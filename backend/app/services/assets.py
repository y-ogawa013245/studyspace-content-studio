"""Deletion of individual artefacts (separate from deleting a whole video)."""
from sqlalchemy.orm import Session

from app.core.errors import conflict
from app.models.tables import Image, Job, Transcript
from app.repositories import jobs as jobrepo


def request_delete(db: Session, p, asset_type: str, obj) -> Job:
    """Hide the asset immediately, then let a worker remove files and rows."""
    obj.deletion_state = "DELETING"
    job, _ = jobrepo.enqueue(db, job_type="DELETE_ASSET", video_id=obj.video_id, owner_id=p.user.id,
                             target_id=obj.id, parameters={"asset_type": asset_type})
    return job


def resubmit_delete(db: Session, p, old: Job) -> Job:
    model = Image if old.parameters.get("asset_type") == "image" else Transcript
    obj = db.get(model, old.target_id)
    if obj is None:
        raise conflict("TARGET_DELETED", "the target no longer exists")
    return request_delete(db, p, old.parameters["asset_type"], obj)
