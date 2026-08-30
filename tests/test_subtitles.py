from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from potplayer_counter.subtitles import cue_at, find_sidecar_subtitle, find_source_sidecar_subtitle, load_subtitle_file


class SubtitleTests(unittest.TestCase):
    def test_load_srt(self) -> None:
        from tempfile import TemporaryDirectory

        with TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "demo.srt"
            path.write_text(
                "1\n00:00:01,000 --> 00:00:02,500\nHello\n\n"
                "2\n00:00:03,000 --> 00:00:04,000\nWorld\n",
                encoding="utf-8",
            )
            cues = load_subtitle_file(path)

        self.assertEqual(len(cues), 2)
        self.assertEqual(cues[0].start_ms, 1000)
        self.assertEqual(cues[0].end_ms, 2500)
        self.assertEqual(cue_at(cues, 3200).text, "World")

    def test_load_ass_dialogue(self) -> None:
        from tempfile import TemporaryDirectory

        with TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "demo.ass"
            path.write_text(
                "[Events]\n"
                "Format: Layer, Start, End, Style, Text\n"
                "Dialogue: 0,0:00:01.00,0:00:03.00,Default,{\\an8}Line\\NTwo\n",
                encoding="utf-8",
            )
            cues = load_subtitle_file(path)

        self.assertEqual(len(cues), 1)
        self.assertEqual(cues[0].text, "Line\nTwo")

    def test_find_sidecar_subtitle_prefers_translated_srt(self) -> None:
        from tempfile import TemporaryDirectory

        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            video = root / "demo.mp4"
            source = root / "demo.srt"
            translated = root / "demo.zh.srt"
            video.write_bytes(b"demo")
            source.write_text("1\n00:00:01,000 --> 00:00:02,000\nHello\n", encoding="utf-8")
            translated.write_text("1\n00:00:01,000 --> 00:00:02,000\n你好\n", encoding="utf-8")

            self.assertEqual(find_sidecar_subtitle(str(video)), translated)
            self.assertEqual(find_source_sidecar_subtitle(str(video)), source)


if __name__ == "__main__":
    unittest.main()
