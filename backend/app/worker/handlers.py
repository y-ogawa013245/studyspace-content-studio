"""Job handlers. Each writes into the job's temp dir and registers results only inside ctx.finalize()."""
import json
import time
import uuid
import zipfile
from datetime import timedelta
from pathlib import Path

from PIL import Image as PILImage
from sqlalchemy import delete, select, update
from sqlalchemy.orm import selectinload

from app.core.config import get_settings
from app.core.db import session_scope
from app.models.tables import (
    Export,
    Image,
    Job,
    Transcript,
    TranscriptSegment,
    UsageRecord,
    Video,
    utcnow,
)
from app.providers.image_generation import (
    ProviderOutcomeUnknown,
    ProviderRejected,
    ProviderRetryableError,
    get_image_provider,
)
from app.providers.storage import project_key
from app.providers.transcription import get_transcription_provider
from app.repositories import jobs as jobrepo
from app.services import imaging, media, runtime_settings, transcript_export
from app.worker.context import Defer, JobContext, JobFailed, TargetGone


def _load_video(ctx: JobContext) -> Video:
    with session_scope() as db:
        video = db.get(Video, ctx.video_id) if ctx.video_id else None
        if video is None or video.deletion_state != "ACTIVE":
            raise TargetGone()
        db.expunge(video)
        return video


def _image_row(ctx: JobContext, path: Path, *, kind: str, origin: str, area: str, ext: str, fmt: str,
               **fields) -> Image:
    image_id = uuid.uuid4()
    with PILImage.open(path) as im:
        width, height = im.size
        phash = imaging.dhash(im)
    key = project_key(ctx.video_id, area, f"{image_id}.{ext}")
    size = ctx.commit_file(path, key)
    return Image(id=image_id, video_id=ctx.video_id, source_job_id=ctx.job_id, kind=kind, origin_kind=origin,
                 storage_key=key, width=width, height=height, format=fmt, size_bytes=size, phash=phash, **fields)


# ---------------------------------------------------------------- PROXY_VIDEO
def handle_proxy_video(ctx: JobContext) -> None:
    video = _load_video(ctx)
    src = ctx.storage.path(video.storage_key)
    thumb = ctx.tmp / "thumb.jpg"
    media.extract_frame(src, thumb, min(video.duration_ms // 10, 5000), cancel=ctx.cancel, max_width=480)
    proxy = None
    if video.needs_proxy:
        info = media.probe(src)
        proxy = ctx.tmp / "proxy.mp4"
        media.make_proxy(src, proxy, info, cancel=ctx.cancel, progress=ctx.progress)
        ctx.check()
        # The proxy must share the original's timeline, otherwise transcript/frame times would drift.
        drift = abs(media.probe(proxy).duration_ms - video.duration_ms)
        if drift > max(500, video.duration_ms // 200):
            raise JobFailed("PROXY_TIMELINE_MISMATCH")
    with ctx.finalize() as (_db, job, v):
        v.thumbnail_key = project_key(v.id, "thumb", "thumb.jpg")
        ctx.commit_file(thumb, v.thumbnail_key)
        if proxy:
            v.proxy_storage_key = project_key(v.id, "proxy", "proxy.mp4")
            ctx.commit_file(proxy, v.proxy_storage_key)
        jobrepo.complete(job, {"proxy_created": proxy is not None})


# ---------------------------------------------------------------- TRANSCRIBE
def handle_transcribe(ctx: JobContext) -> None:
    video = _load_video(ctx)
    if not video.has_audio:
        raise JobFailed("NO_AUDIO_TRACK")
    with session_scope() as db:
        hints = runtime_settings.load(db).glossary
    wav = ctx.tmp / "audio.wav"
    media.extract_audio(ctx.storage.path(video.storage_key), wav, video.duration_ms, cancel=ctx.cancel,
                        progress=ctx.sub_progress(0.0, 0.1))
    ctx.check()
    ctx.progress(None)  # model load time is unknown: show indeterminate rather than a made-up number
    try:
        provider = get_transcription_provider()
    except RuntimeError as e:
        raise JobFailed(str(e)) from e
    rows: list[dict] = []
    last_end = 0
    try:
        for seg in provider.transcribe(wav, duration_ms=video.duration_ms, language=ctx.params.get("language", "ja"),
                                       hints=hints, cancel=ctx.cancel, progress=ctx.sub_progress(0.1, 1.0)):
            ctx.check()
            # Map onto the source timeline: clamp to the video and reject inverted/out-of-range segments.
            start = max(0, min(seg.start_ms, video.duration_ms))
            end = max(0, min(seg.end_ms, video.duration_ms))
            start = max(start, min(last_end, end))  # no overlap regressions at chunk boundaries
            if end <= start or not seg.text.strip():
                continue
            last_end = end
            rows.append({"start_ms": start, "end_ms": end, "raw_text": seg.text.strip(),
                         "needs_review": seg.needs_review})
    except RuntimeError as e:
        if str(e) == "PROVIDER_NOT_INSTALLED":
            raise JobFailed("PROVIDER_NOT_INSTALLED") from e
        raise
    ctx.check()
    with ctx.finalize() as (db, job, _v):
        # Always a new transcript version: earlier (possibly edited) versions are never overwritten.
        t = Transcript(video_id=ctx.video_id, provider=provider.name, model=provider.model,
                       language=ctx.params.get("language", "ja"), source_job_id=ctx.job_id, revision=1)
        db.add(t)
        db.flush()
        db.add_all(TranscriptSegment(transcript_id=t.id, order_index=i, **r) for i, r in enumerate(rows))
        jobrepo.complete(job, {"transcript_id": str(t.id), "segments": len(rows)})


# ---------------------------------------------------------------- EXTRACT_FRAME(S)
def handle_extract_frame(ctx: JobContext) -> None:
    video = _load_video(ctx)
    ts = int(ctx.params["timestamp_ms"])
    out = ctx.tmp / "frame.jpg"
    media.extract_frame(ctx.storage.path(video.storage_key), out, ts, cancel=ctx.cancel)
    with ctx.finalize() as (db, job, _v):
        img = _image_row(ctx, out, kind="FRAME", origin="FRAME", area="frames", ext="jpg", fmt="JPEG",
                         timestamp_ms=ts, auto_extracted=False)
        db.add(img)
        jobrepo.complete(job, {"image_ids": [str(img.id)]})


def _candidate_times(ctx: JobContext, video: Video, interval_s: int, limit: int) -> list[int]:
    dur = video.duration_ms
    times = set(range(min(interval_s * 500, dur // 2), dur, interval_s * 1000))
    if ctx.params.get("use_scene_detection", True):
        # Fixed-camera interviews rarely cut, so scene changes only supplement the interval sampling.
        scene = media.detect_scene_changes(ctx.storage.path(video.storage_key), dur, cancel=ctx.cancel,
                                           progress=ctx.sub_progress(0.0, 0.4))
        times.update(t + 200 for t in scene if t + 200 < dur)
    if ctx.params.get("transcript_id"):
        with session_scope() as db:
            t = db.get(Transcript, uuid.UUID(ctx.params["transcript_id"]))
            if t is None or t.video_id != video.id or t.revision != ctx.params.get("transcript_revision"):
                raise JobFailed("DEPENDENCY_CHANGED")  # the pinned transcript version no longer exists
            prev = None
            for s in t.segments:  # representative time: where the speaker changes (start of each Q/A turn)
                if s.speaker_label != prev:
                    times.add(min(dur - 1, s.start_ms + min(1500, (s.end_ms - s.start_ms) // 2)))
                    prev = s.speaker_label
    ordered: list[int] = []
    for t in sorted(x for x in times if 0 <= x < dur):
        if not ordered or t - ordered[-1] >= 2000:
            ordered.append(t)
    if len(ordered) > limit:  # thin out evenly rather than truncating the end of the video
        step = len(ordered) / limit
        ordered = [ordered[int(i * step)] for i in range(limit)]
    return ordered


def handle_extract_frames(ctx: JobContext) -> None:
    video = _load_video(ctx)
    with session_scope() as db:
        rs = runtime_settings.load(db)
        existing = db.execute(select(Image.timestamp_ms, Image.phash).where(
            Image.video_id == video.id, Image.kind == "FRAME", Image.auto_extracted.is_(True))).all()
    interval = int(ctx.params.get("interval_seconds") or rs.frame_interval_seconds)
    limit = min(int(ctx.params.get("max_candidates") or rs.max_frame_candidates), rs.max_frame_candidates)
    times = _candidate_times(ctx, video, interval, limit)
    have_ts = {t for t, _ in existing}
    kept_hashes = [h for _, h in existing if h]
    src = ctx.storage.path(video.storage_key)
    accepted: list[tuple[int, Path]] = []
    skipped = {"existing": 0, "poor_quality": 0, "similar": 0, "unavailable": 0}
    for i, ts in enumerate(times):
        ctx.check()
        ctx.progress(0.4 + 0.6 * i / max(1, len(times)))
        if ts in have_ts:
            skipped["existing"] += 1
            continue
        out = ctx.tmp / f"f{i:04d}.jpg"
        try:
            media.extract_frame(src, out, ts, cancel=ctx.cancel)
        except media.MediaError:
            skipped["unavailable"] += 1
            continue
        with PILImage.open(out) as im:
            brightness, sharpness = imaging.quality(im)
            h = imaging.dhash(im)
        if imaging.is_poor(brightness, sharpness):
            skipped["poor_quality"] += 1
        elif any(imaging.hamming(h, k) <= 3 for k in kept_hashes):
            skipped["similar"] += 1
        else:
            kept_hashes.append(h)
            accepted.append((ts, out))
            continue
        out.unlink(missing_ok=True)
    with ctx.finalize() as (db, job, _v):
        imgs = [_image_row(ctx, p, kind="FRAME", origin="FRAME", area="frames", ext="jpg", fmt="JPEG",
                           timestamp_ms=ts, auto_extracted=True) for ts, p in accepted]
        db.add_all(imgs)
        jobrepo.complete(job, {"image_ids": [str(i.id) for i in imgs], "candidates": len(times), "skipped": skipped})


# ---------------------------------------------------------------- GENERATE_IMAGE
def handle_generate_image(ctx: JobContext) -> None:
    _load_video(ctx)
    with session_scope() as db:
        rs = runtime_settings.load(db)
        video = db.get(Video, ctx.video_id)
        consent = (video.consent_flags or {}).get("external_ai", "UNKNOWN")
    provider = get_image_provider()
    # Re-check at execution time: the feature may have been disabled after the job was accepted.
    if not rs.ai_image_enabled or provider is None:
        raise JobFailed("AI_IMAGE_DISABLED")
    if provider.is_external and consent != "GRANTED":
        raise JobFailed("EXTERNAL_AI_NOT_PERMITTED")
    target_w, target_h = imaging.PRESETS[ctx.params["preset"]]
    native_w, native_h = provider.native_size(target_w, target_h)
    count = int(ctx.params["count"])
    results: list[tuple[Path, str]] = []
    actual_cost: float | None = None
    cancelled = False
    for i in range(count):
        if ctx.cancel.is_set():
            if ctx.lost:
                ctx.check()
            cancelled = True  # stop before the next billable call; keep what was already paid for
            break
        ctx.progress(i / count)
        key = f"{ctx.job_id}:{i}"  # provider-side idempotency key
        try:
            gen = _call_with_retry(lambda key=key: provider.generate(
                ctx.params["prompt"], width=native_w, height=native_h, idempotency_key=key))
        except ProviderRejected as e:
            raise JobFailed("PROVIDER_REJECTED") from e
        except ProviderRetryableError as e:
            raise JobFailed("PROVIDER_UNAVAILABLE") from e
        except (ProviderOutcomeUnknown, TimeoutError) as e:
            # The request may have been billed. No automatic re-run: a human decides after checking the provider.
            raise JobFailed("EXTERNAL_OUTCOME_UNKNOWN") from e
        img = imaging.crop_to_aspect(imaging.open_bytes(gen.data), target_w, target_h)
        out = ctx.tmp / f"gen{i}.png"
        imaging.save_image(img, out, "PNG")
        results.append((out, key))
        if gen.actual_cost is not None:
            actual_cost = (actual_cost or 0) + gen.actual_cost
    with ctx.finalize(allow_cancelling=True) as (db, job, _v):
        imgs = [_image_row(ctx, p, kind="AI_GENERATED", origin="AI_GENERATED", area="generated", ext="png",
                           fmt="PNG", timestamp_ms=None, prompt=ctx.params["prompt"], provider=provider.name,
                           model=provider.model) for p, _ in results]
        db.add_all(imgs)
        db.execute(update(UsageRecord).where(UsageRecord.job_id == job.id, UsageRecord.status == "RESERVED")
                   .values(status="CONFIRMED" if imgs else "RELEASED", amount=len(imgs), actual_cost=actual_cost))
        result = {"image_ids": [str(i.id) for i in imgs], "requested": count}
        if cancelled or job.status == "CANCEL_REQUESTED":
            job.result = result
            jobrepo.finish(job, "CANCELLED", None)
        else:
            jobrepo.complete(job, result)


def _call_with_retry(fn, attempts: int = 3):
    for n in range(attempts):
        try:
            return fn()
        except ProviderRetryableError:
            if n == attempts - 1:
                raise
            time.sleep(min(8, 2 ** n))


# ---------------------------------------------------------------- EXPORT_ZIP
def _safe_name(text: str, fallback: str) -> str:
    cleaned = "".join(c for c in text if c.isalnum() or c in "-_ ").strip().replace(" ", "_")[:60]
    return cleaned or fallback


def handle_export_zip(ctx: JobContext) -> None:
    video = _load_video(ctx)
    zpath = ctx.tmp / "export.zip"
    manifest: dict = {"video": {"id": str(video.id), "title": video.title, "duration_ms": video.duration_ms},
                      "generated_at": utcnow().isoformat(), "transcript": None, "images": []}
    with session_scope() as db, zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        if ctx.params.get("transcript_id"):
            t = db.scalar(select(Transcript).where(Transcript.id == uuid.UUID(ctx.params["transcript_id"]))
                          .options(selectinload(Transcript.segments), selectinload(Transcript.sections)))
            if t is None or t.video_id != video.id or t.deletion_state != "ACTIVE":
                raise JobFailed("DEPENDENCY_CHANGED")
            if t.revision != ctx.params.get("transcript_revision"):
                raise JobFailed("DEPENDENCY_CHANGED")  # export exactly the version the user confirmed
            for fmt in ctx.params.get("formats", ["md", "txt"]):
                content, _mt, ext = transcript_export.render(t, video, fmt)
                z.writestr(f"transcript/transcript.{ext}", content)
            manifest["transcript"] = {"id": str(t.id), "revision": t.revision, "provider": t.provider,
                                      "model": t.model, "formats": ctx.params.get("formats", ["md", "txt"])}
        ids = [uuid.UUID(i) for i in ctx.params.get("image_ids", [])]
        images = db.scalars(select(Image).where(Image.video_id == video.id, Image.id.in_(ids),
                                                Image.deletion_state == "ACTIVE").order_by(Image.created_at)).all()
        if len(images) != len(set(ids)):
            raise JobFailed("DEPENDENCY_CHANGED")
        for n, img in enumerate(images, 1):
            ctx.check()
            ctx.progress(n / max(1, len(images)))
            ext = imaging.FORMATS[img.format]
            # Archive paths are generated here, never taken from user-controlled names.
            name = f"images/{n:03d}_{img.kind.lower()}_{img.id.hex[:8]}.{ext}"
            z.write(ctx.storage.path(img.storage_key), name)
            manifest["images"].append({
                "file": name, "id": str(img.id), "kind": img.kind, "origin_kind": img.origin_kind,
                "ai_generated": img.origin_kind == "AI_GENERATED", "source_timestamp_ms": img.timestamp_ms,
                "parent_image_id": str(img.parent_image_id) if img.parent_image_id else None,
                "width": img.width, "height": img.height, "format": img.format, "alt_text": img.alt_text,
                "provider": img.provider, "model": img.model, "created_at": img.created_at.isoformat(),
            })
        z.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
    with ctx.finalize() as (db, job, _v):
        export_id = uuid.uuid4()
        key = project_key(ctx.video_id, "exports", f"{export_id}.zip")
        size = ctx.commit_file(zpath, key)
        db.add(Export(id=export_id, video_id=ctx.video_id, source_job_id=ctx.job_id, storage_key=key, size_bytes=size,
                      expires_at=utcnow() + timedelta(hours=get_settings().export_ttl_hours)))
        jobrepo.complete(job, {"export_id": str(export_id)})


# ---------------------------------------------------------------- DELETE_*
def handle_delete_video(ctx: JobContext) -> None:
    """Order: (API) mark DELETING + request cancellation -> wait for running jobs -> delete files ->
    delete DB rows. Any failure leaves DELETE_FAILED and the job can be retried; steps are idempotent."""
    with session_scope() as db:
        video = db.get(Video, ctx.target_id)
        if video is None:
            exists = False
        else:
            exists = True
            if video.deletion_state == "ACTIVE":
                raise JobFailed("NOT_MARKED_FOR_DELETION")
            jobrepo.cancel_all_for_video(db, video.id, except_job_id=ctx.job_id)
    if exists:
        with session_scope() as db:
            if jobrepo.count_running_for_video(db, ctx.target_id, ctx.job_id):
                raise Defer(3)  # wait until other workers have actually stopped
    try:
        ctx.storage.delete_prefix(f"projects/{ctx.target_id}")
    except OSError as e:
        raise JobFailed("FILE_DELETE_FAILED", retryable=True) from e
    with ctx.finalize(require_video=False) as (db, job, _):
        # Other job rows may hold prompts in their parameters: remove them. Usage and audit rows stay.
        db.execute(delete(Job).where(Job.video_id == ctx.target_id, Job.id != ctx.job_id))
        db.execute(delete(Video).where(Video.id == ctx.target_id))
        jobrepo.complete(job, {"deleted": True})


def handle_delete_asset(ctx: JobContext) -> None:
    kind = ctx.params["asset_type"]
    with session_scope() as db:
        if kind == "image":
            img = db.get(Image, ctx.target_id)
            keys = [img.storage_key] if img else []
        else:
            keys = []
    try:
        for key in keys:
            ctx.storage.delete(key)
    except OSError as e:
        raise JobFailed("FILE_DELETE_FAILED", retryable=True) from e
    with ctx.finalize(require_video=False) as (db, job, _):
        model = Image if kind == "image" else Transcript
        db.execute(delete(model).where(model.id == ctx.target_id, model.deletion_state != "ACTIVE"))
        jobrepo.complete(job, {"deleted": True})


def handle_format_transcript(ctx: JobContext) -> None:
    raise JobFailed("NOT_IMPLEMENTED")  # Phase 3 extension (AI formatting)


HANDLERS = {
    "PROXY_VIDEO": handle_proxy_video,
    "TRANSCRIBE": handle_transcribe,
    "EXTRACT_FRAME": handle_extract_frame,
    "EXTRACT_FRAMES": handle_extract_frames,
    "GENERATE_IMAGE": handle_generate_image,
    "EXPORT_ZIP": handle_export_zip,
    "DELETE_VIDEO": handle_delete_video,
    "DELETE_ASSET": handle_delete_asset,
    "FORMAT_TRANSCRIPT": handle_format_transcript,
}
