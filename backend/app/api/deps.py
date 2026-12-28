"""Authentication, CSRF and per-resource authorisation. A UUID alone is never proof of access."""
import uuid
from dataclasses import dataclass

from fastapi import Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import security
from app.core.db import get_db
from app.core.errors import ApiError, forbidden, not_found
from app.models.tables import AuditLog, AuthSession, Image, Transcript, User, Video, VideoMember, utcnow

UNSAFE = {"POST", "PUT", "PATCH", "DELETE"}


@dataclass
class Principal:
    user: User
    session: AuthSession

    @property
    def is_admin(self) -> bool:
        return self.user.role == "ADMIN"


def current_principal(request: Request, db: Session = Depends(get_db)) -> Principal:
    token = request.cookies.get(security.SESSION_COOKIE)
    if not token:
        raise ApiError(401, "UNAUTHENTICATED", "login required")
    sess = db.scalar(select(AuthSession).where(AuthSession.token_hash == security.token_hash(token)))
    if sess is None or sess.expires_at < utcnow():
        raise ApiError(401, "UNAUTHENTICATED", "login required")
    user = db.get(User, sess.user_id)
    if user is None or not user.is_active:
        raise ApiError(401, "UNAUTHENTICATED", "login required")
    if request.method in UNSAFE:
        sent = request.headers.get(security.CSRF_HEADER, "")
        if not sent or not security.hmac.compare_digest(sent, sess.csrf_token):
            raise ApiError(403, "CSRF_FAILED", "missing or invalid CSRF token")
    request.state.user_id = user.id
    return Principal(user, sess)


def require_admin(p: Principal = Depends(current_principal)) -> Principal:
    if not p.is_admin:
        raise forbidden()
    return p


def audit(db: Session, actor_id, action: str, target_type: str | None, target_id, result: str = "OK") -> None:
    db.add(AuditLog(actor_id=actor_id, action=action, target_type=target_type, target_id=target_id, result=result))


def _permission(db: Session, p: Principal, video: Video) -> str | None:
    if p.is_admin or video.owner_id == p.user.id:
        return "EDIT"
    m = db.get(VideoMember, (video.id, p.user.id))
    return m.permission if m else None


def get_video(db: Session, p: Principal, video_id: uuid.UUID, *, edit: bool = False, owner: bool = False,
              allow_deleting: bool = False, lock: bool = False) -> Video:
    """404 when the video does not exist OR the caller may not see it (no existence leak); 403 when it is
    visible but the caller lacks edit rights. Videos being deleted are hidden unless allow_deleting."""
    stmt = select(Video).where(Video.id == video_id)
    video = db.scalar(stmt.with_for_update() if lock else stmt)
    perm = _permission(db, p, video) if video else None
    if video is None or perm is None:
        raise not_found("video")
    if video.deletion_state != "ACTIVE" and not allow_deleting:
        raise not_found("video")
    if owner and not (p.is_admin or video.owner_id == p.user.id):
        raise forbidden()
    if edit and perm != "EDIT":
        raise forbidden()
    return video


def get_transcript(db: Session, p: Principal, transcript_id: uuid.UUID, *, edit: bool = False,
                   lock: bool = False) -> tuple[Transcript, Video]:
    stmt = select(Transcript).where(Transcript.id == transcript_id)
    t = db.scalar(stmt.with_for_update() if lock else stmt)
    if t is None or t.deletion_state != "ACTIVE":
        raise not_found("transcript")
    try:
        return t, get_video(db, p, t.video_id, edit=edit)
    except ApiError as e:
        raise not_found("transcript") if e.status == 404 else e from None


def get_image(db: Session, p: Principal, image_id: uuid.UUID, *, edit: bool = False,
              lock: bool = False) -> tuple[Image, Video]:
    stmt = select(Image).where(Image.id == image_id)
    img = db.scalar(stmt.with_for_update() if lock else stmt)
    if img is None or img.deletion_state != "ACTIVE":
        raise not_found("image")
    try:
        return img, get_video(db, p, img.video_id, edit=edit)
    except ApiError as e:
        raise not_found("image") if e.status == 404 else e from None
