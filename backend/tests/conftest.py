"""Test harness: real PostgreSQL (the queue relies on row locks), temp storage, mock AI providers, and
synthetic media generated with FFmpeg. No real interview material and no external API calls."""
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[2]
_TOOLS = _ROOT / ".tools" / "ffmpeg"
_EXE = ".exe" if os.name == "nt" else ""
_STORAGE = Path(tempfile.mkdtemp(prefix="scs-test-"))
os.environ.update({
    "APP_ENV": "test",
    "DATABASE_URL": os.environ.get("TEST_DATABASE_URL", "postgresql+psycopg://studio@127.0.0.1:54329/studio_test"),
    "STORAGE_ROOT": str(_STORAGE),
    "TRANSCRIPTION_PROVIDER": "mock",
    "MIN_FREE_DISK_BYTES": "0",
    "MAX_UPLOAD_BYTES": str(20 * 1024 * 1024),
    "MAX_DURATION_SECONDS": "60",
    "AI_IMAGE_ENABLED": "false",
    "IMAGE_GENERATION_PROVIDER": "",
    "JOB_LEASE_SECONDS": "30",
})
if (_TOOLS / f"ffmpeg{_EXE}").exists():
    os.environ.setdefault("FFMPEG_PATH", str(_TOOLS / f"ffmpeg{_EXE}"))
    os.environ.setdefault("FFPROBE_PATH", str(_TOOLS / f"ffprobe{_EXE}"))

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.core import security  # noqa: E402
from app.core.config import get_settings  # noqa: E402
from app.core.db import get_engine, session_scope  # noqa: E402
from app.main import app  # noqa: E402
from app.models.tables import Base, User  # noqa: E402
from app.worker.main import run_one  # noqa: E402

PASSWORD = "correct-horse-battery"


@pytest.fixture(scope="session", autouse=True)
def _schema():
    Base.metadata.drop_all(get_engine())
    with get_engine().begin() as conn:
        conn.execute(text("DROP TABLE IF EXISTS alembic_version"))
    Base.metadata.create_all(get_engine())
    yield
    shutil.rmtree(_STORAGE, ignore_errors=True)


@pytest.fixture(autouse=True)
def _clean():
    with get_engine().begin() as conn:
        names = ", ".join(t.name for t in Base.metadata.sorted_tables)
        conn.execute(text(f"TRUNCATE {names} CASCADE"))
    for child in _STORAGE.iterdir():
        shutil.rmtree(child, ignore_errors=True)
    yield


def _ffmpeg(*args: str) -> None:
    subprocess.run([get_settings().ffmpeg_path, "-hide_banner", "-loglevel", "error", "-y", *args], check=True)


@pytest.fixture(scope="session")
def media_dir(tmp_path_factory) -> Path:
    d = tmp_path_factory.mktemp("media")
    video = ["-f", "lavfi", "-i", "testsrc2=size=640x360:rate=15:duration=12"]
    audio = ["-f", "lavfi", "-i", "sine=frequency=440:duration=12"]
    h264 = ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p"]
    _ffmpeg(*video, *audio, *h264, "-c:a", "aac", "-shortest", str(d / "talk.mp4"))
    _ffmpeg(*video, *h264, str(d / "silent.mp4"))
    _ffmpeg(*video, *audio, "-c:v", "mpeg4", "-c:a", "pcm_s16le", "-shortest", str(d / "camera.mov"))
    _ffmpeg("-f", "lavfi", "-i", "testsrc2=size=320x180:rate=5:duration=90", *h264, str(d / "long.mp4"))
    _ffmpeg("-f", "lavfi", "-i", "sine=frequency=440:duration=3", "-c:a", "aac", str(d / "audio_only.mp4"))
    (d / "fake.mp4").write_bytes(b"this is not a video " * 100)
    return d


class Api:
    """TestClient wrapper that carries the session cookie and CSRF token like the browser client does."""

    def __init__(self):
        self.c = TestClient(app)
        self.csrf = ""

    def login(self, login_id: str, password: str = PASSWORD):
        r = self.c.post("/api/v1/auth/login", json={"login_id": login_id, "password": password})
        if r.status_code == 200:
            self.csrf = r.json()["csrf_token"]
        return r

    def req(self, method: str, path: str, **kw):
        headers = {"X-CSRF-Token": self.csrf, **kw.pop("headers", {})}
        return self.c.request(method, f"/api/v1{path}", headers=headers, **kw)

    def get(self, path, **kw):
        return self.req("GET", path, **kw)

    def post(self, path, **kw):
        return self.req("POST", path, **kw)

    def patch(self, path, **kw):
        return self.req("PATCH", path, **kw)

    def put(self, path, **kw):
        return self.req("PUT", path, **kw)

    def delete(self, path, **kw):
        return self.req("DELETE", path, **kw)

    def upload(self, path: Path, **params):
        return self.post("/videos", params={"filename": path.name, **params}, content=path.read_bytes(),
                         headers={"Content-Type": "application/octet-stream"})


def make_user(login_id: str, role: str = "EDITOR") -> str:
    with session_scope() as db:
        db.add(User(login_id=login_id, password_hash=security.hash_password(PASSWORD), role=role))
    return login_id


@pytest.fixture
def client_for():
    def factory(login_id: str, role: str = "EDITOR") -> Api:
        make_user(login_id, role)
        api = Api()
        assert api.login(login_id).status_code == 200
        return api
    return factory


@pytest.fixture
def editor(client_for) -> Api:
    return client_for("editor1")


@pytest.fixture
def admin(client_for) -> Api:
    return client_for("admin1", "ADMIN")


def drain(limit: int = 50) -> int:
    """Run the worker in-process until the queue is empty."""
    n = 0
    while n < limit and run_one():
        n += 1
    return n


@pytest.fixture
def uploaded(editor, media_dir):
    r = editor.upload(media_dir / "talk.mp4")
    assert r.status_code == 201, r.text
    drain()
    return r.json()
