"""CLI boundary. Resource operations have no access to the render request."""

import json
import os
import sys
import traceback
from pathlib import Path

from voicedub import engine
from voicedub.i18n import tr
from voicedub.paths import BUNDLED, init, read_json


def emit(event, **data):
    print("@@VDS " + json.dumps(dict(event=event, **data), ensure_ascii=False), flush=True)


def status(text, pct=-1):
    emit("status", text=text, pct=pct)


def main(argv):
    os.umask(0o077)
    os.environ.update(HF_HUB_DISABLE_TELEMETRY="1", GRADIO_ANALYTICS_ENABLED="False", DO_NOT_TRACK="1")
    action, *args = argv
    if action == "preflight":
        from voicedub.resources import download_prompt

        device, models, size, *stages = args
        options = dict(device=device, engines=os.environ["VDS_ENGINES"], models=models, size=size)
        prompt, enough = download_prompt(options, stages)
        emit("done", action=action, prompt=prompt, enough=enough)
        return
    if action == "setup" and BUNDLED:
        emit("done", action=action, path=str(engine.prepare(args[0], status)))
        return
    if action == "download":
        from voicedub.models import ensure_model

        models, size, source, device = args
        if BUNDLED:
            engine.activate(device)
        emit("done", action=action, path=str(ensure_model(models, size, source, status)))
        return
    if action != "run" or len(args) != 1:
        raise ValueError(tr("未知任务。"))
    from voicedub.offline import isolate

    isolate()
    init()
    path = Path(args[0])
    job = read_json(path)
    if not job:
        raise ValueError(tr("缺少任务文件，请重新启动配音。"))
    from voicedub.pipeline import Stopped, work

    def abort():
        if path.with_suffix(".cancel").exists():
            raise Stopped()

    try:
        abort()
        emit("done", **work(job, abort, emit=emit))
    except Stopped:
        emit("stopped")


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except Exception as exc:
        traceback.print_exc()
        emit("error", text=str(exc) or type(exc).__name__)
        sys.exit(1)
