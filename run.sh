#!/usr/bin/env bash
set -euo pipefail
root="$(cd -- "$(dirname -- "$0")" && pwd)"
umask 077
export PYTHONNOUSERSITE=1 PYTHONUTF8=1 HF_HUB_DISABLE_TELEMETRY=1 GRADIO_ANALYTICS_ENABLED=False DO_NOT_TRACK=1
unset PYTHONPATH PYTHONHOME QT_PLUGIN_PATH QT_QPA_PLATFORM_PLUGIN_PATH
if [ ! -f "$root/.venv/.ready" ]; then
  echo '请先在软件目录运行 bash install.sh 安装依赖。';exit 1
fi
exec "$root/.venv/bin/python" "$root/studio.py" "$@"
