from pathlib import Path
import sys
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from potplayer_counter.config import AppConfig
from potplayer_counter.monitor import PotPlayerMonitor
from potplayer_counter.store import LibraryStoreCollection


class MonitorTests(unittest.TestCase):
    def test_monitor_counts_watch_session(self) -> None:
        from tempfile import TemporaryDirectory

        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            dpl = root / "PotPlayerMini.dpl"
            config = AppConfig(
                potplayer_dpl_path=str(dpl),
                library_roots=[str(root)],
                watch_threshold_seconds=2,
                idle_timeout_seconds=2,
                poll_interval_seconds=1,
                server_port=8765,
                rescan_on_startup=False,
                ffprobe_path="bin\\ffprobe.exe",
                password_salt_b64="",
                password_hash_b64="",
            )
            store = LibraryStoreCollection(config)
            store.unlock("pass1234")
            monitor = PotPlayerMonitor(store, config)

            target = root / "demo.mp4"
            target.write_bytes(b"demo")

            try:
                monitor.start()
                dpl.write_text(f"DAUMPLAYLIST\nplayname={target}\nplaytime=1000\n", encoding="utf-8")
                time.sleep(1.3)
                dpl.write_text(f"DAUMPLAYLIST\nplayname={target}\nplaytime=2000\n", encoding="utf-8")
                time.sleep(1.3)
                dpl.write_text(f"DAUMPLAYLIST\nplayname={target}\nplaytime=3000\n", encoding="utf-8")
                time.sleep(2.6)
            finally:
                monitor.stop()
                monitor.join(timeout=5)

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
            self.assertGreaterEqual(rows[0]["total_watch_seconds"], 2)
            store.lock()

    def test_short_video_counts_when_completed_below_threshold(self) -> None:
        from tempfile import TemporaryDirectory

        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            dpl = root / "PotPlayerMini.dpl"
            config = AppConfig(
                potplayer_dpl_path=str(dpl),
                library_roots=[str(root)],
                watch_threshold_seconds=20,
                idle_timeout_seconds=30,
                poll_interval_seconds=1,
                server_port=8765,
                rescan_on_startup=False,
                ffprobe_path="bin\\ffprobe.exe",
                password_salt_b64="",
                password_hash_b64="",
            )
            store = LibraryStoreCollection(config)
            store.unlock("pass1234")
            monitor = PotPlayerMonitor(store, config)

            target = root / "short.mp4"
            target.write_bytes(b"demo")

            try:
                monitor.start()
                dpl.write_text(
                    "\n".join(
                        [
                            "DAUMPLAYLIST",
                            f"playname={target}",
                            "playtime=1000",
                            "topindex=0",
                            f"1*file*{target}",
                            "1*duration2*11749",
                        ]
                    ),
                    encoding="utf-8",
                )
                time.sleep(1.2)
                dpl.write_text(
                    "\n".join(
                        [
                            "DAUMPLAYLIST",
                            f"playname={target}",
                            "playtime=11000",
                            "topindex=0",
                            f"1*file*{target}",
                            "1*duration2*11749",
                        ]
                    ),
                    encoding="utf-8",
                )
                time.sleep(1.2)
                dpl.write_text(
                    "\n".join(
                        [
                            "DAUMPLAYLIST",
                            f"playname={target}",
                            "topindex=0",
                            f"1*file*{target}",
                            "1*duration2*11749",
                        ]
                    ),
                    encoding="utf-8",
                )
                time.sleep(1.3)
            finally:
                monitor.stop()
                monitor.join(timeout=5)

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
            store.lock()

    def test_counts_short_video_without_playtime_signal(self) -> None:
        from tempfile import TemporaryDirectory

        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            dpl = root / "PotPlayerMini.dpl"
            config = AppConfig(
                potplayer_dpl_path=str(dpl),
                library_roots=[str(root)],
                watch_threshold_seconds=20,
                idle_timeout_seconds=30,
                poll_interval_seconds=1,
                server_port=8765,
                rescan_on_startup=False,
                ffprobe_path="bin\\ffprobe.exe",
                password_salt_b64="",
                password_hash_b64="",
            )
            store = LibraryStoreCollection(config)
            store.unlock("pass1234")
            monitor = PotPlayerMonitor(store, config)

            target = root / "noprog.mp4"
            target.write_bytes(b"demo")

            try:
                monitor.start()
                dpl.write_text(
                    "\n".join(
                        [
                            "DAUMPLAYLIST",
                            f"playname={target}",
                            "topindex=0",
                            f"1*file*{target}",
                            "1*duration2*2500",
                        ]
                    ),
                    encoding="utf-8",
                )
                time.sleep(4.2)
            finally:
                monitor.stop()
                monitor.join(timeout=5)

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
            self.assertGreaterEqual(rows[0]["total_watch_seconds"], 2)
            store.lock()


if __name__ == "__main__":
    unittest.main()
