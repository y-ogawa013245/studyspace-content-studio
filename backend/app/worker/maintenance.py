"""Periodic cleanup of temporary data only. Persistent originals/artefacts are never auto-deleted."""
import logging
import shutil
import time

from sqlalchemy import delete, select

from app.core.config import get_settings
from app.core.db import session_scope
from app.models.tables import ACTIVE_JOB_STATUSES, AuthSession, Export, Job, LoginAttempt, utcnow
from app.providers.storage import get_storage

log = logging.getLogger("worker.maintenance")


def run() -> dict:
    s, storage = get_settings(), get_storage()
    cutoff = time.time() - s.tmp_retention_hours * 3600
    removed_tmp = removed_exports = 0
    with session_scope() as db:
        active = {str(i) for i in db.scalars(select(Job.id).where(Job.status.in_(ACTIVE_JOB_STATUSES))).all()}
    tmp_root = storage.root / "tmp"
    if tmp_root.is_dir():
        for entry in tmp_root.iterdir():
            if entry.name == "uploads":
                for f in entry.iterdir():  # abandoned upload fragments
                    if f.stat().st_mtime < cutoff:
                        f.unlink(missing_ok=True)
                        removed_tmp += 1
                continue
            if entry.name in active:  # never touch a running job's workspace
                continue
            if entry.stat().st_mtime < cutoff:
                shutil.rmtree(entry, ignore_errors=True)
                removed_tmp += 1
    with session_scope() as db:
        for exp in db.scalars(select(Export).where(Export.expires_at < utcnow())).all():
            try:
                storage.delete(exp.storage_key)
            except OSError:
                continue
            db.delete(exp)
            removed_exports += 1
        db.execute(delete(AuthSession).where(AuthSession.expires_at < utcnow()))
        db.execute(delete(LoginAttempt).where(LoginAttempt.created_at < utcnow().replace(hour=0, minute=0)))
    log.info("maintenance removed_tmp=%d removed_exports=%d", removed_tmp, removed_exports)
    return {"removed_tmp": removed_tmp, "removed_exports": removed_exports}


