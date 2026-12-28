"""Logging setup. Policy: never log request bodies, transcript text, prompts, credentials or query strings."""
import logging
import sys


def setup_logging(level: str = "INFO") -> None:
    logging.basicConfig(
        level=level, stream=sys.stdout,
        format="%(asctime)s %(levelname)s %(name)s %(message)s", force=True,
    )
    logging.getLogger("uvicorn.access").disabled = True  # replaced by request-id middleware (no query strings)
    logging.getLogger("sqlalchemy.engine").setLevel(logging.WARNING)
