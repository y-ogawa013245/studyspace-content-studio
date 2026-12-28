"""AC-06, 07, 10..13, 15 (ids refer to docs/requirements.md section 17)."""
import logging
import os
import threading
import time
import uuid
from datetime import timedelta

import pytest
from sqlalchemy import select, update

from app.core.config import get_settings
from app.core.db import session_scope
from app.models.tables import AuditLog, Image, Job, Transcript, UsageRecord, Video, utcnow
from app.providers import image_generation
from app.providers.storage import get_storage
from app.repositories import jobs as jobrepo
from app.worker import handlers, maintenance
from app.worker.context import LostJob, TargetGone
from app.worker.main import run_one
from tests.conftest import PASSWORD, Api, drain
from tests.helpers import GEN, ai_enabled, context_for, job_of, transcribe  # noqa: F401


# ------------------------------------------------------------------ AC-06 / AC-07 / AC-13
def test_ac06_ai_disabled_blocks_generation_but_nothing_else(editor, admin, uploaded, monkeypatch):
    def boom(*a, **k):
        raise AssertionError("provider must not be called while disabled")
    monkeypatch.setattr(image_generation.MockImageProvider, "generate", boom)
    vid = uploaded["id"]
    pv = editor.get(f"/videos/{vid}/images/generate/preview").json()
    assert pv["enabled"] is False and pv["disabled_reason"] == "DISABLED_BY_ENVIRONMENT"
    r = editor.post(f"/videos/{vid}/images/generate", json=GEN)
    assert r.status_code == 409 and r.json()["error"]["code"] == "AI_IMAGE_DISABLED"
    assert admin.patch("/admin/settings", json={"ai_image_enabled": True}).status_code == 409  # env is the master switch
    with session_scope() as db:
        assert db.scalar(select(UsageRecord)) is None
    transcribe(editor, vid)  # everything else still works
    editor.post(f"/videos/{vid}/images/extract", json={"timestamp_ms": 1000})
    assert drain() == 1 and len(editor.get(f"/videos/{vid}/images").json()) == 1


def test_ac06_job_accepted_then_feature_disabled_is_not_executed(editor, uploaded, ai_enabled, monkeypatch):  # noqa: F811
    r = editor.post(f"/videos/{uploaded['id']}/images/generate", json=GEN)
    monkeypatch.setattr(get_settings(), "ai_image_enabled", False)
    drain()
    job = job_of(editor, r)
    assert job["status"] == "FAILED" and job["error_code"] == "AI_IMAGE_DISABLED"
    assert ai_enabled.get("/admin/usage").json()["records"][0]["status"] == "RELEASED"


def test_ac07_generation_requires_confirmation_respects_limits_and_is_labelled(editor, uploaded, ai_enabled):  # noqa: F811
    vid = uploaded["id"]
    pv = editor.get(f"/videos/{vid}/images/generate/preview", params={"count": 2}).json()
    assert pv["enabled"] and pv["estimated_cost"] == 20 and pv["daily_limit"] == 5 and not pv["sends_data_externally"]
    r = editor.post(f"/videos/{vid}/images/generate", json={**GEN, "confirm_cost": False})
    assert r.status_code == 422 and r.json()["error"]["code"] == "CONFIRMATION_REQUIRED"

    r = editor.post(f"/videos/{vid}/images/generate", json={**GEN, "count": 2})
    dup = editor.post(f"/videos/{vid}/images/generate", json={**GEN, "count": 2})  # double click
    assert dup.json()["job_id"] == r.json()["job_id"]
    drain()
    job = job_of(editor, r)
    assert job["status"] == "COMPLETED" and len(job["result"]["image_ids"]) == 2
    imgs = editor.get(f"/videos/{vid}/images", params={"kind": "AI_GENERATED"}).json()
    assert len(imgs) == 2
    for i in imgs:
        assert i["is_ai_generated"] and i["timestamp_ms"] is None and i["provider"] == "mock"
        assert (i["width"], i["height"]) == (1200, 630)  # provider returned 1536x1024: cropped, never stretched
    u = ai_enabled.get("/admin/usage").json()
    assert u["images_today"] == 2 and len(u["records"]) == 1
    rec = u["records"][0]
    assert rec["status"] == "CONFIRMED" and rec["estimated_cost"] == 20 and rec["actual_cost"] == 0

    over = editor.post(f"/videos/{vid}/images/generate", json={**GEN, "count": 4})
    assert over.status_code == 429 and over.json()["error"]["code"] == "DAILY_LIMIT_EXCEEDED"
    ai_enabled.patch("/admin/settings", json={"ai_image_daily_limit": 100, "ai_monthly_budget_limit": 15})
    over = editor.post(f"/videos/{vid}/images/generate", json={**GEN, "count": 2})
    assert over.status_code == 429 and over.json()["error"]["code"] == "BUDGET_EXCEEDED"
    assert ai_enabled.get("/admin/usage").json()["images_today"] == 2  # rejected requests reserve nothing


def test_ac07_external_provider_needs_recorded_consent(editor, uploaded, ai_enabled, monkeypatch):  # noqa: F811
    monkeypatch.setattr(image_generation.MockImageProvider, "is_external", True)
    vid = uploaded["id"]
    assert editor.get(f"/videos/{vid}/images/generate/preview").json()["sends_data_externally"] is True
    r = editor.post(f"/videos/{vid}/images/generate", json=GEN)
    assert r.status_code == 409 and r.json()["error"]["code"] == "EXTERNAL_AI_NOT_PERMITTED"
    editor.patch(f"/videos/{vid}", json={"consent_flags": {"filming": "GRANTED", "article_use": "GRANTED",
                                                           "external_ai": "GRANTED"}})
    assert editor.post(f"/videos/{vid}/images/generate", json=GEN).status_code == 202


def test_ac07_cancel_between_images_keeps_paid_results_and_records_usage(editor, uploaded, ai_enabled, monkeypatch):  # noqa: F811
    real = image_generation.MockImageProvider.generate
    r = editor.post(f"/videos/{uploaded['id']}/images/generate", json={**GEN, "count": 3})
    jid = r.json()["job_id"]

    def cancel_after_first(self, prompt, **kw):
        out = real(self, prompt, **kw)
        with session_scope() as db:  # the user presses cancel while image 1 is being produced
            jobrepo.request_cancel(db, db.get(Job, uuid.UUID(jid)))
        return out
    monkeypatch.setattr(image_generation.MockImageProvider, "generate", cancel_after_first)
    monkeypatch.setattr(get_settings(), "job_lease_seconds", 4)
    real_open = handlers.imaging.open_bytes

    def slow_open(data):
        time.sleep(2.5)  # let the heartbeat observe CANCEL_REQUESTED
        return real_open(data)
    monkeypatch.setattr(handlers.imaging, "open_bytes", slow_open)
    drain()
    job = editor.get(f"/jobs/{jid}").json()
    assert job["status"] == "CANCELLED" and len(job["result"]["image_ids"]) == 1  # no further billable calls
    rec = ai_enabled.get("/admin/usage").json()["records"][0]
    assert rec["status"] == "CONFIRMED" and rec["amount"] == 1


def test_ac13_timeout_means_unknown_outcome_no_automatic_recharge(editor, uploaded, ai_enabled, monkeypatch):  # noqa: F811
    calls = []

    def timeout(self, prompt, **kw):
        calls.append(kw["idempotency_key"])
        raise image_generation.ProviderOutcomeUnknown()
    monkeypatch.setattr(image_generation.MockImageProvider, "generate", timeout)
    vid = uploaded["id"]
    r = editor.post(f"/videos/{vid}/images/generate", json=GEN)
    drain()
    job = job_of(editor, r)
    assert job["status"] == "FAILED" and job["error_code"] == "EXTERNAL_OUTCOME_UNKNOWN" and job["attempts"] == 1
    assert len(calls) == 1 and drain() == 0  # never re-sent on its own
    u = ai_enabled.get("/admin/usage").json()
    assert u["records"][0]["status"] == "UNKNOWN" and u["images_today"] == 1  # still counted against the limit
    blocked = editor.post(f"/jobs/{job['id']}/retry")
    assert blocked.status_code == 409 and blocked.json()["error"]["code"] == "DUPLICATE_CHARGE_RISK"
    ok = editor.post(f"/jobs/{job['id']}/retry", json={"acknowledge_possible_duplicate_charge": True})
    assert ok.status_code == 202 and ok.json()["job_id"] != job["id"]


def test_ac13_transient_failure_before_send_is_retried_within_the_job(editor, uploaded, ai_enabled, monkeypatch):  # noqa: F811
    real, state = image_generation.MockImageProvider.generate, {"n": 0}

    def flaky(self, prompt, **kw):
        state["n"] += 1
        if state["n"] == 1:
            raise image_generation.ProviderRetryableError()
        return real(self, prompt, **kw)
    monkeypatch.setattr(image_generation.MockImageProvider, "generate", flaky)
    monkeypatch.setattr(handlers.time, "sleep", lambda s: None)
    r = editor.post(f"/videos/{uploaded['id']}/images/generate", json=GEN)
    drain()
    assert job_of(editor, r)["status"] == "COMPLETED" and state["n"] == 2


def test_ac13_worker_death_during_generation_is_not_rerun(editor, uploaded, ai_enabled):  # noqa: F811
    r = editor.post(f"/videos/{uploaded['id']}/images/generate", json=GEN)
    with session_scope() as db:
        job = jobrepo.claim(db)  # a worker takes the job ...
        job.lease_until = utcnow() - timedelta(seconds=1)  # ... and dies mid-request
    assert drain() == 0
    job = job_of(editor, r)
    assert job["status"] == "FAILED" and job["error_code"] == "EXTERNAL_OUTCOME_UNKNOWN"
    assert ai_enabled.get("/admin/usage").json()["records"][0]["status"] == "UNKNOWN"


# ------------------------------------------------------------------ AC-10
def test_ac10_duplicate_submission_returns_the_same_job(editor, uploaded):
    a = editor.post(f"/videos/{uploaded['id']}/jobs", json={"type": "TRANSCRIBE"}).json()
    b = editor.post(f"/videos/{uploaded['id']}/jobs", json={"type": "TRANSCRIBE"}).json()
    assert a["job_id"] == b["job_id"]
    assert drain() == 1 and len(editor.get(f"/videos/{uploaded['id']}/transcripts").json()) == 1


def test_ac10_two_workers_never_claim_the_same_job(editor, uploaded):
    editor.post(f"/videos/{uploaded['id']}/jobs", json={"type": "TRANSCRIBE"})
    with session_scope() as db1, session_scope() as db2:
        first = jobrepo.claim(db1)   # row stays locked until db1 commits
        second = jobrepo.claim(db2)  # SKIP LOCKED: sees nothing instead of waiting or double-claiming
        assert first is not None and second is None


def test_ac10_worker_crash_is_recovered_and_stale_attempt_cannot_register(editor, uploaded):
    r = editor.post(f"/videos/{uploaded['id']}/jobs", json={"type": "TRANSCRIBE"})
    with session_scope() as db:
        dead = jobrepo.claim(db)
        stale = context_for(dead)
        dead.lease_until = utcnow() - timedelta(seconds=1)  # heartbeat stopped: lease expires
    assert drain() == 1  # another worker re-runs it under a new attempt id
    job = job_of(editor, r)
    assert job["status"] == "COMPLETED" and job["attempts"] == 2
    with pytest.raises(LostJob):  # the old attempt wakes up late and tries to register its result
        handlers.handle_transcribe(stale)
    assert len(editor.get(f"/videos/{uploaded['id']}/transcripts").json()) == 1

    # attempts exhausted -> FAILED instead of looping forever
    r = editor.post(f"/videos/{uploaded['id']}/jobs", json={"type": "TRANSCRIBE"})
    for _ in range(get_settings().job_max_attempts):
        with session_scope() as db:
            jobrepo.claim(db).lease_until = utcnow() - timedelta(seconds=1)
    assert drain() == 0
    job = job_of(editor, r)
    assert job["status"] == "FAILED" and job["error_code"] == "WORKER_LOST"


def test_ac10_cancel_waiting_and_running_then_retry(editor, uploaded, monkeypatch):
    vid = uploaded["id"]
    r = editor.post(f"/videos/{vid}/jobs", json={"type": "TRANSCRIBE"})
    jid = r.json()["job_id"]
    assert editor.post(f"/jobs/{jid}/cancel").json()["status"] == "CANCELLED"
    assert editor.post(f"/jobs/{jid}/cancel").status_code == 409
    assert drain() == 0

    retry = editor.post(f"/jobs/{jid}/retry")
    assert retry.status_code == 202
    jid2 = retry.json()["job_id"]
    started, release = threading.Event(), threading.Event()
    real = handlers.media.extract_audio

    def slow_extract(src, dst, duration_ms, cancel=None, progress=None):
        started.set()
        release.wait(10)
        real(src, dst, duration_ms, cancel=cancel, progress=progress)
    monkeypatch.setattr(handlers.media, "extract_audio", slow_extract)
    monkeypatch.setattr(get_settings(), "job_lease_seconds", 4)  # heartbeat every second
    worker = threading.Thread(target=run_one)
    worker.start()
    assert started.wait(10)
    assert editor.get(f"/jobs/{jid2}").json()["progress"] is None  # unknown progress is not invented
    assert editor.post(f"/jobs/{jid2}/cancel").json()["status"] == "CANCEL_REQUESTED"
    time.sleep(2.5)  # heartbeat notices the request
    release.set()
    worker.join(20)
    assert editor.get(f"/jobs/{jid2}").json()["status"] == "CANCELLED"
    assert editor.get(f"/videos/{vid}/transcripts").json() == []
    assert not (get_storage().root / "tmp" / jid2).exists()  # workspace cleaned up

    monkeypatch.setattr(handlers.media, "extract_audio", real)
    again = editor.post(f"/jobs/{jid2}/retry")
    drain()
    assert job_of(editor, again)["status"] == "COMPLETED"


def test_ac10_failed_rerun_keeps_existing_artifacts(editor, uploaded, monkeypatch):
    t = transcribe(editor, uploaded["id"])

    def broken(*a, **k):
        raise handlers.media.MediaError("MEDIA_COMMAND_FAILED")
    monkeypatch.setattr(handlers.media, "extract_audio", broken)
    r = editor.post(f"/videos/{uploaded['id']}/jobs", json={"type": "TRANSCRIBE"})
    drain()
    job = job_of(editor, r)
    assert job["status"] == "FAILED" and job["error_code"] == "MEDIA_COMMAND_FAILED"
    assert editor.get(f"/videos/{uploaded['id']}").json()["processing_state"] == "FAILED"
    assert editor.get("/videos", params={"state": "FAILED"}).json()["total"] == 1
    assert editor.get(f"/transcripts/{t['transcript_id']}").status_code == 200


# ------------------------------------------------------------------ AC-11
def test_ac11_delete_video_removes_everything_and_blocks_resurrection(editor, uploaded):
    vid = uploaded["id"]
    t = transcribe(editor, vid)
    editor.post(f"/videos/{vid}/images/extract", json={"timestamp_ms": 1000})
    drain()
    # a frame job is "in flight" on another worker when deletion is requested
    pending = editor.post(f"/videos/{vid}/images/extract", json={"timestamp_ms": 3000})
    with session_scope() as db:
        inflight = context_for(jobrepo.claim(db))
    project = get_storage().root / "projects" / vid

    r = editor.delete(f"/videos/{vid}")
    assert r.status_code == 202
    # from the moment deletion is accepted: no viewing, no new jobs
    assert editor.get(f"/videos/{vid}/stream").status_code == 404
    assert editor.get(f"/transcripts/{t['transcript_id']}").status_code == 404
    assert editor.post(f"/videos/{vid}/jobs", json={"type": "TRANSCRIBE"}).status_code == 404
    assert editor.get(f"/videos/{vid}").json()["deletion_state"] == "DELETING"
    assert editor.get(f"/jobs/{pending.json()['job_id']}").json()["status"] == "CANCEL_REQUESTED"

    assert run_one()  # delete job defers while the other job has not stopped
    assert project.exists() and editor.get(f"/jobs/{r.json()['job_id']}").json()["status"] == "WAITING"
    with pytest.raises(TargetGone):  # the in-flight worker finishes late: its result is refused
        handlers.handle_extract_frame(inflight)
    with session_scope() as db:
        jobrepo.finish(jobrepo.lock_attempt(db, inflight.job_id, inflight.attempt_id), "CANCELLED", None)
        db.execute(update(Job).where(Job.type == "DELETE_VIDEO").values(run_after=utcnow()))
    drain()
    done = editor.get(f"/jobs/{r.json()['job_id']}").json()  # the delete record itself survives
    assert done["status"] == "COMPLETED" and done["video_id"] is None and done["target_id"] == vid
    assert not project.exists() and editor.get(f"/videos/{vid}").status_code == 404
    with session_scope() as db:
        assert db.scalar(select(Video)) is None and db.scalar(select(Transcript)) is None
        assert db.scalar(select(Image)) is None
        assert [j.type for j in db.scalars(select(Job)).all()] == ["DELETE_VIDEO"]  # other job rows are purged
        assert db.scalar(select(AuditLog).where(AuditLog.action == "VIDEO_DELETE_REQUEST")) is not None
    assert editor.get("/videos").json()["total"] == 0


def test_ac11_failed_deletion_is_visible_and_retryable(editor, uploaded, monkeypatch):
    vid = uploaded["id"]

    def locked(prefix):
        raise OSError("file in use")
    with monkeypatch.context() as m:
        m.setattr(get_storage(), "delete_prefix", locked)
        m.setattr(get_settings(), "job_max_attempts", 1)
        r = editor.delete(f"/videos/{vid}")
        drain()
    job = editor.get(f"/jobs/{r.json()['job_id']}").json()
    assert job["status"] == "FAILED" and job["error_code"] == "FILE_DELETE_FAILED"
    assert editor.get(f"/videos/{vid}").json()["deletion_state"] == "DELETE_FAILED"
    assert editor.get(f"/videos/{vid}/stream").status_code == 404  # still not viewable
    assert editor.post(f"/jobs/{job['id']}/cancel").status_code == 409
    retry = editor.post(f"/jobs/{job['id']}/retry")
    assert retry.status_code == 202
    drain()
    assert editor.get(f"/videos/{vid}").status_code == 404


def test_ac11_delete_transcript_only(editor, uploaded):
    t = transcribe(editor, uploaded["id"])
    r = editor.delete(f"/transcripts/{t['transcript_id']}")
    assert editor.get(f"/transcripts/{t['transcript_id']}").status_code == 404
    drain()
    assert job_of(editor, r)["status"] == "COMPLETED"
    assert editor.get(f"/videos/{uploaded['id']}/transcripts").json() == []
    assert editor.get(f"/videos/{uploaded['id']}/stream").status_code == 200  # the video itself is untouched


# ------------------------------------------------------------------ AC-12
def test_ac12_other_users_are_denied_everything(editor, admin, uploaded, client_for):
    vid = uploaded["id"]
    t = transcribe(editor, vid)
    editor.post(f"/videos/{vid}/images/extract", json={"timestamp_ms": 1000})
    drain()
    img = editor.get(f"/videos/{vid}/images").json()[0]
    exp = editor.post(f"/videos/{vid}/exports", json={"transcript_id": t["transcript_id"]})
    drain()
    export_id = job_of(editor, exp)["result"]["export_id"]
    other = client_for("editor2")
    tid, iid, jid = t["transcript_id"], img["id"], exp.json()["job_id"]

    reads = [f"/videos/{vid}", f"/videos/{vid}/stream", f"/videos/{vid}/download", f"/videos/{vid}/thumbnail",
             f"/videos/{vid}/jobs", f"/videos/{vid}/transcripts", f"/videos/{vid}/images", f"/videos/{vid}/members",
             f"/videos/{vid}/exports", f"/videos/{vid}/images/generate/preview", f"/transcripts/{tid}",
             f"/transcripts/{tid}/export?format=md", f"/images/{iid}/download", f"/jobs/{jid}",
             f"/exports/{export_id}/download"]
    for path in reads:
        assert other.get(path).status_code == 404, path
    assert other.get(f"/videos/{vid}/stream", headers={"Range": "bytes=0-10"}).status_code == 404
    writes = [("PATCH", f"/videos/{vid}", {"title": "x"}), ("DELETE", f"/videos/{vid}", None),
              ("POST", f"/videos/{vid}/jobs", {"type": "TRANSCRIBE"}),
              ("POST", f"/videos/{vid}/images/extract", {"timestamp_ms": 1}),
              ("POST", f"/videos/{vid}/images/generate", GEN), ("POST", f"/videos/{vid}/exports", {}),
              ("PATCH", f"/transcripts/{tid}", {"revision": 1}), ("DELETE", f"/transcripts/{tid}", None),
              ("PATCH", f"/images/{iid}", {"selection": "SELECTED"}), ("DELETE", f"/images/{iid}", None),
              ("POST", f"/images/{iid}/derive", {}), ("POST", f"/jobs/{jid}/cancel", None),
              ("POST", f"/jobs/{jid}/retry", None), ("PUT", f"/videos/{vid}/members", [])]
    for method, path, body in writes:
        assert other.req(method, path, json=body).status_code == 404, (method, path)
    assert other.get("/videos").json()["total"] == 0
    for path in ("/admin/users", "/admin/storage", "/admin/usage", "/admin/settings", "/admin/jobs"):
        assert other.get(path).status_code == 403, path

    # explicit VIEW share: can read, cannot modify
    other_id = other.get("/auth/me").json()["user"]["id"]
    assert editor.put(f"/videos/{vid}/members", json=[{"user_id": other_id, "permission": "VIEW"}]).status_code == 200
    assert other.get(f"/videos/{vid}/stream", headers={"Range": "bytes=0-10"}).status_code == 206
    assert other.get(f"/transcripts/{tid}").status_code == 200
    assert other.get(f"/videos/{vid}").json()["can_edit"] is False
    assert other.patch(f"/transcripts/{tid}", json={"revision": 1}).status_code == 403
    assert other.delete(f"/videos/{vid}").status_code == 403
    assert other.put(f"/videos/{vid}/members", json=[]).status_code == 403
    editor.put(f"/videos/{vid}/members", json=[{"user_id": other_id, "permission": "EDIT"}])
    assert other.patch(f"/transcripts/{tid}", json={"revision": 1}).status_code == 200
    assert other.delete(f"/videos/{vid}").status_code == 403  # deletion stays with owner/admin
    assert other.patch(f"/videos/{vid}", json={"consent_flags": {"external_ai": "GRANTED"}}).status_code == 403

    assert admin.get(f"/videos/{vid}").status_code == 200  # ADMIN manages everything
    # a deactivated account loses access immediately, even with a live session
    admin.patch(f"/admin/users/{other_id}", json={"is_active": False})
    assert other.get("/videos").status_code == 401


def test_admin_user_management_and_settings(admin):
    r = admin.post("/admin/users", json={"login_id": "writer1", "password": "a-long-password-1", "role": "EDITOR"})
    assert r.status_code == 201 and "password" not in r.text
    assert admin.post("/admin/users", json={"login_id": "writer1", "password": "a-long-password-1"}).status_code == 409
    assert admin.post("/admin/users", json={"login_id": "w2", "password": "short"}).status_code == 422
    assert Api().login("writer1", "a-long-password-1").status_code == 200
    me = admin.get("/auth/me").json()["user"]["id"]
    assert admin.patch(f"/admin/users/{me}", json={"role": "EDITOR"}).json()["error"]["code"] == "LAST_ADMIN"
    s = admin.get("/admin/settings").json()
    assert s["environment"]["image_generation_api_key_configured"] is False
    updated = admin.patch("/admin/settings", json={"frame_interval_seconds": 15, "glossary": ["共通テスト", "過去問"]})
    assert updated.json()["effective"]["frame_interval_seconds"] == 15
    assert admin.get("/admin/storage").json()["video_count"] == 0
    assert admin.get("/admin/health").json()["stale_running_jobs"] == 0
    assert Api().get("/health").json() == {"status": "ok"}


# ------------------------------------------------------------------ AC-15
def test_ac15_logs_and_audit_contain_no_content_or_secrets(editor, uploaded, ai_enabled, caplog):  # noqa: F811
    secret_text, prompt = "偏差値40から合格した山田さんの話", "秘密のプロンプト文字列"
    vid = uploaded["id"]
    with caplog.at_level(logging.DEBUG):
        Api().login("editor1", "wrong-password-value")
        t = transcribe(editor, vid)
        editor.patch(f"/transcripts/{t['transcript_id']}", json={"revision": 1, "segments": [
            {"segment_id": t["segments"][0]["segment_id"], "edited_text": secret_text}]})
        editor.patch(f"/transcripts/{t['transcript_id']}", json={"revision": 99, "segments": []})  # conflict path
        editor.post(f"/videos/{vid}/images/generate", json={**GEN, "prompt": prompt})
        editor.post(f"/videos/{vid}/images/generate", json={"prompt": prompt})  # validation error path
        editor.get("/videos", params={"q": secret_text})
        drain()
    logged = "\n".join(r.getMessage() for r in caplog.records)
    assert "POST /videos/{video_id}/images/generate -> 202" in logged  # logging is active
    for needle in (secret_text, prompt, "wrong-password-value", PASSWORD, "テスト発話", editor.csrf,
                   editor.c.cookies.get("scs_session")):
        assert needle not in logged
    invalid = editor.post(f"/videos/{vid}/images/generate", json={"prompt": prompt, "count": "x"})
    assert invalid.status_code == 422 and prompt not in invalid.text  # errors do not echo submitted content
    with session_scope() as db:
        rows = db.scalars(select(AuditLog)).all()
        assert {"LOGIN", "VIDEO_UPLOAD", "TRANSCRIPT_EDIT", "JOB_GENERATE_IMAGE"} <= {r.action for r in rows}


def test_maintenance_removes_only_stale_temporary_data(editor, uploaded):
    storage = get_storage()
    old = time.time() - 48 * 3600
    stale_dir = storage.tmp_dir(str(uuid.uuid4()), "attempt")
    (stale_dir / "audio.wav").write_bytes(b"x")
    os.utime(stale_dir.parent, (old, old))
    leftover = storage.tmp_dir("uploads") / "abandoned.part"
    leftover.write_bytes(b"x")
    os.utime(leftover, (old, old))
    r = editor.post(f"/videos/{uploaded['id']}/jobs", json={"type": "TRANSCRIBE"})  # active job: workspace is protected
    active_dir = storage.tmp_dir(r.json()["job_id"], "attempt")
    os.utime(active_dir.parent, (old, old))
    result = maintenance.run()
    assert result["removed_tmp"] == 2 and not stale_dir.parent.exists() and not leftover.exists()
    assert active_dir.exists()
    assert storage.exists(f"projects/{uploaded['id']}/original/source.mp4")  # persistent data is never auto-deleted
