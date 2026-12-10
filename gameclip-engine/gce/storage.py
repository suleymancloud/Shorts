"""Storage backends. The local one is real; the Drive one reports honestly.

The engine only ever reads and writes through this interface, so switching to
Drive later changes configuration rather than code. Drive is NOT implemented
yet: `DriveBackend` raises with a clear reason rather than pretending to sync.
"""
from __future__ import annotations

import shutil
from abc import ABC, abstractmethod
from pathlib import Path

FOLDERS = ("Sources", "Rights", "Review", "Approved", "Published", "Reports")


class StorageUnavailable(RuntimeError):
    pass


class Backend(ABC):
    @abstractmethod
    def put(self, local_path: Path, folder: str, name: str | None = None) -> str: ...

    @abstractmethod
    def get(self, handle: str, dest: Path) -> Path: ...

    @abstractmethod
    def describe(self) -> str: ...


class LocalBackend(Backend):
    def __init__(self, root: Path):
        self.root = Path(root)

    def put(self, local_path: Path, folder: str, name: str | None = None) -> str:
        if folder not in FOLDERS:
            raise ValueError(f"folder must be one of {FOLDERS}")
        dest_dir = self.root / folder
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest = dest_dir / (name or Path(local_path).name)
        if Path(local_path).resolve() != dest.resolve():
            shutil.copy2(local_path, dest)
        return str(dest)

    def get(self, handle: str, dest: Path) -> Path:
        src = Path(handle)
        if not src.is_file():
            raise StorageUnavailable(f"no such local file: {handle}")
        Path(dest).parent.mkdir(parents=True, exist_ok=True)
        if src.resolve() != Path(dest).resolve():
            shutil.copy2(src, dest)
        return Path(dest)

    def describe(self) -> str:
        return f"local filesystem under {self.root}"


class DriveBackend(Backend):
    """Placeholder with an honest failure. Nothing here talks to Drive."""

    def __init__(self, root_folder: str):
        self.root_folder = root_folder

    def _unavailable(self):
        raise StorageUnavailable(
            "the Google Drive backend is not implemented yet; no credentials are "
            "configured and nothing has been synced. Keep STORAGE_BACKEND=local."
        )

    def put(self, local_path: Path, folder: str, name: str | None = None) -> str:
        self._unavailable()

    def get(self, handle: str, dest: Path) -> Path:
        self._unavailable()

    def describe(self) -> str:
        return f"Google Drive folder {self.root_folder!r} - NOT IMPLEMENTED"


def backend_for(cfg) -> Backend:
    if cfg.storage_backend == "drive":
        return DriveBackend(getattr(cfg, "drive_root_folder", "GameClip"))
    return LocalBackend(cfg.data_dir / "media")
