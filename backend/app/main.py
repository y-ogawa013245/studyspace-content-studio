import logging
import time
import uuid

from fastapi import FastAPI, Request
from sqlalchemy import text

from app.api import admin, auth, images, jobs, transcripts, videos
from app.core.config import get_settings
from app.core.db import get_engine
from app.core.errors import ApiError, install_error_handlers
from app.core.logging import setup_logging
from app.schemas.api import ErrorResponse

log = logging.getLogger("app.access")
API_PREFIX = "/api/v1"


def create_app() -> FastAPI:
    setup_logging()
    settings = get_settings()
    app = FastAPI(
        title="StudySpace Content Studio API", version="0.1.0",
        docs_url=None if settings.is_production else f"{API_PREFIX}/docs", redoc_url=None,
        openapi_url=None if settings.is_production else f"{API_PREFIX}/openapi.json",
        responses={c: {"model": ErrorResponse} for c in (400, 401, 403, 404, 409, 413, 422, 429)},
    )
    install_error_handlers(app)

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        rid = uuid.uuid4().hex
        request.state.request_id = rid
        start = time.monotonic()
        response = await call_next(request)
        response.headers["X-Request-ID"] = rid
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        if request.url.path.startswith(API_PREFIX):
            response.headers.setdefault("Cache-Control", "no-store")
        route = request.scope.get("route")
        # Route template only: no query strings, ids-in-path are fine, bodies are never logged.
        log.info("%s %s -> %s %.0fms rid=%s", request.method, getattr(route, "path", "-"), response.status_code,
                 (time.monotonic() - start) * 1000, rid)
        return response

    for r in (auth.router, videos.router, jobs.router, transcripts.router, images.router, admin.router,
              admin.users_router):
        app.include_router(r, prefix=API_PREFIX)

    @app.get(f"{API_PREFIX}/health", tags=["health"])
    def health():
        """Liveness + DB connectivity (no authentication, no sensitive detail)."""
        try:
            with get_engine().connect() as conn:
                conn.execute(text("SELECT 1"))
        except Exception:  # noqa: BLE001
            raise ApiError(503, "DB_UNAVAILABLE", "database unavailable") from None
        return {"status": "ok"}

    return app


app = create_app()
