"""Transcript exports: TXT / Markdown / JSON / SRT. Uses edited text when present, raw text otherwise."""
import json

from app.models.tables import Transcript, Video


def seg_text(seg) -> str:
    return seg.edited_text if seg.edited_text is not None else seg.raw_text


def _clock(ms: int, sep: str | None = None) -> str:
    h, rem = divmod(ms, 3_600_000)
    m, rem = divmod(rem, 60_000)
    s, milli = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d}{sep}{milli:03d}" if sep else f"{h:02d}:{m:02d}:{s:02d}"


def to_txt(t: Transcript) -> str:
    lines = []
    for s in t.segments:
        who = f"{s.speaker_label}: " if s.speaker_label else ""
        lines.append(f"[{_clock(s.start_ms)}] {who}{seg_text(s)}")
    return "\n".join(lines) + "\n"


def to_markdown(t: Transcript, video: Video) -> str:
    out = [f"# {video.title}", "", f"- 文字起こし版: revision {t.revision}（{t.provider} / {t.model or '-'}）",
           f"- 言語: {t.language}", ""]
    if t.sections:
        out += ["## 記事用整形（質問・回答）", ""]
        for sec in t.sections:
            out += [f"### {sec.title or '（無題）'}", ""]
            if sec.question:
                out += [f"**Q.** {sec.question}", ""]
            if sec.answer:
                out += [f"**A.** {sec.answer}", ""]
            by_id = {str(s.id): s for s in t.segments}
            src = [by_id[i] for i in sec.source_segment_ids if i in by_id]
            if src:
                out += [f"<!-- 出典: {_clock(min(s.start_ms for s in src))}–{_clock(max(s.end_ms for s in src))} -->", ""]
    out += ["## 逐語録", ""]
    prev = object()
    for s in t.segments:
        if s.speaker_label != prev:
            out += ["", f"**{s.speaker_label or '（話者未設定）'}**", ""]
            prev = s.speaker_label
        flag = " ⚠要確認" if s.needs_review else ""
        out.append(f"- `[{_clock(s.start_ms)}]` {seg_text(s)}{flag}")
    return "\n".join(out) + "\n"


def to_srt(t: Transcript) -> str:
    blocks, n = [], 0
    for s in t.segments:
        text = seg_text(s).strip()
        if s.end_ms <= s.start_ms or not text:
            continue
        n += 1
        who = f"{s.speaker_label}: " if s.speaker_label else ""
        blocks.append(f"{n}\n{_clock(s.start_ms, ',')} --> {_clock(s.end_ms, ',')}\n{who}{text}\n")
    return "\n".join(blocks)


def to_dict(t: Transcript) -> dict:
    return {
        "transcript_id": str(t.id), "video_id": str(t.video_id), "language": t.language, "revision": t.revision,
        "provider": t.provider, "model": t.model,
        "segments": [{"segment_id": str(s.id), "start_ms": s.start_ms, "end_ms": s.end_ms,
                      "speaker_label": s.speaker_label, "raw_text": s.raw_text, "edited_text": s.edited_text,
                      "needs_review": s.needs_review} for s in t.segments],
        "sections": [{"section_id": str(x.id), "title": x.title, "question": x.question, "answer": x.answer,
                      "source_segment_ids": x.source_segment_ids} for x in t.sections],
    }


def render(t: Transcript, video: Video, fmt: str) -> tuple[str, str, str]:
    """Returns (content, media_type, extension)."""
    if fmt == "txt":
        return to_txt(t), "text/plain; charset=utf-8", "txt"
    if fmt == "md":
        return to_markdown(t, video), "text/markdown; charset=utf-8", "md"
    if fmt == "srt":
        return to_srt(t), "application/x-subrip; charset=utf-8", "srt"
    if fmt == "json":
        return json.dumps(to_dict(t), ensure_ascii=False, indent=2), "application/json", "json"
    raise ValueError(fmt)
