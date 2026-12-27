#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
umask 077
unset PYTHONHOME PYTHONPATH
export PYTHONNOUSERSITE=1 PIP_DISABLE_PIP_VERSION_CHECK=1 HF_HUB_DISABLE_TELEMETRY=1 DO_NOT_TRACK=1
[ "$(uname -s)" = Linux ] && [ "$(uname -m)" = x86_64 ] || { echo '当前安装脚本适用于 Linux x86_64。'; exit 1; }
if [ "$#" -gt 1 ] || { [ "$#" = 1 ] && [ "$1" != '--cpu' ]; }; then echo '用法：bash install.sh [--cpu]';exit 1;fi
for exe in ffmpeg ffprobe sox; do
  command -v "$exe" >/dev/null || { echo "缺少 $exe，请先安装 README 列出的系统依赖。";exit 1; }
done
ffmpeg -hide_banner -encoders 2>/dev/null | grep -q '\blibx264\b' || { echo '当前 PATH 中的 ffmpeg 缺少 libx264 编码器（例如 Conda 精简版），请使用系统 apt 安装的完整 ffmpeg。';exit 1; }
ffmpeg -hide_banner -filters 2>/dev/null | grep -q '\bass\b' || { echo '当前 PATH 中的 ffmpeg 缺少 ass 字幕滤镜，请使用系统 apt 安装的完整 ffmpeg。';exit 1; }
if [ "$#" = 1 ]; then
  wheel=cpu; version=2.8.0
else
  if ! description="$(LC_ALL=C nvidia-smi 2>/dev/null)"; then
    echo '未检测到可用的 NVIDIA 驱动，请先检查 nvidia-smi。若只使用 CPU，可执行 bash install.sh --cpu。'; exit 1
  fi
  cap="$(printf '%s\n' "$description" | sed -nE 's/.*CUDA Version: *([0-9]+)\.([0-9]+).*/\1 \2/p' | head -1)"
  read -r major minor <<<"$cap"
  if [ -z "$major" ] || [ -z "$minor" ];then echo '无法判断驱动支持的 CUDA 版本。';exit 1;fi
  if ((major*100+minor>=1206)); then wheel=cu126;version=2.8.0
  elif ((major*100+minor>=1108)); then wheel=cu118;version=2.7.1
  else echo '请更新 NVIDIA 驱动，或选择 --cpu。';exit 1;fi
fi
if [ ! -x .venv/bin/python ]; then
  if command -v python3.12 >/dev/null && python3.12 -m venv .venv; then :
  else
    if command -v uv >/dev/null; then UV=uv
    else
      echo '使用隔离的 uv 工具准备 Python 3.12。'
      python3 -m venv .setup
      .setup/bin/python -m pip install uv
      UV=.setup/bin/uv
    fi
    "$UV" venv --python 3.12 --seed .venv
  fi
fi
py=.venv/bin/python
"$py" -c "import sys; assert sys.version_info[:2]==(3,12), '当前 .venv 不是 Python 3.12，请选择新的程序目录。'"
echo "安装 PyTorch $version ($wheel) 和配音依赖。"
"$py" -m pip install -U pip 'setuptools<81' wheel
"$py" -m pip install --index-url "https://download.pytorch.org/whl/$wheel" "torch==$version+$wheel" "torchaudio==$version+$wheel"
"$py" -m pip install -r requirements.txt
"$py" -m pip check
"$py" - "$wheel" <<'PY'
from voicedub.offline import isolate
isolate()
import sys
import onnxruntime
onnxruntime.disable_telemetry_events()
from PyQt6 import QtCore,QtWidgets,QtSvg,QtMultimedia
from qwen_tts import Qwen3TTSModel
import numpy, scipy, torch
if sys.argv[1]!='cpu':
    if not torch.cuda.is_available():
        raise RuntimeError('驱动可见，但 PyTorch 无法使用 CUDA。请核对驱动版本。')
    a=torch.ones((16,16),device='cuda:0')
    assert (a@a)[0,0].item()==16
    print('显卡检查通过',torch.cuda.get_device_name())
print('PyQt',QtCore.PYQT_VERSION_STR,'PyTorch',torch.__version__)
PY
printf '%s\n' "$wheel" >.venv/.ready
"$py" - <<'PY'
from pathlib import Path
import os
root=Path(__file__).resolve().parent
launcher=Path(os.getenv('XDG_DATA_HOME',str(Path.home()/'.local/share')))/'applications'/'VoiceDubStudio.desktop'
launcher.parent.mkdir(parents=True,exist_ok=True)
def quote(arg):
    arg=str(arg).replace('%','%%')
    for c in ('\\','"','$','\x60'):arg=arg.replace(c,'\\'+c)
    return '"'+arg+'"'
entry='[Desktop Entry]\nName=VoiceDubStudio\nComment=本地视频配音\nType=Application\nCategories=AudioVideo;AudioVideoEditing;\nTerminal=false\n'
entry+='Exec=/usr/bin/bash '+quote(root/'run.sh')+' %F\nIcon='+str(root/'icon.svg')+'\n'
launcher.write_text(entry,encoding='utf-8')
launcher.chmod(0o700)
print('安装完成。可在应用菜单搜索 VoiceDubStudio，或执行 bash run.sh。')
PY
