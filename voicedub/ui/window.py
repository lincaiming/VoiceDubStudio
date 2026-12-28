"""Main window controller coordinating a project, its views and one task runner."""

from pathlib import Path

from PyQt6.QtCore import QTimer, QUrl
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import QApplication, QDialog, QFileDialog, QMainWindow

from .. import engine
from ..i18n import LANGUAGES, set_language, tr
from ..library import cache_file, existing, voicefile, voices
from ..media import probe, run
from ..models import model_path, ready
from ..paths import BUNDLED, ROOT, SETTINGS, WINDOWS, load_settings, output_folder, write_json
from ..project import Project, open_files
from ..resources import download_prompt, plan
from ..subtitles import speech_error
from .dialogs import Settings, VoiceDialog, choose_episode, msg
from .layout import MODES, build_layout
from .player import Listen
from .runner import TaskRunner
from .theme import THEMES, apply_theme, color
from .widgets import icon, refresh_widgets


def device_label():
    try:
        gpu = (
            run(["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"], timeout=4)
            .decode()
            .splitlines()[0]
        )
        return gpu.replace("NVIDIA GeForce ", "")
    except Exception:
        return None


class Window(QMainWindow, Listen):
    def __init__(self, restore=True):
        super().__init__()
        self.opt = load_settings()
        if self.opt["theme"] not in THEMES:
            self.opt["theme"] = "dark"
        if self.opt["language"] not in LANGUAGES:
            self.opt["language"] = "zh"
        set_language(self.opt["language"])
        self.setAcceptDrops(True)
        self.setMinimumSize(1020, 680)
        self.init_audio()
        if (
            not SETTINGS.exists()
            and (ROOT / ".venv" / ".ready").is_file()
            and (ROOT / ".venv" / ".ready").read_text().strip() == "cpu"
        ):
            self.opt["device"] = "cpu"
        self.gpu = device_label()
        if (BUNDLED or WINDOWS) and not self.gpu:
            self.opt["device"] = "cpu"
        self.project = Project()
        self.edit_timer = QTimer(self)
        self.edit_timer.setSingleShot(True)
        self.edit_timer.timeout.connect(self.flush_edits)
        self.ports = {}
        self.last = "original"
        self.runner = TaskRunner(self)
        self.runner.progress.connect(self.status)
        self.runner.completed.connect(self.completed)
        self.runner.failed.connect(self.failed)
        self.runner.cancelled.connect(self.cancelled)
        build_layout(self)
        self.runner.cue.connect(self.timeline.cue_status)
        self.runner.finishing.connect(self.update_controls)
        QApplication.styleHints().colorSchemeChanged.connect(self.system_changed)
        self.fill_voices(self.opt["voice"])
        self.refresh_appearance()
        self.timeline.populate([])
        self.restore(restore)
        self.resize(
            min(1340, self.screen().availableGeometry().width() - 48),
            min(858, self.screen().availableGeometry().height() - (44 if WINDOWS else 48)),
        )

    @property
    def busy(self):
        return self.runner.busy

    def appearance_changed(self):
        self.opt.update(theme=self.theme.currentData(), language=self.language.currentData())
        set_language(self.opt["language"])
        self.refresh_appearance()
        self.save()

    def system_changed(self, scheme):
        if self.opt["theme"] == "system":
            self.refresh_appearance()

    def refresh_appearance(self):
        apply_theme(self.opt["theme"])
        self.setWindowTitle("VoiceDubStudio   ·   " + tr("本地视频配音"))
        self.setWindowIcon(icon("wave", "accent", 52))
        refresh_widgets(self)
        for combo, tip in ((self.theme, "颜色主题"), (self.language, "界面语言")):
            combo.setToolTip(tr(tip))
            combo.setAccessibleName(tr(tip))
        for combo, options in ((self.theme, THEMES), (self.captions, MODES)):
            for i in range(combo.count()):
                combo.setItemText(i, tr(options[combo.itemData(i)]))
        if not self.profile:
            self.voicelist.setItemText(0, tr("请添加音色"))
        self.timeline.refresh()
        self.file_labels()
        self.result.setText(self.result_title())
        self.refresh_model()
        self.view.video.update()
        self.idle_text()

    def file_labels(self):
        p = self.project
        self.vname.setText(p.video.name if p.video else tr("选择无声视频"))
        self.sname.setText(p.subtitle.name if p.subtitle else tr("选择带时间轴的字幕"))

    def result_title(self):
        if not self.ports:
            return tr("试听 / 成片")
        return tr("试听" if "preview" in self.ports else "成片")

    def restore(self, load_previous=True):
        paths = [Path(self.opt[k]) for k in ("video", "subs") if load_previous and self.opt[k]]
        # An incomplete saved pair must not become a deliberately selected subtitle-only project.
        error = ""
        for path in paths:
            try:
                if not path.is_file():
                    error = tr("上次的素材缺失，请重新导入。找不到 {name}", name=path.name)
                    break
            except OSError as exc:
                error = tr("上次的素材不可访问，请重新导入。{error}", error=exc)
                break
        if paths and not error:
            self.import_paths(paths, True)
        self.update_controls()
        self.idle_text()
        if error:
            self.status(error)

    def save(self):
        if self.project.video or self.project.subtitle:
            self.opt.update(video=str(self.project.video or ""), subs=str(self.project.subtitle or ""))
        try:
            write_json(SETTINGS, self.opt)
        except OSError as exc:
            msg(self, tr("设置未保存，请检查磁盘空间和写入权限。\n{error}", error=exc))

    def refresh_model(self):
        device = self.opt["device"]
        self.deviceText.setText("CPU" if device == "cpu" else self.gpu or tr("未检测到 NVIDIA 显卡"))
        try:
            model = ready(model_path(self.opt["models"], self.opt["size"]))
            runtime = not BUNDLED or engine.installed(device, self.opt["engines"])
            ok = model and runtime
        except (OSError, RuntimeError, ValueError):
            ok = False
        title = (
            "资源已就绪" if ok else "缺少本地资源" if self.opt["source"] == "offline" else "首次使用按需下载"
        )
        self.available.setText(tr(title))
        self.available.setStyleSheet("color:" + color("accent" if ok else "muted"))

    def invalidate(self):
        self.ports = {}
        if self.project.video and self.last != "original":
            self.display("original")
        self.result.setChecked(False)
        self.result.setEnabled(False)
        self.result.setText(self.result_title())

    def change_size(self, size):
        if self.opt["size"] == size:
            return
        self.opt["size"] = size
        self.refresh_model()
        self.reset_states()
        self.save()

    def mode_changed(self):
        self.opt["mode"] = self.captions.currentData()
        self.invalidate()
        self.save()
        self.idle_text()

    def fill_voices(self, ident):
        self.voicelist.blockSignals(True)
        self.voicelist.clear()
        self.profile = voices()
        for v in self.profile:
            self.voicelist.addItem(v["name"], v["id"])
        if not self.profile:
            self.voicelist.addItem(tr("请添加音色"), "")
        self.voicelist.setCurrentIndex(max(0, self.voicelist.findData(ident)))
        self.opt["voice"] = self.voicelist.currentData()
        self.voicelist.blockSignals(False)

    def voice_changed(self):
        self.opt["voice"] = self.voicelist.currentData()
        self.save()
        self.reset_states()

    def voices_dialog(self, add=False, reference=None):
        if self.busy:
            return
        self.view.media.pause()
        self.player.stop()
        self.player.setSource(QUrl())
        d = VoiceDialog(self, self.opt["voice"])
        if add:
            d.new()
        if reference:
            d.use_file(reference)
        ok = d.exec() == QDialog.DialogCode.Accepted
        old = self.opt["voice"]
        self.fill_voices(d.current if ok else old)
        if old != self.opt["voice"]:
            self.save()
            self.reset_states()
        return ok

    def sample(self):
        v = self.voicelist.currentIndex()
        if not self.profile:
            return
        self.view.media.pause()
        if self.player.isPlaying():
            self.player.stop()
        else:
            self.listen(voicefile(self.profile[v]))

    def preferences(self):
        self.player.stop()
        self.player.setSource(QUrl())
        d = Settings(self, self.opt)
        accepted = d.exec() == QDialog.DialogCode.Accepted
        changed = accepted and any(d.opt[k] != self.opt[k] for k in ("models", "device", "engines"))
        if accepted:
            self.opt = d.opt
            if self.opt["device"] == "cuda" and not self.gpu:
                self.gpu = device_label()
            self.save()
            self.refresh_model()
        if changed or d.cleared:
            self.reset_states()
        if accepted and d.download:
            self.prepare("download")

    def pick_folder(self):
        d = QFileDialog.getExistingDirectory(self, tr("选择成片目录"), self.opt["folder"])
        if d:
            try:
                output_folder(d)
            except (ValueError, OSError, RuntimeError) as exc:
                return msg(self, exc)
            self.opt["folder"] = d
            self.fname.setText(d)
            self.save()

    def open_folder(self):
        try:
            folder = Path(self.opt["folder"])
            folder.mkdir(parents=True, exist_ok=True)
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))
        except OSError as e:
            msg(self, e)

    def choose_both(self):
        if self.busy:
            return
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            tr("选择视频和字幕"),
            "",
            tr("视频和字幕 (*.mp4 *.mov *.mkv *.m4v *.webm *.avi *.srt *.vtt);;所有文件 (*)"),
        )
        if paths:
            self.import_paths(list(map(Path, paths)))

    def choose_video(self):
        p, _ = QFileDialog.getOpenFileName(
            self, tr("选择视频"), "", tr("视频 (*.mp4 *.mov *.mkv *.webm *.m4v *.avi);;所有文件 (*)")
        )
        if p:
            self.import_paths([Path(p)])

    def choose_sub(self):
        p, _ = QFileDialog.getOpenFileName(self, tr("选择字幕"), "", tr("字幕 (*.srt *.vtt);;所有文件 (*)"))
        if p:
            self.import_paths([Path(p)])

    def dragEnterEvent(self, e):
        if not self.busy and e.mimeData().hasUrls() and all(u.isLocalFile() for u in e.mimeData().urls()):
            e.acceptProposedAction()

    def dropEvent(self, e):
        if not self.busy:
            self.import_paths([Path(u.toLocalFile()) for u in e.mimeData().urls()])
            e.acceptProposedAction()

    def import_paths(self, paths, restoring=False):
        if self.busy:
            return
        try:
            self.edit_timer.stop()
            self.project.flush_edits()
            project, reference = open_files(
                paths, self.project, restoring, lambda v, s: choose_episode(self, v, s)
            )
            if project is not self.project:
                self.project = project
                self.player.stop()
                self.ports.clear()
                self.display("original")
                self.file_labels()
                self.timeline.populate(project.rows)
                self.reset_states()
                self.save()
            if reference:
                self.voices_dialog(True, reference)
        except Exception as e:
            msg(self, e, "无法导入")

    def display(self, kind, play=False):
        if kind not in self.ports:
            kind = "original"
        self.last = kind
        if kind == "original":
            self.view.set_source(self.project.video, self.project.info["ms"] if self.project.info else 0)
        else:
            p, ms, offset = self.ports[kind]
            self.view.set_source(p, ms, offset)
            self.result.setText(self.result_title())
            self.result.setEnabled(True)
        self.original.setChecked(kind == "original")
        self.result.setChecked(kind != "original")
        if play:
            self.view.media.play()

    def switch_result(self):
        if self.ports:
            self.display(next(reversed(self.ports)))

    def reset_states(self):
        self.invalidate()
        self.timeline.filter.setChecked(False)
        for i in range(len(self.project.rows)):
            self.refresh_cue(i)
        self.update_controls()
        self.idle_text()

    def refresh_cue(self, i):
        c = self.project.rows[i]
        v = next((v for v in self.profile if v["id"] == self.opt["voice"]), None)
        if speech_error(c, i + 1):
            status = "invalid"
        elif self.project.info and c.end > self.project.info["ms"]:
            status = "outside"
        elif v and existing(cache_file(v, self.opt, c, self.project.script_id, i)):
            status = "cached"
        elif str(i) in self.project.changes:
            status = "updated"
        else:
            status = "new"
        self.timeline.cue_status(i, status)

    def seek_to(self, i, *args):
        if not self.project.video:
            return
        self.view.media.pause()
        if (
            self.last == "preview"
            and not self.view.offset <= self.project.rows[i].start < self.view.offset + self.view.length
        ):
            self.display("original")
        self.view.seek(self.project.rows[i].start)

    def flush_edits(self):
        try:
            self.project.flush_edits()
        except OSError as e:
            self.status(str(e))

    def edit(self, index, text):
        try:
            self.project.edit(index, text, defer=self.edit_timer.isActive())
            self.edit_timer.start(300)
        except OSError as e:
            self.status(str(e))
        else:
            self.idle_text()
        self.invalidate()
        self.refresh_cue(index)

    def update_controls(self):
        for w in self.locked:
            w.setEnabled(not self.busy)
        self.timeline.begin.setEnabled(not self.busy)
        self.preview.setEnabled(not self.busy and bool(self.project.rows and self.project.video))
        self.full.setEnabled(self.preview.isEnabled())
        self.timeline.controls(self.busy)
        self.listenBtn.setEnabled(bool(self.profile) and not self.busy)
        self.abortBtn.setVisible(self.busy)
        self.abortBtn.setEnabled(self.runner.cancellable)
        self.full.setVisible(not self.busy)

    def status(self, text, pct=None):
        self.state.setText(text)
        if pct is not None:
            self.pbar.setRange(0, 0 if pct < 0 else 100)
            self.pbar.setValue(max(0, pct))

    def idle_text(self):
        if self.busy:
            return
        p = self.project
        self.timeline.begin.setText(tr("导入字幕" if p.video else "选择视频和字幕"))
        if not p.video and p.rows:
            self.status(tr("字幕已就绪，请选择本集视频"), 0)
        elif p.video and not p.rows:
            self.status(tr("视频已就绪，请导入字幕"), 0)
        elif not p.video:
            self.status(tr("导入视频和字幕开始配音"), 0)
        elif not self.profile:
            self.status(tr("请先在音色库保存一段参考录音"), 0)
        else:
            info = self.project.info
            extra = tr("  ·  导出会替换原音轨") if info["audio"] else ""
            self.status(
                f"{info['w']} × {info['h']}   ·   {info['fps']:g} fps   ·   "
                + tr("{n} 句", n=len(self.project.rows))
                + extra,
                0,
            )

    def ensure_device(self):
        if self.opt["device"] != "cuda":
            return True
        if not self.gpu:
            self.gpu = device_label()
            if self.gpu:
                self.refresh_model()
        if not self.gpu:
            msg(self, tr("没有检测到 NVIDIA 驱动。请检查 nvidia-smi，或在设置中切换到 CPU。"))
            return False
        return True

    def start(self, action):
        if self.busy:
            return
        if not self.project.video or not self.project.rows:
            return msg(self, tr("请先导入视频和字幕。"))
        if action in ("line", "redo") and self.timeline.current < 0:
            return
        if not self.opt["voice"] and not self.voices_dialog():
            return
        try:
            job = self.project.job(action, self.opt, self.timeline.current)
        except ValueError as e:
            return msg(self, e, "请核对字幕时间")
        self.view.media.pause()
        self.player.stop()
        self.player.setSource(QUrl())
        if action == "preview" and self.last == "preview":
            self.display("original")
        if action not in ("line", "redo"):
            self.timeline.filter.setChecked(False)
        self.prepare(action, job)

    def prepare(self, action, job=None):
        try:
            if job and action == "full":
                output_folder(job["options"]["folder"])
            cached = False
            if job and self.profile:
                voice = self.profile[self.voicelist.currentIndex()]
                cached = self.project.cached(action, job["options"], job["index"], voice)
            if not cached and not self.ensure_device():
                return
            stages = plan(self.opt, action, cached=cached)
            prompt, enough = download_prompt(self.opt, stages)
        except (OSError, RuntimeError, ValueError) as exc:
            return msg(self, exc)
        if not stages:
            return self.status(tr("资源已就绪"), 100)
        if prompt:
            confirmed = msg(self, prompt, "准备资源", enough, directories=True)
            if not enough or not confirmed:
                return
        self.runner.start(stages, self.opt, job)
        self.update_controls()

    def cancel(self):
        if self.runner.cancellable:
            self.runner.cancel()
            self.status(tr("正在取消…"), -1)

    def cancelled(self):
        self.refresh_model()
        self.reset_states()
        self.status(tr("任务已取消"), 0)

    def failed(self, text):
        self.refresh_model()
        self.reset_states()
        self.status(tr("任务失败"), 0)
        msg(self, text, "任务失败")

    def completed(self, reply):
        self.update_controls()
        self.refresh_model()
        act = reply["action"]
        if act in ("setup", "download"):
            return self.status(tr("资源已就绪"), 100)
        path = Path(reply["path"])
        count = reply["warnings"]
        if act in ("line", "redo"):
            if act == "redo":
                self.invalidate()
            self.view.media.pause()
            self.listen(path)
            self.status(
                tr("第 {n} 句  ·  正在试听", n=reply.get("index", self.timeline.current) + 1)
                + (tr("  ·  建议复听") if count else ""),
                100,
            )
            return
        try:
            duration = probe(path)["ms"]
        except Exception as exc:
            self.failed(str(exc))
            return
        self.ports = {act: (path, duration, reply["start"])}
        self.display(act, act == "preview")
        alert = tr("  ·  {n} 句需复听", n=count) if count else ""
        self.status(tr("{tag}已生成  ·  {n} 句", tag=self.result_title(), n=reply["count"]) + alert, 100)
        self.state.setToolTip(str(path))

    def closeEvent(self, e):
        if self.busy:
            if self.runner.cancellable and msg(
                self, tr("已有任务正在进行，是否先取消？完成取消后可关闭窗口。"), "关闭", True
            ):
                self.cancel()
            e.ignore()
            return
        try:
            self.project.flush_edits()
        except OSError as exc:
            if not msg(self, tr("朗读稿未保存，仍要关闭吗？\n{error}", error=exc), "关闭", True):
                e.ignore()
                return
        self.edit_timer.stop()
        self.save()
        self.player.stop()
        self.player.setSource(QUrl())
        self.view.media.stop()
        self.view.media.setSource(QUrl())
        e.accept()
