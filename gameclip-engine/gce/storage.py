"""Storage backends: a local filesystem one and a real Google Drive one.

The engine only ever reads and writes through this interface, so choosing
between them is configuration, not code. The Drive backend uploads to the
account's existing free space, checks the remaining room first, and refuses
rather than fill the account up - there is no paid upgrade path here.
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
    """Real Google Drive, on the account's existing free capacity.

    `put` mirrors the local folder layout into Drive and returns a handle of
    the form `drive:<file id>`, so a caller can always tell the two backends'
    handles apart. Before any upload the client checks the remaining space and
    refuses rather than let the account fill up.
    """

    def __init__(self, token_path, root_folder_id: str = ""):
        from .platforms.drive import DriveClient
        self.client = DriveClient(token_path, root_folder_id)
        self.root_folder_id = root_folder_id
        self._folders: dict[str, str] = {}

    def _folder_id(self, folder: str) -> str:
        if folder not in FOLDERS:
            raise ValueError(f"folder must be one of {FOLDERS}")
        if folder not in self._folders:
            self._folders[folder] = self.client.ensure_folder(folder,
                                                              self.root_folder_id)
        return self._folders[folder]

    def put(self, local_path: Path, folder: str, name: str | None = None) -> str:
        from .platforms.drive import DriveFull
        from .platforms.oauth import OAuthNotConfigured
        try:
            fid = self.client.upload(Path(local_path), self._folder_id(folder),
                                     name or Path(local_path).name)
        except OAuthNotConfigured as e:
            raise StorageUnavailable(
                f"Drive is not connected: {e}. Run `python3 -m gce.cli drive-connect`."
            ) from e
        except DriveFull as e:
            raise StorageUnavailable(str(e)) from e
        return f"drive:{fid}"

    def get(self, handle: str, dest: Path) -> Path:
        if not str(handle).startswith("drive:"):
            raise StorageUnavailable(f"not a Drive handle: {handle}")
        return self.client.download(str(handle)[len("drive:"):], Path(dest))

    def describe(self) -> str:
        try:
            q = self.client.quota()
        except Exception as e:                               # noqa: BLE001
            return f"Google Drive - not reachable ({type(e).__name__}: {e})"
        if q["free"] is None:
            return f"Google Drive ({q['user']}) - no storage limit reported"
        return (f"Google Drive ({q['user']}) - {q['free'] / 1e9:.1f} GB free of "
                f"{q['limit'] / 1e9:.1f} GB")


def backend_for(cfg) -> Backend:
    if cfg.storage_backend == "drive":
        return DriveBackend(cfg.drive_token_path, cfg.drive_folder_id)
    return LocalBackend(cfg.data_dir / "media")
