from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
import json
import os

from .utils import app_root, normalize_path


DEFAULT_VIDEO_EXTENSIONS = [
    ".3gp",
    ".asf",
    ".avi",
    ".flv",
    ".m2ts",
    ".m4v",
    ".mkv",
    ".mov",
    ".mp4",
    ".mpeg",
    ".mpg",
    ".rmvb",
    ".ts",
    ".webm",
    ".wmv",
]


@dataclass(slots=True)
class AppConfig:
    potplayer_dpl_path: str
    library_roots: list[str] = field(default_factory=list)
    watch_threshold_seconds: int = 20
    idle_timeout_seconds: int = 30
    poll_interval_seconds: int = 3
    server_port: int = 8765
    rescan_on_startup: bool = True
    ffprobe_path: str = "bin\\ffprobe.exe"
    player_state_path: str = "data\\player_state.json"
    password_salt_b64: str = ""
    password_hash_b64: str = ""

    @classmethod
    def default(cls) -> "AppConfig":
        return cls(
            potplayer_dpl_path=r"%APPDATA%\PotPlayerMini\Playlist\PotPlayerMini.dpl",
            library_roots=[],
            watch_threshold_seconds=20,
            idle_timeout_seconds=30,
            poll_interval_seconds=3,
            server_port=8765,
            rescan_on_startup=True,
            ffprobe_path=r"bin\ffprobe.exe",
            player_state_path=r"data\player_state.json",
            password_salt_b64="",
            password_hash_b64="",
        )

    def to_public_dict(self) -> dict[str, object]:
        data = asdict(self)
        data["resolved_potplayer_dpl_path"] = self.resolved_dpl_path
        data["resolved_library_roots"] = self.resolved_library_roots
        data["resolved_ffprobe_path"] = self.resolved_ffprobe_path
        data["resolved_player_state_path"] = self.resolved_player_state_path
        data["video_extensions"] = list(DEFAULT_VIDEO_EXTENSIONS)
        data["password_configured"] = bool(self.password_salt_b64 and self.password_hash_b64)
        return data

    @property
    def resolved_dpl_path(self) -> str:
        return normalize_path(self.potplayer_dpl_path)

    @property
    def resolved_ffprobe_path(self) -> str:
        candidate = Path(os.path.expandvars(self.ffprobe_path))
        if not candidate.is_absolute():
            candidate = app_root() / candidate
        return str(candidate.resolve(strict=False))

    @property
    def resolved_player_state_path(self) -> str:
        candidate = Path(os.path.expandvars(self.player_state_path))
        if not candidate.is_absolute():
            candidate = app_root() / candidate
        return str(candidate.resolve(strict=False))

    @property
    def resolved_library_roots(self) -> list[str]:
        cleaned: list[str] = []
        for root in self.library_roots:
            if not root:
                continue
            cleaned.append(normalize_path(root))
        return cleaned

    def sanitized(self) -> "AppConfig":
        return AppConfig(
            potplayer_dpl_path=self.potplayer_dpl_path.strip(),
            library_roots=[root.strip() for root in self.library_roots if root and root.strip()],
            watch_threshold_seconds=max(1, int(self.watch_threshold_seconds)),
            idle_timeout_seconds=max(3, int(self.idle_timeout_seconds)),
            poll_interval_seconds=max(1, int(self.poll_interval_seconds)),
            server_port=max(1024, min(65535, int(self.server_port))),
            rescan_on_startup=bool(self.rescan_on_startup),
            ffprobe_path=self.ffprobe_path.strip() or r"bin\ffprobe.exe",
            player_state_path=self.player_state_path.strip() or r"data\player_state.json",
            password_salt_b64=str(self.password_salt_b64 or ""),
            password_hash_b64=str(self.password_hash_b64 or ""),
        )


class ConfigManager:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or (app_root() / "config" / "config.json")

    def load(self) -> AppConfig:
        if not self.path.exists():
            self.save(AppConfig.default())
        with self.path.open("r", encoding="utf-8-sig") as handle:
            data = json.load(handle)
        merged = asdict(AppConfig.default())
        merged.update(data)
        return AppConfig(**merged).sanitized()

    def save(self, config: AppConfig) -> AppConfig:
        config = config.sanitized()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("w", encoding="utf-8") as handle:
            json.dump(asdict(config), handle, ensure_ascii=False, indent=2)
        return config

    def update(self, payload: dict[str, object]) -> AppConfig:
        current = self.load()
        data = asdict(current)
        for key in data:
            if key in payload:
                data[key] = payload[key]
        return self.save(AppConfig(**data))
