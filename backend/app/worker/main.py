"""Independent worker process: `python -m app.worker.main`. Claims jobs from PostgreSQL and runs them one at a
time per worker thread (WORKER_CONCURRENCY, default 1)."""
import logging
import shutil
import signal
import threading
import time

from app.core.config import get_settings
from app.core.db import get_sessionmaker, session_scope
from app.core.logging import setup_logging
from app.providers.storage import get_storage
from app.repositories import jobs as jobrepo
from app.services.media import Cancelled, MediaError
from app.worker import maintenance
from app.worker.context import Defer, JobContext, JobFailed, LostJob, TargetGone
from app.worker.handlers import HANDLERS

log = logging.getLogger("worker")
_stop = threading.Event()


def _heartbeat_loop(ctx: JobContext, done: threading.Event) -> None:
    interval = max(1.0, get_settings().job_lease_seconds / 4)
    while not done.wait(interval):
        try:
            with session_scope() as db:
                status = jobrepo.heartbeat(db, ctx.job_id, ctx.attempt_id, ctx.progress_value)
        except Exception as e:  # noqa: BLE001 - DB hiccup: keep trying until the lease decides
            log.warning("heartbeat error job=%s type=%s", ctx.job_id, type(e).__name__)
            continue
        if status is None:
            ctx.lost = True
            ctx.cancel.set()
            return
        if status == "CANCEL_REQUESTED":
            ctx.cancel.set()


def _settle(ctx: JobContext, action) -> None:
    """Apply a terminal/non-success transition if this attempt still owns the job."""
    with session_scope() as db:
        job = jobrepo.lock_attempt(db, ctx.job_id, ctx.attempt_id)
        if job is None:
            log.info("job=%s attempt lost; leaving state untouched", ctx.job_id)
            return
        action(job)


def run_one() -> bool:
    """Claim and run a single job. Returns False when the queue is empty."""
    with session_scope() as db:
        job = jobrepo.claim(db)
        if job is None:
            return False
        storage = get_storage()
        ctx = JobContext(job_id=job.id, attempt_id=job.attempt_id, type=job.type, video_id=job.video_id,
                         target_id=job.target_id, owner_id=job.owner_id, params=dict(job.parameters),
                         tmp=storage.tmp_dir(str(job.id), str(job.attempt_id)), storage=storage)
    log.info("job start id=%s type=%s attempt=%s", ctx.job_id, ctx.type, ctx.attempt_id)
    done = threading.Event()
    hb = threading.Thread(target=_heartbeat_loop, args=(ctx, done), daemon=True)
    hb.start()
    outcome = "COMPLETED"
    try:
        HANDLERS[ctx.type](ctx)
    except LostJob:
        outcome = "LOST"
    except Cancelled:
        if ctx.lost:
            outcome = "LOST"
        else:
            outcome = "CANCELLED"
            _settle(ctx, lambda j: jobrepo.finish(j, "CANCELLED", None))
    except TargetGone:
        outcome = "FAILED:TARGET_DELETED"
        _settle(ctx, lambda j: jobrepo.fail(j, "TARGET_DELETED", retryable=False))
    except Defer as d:
        outcome = "DEFERRED"
        _settle(ctx, lambda j, s=d.seconds: jobrepo.defer(j, s))
    except JobFailed as e:
        outcome = f"FAILED:{e.code}"
        _settle(ctx, lambda j, c=e.code, r=e.retryable: jobrepo.fail(j, c, retryable=r))
    except MediaError as e:
        outcome = f"FAILED:{e.code}"
        _settle(ctx, lambda j, c=e.code: jobrepo.fail(j, c, retryable=False))
    except Exception as e:  # noqa: BLE001
        # Only the exception type is logged: messages may embed transcript text or prompts.
        outcome = f"FAILED:INTERNAL_ERROR({type(e).__name__})"
        _settle(ctx, lambda j: jobrepo.fail(j, "INTERNAL_ERROR", retryable=True))
    finally:
        done.set()
        hb.join(timeout=5)
        shutil.rmtree(ctx.tmp, ignore_errors=True)
        try:
            ctx.tmp.parent.rmdir()
        except OSError:
            pass
    log.info("job end id=%s type=%s outcome=%s", ctx.job_id, ctx.type, outcome)
    return True


def _loop(idx: int) -> None:
    last_maintenance = 0.0
    while not _stop.is_set():
        try:
            if idx == 0 and time.monotonic() - last_maintenance > 600:
                last_maintenance = time.monotonic()
                maintenance.run()
            if not run_one():
                _stop.wait(2.0)
        except Exception as e:  # noqa: BLE001
            log.error("worker loop error type=%s", type(e).__name__)
            _stop.wait(5.0)


def main() -> None:
    setup_logging()
    get_sessionmaker()
    signal.signal(signal.SIGINT, lambda *_: _stop.set())
    signal.signal(signal.SIGTERM, lambda *_: _stop.set())
    n = max(1, get_settings().worker_concurrency)
    log.info("worker started concurrency=%d", n)
    threads = [threading.Thread(target=_loop, args=(i,), daemon=True) for i in range(n)]
    for t in threads:
        t.start()
    while not _stop.is_set():
        time.sleep(0.5)
    log.info("worker stopping (running job, if any, is re-queued when its lease expires)")


if __name__ == "__main__":
    main()
