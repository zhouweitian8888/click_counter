from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import subprocess
import threading

from .config import AppConfig, DEFAULT_VIDEO_EXTENSIONS
from .store import LibraryStoreCollection
from .utils import iso_from_timestamp, normalize_path, utc_iso


@dataclass(slots=True)
class ScanStatus:
    running: bool = False
    last_started_at: str | None = None
    last_finished_at: str | None = None
    last_error: str | None = None
    indexed_files: int = 0


class DurationProbe:
    def __init__(self, config: AppConfig) -> None:
        self.config = config

    def resolve_ffprobe(self) -> str | None:
        candidate = Path(self.config.resolved_ffprobe_path)
        if candidate.exists():
            return str(candidate)
        return None

    def probe_seconds(self, video_path: str) -> tuple[float | None, str]:
        ffprobe = self.resolve_ffprobe()
        if not ffprobe:
            return None, "ffprobe_missing"
        try:
            result = subprocess.run(
                [
                    ffprobe,
                    "-v",
                    "error",
                    "-show_entries",
                    "format=duration",
                    "-of",
                    "default=noprint_wrappers=1:nokey=1",
                    video_path,
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=15,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            return None, "ffprobe_error"

        if result.returncode != 0:
            return None, "ffprobe_error"

        raw = result.stdout.strip()
        try:
            return float(raw), "ok"
        except ValueError:
            return None, "ffprobe_error"


class LibraryScanner(threading.Thread):
    def __init__(self, store: LibraryStoreCollection, config: AppConfig) -> None:
        super().__init__(name="library-scanner", daemon=True)
        self.store = store
        self.config = config
        self._rescan_requested = threading.Event()
        self._stop_event = threading.Event()
        self.status = ScanStatus()

        if config.rescan_on_startup:
            self._rescan_requested.set()

    def update_config(self, config: AppConfig) -> None:
        self.config = config

    def request_rescan(self) -> None:
        self._rescan_requested.set()

    def stop(self) -> None:
        self._stop_event.set()
        self._rescan_requested.set()

    def run(self) -> None:
        while not self._stop_event.is_set():
            self._rescan_requested.wait()
            if self._stop_event.is_set():
                return
            self._rescan_requested.clear()
            self._scan()

    def _scan(self) -> None:
        self.status.running = True
        self.status.last_started_at = utc_iso()
        self.status.last_error = None
        self.status.indexed_files = 0
        probe = DurationProbe(self.config)
        try:
            if not self.store.unlocked:
                self.status.last_error = "尚未解锁，无法扫描视频库"
                return
            roots = [Path(path) for path in self.config.resolved_library_roots if Path(path).exists()]
            extensions = {ext.lower() for ext in DEFAULT_VIDEO_EXTENSIONS}
            for root in roots:
                self.store.begin_scan(str(root))
                for file_path in root.rglob("*"):
                    if self._stop_event.is_set():
                        return
                    if not file_path.is_file() or file_path.suffix.lower() not in extensions:
                        continue
                    stat = file_path.stat()
                    duration_seconds, duration_status = probe.probe_seconds(str(file_path))
                    self.store.upsert_scanned_video(
                        root=str(root),
                        absolute_path=normalize_path(file_path),
                        file_size=stat.st_size,
                        modified_time=iso_from_timestamp(stat.st_mtime),
                        duration_seconds=duration_seconds,
                        duration_status=duration_status,
                        last_indexed_at=utc_iso(),
                    )
                    self.status.indexed_files += 1
                self.store.finish_scan(str(root))
        except Exception as exc:  # noqa: BLE001
            self.status.last_error = str(exc)
        finally:
            self.status.running = False
            self.status.last_finished_at = utc_iso()
