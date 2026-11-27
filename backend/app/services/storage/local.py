"""Content-addressed storage of original uploads on local disk.

Keys look like "ab/abcdef...pdf" (first two hex chars of the SHA-256 as a fan-out directory),
so identical content maps to the same key and nothing is ever overwritten with different bytes.
"""

import os
import tempfile
from pathlib import Path


class StorageError(Exception):
    pass


class LocalFileStorage:
    def __init__(self, base_dir: Path) -> None:
        self.base_dir = Path(base_dir).resolve()
        self.base_dir.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def key_for(sha256: str, extension: str) -> str:
        ext = extension.lower().lstrip(".")
        return f"{sha256[:2]}/{sha256}.{ext}"

    def _path(self, key: str) -> Path:
        path = (self.base_dir / key).resolve()
        if not path.is_relative_to(self.base_dir):  # reject "../" tricks in keys
            raise StorageError("Invalid storage key.")
        return path

    def save(self, key: str, data: bytes) -> None:
        path = self._path(key)
        if path.exists():
            return  # content-addressed: same key means same bytes
        path.parent.mkdir(parents=True, exist_ok=True)
        # Write to a temp file then rename, so a crash never leaves a half-written original.
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".upload-")
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
            os.replace(tmp, path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise

    def read(self, key: str) -> bytes:
        path = self._path(key)
        if not path.is_file():
            raise StorageError(f"Stored file is missing: {key}")
        return path.read_bytes()

    def exists(self, key: str) -> bool:
        return self._path(key).is_file()

    def delete(self, key: str) -> None:
        self._path(key).unlink(missing_ok=True)


def get_storage() -> LocalFileStorage:
    from app.core.config import get_settings

    return LocalFileStorage(get_settings().storage_local_dir)
