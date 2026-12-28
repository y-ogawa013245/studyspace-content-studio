"""StorageProvider: private persistent storage addressed by relative keys (never by user-supplied paths)."""
import os
import shutil
import uuid
from pathlib import Path
from typing import Protocol

from app.core.config import get_settings


class StorageProvider(Protocol):
    def path(self, key: str) -> Path: ...
    def exists(self, key: str) -> bool: ...
    def commit_file(self, src: Path, key: str) -> int: ...
    def delete(self, key: str) -> None: ...
    def delete_prefix(self, prefix: str) -> None: ...
    def tmp_dir(self, *parts: str) -> Path: ...
    def used_bytes(self, prefix: str = "projects") -> int: ...
    def free_bytes(self) -> int: ...


class LocalStorage:
    def __init__(self, root: Path):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def path(self, key: str) -> Path:
        p = (self.root / key).resolve()
        if not p.is_relative_to(self.root) or p == self.root:
            raise ValueError("invalid storage key")
        return p

    def exists(self, key: str) -> bool:
        return self.path(key).is_file()

    def commit_file(self, src: Path, key: str) -> int:
        """Atomically move a finished temp file to its final key. Returns size in bytes."""
        dst = self.path(key)
        dst.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.replace(src, dst)
        except OSError:  # different volume
            staging = dst.with_name(dst.name + f".{uuid.uuid4().hex}.part")
            shutil.copyfile(src, staging)
            os.replace(staging, dst)
            Path(src).unlink(missing_ok=True)
        return dst.stat().st_size

    def delete(self, key: str) -> None:
        self.path(key).unlink(missing_ok=True)

    def delete_prefix(self, prefix: str) -> None:
        p = self.path(prefix)
        if p.is_dir():
            shutil.rmtree(p)
            if p.exists():
                raise OSError("could not remove directory")
        else:
            p.unlink(missing_ok=True)

    def tmp_dir(self, *parts: str) -> Path:
        p = self.path("/".join(("tmp", *parts)))
        p.mkdir(parents=True, exist_ok=True)
        return p

    def used_bytes(self, prefix: str = "projects") -> int:
        base = self.root / prefix
        if not base.exists():
            return 0
        return sum(f.stat().st_size for f in base.rglob("*") if f.is_file())

    def free_bytes(self) -> int:
        return shutil.disk_usage(self.root).free


_storage: LocalStorage | None = None


def get_storage() -> LocalStorage:
    global _storage
    if _storage is None or _storage.root != Path(get_settings().storage_root).resolve():
        _storage = LocalStorage(get_settings().storage_root)
    return _storage


def project_key(video_id, area: str, name: str) -> str:
    assert area in {"original", "proxy", "audio", "frames", "generated", "derived", "exports", "thumb"}
    return f"projects/{video_id}/{area}/{name}"
