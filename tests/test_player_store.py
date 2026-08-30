from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from potplayer_counter.config import AppConfig
from potplayer_counter.store import LibraryStoreCollection
from potplayer_counter.utils import normalize_path


class PlayerStoreTests(unittest.TestCase):
    def test_record_player_session_persists_media_progress(self) -> None:
        from tempfile import TemporaryDirectory

        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            target = root / "demo.mp4"
            target.write_bytes(b"demo")
            config = AppConfig(
                potplayer_dpl_path=str(root / "PotPlayerMini.dpl"),
                library_roots=[str(root)],
                watch_threshold_seconds=2,
                idle_timeout_seconds=3,
                poll_interval_seconds=1,
                server_port=8765,
                rescan_on_startup=False,
                ffprobe_path="bin\\ffprobe.exe",
                player_state_path="data\\player_state.json",
                password_salt_b64="",
                password_hash_b64="",
            )
            store = LibraryStoreCollection(config)
            store.unlock("pass1234")

            stored = store.record_player_session(
                path=str(target),
                started_at="2026-07-13T00:00:00+00:00",
                ended_at="2026-07-13T00:00:03+00:00",
                watched_seconds=3,
                media_progress_seconds=6,
                threshold_seconds=2,
                max_playtime_ms=6000,
                last_playtime_ms=6000,
                duration_seconds=12,
            )

            self.assertTrue(stored)
            rows = store.videos(
                root=str(root),
                search="",
                directory="",
                filter_mode="all",
                sort_key="play_count",
                sort_dir="desc",
            )
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["play_count"], 1)
            self.assertEqual(rows[0]["total_watch_seconds"], 3)
            self.assertEqual(rows[0]["total_media_progress_seconds"], 6)
            self.assertEqual(rows[0]["duration_seconds"], 12)
            store.lock()

    def test_stats_for_paths_returns_absolute_path_stats(self) -> None:
        from tempfile import TemporaryDirectory

        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            target = root / "demo.mp4"
            target.write_bytes(b"demo")
            config = AppConfig(
                potplayer_dpl_path=str(root / "PotPlayerMini.dpl"),
                library_roots=[str(root)],
                watch_threshold_seconds=2,
                idle_timeout_seconds=3,
                poll_interval_seconds=1,
                server_port=8765,
                rescan_on_startup=False,
                ffprobe_path="bin\\ffprobe.exe",
                player_state_path="data\\player_state.json",
                password_salt_b64="",
                password_hash_b64="",
            )
            store = LibraryStoreCollection(config)
            store.unlock("pass1234")

            store.record_player_session(
                path=str(target),
                started_at="2026-07-13T00:00:00+00:00",
                ended_at="2026-07-13T00:00:03+00:00",
                watched_seconds=3,
                media_progress_seconds=6,
                threshold_seconds=2,
                max_playtime_ms=6000,
                last_playtime_ms=6000,
                duration_seconds=12,
            )

            stats = store.stats_for_paths([str(target)])

            normalized_target = normalize_path(target)
            self.assertEqual(stats[normalized_target]["play_count"], 1)
            self.assertEqual(stats[normalized_target]["total_watch_seconds"], 3)
            store.lock()


if __name__ == "__main__":
    unittest.main()
