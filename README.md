# VoiceDubStudio

**[v1.5.0 双平台免安装版](https://github.com/lincaiming/VoiceDubStudio/releases/tag/v1.5.0)**　[全部版本](https://github.com/lincaiming/VoiceDubStudio/releases)

| 电脑系统 | 直接下载 | 解压后双击 |
| --- | --- | --- |
| Windows 10 1809 及以上或 Windows 11，x64 | [VoiceDubStudio-1.5.0-Win64.zip](https://github.com/lincaiming/VoiceDubStudio/releases/download/v1.5.0/VoiceDubStudio-1.5.0-Win64.zip) · 136 MiB · [校验](https://github.com/lincaiming/VoiceDubStudio/releases/download/v1.5.0/VoiceDubStudio-1.5.0-Win64.zip.sha256) | `VoiceDubStudio.exe` |
| Ubuntu 22.04 桌面版，x86_64 | [VoiceDubStudio-1.5.0-Ubuntu22.04-x86_64.tar.gz](https://github.com/lincaiming/VoiceDubStudio/releases/download/v1.5.0/VoiceDubStudio-1.5.0-Ubuntu22.04-x86_64.tar.gz) · 156 MiB · [校验](https://github.com/lincaiming/VoiceDubStudio/releases/download/v1.5.0/VoiceDubStudio-1.5.0-Ubuntu22.04-x86_64.tar.gz.sha256) | `VoiceDubStudio` |

两个版本都能以普通用户身份启动。压缩包包含独立的 Python 3.12、PyQt6、FFmpeg 和 FFprobe。无需安装应用、配置环境、输入命令或使用管理员权限。

**一段录音保存一次，一集视频导入一次。** 选择本地音色，把视频与带时间轴的字幕拖入窗口，点击「一键合成」即可导出普通话配音视频。支持 0.6B 与 1.7B 切换、按句对时、试听片头、单句重配和续做。

## 从第一集到下一集

![三步上手](docs/first-run.png)

1. 将本集视频和 SRT 或 VTT 同时拖入。视频旁有同名字幕时，只需拖入视频。
2. 选择音色。第一次使用时，添加已获授权的单人录音和对应原文。截取后请试听，并核对原文只包含实际保留的内容。
3. 点「试听片头」。资源缺失时，可在下载前查看所需空间和存储目录。若要更换目录，在设置保存后再次试听。确认后点击「一键合成」。

继续下一集时，直接拖入一对新素材。若先单独导入异名字幕，请选「开始下一集」，再选视频。要给现有视频换字幕，选「替换本集字幕」。试听本句及片头只检查对应范围的朗读稿和片长，整片导出仍检查所有句子。

重新打开程序时，如果上次配对的视频或字幕已移走或无法访问，程序会提示重新导入这组素材。主动单独导入的字幕仍会保留，等待选择视频。若视频导入后才补上同名字幕，可重新拖入视频来匹配。

## 主题与语言

右上角有两个下拉框，分别用于选择颜色主题和界面语言。默认使用石墨青绿和简体中文。可选石墨青绿、雾白青绿、黑曜紫、瓷白蓝、炭金色，也可跟随系统。系统未提供深浅偏好时使用石墨青绿。

主题可以随时切换，任务运行时暂时锁定语言。空闲时切换简体中文或 English 立即生效，下次打开自动恢复。界面语言不改变普通话合成、字幕原文、用户命名或已保存的朗读稿。系统文件选择框遵循操作系统语言。

**English** · Extract the full archive for your operating system and start VoiceDubStudio. Select English in the top bar. Add an authorized voice sample and its transcript under Voices. Import a video and timed SRT or VTT subtitles. Choose Preview intro, then Dub & export. Voice synthesis stays in Mandarin.

## 已有 v1.4.0 免安装版

两个平台可以共用轻量更新包  [VoiceDubStudio-1.5.0-App.zip](https://github.com/lincaiming/VoiceDubStudio/releases/download/v1.5.0/VoiceDubStudio-1.5.0-App.zip) · [校验](https://github.com/lincaiming/VoiceDubStudio/releases/download/v1.5.0/VoiceDubStudio-1.5.0-App.zip.sha256)。这个小包只包含应用文件，首次使用请下载上表中的完整包。

1. 退出程序，将启动程序旁的 `app` 文件夹改名为 `app.previous` 备份。已有同名备份时请另取名字。
2. 把更新包里的 `app` 文件夹放回原位置。确认 `app/studio.py` 存在，避免多套一层目录。保留 `runtime`、`media` 和其他所有文件。
3. 双击原启动程序，核对窗口顶部为 v1.5.0。要回退时，先退出，移走新版 `app`，将备份改回 `app`。升级不移动音色、引擎和模型。

设置里可以分别指定引擎根目录和模型目录。更改路径不会搬移文件。迁移资源时请先退出软件，复制完整目录后在设置中选中副本，确认“资源已就绪”再处理原目录。引擎只在相同操作系统和兼容的运行环境中复用。

修复损坏的引擎时，程序先在临时目录验证新引擎，成功后把旧目录保留为同级的 `<引擎版本>.previous-<编号>`。备份会继续占用磁盘空间。请先确认新引擎能完成配音，并检查备份中是否有自己的文件。

## 解压即用

1. Windows 右键 ZIP 选择「全部提取」。Ubuntu 用自带的归档管理器将 tar.gz 解压到主目录。打开解压后的文件夹，双击表格中的程序。请保留旁边的所有文件和子目录。GitHub 的 Code 和 Source code 按钮用于下载开发源码。
2. 打开界面、导入素材、保存音色、编辑字幕和预览原片均可断网使用。首次配音时，程序会提示下载所选设备的推理引擎和缺少的模型。点击确认后自动下载并继续任务。准备好后可选「仅使用本地资源」离线配音。
3. 新版本解压到新文件夹即可。音色、引擎、已下载模型保存在用户目录。同一用户的已有资源会继续使用。分享软件请转发原始压缩包，不要转发自己的数据目录。

| 首次使用时按需下载 | Windows | Ubuntu 22.04 |
| --- | ---: | ---: |
| CPU 引擎 | 约 377 MB | 约 336 MB |
| NVIDIA 引擎 | 约 3.05 GB | 约 3.53 GB |
| 0.6B 模型 | 约 2.52 GB | 约 2.52 GB |
| 1.7B 模型 | 约 4.54 GB | 约 4.54 GB |

选择一个计算设备和一个模型即可开始。NVIDIA 模式使用 PyTorch 2.8.0 cu126，需可用的显卡驱动。未检测到 NVIDIA 显卡会默认选择 CPU，生成较慢。更换设备时会准备其对应的引擎，模型与音色共用。引擎来自 PyPI 和 PyTorch 官方源，支持断点续传和 SHA-256 校验。模型可选魔搭或 Hugging Face。建议为用户数据预留 20 GB 以上，成片另计。

### 无法打开时

- 两个系统都请先核对下载来源和同名 SHA-256 校验文件，完整解压后再打开。不要关闭安全防护。
- Windows 程序未做数字签名，系统可能提示发布者未知。启动异常日志位于 `%LOCALAPPDATA%\VoiceDubStudio\startup.log`。精简版、N 版系统可能缺少媒体组件。中文界面及烧录字幕需中文字体。
- Ubuntu 请在本机主目录运行，避免使用禁止执行的 U 盘或共享盘。使用系统归档管理器重新解压可恢复压缩包内的执行权限。包内含中文字体，不依赖 FUSE。启动异常日志位于 `~/.local/state/VoiceDubStudio/startup.log`。
- 支持常规 x86-64 桌面系统。无图形界面的服务器及 ARM 设备不在本版本适用范围内。

## 从手机录音制作音色

1. 将手机录音复制到电脑。打开「音色库」→「添加音色」，拖入一个本地文件，或点击「导入手机录音」。支持 M4A、WAV、MP3、AAC、FLAC、OGG、Opus、AMR、3GP 和 CAF，具体编码需 FFmpeg 支持。
2. 软件按音量估计首尾静音，保留句间停顿。超过 30 秒时优先在前 30 秒末段的停顿处结束。建议位置可以修改，轻声、背景噪声和音乐可能影响判断。
3. 在波形上左右拖动框选，拖动两端微调，或输入起点和时长。可选 3～30 秒，建议先试 6～15 秒清晰单人讲话。点击「自动选段」恢复建议范围。
4. 勾选「循环试听」并点击「试听选段」，确认首尾没有切掉字音。核对原文只包含选段中的话，点击「保存并使用」。同名 TXT 只会预填，截取后需自行校对。

整个编辑过程在本机完成，不依赖 ChatGPT、显卡或配音模型。原始文件保持不变。长录音解码会临时占用本机磁盘空间，关闭音色窗口或切换文件时释放。

![音色库编辑示例，使用合成测试波形](docs/voice-editor.png)

## 首次使用

1. 打开「音色库」，选择 6～15 秒清晰的单人录音，填写名称与录音逐字稿。录音旁如有同名 UTF-8 TXT 会预填文字。长录音可以指定起点和长度，截取 3～30 秒。试听后点击「保存并使用」。本地保存的是参考音频副本与对应原文，无需训练。
2. 从「设置」选择模型目录。已有完整权重可直接选取上一级目录或官方命名的模型子目录。首次使用缺失的模型时，应用从魔搭或 Hugging Face 下载。也可以提前下载后切换为「仅使用本地资源」。
3. 将一个视频和一份 SRT 或 VTT 拖到窗口。只拖视频时会查找同目录、同名的字幕，也可以分别选择两个文件。包含一套素材的文件夹支持整体拖入，若有一个参考音频，同时会打开音色保存对话框。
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

时间轴以原片播放起点为零，截止到视频轨末尾。烧录字幕会在可变帧率录屏的静止区间补帧。若画面晚于音轨开始，重编码时用第一帧填充开头，直接复制视频流时保留原有偏移。请选择缓存、试听、音色及引擎安装和下载目录以外的成片目录。

- 字幕须按时间递增、互不重叠且不超过原视频。每句至少 0.1 秒，朗读稿最多 400 字。超限的句子可用「只看需复听」筛选。
- 点击某一行可跳到对应画面。下方的「朗读稿」可修订读音，例如把单位、数字或缩写写成中文。画面使用原字幕，朗读稿单独记忆。
- 同一音色和模型下，朗读稿、时长相同的句子共享首次生成的语音。「重配本句」单独保存当前字幕文件中这一句的新版本，其他句子和已导出的文件保持不变。再次点击「一键合成」更新视频。
- 本次试听或导出所需的分句全部已有缓存时，无需准备推理引擎、模型或显卡。重配或补齐缺失的语句仍需相应资源。
- 对时先处理首尾静音和过长停顿，再用 FFmpeg 调整语速。语速超过 1.2 倍、语音过短等情况会提示复听。自动对时不能验证漏字、读音、音色和语义，请听校后再发布。
- 取消任务后，已完成的分句保留。再次运行可继续生成。更换字幕文件或改动原字幕后，原文件对应的手工读法不会自动迁移。

## 本地数据与网络

Windows 数据目录为 `%LOCALAPPDATA%\VoiceDubStudio`。Ubuntu 默认数据目录为 `~/.local/share/DubbingStudio`，遵循 XDG_DATA_HOME。可在「设置」中打开。默认成片目录为 `~/Videos/配音成片`。

- 音色保存为本机的单声道 WAV 与 JSON。数据未加密，请保护本机账号和备份。删除音色会清除该音色的本地参考副本、缓存与试听文件。原始录音和已导出的成片仍会保留。
- 引擎和模型下载进程接收设备、模型目录、型号和来源等参数，不接收录音、台词和视频。配音时使用本地权重，关闭模型库联网功能和 ONNX Runtime 遥测。Linux 在加载推理库前使用 libseccomp 限制网络并验证。Windows 在推理进程内限制 Python 套接字，无法覆盖原生 DLL 的全部行为。如需严格离线，请预先下载并断网运行。
- 请仅处理本人或已获授权的录音，确认公开传播权限，按照发布平台要求标识合成内容。不要提交音色、项目、模型权重或私人素材到仓库。
- 只从可信来源导入本地媒体和模型。若遇到 CUDA 显存不足，请释放其他任务的显存或切换到 0.6B。

## 验证与维护

[架构与模块分工](ARCHITECTURE.md) · [桌面构建与验证记录](https://github.com/lincaiming/VoiceDubStudio/actions/workflows/portable.yml)

### v1.3.0 验证记录

[查看本版自动化测试和发布记录](https://github.com/lincaiming/VoiceDubStudio/actions/runs/52111881459)

- Ubuntu 22.04.5 x86_64 通过 32 项测试。以普通用户启动只读目录内的程序，用人工生成的参考音和真实 0.6B 模型完成了 CPU 配音、字幕对时和 4 秒 MP4 导出。
- Windows Server 2022 x64 通过 31 项适用测试，跳过 1 项 POSIX 文件权限检查。验证了免安装启动、播放、字幕导出、CPU 引擎下载与加载。
- 两个平台都检查了 5 种配色及跟随系统在中英文下的切换，验证选中行、复听筛选、编辑选区、字幕内容和用户命名保持不变，重启后主题与语言恢复。
- 从公开下载地址取回三个压缩包，通过 SHA-256 校验。忽略平台换行符后，两个完整包和更新包中的 50 个应用文件一致。使用 Ubuntu v1.2.0 原包实测升级与回退，保留测试音色、朗读稿、模型选择、缓存和引擎路径。Windows 两版的运行库和媒体工具文件逐一校验一致。
- 尚未在 Windows 10 实机、RTX 3090 或 1.7B 模型上完整验证配音。自动化测试不评估音色相似度。

## 仅供开发者从 Ubuntu 源码运行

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

## 从源码测试

```bash
QT_QPA_PLATFORM=offscreen .venv/bin/python -m unittest discover -s tests -v
```

自动化测试使用临时目录、合成测试音和纯色短片，无需下载真实模型。覆盖字幕解析、数值朗读、非法时间窗、音色存储、缓存隔离、取消、离线限制、图形界面恢复与三种导出方式。真实音色和 GPU 性能需在相应设备上另行试听验证。

参考文档包括 [Qwen3-TTS](https://github.com/QwenLM/Qwen3-TTS)、[PyTorch 安装版本](https://pytorch.org/get-started/previous-versions/)、[PyQt6](https://pypi.org/project/PyQt6/) 和 [FFmpeg 音视频滤镜](https://ffmpeg.org/ffmpeg-filters.html)。各依赖及模型遵循各自的许可。

## 构建 Ubuntu 22.04 便携包

使用 x86_64 Ubuntu 22.04 构建机，依赖清单及端到端测试见 [双平台构建工作流](.github/workflows/portable.yml)。开发者执行 `python3.12 ubuntu/build.py` 生成 tar.gz 与 SHA-256 校验文件。构建脚本仅打包应用清单中的文件及已核验的第三方运行组件。使用归档内原生启动器的 `--smoke-test` 参数可测试界面和内置工具。用户无需构建。

## 构建 Windows 便携包

开发者使用 Python 3.12 和 Zig 0.13.0，在已加入 Zig 的 PATH 下运行 `python windows/build.py`，可在 Linux 或 Windows 生成 x64 程序和校验文件。构建脚本只复制列出的应用文件并验证每个下载包的 SHA-256。输出目录为 `dist`，再次构建请用 `--output` 指定新的目录。压缩包内 `app` 目录含应用与启动器源码，`licenses` 目录包含第三方说明。桌面运行库清单见 `windows/desktop.lock`，两个推理环境的清单见 `windows/engine.lock`。仅使用 12 Hz Base 语音接口，不安装 Gradio 演示服务。

Windows PowerShell 下从已解压目录检查启动和导出，不需要私人素材。

```powershell
$p = Start-Process .\VoiceDubStudio.exe -ArgumentList "--smoke-test" -Wait -PassThru
$p.ExitCode
.\runtime\python.exe -X utf8 -B -m unittest discover -s .\app\tests -v
```

启动测试成功时退出码为 0。GPU 性能、模型生成效果和真实中文音色需要在目标电脑上进一步试听。
