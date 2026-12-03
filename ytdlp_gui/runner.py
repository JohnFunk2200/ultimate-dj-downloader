"""Runs command-line tools without blocking the window, and runs Python work on background threads."""

import queue
import re
import traceback
from concurrent.futures import ThreadPoolExecutor

from PySide6.QtCore import QObject, QProcess, QProcessEnvironment, QTimer, Signal

try:
    import psutil
except ImportError:  # pragma: no cover
    psutil = None

from . import tools

_LINE_SPLIT = re.compile(r"\r\n|\n|\r")


class Job(QObject):
    """One running tool. on_line(line, 'out'|'err', state) per output line, on_exit(code, state) at the end."""

    def __init__(self, runner, exe, args, on_line, on_exit, state):
        super().__init__(runner)
        self.runner = runner
        self.on_line, self.on_exit, self.state = on_line, on_exit, state
        self.buf = {"out": "", "err": ""}
        self.done = False
        p = self.proc = QProcess(self)
        env = QProcessEnvironment()
        for k, v in tools.tool_env().items():
            env.insert(k, v)
        p.setProcessEnvironment(env)
        p.setProgram(str(exe))
        p.setArguments([str(a) for a in args])
        p.readyReadStandardOutput.connect(lambda: self._read("out"))
        p.readyReadStandardError.connect(lambda: self._read("err"))
        p.finished.connect(self._finished)
        p.errorOccurred.connect(self._error)
        p.started.connect(self._lower_priority)
        p.start()

    def _lower_priority(self):
        """Helpers (yt-dlp -> ffmpeg / deno) run a notch below normal so the computer stays responsive.
        On Windows the programs they start inherit this automatically."""
        if not psutil:
            return
        try:
            proc = psutil.Process(self.proc.processId())
            proc.nice(psutil.BELOW_NORMAL_PRIORITY_CLASS if hasattr(psutil, "BELOW_NORMAL_PRIORITY_CLASS") else 5)
        except (psutil.Error, OSError, ValueError):
            pass

    def _read(self, which, final=False):
        data = self.proc.readAllStandardOutput() if which == "out" else self.proc.readAllStandardError()
        text = self.buf[which] + bytes(data).decode("utf-8", errors="replace")
        parts = _LINE_SPLIT.split(text)
        self.buf[which] = "" if final else parts.pop()
        for line in parts:
            if final and not line:
                continue
            try:
                self.on_line(line, which, self.state)
            except Exception:
                traceback.print_exc()

    def _finished(self, code, status):
        if self.done:
            return
        self._read("out", True)
        self._read("err", True)
        self._end(code if status == QProcess.NormalExit else -1)

    def _error(self, err):
        if err == QProcess.FailedToStart and not self.done:
            try:
                self.on_line(f"ERROR: could not start {self.proc.program()}: {self.proc.errorString()}", "err", self.state)
            except Exception:
                traceback.print_exc()
            self._end(-1)

    def _end(self, code):
        self.done = True
        if self in self.runner.jobs:
            self.runner.jobs.remove(self)
        try:
            self.on_exit(code, self.state)
        except Exception:
            traceback.print_exc()
        self.deleteLater()

    def stop(self):
        """Kill the tool and anything it started (yt-dlp -> ffmpeg)."""
        if self.done or self.proc.state() == QProcess.NotRunning:
            return
        pid = self.proc.processId()
        if psutil and pid:
            try:
                parent = psutil.Process(pid)
                for ch in parent.children(recursive=True):
                    try:
                        ch.kill()
                    except psutil.Error:
                        pass
            except psutil.Error:
                pass
        self.proc.kill()


class Runner(QObject):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.jobs = []

    def start(self, exe, args, on_line, on_exit, state=None) -> Job:
        j = Job(self, exe, args, on_line, on_exit, state)
        if not j.done:
            self.jobs.append(j)
        return j

    def stop_all(self):
        for j in list(self.jobs):
            j.stop()


# ---------------------------------------------------------------- background Python work
# Worker threads never touch Qt: they only put callbacks in a plain queue, and a timer on the UI thread
# runs them. (Qt objects created for, or deleted from, worker threads caused rare hard crashes when
# Python's garbage collector freed them at the wrong moment.)
_calls = queue.SimpleQueue()
_pump = None
_workers = None


def _run_calls():
    for _ in range(200):                 # bounded, so a flood of progress updates can't freeze the window
        try:
            fn, args = _calls.get_nowait()
        except queue.Empty:
            return
        try:
            fn(*args)
        except Exception:  # noqa: BLE001 - one bad callback must not stop the others
            traceback.print_exc()


def _ensure_pump():
    """Called on the UI thread (first in_thread call / app start)."""
    global _pump, _workers
    if _pump is None:
        _pump = QTimer()
        _pump.setInterval(15)
        _pump.timeout.connect(_run_calls)
        _pump.start()
        _workers = ThreadPoolExecutor(max_workers=8, thread_name_prefix="work")


def ui_call(fn, *args):
    """Run fn(*args) on the UI thread soon. Safe to call from any thread."""
    _calls.put((fn, args))


def in_thread(fn, on_done, on_progress=None):
    """Run fn(report) on a worker thread. on_done(result, error) and on_progress(x) run on the UI thread."""
    _ensure_pump()
    report = (lambda x: ui_call(on_progress, x)) if on_progress else (lambda x: None)

    def work():
        try:
            res = fn(report)
        except Exception as e:  # noqa: BLE001 - reported to the UI
            traceback.print_exc()
            ui_call(on_done, None, e)
        else:
            ui_call(on_done, res, None)

    _workers.submit(work)
