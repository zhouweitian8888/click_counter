from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from potplayer_counter.playlist import (
    PLAYBACK_MODES,
    SORT_DOWNLOAD_TIME,
    SORT_DURATION,
    SORT_NAME,
    SORT_PLAY_COUNT,
    SORT_WATCH_SECONDS,
    ShuffleQueue,
    playlist_item_matches,
    sort_playlist_paths,
)


class PlaylistTests(unittest.TestCase):
    def test_shuffle_playback_mode_is_available(self) -> None:
        self.assertEqual(PLAYBACK_MODES["shuffle"], "随机播放")

    def test_playlist_item_matches_file_name_and_full_path(self) -> None:
        path = r"D:\videos\Series\Episode 01.mp4"

        self.assertTrue(playlist_item_matches(path, "episode"))
        self.assertTrue(playlist_item_matches(path, "series"))
        self.assertFalse(playlist_item_matches(path, "trailer"))

    def test_sort_playlist_paths_by_name(self) -> None:
        paths = [r"D:\videos\b.mp4", r"D:\videos\A.mp4", r"D:\videos\c.MKV"]

        ordered = sort_playlist_paths(
            paths,
            SORT_NAME,
            get_file_timestamp=lambda _path: 0,
            get_duration=lambda _path: None,
        )

        self.assertEqual(ordered, [r"D:\videos\A.mp4", r"D:\videos\b.mp4", r"D:\videos\c.MKV"])

    def test_sort_playlist_paths_by_download_time_newest_first(self) -> None:
        paths = [r"D:\videos\old.mp4", r"D:\videos\new.mp4", r"D:\videos\middle.mp4"]
        timestamps = {
            r"D:\videos\old.mp4": 100.0,
            r"D:\videos\new.mp4": 300.0,
            r"D:\videos\middle.mp4": 200.0,
        }

        ordered = sort_playlist_paths(
            paths,
            SORT_DOWNLOAD_TIME,
            get_file_timestamp=timestamps.__getitem__,
            get_duration=lambda _path: None,
        )

        self.assertEqual(ordered, [r"D:\videos\new.mp4", r"D:\videos\middle.mp4", r"D:\videos\old.mp4"])

    def test_sort_playlist_paths_by_duration_longest_first(self) -> None:
        paths = [r"D:\videos\short.mp4", r"D:\videos\unknown.mp4", r"D:\videos\long.mp4"]
        durations = {
            r"D:\videos\short.mp4": 60.0,
            r"D:\videos\unknown.mp4": None,
            r"D:\videos\long.mp4": 3600.0,
        }

        ordered = sort_playlist_paths(
            paths,
            SORT_DURATION,
            get_file_timestamp=lambda _path: 0,
            get_duration=durations.__getitem__,
        )

        self.assertEqual(ordered, [r"D:\videos\long.mp4", r"D:\videos\short.mp4", r"D:\videos\unknown.mp4"])

    def test_sort_playlist_paths_by_play_count_highest_first(self) -> None:
        paths = [r"D:\videos\one.mp4", r"D:\videos\many.mp4", r"D:\videos\none.mp4"]
        stats = {
            r"D:\videos\one.mp4": {"play_count": 1},
            r"D:\videos\many.mp4": {"play_count": 8},
        }

        ordered = sort_playlist_paths(
            paths,
            SORT_PLAY_COUNT,
            get_file_timestamp=lambda _path: 0,
            get_duration=lambda _path: None,
            get_stats=lambda path: stats.get(path, {}),
        )

        self.assertEqual(ordered, [r"D:\videos\many.mp4", r"D:\videos\one.mp4", r"D:\videos\none.mp4"])

    def test_sort_playlist_paths_by_watch_seconds_longest_first(self) -> None:
        paths = [r"D:\videos\short.mp4", r"D:\videos\long.mp4"]
        stats = {
            r"D:\videos\short.mp4": {"total_watch_seconds": 20},
            r"D:\videos\long.mp4": {"total_watch_seconds": 120},
        }

        ordered = sort_playlist_paths(
            paths,
            SORT_WATCH_SECONDS,
            get_file_timestamp=lambda _path: 0,
            get_duration=lambda _path: None,
            get_stats=lambda path: stats[path],
        )

        self.assertEqual(ordered, [r"D:\videos\long.mp4", r"D:\videos\short.mp4"])

    def test_shuffle_queue_plays_every_candidate_before_repeating(self) -> None:
        queue = ShuffleQueue()
        candidates = ["a.mp4", "b.mp4", "c.mp4", "d.mp4"]

        first = queue.next_path(candidates, "a.mp4", shuffle=lambda values: values.reverse())
        second = queue.next_path(candidates, first or "", shuffle=lambda values: values.reverse())
        third = queue.next_path(candidates, second or "", shuffle=lambda values: values.reverse())

        self.assertEqual([first, second, third], ["d.mp4", "c.mp4", "b.mp4"])
        self.assertEqual(len({first, second, third}), 3)

    def test_shuffle_queue_resets_when_candidate_list_changes(self) -> None:
        queue = ShuffleQueue()

        self.assertEqual(queue.next_path(["a.mp4", "b.mp4"], "a.mp4", shuffle=lambda _values: None), "b.mp4")
        self.assertEqual(queue.next_path(["a.mp4", "c.mp4"], "a.mp4", shuffle=lambda _values: None), "c.mp4")

    def test_shuffle_queue_previous_path_uses_fixed_history(self) -> None:
        queue = ShuffleQueue()
        queue.remember("a.mp4")
        queue.remember("b.mp4")

        self.assertEqual(queue.previous_path(["a.mp4", "b.mp4", "c.mp4"]), "b.mp4")
        self.assertEqual(queue.previous_path(["a.mp4", "b.mp4", "c.mp4"]), "a.mp4")
        self.assertIsNone(queue.previous_path(["a.mp4", "b.mp4", "c.mp4"]))

    def test_shuffle_queue_previous_path_skips_removed_items(self) -> None:
        queue = ShuffleQueue()
        queue.remember("removed.mp4")
        queue.remember("a.mp4")

        self.assertEqual(queue.previous_path(["a.mp4"]), "a.mp4")
        self.assertIsNone(queue.previous_path(["a.mp4"]))


if __name__ == "__main__":
    unittest.main()
