from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from potplayer_counter.player_session import PlayerSessionTracker


class PlayerSessionTrackerTests(unittest.TestCase):
    def test_counts_wall_time_and_media_progress_with_speed(self) -> None:
        tracker = PlayerSessionTracker()
        tracker.begin(
            path=r"D:\Videos\demo.mp4",
            position_ms=0,
            duration_ms=10000,
            is_playing=True,
            playback_rate=2.0,
            now=0.0,
            started_at="2026-07-13T00:00:00+00:00",
        )
        tracker.observe(position_ms=2000, duration_ms=10000, is_playing=True, playback_rate=2.0, now=1.0)
        record = tracker.finish(
            position_ms=4000,
            duration_ms=10000,
            is_playing=False,
            playback_rate=2.0,
            now=2.0,
            ended_at="2026-07-13T00:00:02+00:00",
        )

        self.assertIsNotNone(record)
        assert record is not None
        self.assertAlmostEqual(record.watched_seconds, 2.0)
        self.assertAlmostEqual(record.media_progress_seconds, 4.0)

    def test_ignores_large_seek_jump_as_progress(self) -> None:
        tracker = PlayerSessionTracker()
        tracker.begin(
            path=r"D:\Videos\demo.mp4",
            position_ms=1000,
            duration_ms=120000,
            is_playing=True,
            playback_rate=1.0,
            now=0.0,
            started_at="2026-07-13T00:00:00+00:00",
        )
        tracker.observe(position_ms=90000, duration_ms=120000, is_playing=True, playback_rate=1.0, now=0.2)
        record = tracker.finish(
            position_ms=91000,
            duration_ms=120000,
            is_playing=False,
            playback_rate=1.0,
            now=1.2,
            ended_at="2026-07-13T00:00:02+00:00",
        )

        self.assertIsNotNone(record)
        assert record is not None
        self.assertAlmostEqual(record.watched_seconds, 1.2)
        self.assertAlmostEqual(record.media_progress_seconds, 1.0)


if __name__ == "__main__":
    unittest.main()
