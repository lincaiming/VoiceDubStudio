"""One cancellable worker at a time. Persist private inputs only for the offline step."""

import json
import tempfile
import uuid

from PyQt6.QtCore import QObject, QProcess, QProcessEnvironment, QTimer, pyqtSignal

from ..i18n import language, tr
from ..paths import HOME, ROOT, WINDOWS, worker_exe, write_json
from ..project import Job, render_folder


class TaskRunner(QObject):
    progress = pyqtSignal(str, int)
    cue = pyqtSignal(int, str, object)
    finishing = pyqtSignal()
    checked = pyqtSignal(dict, tuple, object)
    completed = pyqtSignal(dict)
    failed = pyqtSignal(str)
    cancelled = pyqtSignal()

    def __init__(self, parent):
        super().__init__(parent)
        self.process = None
        self.stopping = False
        self.jobfile = None
        self.workspace = None

    @property
    def busy(self):
        return self.process is not None

    @property
    def cancellable(self):
        return self.busy and not self.stopping and not (self.reply and self.step == len(self.stages))

    def start(self, stages, options, job: Job | None = None):
        if self.busy or not stages:
            raise RuntimeError(tr("任务状态异常。"))
        self.options = options.copy()
        self.stages = tuple(stages)
        self.step = 0
        self.job = job
        self.stopping = False
        self._launch()

    def _launch(self):
        self.buffer = b""
        self.errors = b""
        self.reply = None
        self.error = ""
        self.action = action = self.stages[self.step]
        self.step += 1
        self.jobfile = None
        params = self.options
        args = ["-X", "utf8", "-B", "-u", str(ROOT / "worker.py")]
        if action == "preflight":
            self.progress.emit(tr("正在检查下载文件和磁盘空间…"), -1)
            args += [action, params["device"], params["models"], params["size"]]
            args += [s for s in self.stages if s in ("setup", "download")]
        elif action == "setup":
            self.progress.emit(tr("正在准备配音引擎…"), -1)
            args += ["setup", params["device"]]
        elif action == "download":
            self.progress.emit(tr("正在准备模型…"), -1)
            args += ["download", params["models"], params["size"], params["source"], params["device"]]
        else:
            self.progress.emit(tr("正在准备本地合成…"), -1)
            self.jobfile = HOME / "jobs" / (uuid.uuid4().hex + ".json")
            try:
                if self.job:
                    # The parent survives a forced kill and only cleans the directory it created.
                    self.workspace = tempfile.TemporaryDirectory(prefix=".vds-", dir=render_folder(self.job))
                    self.job = self.job | {"workspace": self.workspace.name}
                write_json(self.jobfile, self.job)
            except (OSError, ValueError, RuntimeError) as exc:
                self._cleanup_workspace()
                self.jobfile = None
                self.job = None
                self.failed.emit(str(exc))
                return
            args += ["run", str(self.jobfile)]
        proc = QProcess(self)
        self.process = proc
        env = QProcessEnvironment.systemEnvironment()
        env.insert("VDS_LANGUAGE", language())
        env.insert("VDS_ENGINES", params["engines"])
        proc.setProcessEnvironment(env)
        proc.setWorkingDirectory(str(ROOT))
        proc.readyReadStandardOutput.connect(self._read)
        proc.readyReadStandardError.connect(self._stderr)
        proc.errorOccurred.connect(self._error)
        proc.finished.connect(self._finish)
        proc.start(worker_exe(), args)

    def _stderr(self):
        self.errors = (self.errors + bytes(self.process.readAllStandardError()))[-3000:]

    def _read(self):
        self.buffer += bytes(self.process.readAllStandardOutput())
        while b"\n" in self.buffer:
            raw, self.buffer = self.buffer.split(b"\n", 1)
            _, prefix, line = raw.partition(b"@@VDS ")
            if not prefix:
                continue
            try:
                ev = json.loads(line)
                op = ev["event"]
                if op == "status" and not self.stopping:
                    prefix = f"{self.step}/{len(self.stages)}  ·  " if len(self.stages) > 1 else ""
                    self.progress.emit(prefix + ev["text"], ev["pct"])
                elif op == "cue":
                    self.cue.emit(ev["index"], ev["state"], ev.get("speed"))
                elif op == "error":
                    self.error = ev["text"]
                elif op == "done" and ev["action"] == self.action:
                    self.reply = ev
                    if self.step == len(self.stages):
                        # A late cancellation cannot undo an already published result.
                        self.stopping = False
                        self.finishing.emit()
            except (ValueError, KeyError, TypeError):
                continue

    def _error(self, code):
        if code == QProcess.ProcessError.FailedToStart:
            self.error = tr("无法启动工作进程，请检查程序文件是否完整。")
            self._finish(1)

    def cancel(self):
        if not self.cancellable:
            return
        self.stopping = True
        proc = self.process
        if self.jobfile:
            try:
                self.jobfile.with_suffix(".cancel").touch()
            except OSError:
                proc.terminate()
        else:
            proc.kill() if WINDOWS else proc.terminate()
        QTimer.singleShot(8000, lambda: proc.kill() if self.process is proc and self.stopping else None)

    def _cleanup_workspace(self):
        if self.workspace:
            try:
                self.workspace.cleanup()
            except OSError as exc:
                self.error = str(exc)
            self.workspace = None

    def _finish(self, rc, *args):
        if not self.process:
            return
        self._read()
        self._stderr()
        self.process.deleteLater()
        self.process = None
        self._cleanup_workspace()
        if self.jobfile:
            for file in (self.jobfile, self.jobfile.with_suffix(".cancel")):
                try:
                    file.unlink(missing_ok=True)
                except OSError as exc:
                    self.error = str(exc)
            self.jobfile = None
        if self.stopping and not self.error:
            self.cancelled.emit()
        elif rc or self.error or not self.reply:
            self.failed.emit(
                self.error or self.errors.decode("utf-8", "replace")[-650:] or tr("工作进程提前退出。")
            )
        elif self.action == "preflight":
            # The confirmation dialog may immediately start a different job.
            job, self.job = self.job, None
            self.checked.emit(self.reply, self.stages[1:], job)
            return
        elif self.step < len(self.stages):
            self._launch()
            return
        else:
            self.completed.emit(self.reply)
        self.job = None
