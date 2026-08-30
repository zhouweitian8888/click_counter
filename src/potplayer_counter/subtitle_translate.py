from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import argparse
import json
import os
import re
import time
from typing import Callable
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


DEFAULT_OPENAI_ENDPOINT = "https://api.openai.com/v1/responses"
DEFAULT_OPENAI_MODEL = "gpt-5.6"
DEFAULT_CONFIG_PATH = Path("config/openai_translation.txt")
CHINESE_TEXT_RE = re.compile(r"[\u3400-\u9fff]")


@dataclass(slots=True)
class SrtEntry:
    number: str
    timing: str
    text: str


class SubtitleTranslationError(RuntimeError):
    pass


def translated_srt_path(path: str | Path, language_suffix: str = "zh") -> Path:
    source = Path(path)
    return source.with_name(f"{source.stem}.{language_suffix}.srt")


def read_srt_entries(path: str | Path) -> list[SrtEntry]:
    text = _read_text(Path(path))
    normalized = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not normalized:
        return []
    entries: list[SrtEntry] = []
    for sequence, block in enumerate(re.split(r"\n\s*\n", normalized), start=1):
        lines = [line.rstrip() for line in block.split("\n")]
        if not lines:
            continue
        if "-->" in lines[0]:
            number = str(sequence)
            timing_index = 0
        elif len(lines) > 1 and "-->" in lines[1]:
            number = lines[0].strip() or str(sequence)
            timing_index = 1
        else:
            continue
        body = "\n".join(lines[timing_index + 1 :]).strip()
        if not body:
            continue
        entries.append(SrtEntry(number=number, timing=lines[timing_index].strip(), text=body))
    return entries


def write_srt_entries(path: str | Path, entries: list[SrtEntry]) -> None:
    blocks = []
    for index, entry in enumerate(entries, start=1):
        number = entry.number.strip() or str(index)
        text = entry.text.strip()
        blocks.append(f"{number}\n{entry.timing}\n{text}")
    Path(path).write_text("\n\n".join(blocks) + "\n", encoding="utf-8")


def srt_entries_look_chinese(entries: list[SrtEntry]) -> bool:
    sample = "\n".join(entry.text for entry in entries[:80])
    return text_looks_chinese(sample)


def text_looks_chinese(value: str) -> bool:
    chinese_chars = len(CHINESE_TEXT_RE.findall(value))
    if chinese_chars >= 4:
        return True
    letters = len(re.findall(r"[A-Za-z\u3400-\u9fff]", value))
    return bool(letters) and (chinese_chars / letters) >= 0.15


def translate_srt_file(
    source_path: str | Path,
    output_path: str | Path | None = None,
    *,
    translator: Callable[[list[str]], list[str]],
    batch_size: int = 12,
    batch_chars: int = 1800,
    overwrite: bool = False,
) -> Path:
    source = Path(source_path)
    if source.suffix.lower() != ".srt":
        raise SubtitleTranslationError("当前一次性翻译脚本只支持 .srt 文件。")
    target = Path(output_path) if output_path else translated_srt_path(source)
    if target.exists() and not overwrite:
        return target

    entries = read_srt_entries(source)
    if not entries:
        raise SubtitleTranslationError("没有解析到有效 SRT 字幕条目。")

    translated_entries: list[SrtEntry] = []
    for batch in _batched_entries(entries, batch_size=batch_size, batch_chars=batch_chars):
        translated_texts = _translate_batch_with_split(batch, translator)
        for entry, translated_text in zip(batch, translated_texts, strict=True):
            translated_entries.append(SrtEntry(number=entry.number, timing=entry.timing, text=translated_text))

    temp_path = target.with_suffix(target.suffix + ".tmp")
    write_srt_entries(temp_path, translated_entries)
    temp_path.replace(target)
    return target


class OpenAITranslationClient:
    def __init__(
        self,
        *,
        api_key: str | None = None,
        model: str | None = None,
        endpoint: str | None = None,
        config_path: str | Path | None = DEFAULT_CONFIG_PATH,
        timeout_seconds: int = 90,
        retries: int = 2,
    ) -> None:
        config = load_translation_config(config_path)
        self.api_key = api_key or os.environ.get("OPENAI_API_KEY", "") or config.get("api_key", "") or config.get("key", "")
        self.model = model or os.environ.get("OPENAI_TRANSLATION_MODEL", "") or config.get("model", "") or DEFAULT_OPENAI_MODEL
        raw_endpoint = (
            endpoint
            or os.environ.get("OPENAI_RESPONSES_ENDPOINT", "")
            or config.get("responses_url", "")
            or config.get("endpoint", "")
            or config.get("url", "")
            or config.get("base_url", "")
            or DEFAULT_OPENAI_ENDPOINT
        )
        self.endpoint = normalize_responses_endpoint(raw_endpoint)
        self.timeout_seconds = timeout_seconds
        self.retries = max(0, retries)
        if not self.api_key:
            raise SubtitleTranslationError(f"缺少 OpenAI API Key。请设置 OPENAI_API_KEY，或填写 {Path(config_path or DEFAULT_CONFIG_PATH)}。")

    def translate_batch(self, texts: list[str]) -> list[str]:
        items = [{"id": index, "text": text} for index, text in enumerate(texts)]
        payload = {
            "model": self.model,
            "instructions": (
                "Translate subtitle text to natural Simplified Chinese. "
                "Preserve line breaks inside each subtitle item. "
                "Return JSON only, shaped exactly as: "
                '{"translations":[{"id":0,"text":"..."}]}. '
                "Keep all ids unchanged and do not add explanations."
            ),
            "input": json.dumps({"items": items}, ensure_ascii=False),
        }
        response = self._post_json(payload)
        output_text = _extract_output_text(response)
        translations = _parse_translation_json(output_text)
        by_id = {int(item["id"]): str(item["text"]).strip() for item in translations}
        try:
            return [by_id[index] for index in range(len(texts))]
        except KeyError as exc:
            raise SubtitleTranslationError(f"翻译结果缺少字幕条目：{exc}") from exc

    def _post_json(self, payload: dict[str, object]) -> dict[str, object]:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        request = Request(
            self.endpoint,
            data=body,
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        last_error: Exception | None = None
        for attempt in range(self.retries + 1):
            try:
                with urlopen(request, timeout=self.timeout_seconds) as response:
                    return json.loads(response.read().decode("utf-8"))
            except HTTPError as exc:
                detail = exc.read().decode("utf-8", errors="replace")
                last_error = SubtitleTranslationError(f"OpenAI API 请求失败：HTTP {exc.code} {detail}")
                if exc.code not in {429, 500, 502, 503, 504}:
                    break
            except (TimeoutError, URLError) as exc:
                last_error = exc
            if attempt < self.retries:
                time.sleep(1.5 * (attempt + 1))
        raise SubtitleTranslationError(str(last_error or "OpenAI API 请求失败。"))


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Translate an SRT subtitle file to Simplified Chinese with OpenAI.")
    parser.add_argument("source", help="SRT subtitle path.")
    parser.add_argument("-o", "--output", help="Output SRT path. Defaults to <source>.zh.srt.")
    parser.add_argument("--model", default=None, help=f"OpenAI model. Defaults to {DEFAULT_OPENAI_MODEL} or OPENAI_TRANSLATION_MODEL.")
    parser.add_argument("--config", default=str(DEFAULT_CONFIG_PATH), help="Translation config txt path.")
    parser.add_argument("--url", default=None, help="Responses endpoint or OpenAI-compatible base URL.")
    parser.add_argument("--key", default=None, help="API key. Prefer the config txt or OPENAI_API_KEY to avoid exposing it in shell history.")
    parser.add_argument("--overwrite", action="store_true", help="Overwrite existing output file.")
    parser.add_argument("--batch-size", type=int, default=12, help="Max subtitle cues per API request.")
    parser.add_argument("--batch-chars", type=int, default=1800, help="Approximate max source characters per API request.")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    client = OpenAITranslationClient(api_key=args.key, model=args.model, endpoint=args.url, config_path=args.config)
    target = translate_srt_file(
        args.source,
        args.output,
        translator=client.translate_batch,
        batch_size=args.batch_size,
        batch_chars=args.batch_chars,
        overwrite=args.overwrite,
    )
    print(f"translated: {target}")
    return 0


def _read_text(path: Path) -> str:
    for encoding in ("utf-8-sig", "utf-16", "gb18030"):
        try:
            return path.read_text(encoding=encoding)
        except UnicodeError:
            continue
    return path.read_text(encoding="utf-8", errors="replace")


def load_translation_config(path: str | Path | None) -> dict[str, str]:
    if not path:
        return {}
    config_path = Path(path)
    if not config_path.exists():
        return {}
    values: dict[str, str] = {}
    for raw_line in _read_text(config_path).splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip().lower()
        value = value.strip().strip('"').strip("'")
        if key and value:
            values[key] = value
    return values


def normalize_responses_endpoint(value: str) -> str:
    endpoint = value.strip().rstrip("/")
    if not endpoint:
        return DEFAULT_OPENAI_ENDPOINT
    if endpoint.endswith("/responses"):
        return endpoint
    if endpoint.endswith("/v1"):
        return f"{endpoint}/responses"
    return endpoint


def _batched_entries(entries: list[SrtEntry], *, batch_size: int, batch_chars: int) -> list[list[SrtEntry]]:
    batches: list[list[SrtEntry]] = []
    current: list[SrtEntry] = []
    current_chars = 0
    for entry in entries:
        entry_chars = len(entry.text)
        if current and (len(current) >= batch_size or current_chars + entry_chars > batch_chars):
            batches.append(current)
            current = []
            current_chars = 0
        current.append(entry)
        current_chars += entry_chars
    if current:
        batches.append(current)
    return batches


def _translate_batch_with_split(batch: list[SrtEntry], translator: Callable[[list[str]], list[str]]) -> list[str]:
    try:
        translated_texts = translator([entry.text for entry in batch])
        if len(translated_texts) != len(batch):
            raise SubtitleTranslationError("翻译结果数量与字幕条目数量不一致。")
        return translated_texts
    except SubtitleTranslationError as exc:
        if len(batch) <= 1 or not _should_split_translation_error(exc):
            raise
        middle = len(batch) // 2
        return _translate_batch_with_split(batch[:middle], translator) + _translate_batch_with_split(batch[middle:], translator)


def _should_split_translation_error(exc: SubtitleTranslationError) -> bool:
    message = str(exc)
    return "有效 JSON" in message or "translations 数组" in message or "数量与字幕条目数量不一致" in message


def _extract_output_text(response: dict[str, object]) -> str:
    direct = response.get("output_text")
    if isinstance(direct, str) and direct.strip():
        return direct
    output = response.get("output")
    if isinstance(output, list):
        parts: list[str] = []
        for item in output:
            if not isinstance(item, dict):
                continue
            content = item.get("content")
            if not isinstance(content, list):
                continue
            for content_item in content:
                if isinstance(content_item, dict) and isinstance(content_item.get("text"), str):
                    parts.append(content_item["text"])
        if parts:
            return "\n".join(parts)
    raise SubtitleTranslationError("OpenAI API 返回中没有可读取的文本。")


def _parse_translation_json(value: str) -> list[dict[str, object]]:
    cleaned = value.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        data = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        data = _load_json_from_embedded_object(cleaned, exc)
    if isinstance(data, list):
        translations = data
    else:
        translations = data.get("translations") if isinstance(data, dict) else None
    if not isinstance(translations, list):
        raise SubtitleTranslationError("OpenAI API JSON 中缺少 translations 数组。")
    return [item for item in translations if isinstance(item, dict)]


def _load_json_from_embedded_object(value: str, original_error: json.JSONDecodeError) -> object:
    first_object = value.find("{")
    last_object = value.rfind("}")
    if 0 <= first_object < last_object:
        try:
            return json.loads(value[first_object : last_object + 1])
        except json.JSONDecodeError:
            pass
    first_array = value.find("[")
    last_array = value.rfind("]")
    if 0 <= first_array < last_array:
        try:
            return json.loads(value[first_array : last_array + 1])
        except json.JSONDecodeError:
            pass
    raise SubtitleTranslationError(f"OpenAI API 未返回有效 JSON：{value[:200]}") from original_error


if __name__ == "__main__":
    raise SystemExit(main())
