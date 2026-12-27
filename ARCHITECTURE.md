# VoiceDubStudio 开发导览

界面负责收集输入、展示结果和管理播放。点击合成时，主窗口先固定本次任务的输入，再让独立进程处理音频与视频。主窗口无需加载 PyTorch 或模型。

## 修改功能时从哪里入手

| 需求 | 代码位置 | 需要保持的约定 |
| --- | --- | --- |
| 更换界面布局或播放器 | `voicedub/ui/layout.py`、`player.py`、`widgets.py` | 主窗口 `window.py` 连接交互与项目状态，时间轴在 `timeline.py` |
| 添加主题 | `voicedub/ui/theme.py`、`style.qss` | 为主题指定稳定 ID 和语义颜色。图标、原生控件、自绘区域均从同一调色板取色 |
| 修改中英文文案 | `voicedub/i18n.py`、`english.py` | 界面用 `tr()`，进度与表格状态用固定代码。文件名、音色名、字幕与朗读稿保持原样 |
| 调整字幕与读法 | `voicedub/subtitles.py`、`project.py` | `Cue.text` 为原字幕，`Cue.spoken` 为朗读稿。所有起止时间以毫秒计 |
| 修改音色与缓存 | `voicedub/library.py`、`paths.py` | 音色签名、模型大小、时长和朗读稿共同决定分句缓存。主题和语言不参与计算 |
| 增加模型、调整引擎 | `voicedub/models.py`、`engine.py`、`resources.py` | 只规划缺失的资源。模型检查和引擎安装互相独立 |
| 调整推理或分句 | `voicedub/qwen.py`、`pipeline.py` | `generate(cues)` 按输入顺序返回每句的波形与采样率。测试可传入合成测试音 |
| 调整对时、混音、封装 | `voicedub/audio.py`、`media.py` | 按时间窗对齐，保留原字幕，导出时保留已有成片和同名报告 |

## 从一次点击到成片

1. `studio.py` 启动 Qt。主窗口调用 `Project.job()` 校验时间轴并生成快照。
2. `resources.plan()` 根据设备和本地文件决定是否先准备引擎、模型。离线模式缺资源时直接提示。用户确认下载后，`ui/runner.py` 按顺序启动各个 `worker.py` 子进程。
3. 下载时只传必要的设备、目录、型号和来源。进入配音阶段时才创建任务文件，子进程先执行 `offline.isolate()`，再读取任务。工作进程向标准输出写带有 `@@VDS` 标记的 JSON 事件。
4. `pipeline.work()` 选择单句、片头或整片范围，复用已有音频，按需加载模型，再依次对齐、混音、输出。取消或失败后清理本次临时文件，已完成的分句可继续使用。

## 更新与回退

- 用户数据在独立目录。兼容升级必须保留设置键、音色格式、朗读稿索引与引擎路径的计算规则。如果更换生成算法使旧缓存失效，应更新缓存版本并补充测试。
- `voicedub/__init__.py` 的版本号用于主界面和压缩包命名。新增应用文件时更新 `bundle_common.py` 的明确清单，运行 `python bundle_common.py` 生成只包含 `app/` 的更新包。不要将开发目录整体压缩。
- 当启动器、Python、Qt、FFmpeg、原生库或字体的要求变化时，重新验证旧桌面运行环境。仅向完成兼容验证的版本提供独立更新包。更改 Windows 启动器时同步检查资源版本及 manifest。
- 包内 `desktop.lock` 和 `engine.lock` 分别记录平台组件及推理引擎依赖。索引由引擎依赖计算，新引擎与旧引擎可以共存。
- 提交前执行 README 中的测试。发布工作流对两个系统分别启动解压后的桌面程序，在 Ubuntu 额外比对更新包内容，并用人工生成的测试音执行 0.6B 推理。
