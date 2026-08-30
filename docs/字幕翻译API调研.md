# 字幕翻译 API 调研

调研日期：2026-07-15

## 结论

没有发现稳定、长期、无需密钥、无限额度的免费字幕翻译 API。可行方案是把字幕当作带时间轴的文本：先解析 `.srt` / `.vtt` / `.ass` / `.ssa`，只发送字幕正文给翻译服务，再把中文译文写回新的外挂字幕文件，例如 `demo.zh.srt`。

当前项目建议优先级：

1. OpenAI API：适合一次性把 SRT 翻译为中文字幕文件，翻译质量和上下文理解较好，但不是免费服务。
2. 本机或内网自托管 LibreTranslate：无外部字符费用，隐私最好，质量和速度取决于本机模型与硬件。
3. DeepL API Free：质量较好，免费额度适合少量字幕，但需要注册 API Key。
4. Azure AI Translator F0：免费额度较高，适合批量字幕，但需要 Azure 账号和密钥。
5. Google Cloud Translation：有免费月额度，接入成熟，但需要 Google Cloud 项目和计费配置。
6. MyMemory：公开 API 门槛低，但免费额度小、稳定性和隐私不适合大量字幕。

## 方案对比

| 服务 | 免费方式 | 优点 | 风险与限制 |
| --- | --- | --- | --- |
| OpenAI API | 无免费翻译额度假设，按 API 计费 | 能利用上下文，适合自然字幕中文化；Responses API 接入简单 | 需要 API Key；长字幕会产生费用；需要分批和缓存 |
| LibreTranslate | 开源自托管；也有公共/商业实例 | 不依赖云厂商，字幕内容不必发给第三方 | 自托管需要部署；翻译质量通常弱于 DeepL、Google、Azure |
| DeepL API Free | 官方免费 API 套餐通常提供月度字符额度 | 中英翻译质量较好，REST API 简洁 | 需要账号/API Key；免费额度有限 |
| Azure AI Translator | F0 免费层通常提供月度字符额度 | 免费额度较高，多语言和批处理能力成熟 | 需要 Azure 账号；云服务区域、价格和额度可能变化 |
| Google Cloud Translation | 官方价格页列出月度免费字符额度 | 文档成熟，语言覆盖广 | 需要 Google Cloud 项目和计费配置；额度和价格要以价格页为准 |
| MyMemory | 公共 API 有每日免费请求/字符限制 | 试验成本低，接入简单 | 免费额度小；字幕批量翻译容易触发限制；不建议传隐私字幕 |

## 接入建议

- 不实时翻译播放中的字幕，优先做“生成中文字幕文件”按钮或脚本，避免播放卡顿和 API 限流影响观看。
- 按字幕 cue 分批请求，每批控制在服务限制内，并保留 cue 顺序。
- 翻译前去掉 ASS/SSA 样式控制符，翻译后再写回纯文本字幕。
- 缓存翻译结果：同一个字幕文件按内容哈希生成 `*.zh.srt`，避免重复消耗额度。
- 增加配置项保存 provider、API endpoint、API key 和目标语言，API key 不应写入公开文档。
- 默认目标语言使用 `zh` 或 `zh-CN`，具体参数按服务要求映射。

## 当前 OpenAI 实现

项目已提供 `scripts/translate_srt.py`：

```powershell
$env:OPENAI_API_KEY="你的 API Key"
python .\scripts\translate_srt.py "D:\videos\demo.srt"
```

脚本调用 OpenAI Responses API，默认读取 `config\openai_translation.txt`，也兼容 `OPENAI_API_KEY` 等环境变量。默认输出 `demo.zh.srt`。输出文件已存在时不会重复调用 API；需要强制重翻时加 `--overwrite`。

中转站配置示例：

```text
url=https://你的中转站/v1
key=你的APIKey
model=你的模型名
```

`url` 可以填写 `/v1` 基础地址，脚本会自动拼成 `/v1/responses`。

可选环境变量：

- `OPENAI_TRANSLATION_MODEL`：覆盖默认模型。
- `OPENAI_RESPONSES_ENDPOINT`：覆盖 Responses API 地址，通常不需要。

## 参考来源

- LibreTranslate 文档：https://docs.libretranslate.com/
- LibreTranslate GitHub：https://github.com/LibreTranslate/LibreTranslate
- MyMemory API 文档：https://mymemory.translated.net/doc/spec.php
- MyMemory 使用限制：https://mymemory.translated.net/doc/usagelimits.php
- DeepL API 使用限制：https://developers.deepl.com/docs/resources/usage-limits
- Azure AI Translator 价格：https://azure.microsoft.com/en-us/pricing/details/cognitive-services/translator/
- Google Cloud Translation 价格：https://cloud.google.com/translate/pricing
- OpenAI 文本生成文档：https://developers.openai.com/api/docs/guides/text
