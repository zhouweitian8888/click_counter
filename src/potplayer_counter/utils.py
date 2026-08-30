from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import ctypes
import os
import sys


def app_root() -> Path:
    return Path(__file__).resolve().parents[2]


def ensure_dir(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    return path


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def utc_iso(value: datetime | None = None) -> str:
    actual = value or now_utc()
    return actual.isoformat(timespec="seconds")


def iso_from_timestamp(timestamp: float) -> str:
    return datetime.fromtimestamp(timestamp, tz=timezone.utc).isoformat(timespec="seconds")


def normalize_path(value: str | os.PathLike[str]) -> str:
    return str(Path(os.path.expandvars(str(value))).expanduser().resolve(strict=False))


def path_under_root(path: str | os.PathLike[str], root: str | os.PathLike[str]) -> bool:
    path_obj = Path(normalize_path(path))
    root_obj = Path(normalize_path(root))
    try:
        path_obj.relative_to(root_obj)
        return True
    except ValueError:
        return False


def relative_to_root(path: str | os.PathLike[str], root: str | os.PathLike[str]) -> str:
    path_obj = Path(normalize_path(path))
    root_obj = Path(normalize_path(root))
    return str(path_obj.relative_to(root_obj))


def join_root_and_relative(root: str | os.PathLike[str], relative_path: str) -> str:
    return str((Path(normalize_path(root)) / relative_path).resolve(strict=False))


def display_seconds(total_seconds: float | int | None) -> str:
    if total_seconds is None:
        return "--"
    seconds = max(0, int(total_seconds))
    hours, remainder = divmod(seconds, 3600)
    minutes, secs = divmod(remainder, 60)
    if hours:
        return f"{hours:d}:{minutes:02d}:{secs:02d}"
    return f"{minutes:d}:{secs:02d}"


def find_pythonw() -> str:
    executable = Path(sys.executable)
    pythonw = executable.with_name("pythonw.exe")
    if pythonw.exists():
        return str(pythonw)
    return str(executable)


def mark_hidden(path: Path) -> None:
    if os.name != "nt":
        return
    try:
        FILE_ATTRIBUTE_HIDDEN = 0x02
        ctypes.windll.kernel32.SetFileAttributesW(str(path), FILE_ATTRIBUTE_HIDDEN)
    except Exception:  # noqa: BLE001
        return
