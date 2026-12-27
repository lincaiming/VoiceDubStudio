# VoiceDubStudio

Local-first desktop video dubbing studio with Qwen3-TTS voice cloning, subtitle timing, and FFmpeg export. Python 3.12 · PyQt6.

**一段录音保存一次，一集视频导入一次。** 选择自己的音色，将视频和带时间轴的字幕拖入窗口，点击「一键合成」即可导出普通话配音视频。支持在原字幕时间内调整旁白节奏、试听片头、单句重配和续做。

## 安装和启动

适用于 Ubuntu 22.04 / 24.04、x86-64、Python 3.12 桌面环境。NVIDIA 显卡建议先用 `nvidia-smi` 检查驱动。建议预留 20 GB 以上磁盘空间，供两套模型、运行库、下载缓存和成片使用。

```bash
sudo apt update
sudo apt install -y git python3-venv ffmpeg sox fonts-noto-cjk libseccomp2 libxcb-cursor0 libxcb-xinerama0 libxcb-icccm4 libxcb-keysyms1 libxkbcommon-x11-0 libegl1 libgl1 libpulse0 libasound2
git clone https://github.com/lincaiming/VoiceDubStudio.git
cd VoiceDubStudio
bash install.sh
bash run.sh
```

Ubuntu 24.04 的音频库包名可能为 `libasound2t64`，请用该名称替换 `libasound2`。不要用 sudo 运行安装脚本和应用。安装脚本在项目内创建独立环境。没有 Python 3.12 时，会使用 uv 获取 Python 3.12。安装完成后，可以从系统应用菜单搜索 **VoiceDubStudio**。移动目录后需要重新安装以更新启动器。

默认使用 CUDA。安装脚本根据驱动报告的最高 CUDA 版本选择 PyTorch。支持 12.6 及以上时使用 2.8.0 cu126，支持 11.8 至 12.5 时使用 2.7.1 cu118。安装过程会检查显卡矩阵运算。仅在 CPU 上运行时，改用 `bash install.sh --cpu`。CPU 推理较慢。

## 首次使用

1. 打开「音色库」，选择 6～15 秒清晰的单人录音，填写名称与录音逐字稿。录音旁如有同名 UTF-8 TXT 会预填文字。长录音可以指定起点和长度，截取 3～30 秒。试听后点击「保存并使用」。本地保存的是参考音频副本与对应原文，无需训练。
2. 从「设置」选择模型目录。已有完整权重可直接选取上一级目录或官方命名的模型子目录。首次使用缺失的模型时，应用从魔搭或 Hugging Face 下载。也可以提前下载后切换为「仅使用本地权重」。
3. 将一个视频和一份 SRT 或 VTT 拖到窗口。只拖视频时会查找同目录、同名的字幕；也可以分别选择两个文件。包含一套素材的文件夹支持整体拖入，若有一个参考音频，同时会打开音色保存对话框。
4. 选择字幕方式和输出目录，先「试听片头」，确认后点击「一键合成」。以后会保留音色、模型、字幕方式和输出目录。选择新视频时请确认字幕匹配。

| 模型 | 用法 | 权重大小 |
| --- | --- | --- |
| [Qwen3-TTS-12Hz-0.6B-Base](https://huggingface.co/Qwen/Qwen3-TTS-12Hz-0.6B-Base) | 快速试听、日常合成 | 约 2.52 GB |
| [Qwen3-TTS-12Hz-1.7B-Base](https://huggingface.co/Qwen/Qwen3-TTS-12Hz-1.7B-Base) | 同一段旁白对比试听 | 约 4.54 GB |

两种模型共用本地音色，分别缓存已合成的语句。更换模型只在执行任务时加载所选权重，任务结束后释放。请使用 **Base** 权重并保留模型自带的 `speech_tokenizer` 目录。

## 导出和复听

所有模式均将原音轨替换为单人旁白，建议输入无声视频。需要背景音乐时请另行混音。

| 字幕方式 | 适用情况 | 导出行为 |
| --- | --- | --- |
| 写入画面 | 原视频没有字幕，成片需要直接播放 | 将字幕渲染进画面，编码为 H.264 |
| 画面已有字幕 | 视频本身已显示字幕 | 用导入字幕确定朗读内容和时间，避免重复显示 |
| 内嵌字幕轨 | 需要观众可开关字幕 | 写入 MP4 的 mov_text 轨，显示效果取决于播放器 |

后两种方式对 H.264、HEVC 原片直接复制视频流。片头试听会重新编码，取首句前约半秒至约 15 秒，末句会保留完整。完整版导出 MP4 和同名 TSV 对时记录。重名自动编号，原片保留。

- 字幕须按时间递增、互不重叠且不超过原视频。每个时间段建议写一个自然短句。不要将整段长文放在一条字幕内。
- 点击某一行可跳到对应画面。下方的「朗读稿」可修订读音，例如把单位、数字或缩写写成中文。画面使用原字幕，朗读稿单独记忆。
- 「试听本句」优先复用缓存。「重配本句」重新生成并替换该句缓存，随后再次点击「一键合成」更新视频。已导出的文件不受影响。
- 对时先处理首尾静音和过长停顿，再用 FFmpeg 调整语速。语速超过 1.2 倍、语音过短等情况会提示复听。自动对时不能验证漏字、读音、音色和语义，请听校后再发布。
- 取消任务后，已完成的分句保留。再次运行可继续生成。更换字幕文件或改动原字幕后，原文件对应的手工读法不会自动迁移。

## 本地数据与网络

默认数据目录为 `~/.local/share/DubbingStudio`，遵循 XDG_DATA_HOME。可在「设置」中打开。默认成片目录为 `~/Videos/配音成片`。

- 音色保存为本机的单声道 WAV 与 JSON。数据未加密，请保护本机账号和备份。删除音色会清除该音色的本地参考副本、缓存与试听文件。原始录音和已导出的成片仍会保留。
- 安装与模型下载需要联网。下载进程只接收模型目录、型号和下载来源。配音任务在新的 Linux 进程中运行，在加载推理库前使用 libseccomp 限制网络套接字并验证，同时关闭模型库联网功能。保护不可用时停止合成。
- 请仅处理本人或已获授权的录音，确认公开传播权限，按照发布平台要求标识合成内容。不要提交音色、项目、模型权重或私人素材到仓库。
- 只从可信来源导入本地媒体和模型。若遇到 CUDA 显存不足，请释放其他任务的显存或切换到 0.6B。

## 从源码测试

```bash
QT_QPA_PLATFORM=offscreen .venv/bin/python -m unittest discover -s tests -v
```

自动化测试使用临时目录、合成测试音和纯色短片，无需下载真实模型。覆盖字幕解析、数值朗读、非法时间窗、音色存储、缓存隔离、取消、离线限制、图形界面恢复与三种导出方式。真实音色和 GPU 性能需在相应设备上另行试听验证。

参考文档包括 [Qwen3-TTS](https://github.com/QwenLM/Qwen3-TTS)、[PyTorch 安装版本](https://pytorch.org/get-started/previous-versions/)、[PyQt6](https://pypi.org/project/PyQt6/) 和 [FFmpeg 音视频滤镜](https://ffmpeg.org/ffmpeg-filters.html)。各依赖及模型遵循各自的许可。
