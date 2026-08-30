from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from potplayer_counter.subtitle_translate import (
    SubtitleTranslationError,
    load_translation_config,
    normalize_responses_endpoint,
    read_srt_entries,
    srt_entries_look_chinese,
    text_looks_chinese,
    translate_srt_file,
    translated_srt_path,
)


class SubtitleTranslateTests(unittest.TestCase):
    def test_translated_srt_path_adds_language_suffix(self) -> None:
        self.assertEqual(translated_srt_path(r"D:\videos\demo.srt").name, "demo.zh.srt")

    def test_read_srt_entries_preserves_multiline_text(self) -> None:
        from tempfile import TemporaryDirectory

        with TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "demo.srt"
            path.write_text(
                "1\n00:00:01,000 --> 00:00:02,500\nHello\nWorld\n\n"
                "2\n00:00:03,000 --> 00:00:04,000\nBye\n",
                encoding="utf-8",
            )
            entries = read_srt_entries(path)

        self.assertEqual(len(entries), 2)
        self.assertEqual(entries[0].timing, "00:00:01,000 --> 00:00:02,500")
        self.assertEqual(entries[0].text, "Hello\nWorld")

    def test_translate_srt_file_writes_once_translated_output(self) -> None:
        from tempfile import TemporaryDirectory

        calls = 0

        def translator(texts: list[str]) -> list[str]:
            nonlocal calls
            calls += 1
            return [f"中文：{text}" for text in texts]

        with TemporaryDirectory() as temp_dir:
            source = Path(temp_dir) / "demo.srt"
            source.write_text(
                "1\n00:00:01,000 --> 00:00:02,500\nHello\n\n"
                "2\n00:00:03,000 --> 00:00:04,000\nWorld\n",
                encoding="utf-8",
            )

            target = translate_srt_file(source, translator=translator)
            second = translate_srt_file(source, translator=translator)
            output = target.read_text(encoding="utf-8")

        self.assertEqual(target, second)
        self.assertEqual(calls, 1)
        self.assertIn("中文：Hello", output)
        self.assertIn("00:00:03,000 --> 00:00:04,000", output)

    def test_translate_srt_file_splits_batch_after_json_error(self) -> None:
        from tempfile import TemporaryDirectory

        calls: list[int] = []

        def translator(texts: list[str]) -> list[str]:
            calls.append(len(texts))
            if len(texts) > 1:
                raise SubtitleTranslationError("OpenAI API 未返回有效 JSON：truncated")
            return [f"中文：{texts[0]}"]

        with TemporaryDirectory() as temp_dir:
            source = Path(temp_dir) / "demo.srt"
            source.write_text(
                "1\n00:00:01,000 --> 00:00:02,000\nOne\n\n"
                "2\n00:00:03,000 --> 00:00:04,000\nTwo\n",
                encoding="utf-8",
            )

            target = translate_srt_file(source, translator=translator, batch_size=2, batch_chars=100)
            output = target.read_text(encoding="utf-8")

        self.assertEqual(calls, [2, 1, 1])
        self.assertIn("中文：One", output)
        self.assertIn("中文：Two", output)

    def test_load_translation_config_reads_key_value_txt(self) -> None:
        from tempfile import TemporaryDirectory

        with TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "openai_translation.txt"
            path.write_text(
                "# comment\n"
                "url=https://relay.example.com/v1\n"
                "key=sk-test\n"
                "model=custom-model\n",
                encoding="utf-8",
            )

            config = load_translation_config(path)

        self.assertEqual(config["url"], "https://relay.example.com/v1")
        self.assertEqual(config["key"], "sk-test")
        self.assertEqual(config["model"], "custom-model")

    def test_normalize_responses_endpoint_accepts_base_url(self) -> None:
        self.assertEqual(
            normalize_responses_endpoint("https://relay.example.com/v1"),
            "https://relay.example.com/v1/responses",
        )
        self.assertEqual(
            normalize_responses_endpoint("https://relay.example.com/v1/responses"),
            "https://relay.example.com/v1/responses",
        )

    def test_text_looks_chinese_detects_chinese_subtitles(self) -> None:
        self.assertTrue(text_looks_chinese("你好，世界。"))
        self.assertFalse(text_looks_chinese("Hello, world."))

    def test_srt_entries_look_chinese_detects_bilingual_subtitles(self) -> None:
        from potplayer_counter.subtitle_translate import SrtEntry

        entries = [
            SrtEntry(number="1", timing="00:00:01,000 --> 00:00:02,000", text="Hello\n你好"),
        ]

        self.assertTrue(srt_entries_look_chinese(entries))


if __name__ == "__main__":
    unittest.main()
