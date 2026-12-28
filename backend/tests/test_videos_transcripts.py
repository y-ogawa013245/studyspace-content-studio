"""AC-01..05, 08, 09 (ids refer to docs/requirements.md section 17)."""
import io
import json
import uuid
import zipfile

import pytest

from app.core.config import get_settings
from app.core.db import session_scope
from app.models.tables import Image, Video
from app.providers.storage import get_storage
from tests.conftest import PASSWORD, Api, drain
from tests.helpers import job_of, transcribe


def test_auth_required_csrf_and_lockout(editor):
    anon = Api()
    assert anon.get("/videos").status_code == 401
    assert anon.get("/auth/me").status_code == 401
    # state-changing request without the CSRF header is rejected even with a valid session cookie
    assert editor.c.post("/api/v1/auth/logout").status_code == 403
    for _ in range(get_settings().login_max_failures):
        assert anon.login("editor1", "wrong-password").status_code == 401
    assert anon.login("editor1", PASSWORD).status_code == 429
    assert editor.post("/auth/logout").status_code == 204
    assert editor.get("/auth/me").status_code == 401


def test_error_schema_and_request_id(editor):
    r = editor.get(f"/videos/{uuid.uuid4()}")
    assert r.status_code == 404
    body = r.json()["error"]
    assert body["code"] == "NOT_FOUND" and body["request_id"] == r.headers["X-Request-ID"]


def test_ac01_upload_list_and_range_playback(editor, media_dir):
    r = editor.upload(media_dir / "talk.mp4", title="英語の勉強法インタビュー")
    assert r.status_code == 201, r.text
    v = r.json()
    assert v["has_audio"] and v["duration_ms"] == pytest.approx(12000, abs=300) and len(v["sha256"]) == 64
    assert v["processing_state"] == "PROCESSING"
    drain()
    listed = editor.get("/videos", params={"q": "英語"}).json()
    assert listed["total"] == 1 and listed["items"][0]["has_thumbnail"] and listed["items"][0]["playable"]
    assert editor.get("/videos", params={"q": "数学"}).json()["total"] == 0
    assert editor.get("/videos", params={"state": "IDLE"}).json()["total"] == 1
    full = editor.get(f"/videos/{v['id']}/stream")
    assert full.status_code == 200 and len(full.content) == v["size_bytes"]
    part = editor.get(f"/videos/{v['id']}/stream", headers={"Range": "bytes=100-199"})
    assert part.status_code == 206 and part.content == full.content[100:200]
    assert part.headers["content-range"] == f"bytes 100-199/{v['size_bytes']}"
    assert editor.get(f"/videos/{v['id']}/thumbnail").headers["content-type"] == "image/jpeg"
    # original is stored under a server-generated key, not the user-supplied filename
    with session_scope() as db:
        assert db.get(Video, uuid.UUID(v["id"])).storage_key == f"projects/{v['id']}/original/source.mp4"
    patched = editor.patch(f"/videos/{v['id']}", json={"theme": "英語", "performer_labels": ["回答者A"],
                                                       "categories": ["勉強法"], "memo": "メモ"}).json()
    assert patched["theme"] == "英語" and patched["title"] == "英語の勉強法インタビュー"
    assert editor.get("/videos", params={"performer": "回答者A"}).json()["total"] == 1


def test_ac01_mov_gets_playback_proxy_on_same_timeline(editor, media_dir):
    v = editor.upload(media_dir / "camera.mov").json()
    assert v["container"] == "mov" and not v["playable"]
    assert editor.get(f"/videos/{v['id']}/stream").status_code == 409
    drain()
    assert editor.get(f"/videos/{v['id']}").json()["playable"]
    r = editor.get(f"/videos/{v['id']}/stream", headers={"Range": "bytes=0-99"})
    assert r.status_code == 206 and r.headers["content-type"] == "video/mp4"
    dl = editor.get(f"/videos/{v['id']}/download")  # original stays untouched
    assert len(dl.content) == v["size_bytes"] and "camera.mov" in dl.headers["content-disposition"]


def test_ac02_state_survives_process_restart(editor, uploaded):
    """Jobs and videos live in PostgreSQL only: a brand new client/worker sees the same state."""
    r = editor.post(f"/videos/{uploaded['id']}/jobs", json={"type": "TRANSCRIBE"})
    fresh = Api()
    fresh.login("editor1")
    assert fresh.get(f"/jobs/{r.json()['job_id']}").json()["status"] == "WAITING"
    assert fresh.get("/videos").json()["total"] == 1
    drain()
    assert fresh.get(f"/jobs/{r.json()['job_id']}").json()["status"] == "COMPLETED"


def test_ac03_ac04_transcript_sync_edit_conflict_and_retranscribe(editor, uploaded):
    t = transcribe(editor, uploaded["id"])
    segs = t["segments"]
    assert t["revision"] == 1 and t["language"] == "ja" and len(segs) == 3
    assert segs[0]["start_ms"] == 0 and segs[-1]["end_ms"] <= uploaded["duration_ms"]
    assert all(s["start_ms"] < s["end_ms"] and s["edited_text"] is None for s in segs)
    tid = t["transcript_id"]

    body = {"revision": 1, "segments": [
        {"segment_id": segs[0]["segment_id"], "speaker_label": "質問者", "edited_text": "英語はどう勉強しましたか。"},
        {"segment_id": segs[1]["segment_id"], "speaker_label": "回答者", "edited_text": "毎日単語を覚えました。"}],
        "sections": [{"title": "英語の勉強法", "question": "英語はどう勉強しましたか？", "answer": "毎日単語を覚えた。",
                      "source_segment_ids": [segs[0]["segment_id"], segs[1]["segment_id"]]}]}
    r = editor.patch(f"/transcripts/{tid}", json=body)
    assert r.status_code == 200, r.text
    saved = r.json()
    assert saved["revision"] == 2 and r.headers["etag"] == f'"{tid}:2"'
    assert saved["segments"][0]["raw_text"] == segs[0]["raw_text"]  # recognition output is immutable
    assert saved["segments"][0]["edited_text"] == "英語はどう勉強しましたか。"
    assert saved["segments"][2]["edited_text"] is None
    assert saved["sections"][0]["source_segment_ids"] == [segs[0]["segment_id"], segs[1]["segment_id"]]

    stale = editor.patch(f"/transcripts/{tid}", json={**body, "revision": 1})
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "REVISION_CONFLICT"
    wrong_etag = editor.patch(f"/transcripts/{tid}", json={"revision": 2}, headers={"If-Match": '"x:1"'})
    assert wrong_etag.status_code == 409
    bad = editor.patch(f"/transcripts/{tid}", json={"revision": 2, "segments": [
        {"segment_id": str(uuid.uuid4()), "edited_text": "x"}]})
    assert bad.status_code == 422

    t2 = transcribe(editor, uploaded["id"])  # re-recognition creates a new version
    assert t2["transcript_id"] != tid and all(s["edited_text"] is None for s in t2["segments"])
    again = editor.get(f"/transcripts/{tid}").json()
    assert again["segments"][0]["edited_text"] == "英語はどう勉強しましたか。" and again["sections"]
    assert len(editor.get(f"/videos/{uploaded['id']}/transcripts").json()) == 2


def test_ac05_auto_and_manual_frames_select_and_delete(editor, uploaded):
    vid = uploaded["id"]
    r = editor.post(f"/videos/{vid}/jobs", json={"type": "EXTRACT_FRAMES", "interval_seconds": 3})
    drain()
    job = job_of(editor, r)
    assert job["status"] == "COMPLETED", job
    frames = editor.get(f"/videos/{vid}/images").json()
    assert 1 <= len(frames) <= 4 and all(f["kind"] == "FRAME" and f["auto_extracted"] for f in frames)
    assert all(f["timestamp_ms"] is not None and not f["is_ai_generated"] for f in frames)
    # re-running does not duplicate existing candidates
    editor.post(f"/videos/{vid}/jobs", json={"type": "EXTRACT_FRAMES", "interval_seconds": 3})
    drain()
    assert len(editor.get(f"/videos/{vid}/images").json()) == len(frames)

    assert editor.post(f"/videos/{vid}/images/extract", json={"timestamp_ms": 999_999}).status_code == 422
    r = editor.post(f"/videos/{vid}/images/extract", json={"timestamp_ms": 7777})
    drain()
    manual_id = job_of(editor, r)["result"]["image_ids"][0]
    manual = next(i for i in editor.get(f"/videos/{vid}/images").json() if i["id"] == manual_id)
    assert manual["timestamp_ms"] == 7777 and not manual["auto_extracted"] and manual["width"] == 640

    r = editor.patch(f"/images/{manual_id}", json={"selection": "SELECTED", "alt_text": "インタビュー中の様子"})
    assert r.json()["selection"] == "SELECTED"
    assert len(editor.get(f"/videos/{vid}/images", params={"selection": "SELECTED"}).json()) == 1
    img = editor.get(f"/images/{manual_id}/download")
    assert img.status_code == 200 and img.headers["content-type"] == "image/jpeg"

    d = editor.post(f"/images/{manual_id}/derive", json={"preset": "square_1_1", "format": "PNG"})
    assert d.status_code == 201, d.text
    derived = d.json()
    assert derived["kind"] == "DERIVED" and derived["parent_image_id"] == manual_id
    assert derived["width"] == derived["height"] == 360 and derived["origin_kind"] == "FRAME"  # cropped, not stretched
    bad = editor.post(f"/images/{manual_id}/derive", json={"crop": {"x": 600, "y": 0, "width": 100, "height": 10}})
    assert bad.status_code == 422

    with session_scope() as db:
        key = db.get(Image, uuid.UUID(manual_id)).storage_key
    r = editor.delete(f"/images/{manual_id}")
    assert editor.get(f"/images/{manual_id}/download").status_code == 404  # hidden as soon as deletion is accepted
    drain()
    assert job_of(editor, r)["status"] == "COMPLETED" and not get_storage().exists(key)
    remaining = editor.get(f"/videos/{vid}/images").json()
    assert manual_id not in [i["id"] for i in remaining]
    kept = next(i for i in remaining if i["id"] == derived["id"])  # derived copy keeps its provenance
    assert kept["parent_image_id"] is None and kept["timestamp_ms"] == 7777


def test_ac08_exports_in_all_formats_and_zip(editor, uploaded):
    vid = uploaded["id"]
    t = transcribe(editor, vid)
    tid, segs = t["transcript_id"], t["segments"]
    editor.patch(f"/transcripts/{tid}", json={"revision": 1, "segments": [
        {"segment_id": segs[0]["segment_id"], "speaker_label": "質問者", "edited_text": "得意科目は何ですか。"},
        {"segment_id": segs[1]["segment_id"], "speaker_label": "回答者"}],
        "sections": [{"title": "得意科目", "question": "得意科目は？", "answer": "数学です。",
                      "source_segment_ids": [segs[0]["segment_id"]]}]})
    txt = editor.get(f"/transcripts/{tid}/export", params={"format": "txt"}).text
    assert "[00:00:00] 質問者: 得意科目は何ですか。" in txt
    md = editor.get(f"/transcripts/{tid}/export", params={"format": "md"}).text
    assert "### 得意科目" in md and "**質問者**" in md and "`[00:00:05]`" in md
    srt = editor.get(f"/transcripts/{tid}/export", params={"format": "srt"}).text
    assert srt.startswith("1\n00:00:00,000 --> 00:00:05,000\n質問者: 得意科目は何ですか。")
    js = editor.get(f"/transcripts/{tid}/export", params={"format": "json"}).json()
    assert js["revision"] == 2 and js["segments"][0]["raw_text"] == segs[0]["raw_text"]
    assert editor.get(f"/transcripts/{tid}/export", params={"format": "docx"}).status_code == 422

    for ts in (2000, 6000):
        editor.post(f"/videos/{vid}/images/extract", json={"timestamp_ms": ts})
    drain()
    imgs = editor.get(f"/videos/{vid}/images").json()
    editor.patch(f"/images/{imgs[0]['id']}", json={"selection": "SELECTED", "alt_text": "板書"})
    assert editor.post(f"/videos/{vid}/exports", json={"image_ids": []}).status_code == 422
    r = editor.post(f"/videos/{vid}/exports", json={"transcript_id": tid})
    drain()
    job = job_of(editor, r)
    assert job["status"] == "COMPLETED", job
    z = zipfile.ZipFile(io.BytesIO(editor.get(f"/exports/{job['result']['export_id']}/download").content))
    names = z.namelist()
    assert "transcript/transcript.md" in names and "transcript/transcript.txt" in names
    assert len([n for n in names if n.startswith("images/")]) == 1  # only the selected image
    assert not any(n.endswith((".mp4", ".mov")) for n in names)  # original video is not included
    manifest = json.loads(z.read("manifest.json"))
    assert manifest["transcript"]["revision"] == 2
    entry = manifest["images"][0]
    assert (entry["kind"], entry["ai_generated"], entry["source_timestamp_ms"], entry["alt_text"]) == (
        "FRAME", False, 2000, "板書")


def test_ac08_export_is_pinned_to_the_confirmed_transcript_revision(editor, uploaded):
    t = transcribe(editor, uploaded["id"])
    r = editor.post(f"/videos/{uploaded['id']}/exports", json={"transcript_id": t["transcript_id"]})
    editor.patch(f"/transcripts/{t['transcript_id']}", json={"revision": 1, "segments": [
        {"segment_id": t["segments"][0]["segment_id"], "edited_text": "変更"}]})
    drain()
    job = job_of(editor, r)
    assert job["status"] == "FAILED" and job["error_code"] == "DEPENDENCY_CHANGED"


def test_ac09_invalid_inputs(editor, media_dir, monkeypatch):
    silent = editor.upload(media_dir / "silent.mp4").json()
    assert silent["has_audio"] is False
    r = editor.post(f"/videos/{silent['id']}/jobs", json={"type": "TRANSCRIBE"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "NO_AUDIO_TRACK"
    assert editor.post(f"/videos/{silent['id']}/jobs", json={"type": "EXTRACT_FRAMES"}).status_code == 202  # images OK

    fake = editor.upload(media_dir / "fake.mp4")  # right extension, wrong content
    assert fake.status_code == 422 and fake.json()["error"]["code"] == "UNSUPPORTED_MEDIA"
    audio = editor.upload(media_dir / "audio_only.mp4")
    assert audio.status_code == 422 and audio.json()["error"]["code"] == "NO_VIDEO_STREAM"
    long = editor.upload(media_dir / "long.mp4")
    assert long.status_code == 422 and long.json()["error"]["code"] == "DURATION_LIMIT_EXCEEDED"
    assert editor.post("/videos", params={"filename": "e.mp4"}, content=b"").status_code == 400

    monkeypatch.setattr(get_settings(), "max_upload_bytes", 1000)
    big = editor.upload(media_dir / "talk.mp4")
    assert big.status_code == 413 and big.json()["error"]["code"] == "FILE_TOO_LARGE"
    monkeypatch.setattr(get_settings(), "max_upload_bytes", 20 * 1024 * 1024)
    monkeypatch.setattr(get_settings(), "min_free_disk_bytes", 10**18)
    assert editor.upload(media_dir / "talk.mp4").status_code == 507

    assert editor.get("/videos").json()["total"] == 1  # only the valid upload was registered
    root = get_storage().root
    assert len(list((root / "projects").iterdir())) == 1  # rejected uploads leave nothing behind
    assert list((root / "tmp" / "uploads").iterdir()) == []


def test_ac09_path_traversal_in_filename_is_neutralised(editor, media_dir):
    r = editor.post("/videos", params={"filename": "../../etc/passwd.mp4"},
                    content=(media_dir / "talk.mp4").read_bytes())
    assert r.status_code == 201 and r.json()["original_filename"] == "passwd.mp4"
    with pytest.raises(ValueError):
        get_storage().path("../outside")


def test_playlist_inputs_cannot_make_ffmpeg_read_other_files(editor, tmp_path):
    secret = tmp_path / "secret.ts"
    secret.write_bytes(b"x" * 1000)
    for body in (f"#EXTM3U\n#EXT-X-TARGETDURATION:5\n#EXTINF:5,\n{secret.as_posix()}\n#EXT-X-ENDLIST\n",
                 f"ffconcat version 1.0\nfile '{secret.as_posix()}'\n",
                 "#EXTM3U\n#EXTINF:5,\nhttp://127.0.0.1:9/x.ts\n#EXT-X-ENDLIST\n"):
        r = editor.post("/videos", params={"filename": "clip.mp4"}, content=body.encode())
        assert r.status_code == 422 and r.json()["error"]["code"] == "UNSUPPORTED_MEDIA"
    assert editor.get("/videos").json()["total"] == 0
