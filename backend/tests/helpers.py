import pytest

from app.core.config import get_settings
from app.providers.storage import get_storage
from app.worker.context import JobContext
from tests.conftest import drain

GEN = {"prompt": "机の上のノートと参考書のイラスト", "preset": "ogp_1200x630", "count": 1,
       "confirm_external_send": True, "confirm_cost": True, "confirm_no_personal_info": True}


def job_of(api, accepted_response) -> dict:
    assert accepted_response.status_code == 202, accepted_response.text
    return api.get(f"/jobs/{accepted_response.json()['job_id']}").json()


def transcribe(api, video_id) -> dict:
    r = api.post(f"/videos/{video_id}/jobs", json={"type": "TRANSCRIBE"})
    drain()
    job = job_of(api, r)
    assert job["status"] == "COMPLETED", job
    return api.get(f"/transcripts/{job['result']['transcript_id']}").json()


def context_for(job) -> JobContext:
    """A worker context for an already-claimed job (simulates a second/stale worker)."""
    storage = get_storage()
    return JobContext(job_id=job.id, attempt_id=job.attempt_id, type=job.type, video_id=job.video_id,
                      target_id=job.target_id, owner_id=job.owner_id, params=dict(job.parameters),
                      tmp=storage.tmp_dir(str(job.id), str(job.attempt_id)), storage=storage)


@pytest.fixture
def ai_enabled(monkeypatch, admin):
    s = get_settings()
    monkeypatch.setattr(s, "ai_image_enabled", True)
    monkeypatch.setattr(s, "image_generation_provider", "mock")
    r = admin.patch("/admin/settings", json={"ai_image_enabled": True, "ai_image_daily_limit": 5,
                                             "ai_monthly_budget_limit": 1000, "ai_image_unit_cost": 10})
    assert r.status_code == 200, r.text
    return admin
