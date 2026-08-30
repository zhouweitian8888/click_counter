# 自研视频播放器与观看统计

这是一个仅供本机使用的 Windows 视频观看统计工具。项目保留原有 PotPlayer 监听统计能力，并新增一个 PySide6 桌面播放器，用 Windows 系统媒体后端播放视频，直接记录每个视频的实际观看时长和媒体进度时长。

## 启动桌面播放器

推荐双击或运行：

```powershell
.\start_player.cmd
```

这个启动器会自动切换到项目目录并调用 Python；如果启动失败，窗口会停住并提示查看错误日志。

```powershell
python .\run_player.py
```

也可以双击或运行无控制台入口：

```powershell
pythonw .\launch_player.pyw
```

桌面播放器支持手动添加视频文件形成播放列表，提供上一集、下一集、暂停、停止、顺序播放、单个循环、列表循环、随机播放，以及 PotPlayer 风格倍速快捷键：

- `X`：减速 0.1x
- `C`：加速 0.1x
- `Z`：在 1.0x 和上次设置的倍速之间切换
- `[`：减速 0.1x
- `]`：加速 0.1x
- `\`：在 1.0x 和上次设置的倍速之间切换
- `F` / `F11`：进入或退出全屏
- 双击视频区域：进入或退出全屏
- `Esc`：退出全屏
- `P`：显示或隐藏播放列表
- `Space`：播放/暂停
- `Left` / `Right`：快退或快进 5 秒

播放列表、当前选中项、播放模式、音量和倍速会保存到 `data/player_state.json`。

右侧播放列表提供关键字搜索，匹配文件名和完整路径；排序支持手动顺序、文件名称、下载时间、视频时长、播放次数、累计观看、媒体进度、完成度和最近观看。统计库解锁后，播放列表会显示每个视频的播放统计摘要。

进度条支持点击跳转和拖动定位。拖动造成的大幅跳转不会直接虚增媒体进度统计。
进度条右侧会显示当前播放时间和总时长。
全屏时右侧播放列表仍可显示，并可拖动分隔线调整宽度，也可以用 `P` 或底部按钮隐藏/显示。
倍速变化会以 HUD 形式显示在视频左上角。

字幕会自动读取视频同目录下同名字幕文件，优先支持：

```text
.srt .vtt .ass .ssa
```

例如 `demo.mp4` 会自动尝试加载 `demo.srt`、`demo.vtt`、`demo.ass` 或 `demo.ssa`。
字幕翻译 API 调研见 `docs/字幕翻译API调研.md`。

若要用 OpenAI API 一次性翻译 SRT 字幕：

先填写：

```text
config\openai_translation.txt
```

示例：

```text
url=https://你的中转站/v1
key=你的APIKey
model=你的模型名
```

然后运行：

```powershell
python .\scripts\translate_srt.py "D:\videos\demo.srt"
```

脚本会生成 `D:\videos\demo.zh.srt`。播放器播放 `demo.mp4` 时会优先加载 `demo.zh.srt`，不会每次播放都调用 API。可用 `OPENAI_TRANSLATION_MODEL` 或 `--model` 指定模型。

播放器也会自动处理：播放视频时如果只有非中文 `.srt`，且同目录还没有 `demo.zh.srt`，会在后台调用配置好的中转站生成中文字幕；生成后自动切换到中文字幕。已有 `demo.zh.srt` 时不会再次调用 API。
翻译状态会显示在底部控制条的“字幕翻译”标签；多个字幕会排队顺序翻译。历史结果会写入 `data\logs\subtitle_translation.log`。

若播放器打不开，请先查看：

```text
data\logs\player_error.log
```

## 启动统计网页

```powershell
python .\run.py
```

默认网页地址：

```text
http://127.0.0.1:8765/
```

也可以使用脚本打开网页：

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\open_dashboard.ps1
```

## 存储方式

- 每个视频库目录下会生成隐藏目录 `.potplayer_counter`。
- 真实统计记录以加密文件形式保存：

```text
<视频库目录>\.potplayer_counter\records.vault
```

- 桌面播放器添加不在视频库中的文件时，会自动把该文件所在目录加入视频库。
- 未输入访问密码时，网页和播放器都不会解锁统计库。

## 测试

```powershell
python -m unittest discover tests
```
