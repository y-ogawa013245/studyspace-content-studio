import threading
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy import select

from app.core.db import get_sessionmaker
from app.models.tables import Video
from app.providers.storage import LocalStorage
from app.repositories import jobs as jobrepo
from app.services.media import Cancelled


class LostJob(Exception):
    """This attempt no longer owns the job (lease expired and another attempt took over)."""


class TargetGone(Exception):
    """The video/asset is being deleted or no longer exists: results must be discarded."""


class JobFailed(Exception):
    def __init__(self, code: str, retryable: bool = False):
        super().__init__(code)
        self.code, self.retryable = code, retryable


class Defer(Exception):
    def __init__(self, seconds: int):
        self.seconds = seconds


@dataclass
class JobContext:
    job_id: uuid.UUID
    attempt_id: uuid.UUID
    type: str
    video_id: uuid.UUID | None
    target_id: uuid.UUID | None
    owner_id: uuid.UUID | None
    params: dict[str, Any]
    tmp: Path
    storage: LocalStorage
    cancel: threading.Event = field(default_factory=threading.Event)
    lost: bool = False
    progress_value: float | None = None
    _committed: list[str] = field(default_factory=list)

    def progress(self, value: float | None) -> None:
        self.progress_value = None if value is None else max(0.0, min(1.0, value))

    def sub_progress(self, start: float, end: float):
        return lambda v: self.progress(start + (end - start) * v)

    def check(self) -> None:
        if self.cancel.is_set():
            raise LostJob() if self.lost else Cancelled()

    def commit_file(self, src: Path, key: str) -> int:
        size = self.storage.commit_file(src, key)
        self._committed.append(key)
        return size

    @contextmanager
    def finalize(self, *, require_video: bool = True, allow_cancelling: bool = False):
        """Register results. Re-checks, under row locks, that this attempt still owns the job and that the
        video is not being deleted - so a stale worker can never resurrect deleted artefacts. Files committed
        inside the block are removed again if registration fails."""
        self._committed.clear()
        db = get_sessionmaker()()
        try:
            job = jobrepo.lock_attempt(db, self.job_id, self.attempt_id)
            if job is None:
                raise LostJob()
            if job.status == "CANCEL_REQUESTED" and not allow_cancelling:
                raise Cancelled()
            video = None
            if require_video:
                video = db.scalar(select(Video).where(Video.id == self.video_id).with_for_update())
                if video is None or video.deletion_state != "ACTIVE":
                    raise TargetGone()
            yield db, job, video
            db.commit()
        except BaseException:
            db.rollback()
            for key in self._committed:
                try:
                    self.storage.delete(key)
                except OSError:
                    pass
            raise
        finally:
            db.close()
