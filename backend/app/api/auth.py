from datetime import timedelta

from fastapi import APIRouter, Depends, Response
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.api.deps import Principal, audit, current_principal
from app.core import security
from app.core.config import get_settings
from app.core.db import get_db
from app.core.errors import ApiError
from app.models.tables import AuthSession, LoginAttempt, User, utcnow
from app.schemas.api import LoginIn, MeOut, UserOut

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/login", response_model=MeOut)
def login(body: LoginIn, response: Response, db: Session = Depends(get_db)):
    s = get_settings()
    login_id = body.login_id.strip().lower()
    since = utcnow() - timedelta(minutes=s.login_lockout_minutes)
    failures = db.scalar(select(func.count()).select_from(LoginAttempt).where(
        LoginAttempt.login_id == login_id, LoginAttempt.success.is_(False), LoginAttempt.created_at >= since)) or 0
    if failures >= s.login_max_failures:
        raise ApiError(429, "LOGIN_LOCKED", "too many failed attempts; try again later")
    user = db.scalar(select(User).where(User.login_id == login_id))
    ok = security.verify_password(user.password_hash if user else None, body.password)
    ok = bool(ok and user and user.is_active)
    db.add(LoginAttempt(login_id=login_id, success=ok))
    audit(db, user.id if user else None, "LOGIN", "user", user.id if user else None, "OK" if ok else "DENIED")
    if not ok:
        db.commit()
        raise ApiError(401, "INVALID_CREDENTIALS", "invalid login id or password")
    db.execute(delete(LoginAttempt).where(LoginAttempt.login_id == login_id, LoginAttempt.success.is_(False)))
    token, csrf = security.new_token(), security.new_token()
    db.add(AuthSession(user_id=user.id, token_hash=security.token_hash(token), csrf_token=csrf,
                       expires_at=utcnow() + timedelta(hours=s.session_ttl_hours)))
    db.commit()
    response.set_cookie(security.SESSION_COOKIE, token, httponly=True, secure=s.is_production, samesite="lax",
                        max_age=s.session_ttl_hours * 3600, path="/")
    return MeOut(user=UserOut.model_validate(user), csrf_token=csrf)


@router.post("/logout", status_code=204)
def logout(response: Response, p: Principal = Depends(current_principal), db: Session = Depends(get_db)):
    db.delete(p.session)
    audit(db, p.user.id, "LOGOUT", "user", p.user.id)
    db.commit()
    response.delete_cookie(security.SESSION_COOKIE, path="/")


@router.get("/me", response_model=MeOut)
def me(p: Principal = Depends(current_principal)):
    return MeOut(user=UserOut.model_validate(p.user), csrf_token=p.session.csrf_token)
