"""Start-up: Qt app, dark theme, first-run tool setup, main window."""

import sys

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication, QDialog

from . import tools
from .paths import IS_WIN, ensure_dirs
from .paths import CONFIG_DIR, SETTINGS_FILE
from .theme import C, app_icon, load_fonts, stylesheet, use_theme


def _palette():
    p = QPalette()
    roles = {
        QPalette.Window: "Bg", QPalette.WindowText: "Text", QPalette.Base: "Input", QPalette.AlternateBase: "RowAlt",
        QPalette.Text: "Text", QPalette.Button: "Input", QPalette.ButtonText: "Text", QPalette.Highlight: "Accent",
        QPalette.HighlightedText: "OnAccent", QPalette.ToolTipBase: "Surface", QPalette.ToolTipText: "Text",
        QPalette.PlaceholderText: "Muted", QPalette.Link: "Accent",
    }
    for role, name in roles.items():
        p.setColor(role, QColor(C[name]))
    for role in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText):
        p.setColor(QPalette.Disabled, role, QColor(C["DisabledText"]))
    return p


_crash_file = None


def _setup_crash_log():
    """Hard crashes (with what every thread was doing), stray Python errors and Qt's own warnings
    all go to logs/crash.log - so a crash can be traced afterwards."""
    global _crash_file
    import datetime
    import faulthandler
    import threading
    import traceback
    from PySide6.QtCore import QtMsgType, qInstallMessageHandler
    from .paths import LOG_DIR
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        f = LOG_DIR / "crash.log"
        if f.exists() and f.stat().st_size > 2_000_000:
            f.write_text("", "utf-8")
        _crash_file = open(f, "a", encoding="utf-8", buffering=1)
    except OSError:
        return
    from . import __version__
    _crash_file.write(f"\n===== started {datetime.datetime.now():%Y-%m-%d %H:%M:%S}  v{__version__} =====\n")
    faulthandler.enable(_crash_file, all_threads=True)

    def log_exc(kind, exc_type, exc, tb):
        _crash_file.write(f"[{datetime.datetime.now():%H:%M:%S}] {kind}:\n"
                          + "".join(traceback.format_exception(exc_type, exc, tb)))

    sys.excepthook = lambda t, e, tb: log_exc("Python error", t, e, tb)
    threading.excepthook = lambda a: log_exc(f"Python error in thread {a.thread.name if a.thread else ''}",
                                             a.exc_type, a.exc_value, a.exc_traceback)

    def qt_msg(mode, ctx, msg):
        if mode in (QtMsgType.QtWarningMsg, QtMsgType.QtCriticalMsg, QtMsgType.QtFatalMsg):
            _crash_file.write(f"[{datetime.datetime.now():%H:%M:%S}] Qt {mode.name}: {msg}\n")
    qInstallMessageHandler(qt_msg)


def main() -> int:
    _setup_crash_log()
    if IS_WIN:
        try:   # own taskbar icon instead of Python's
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("ytdlp.gui")
        except Exception:
            pass
    app = QApplication(sys.argv)
    app.setApplicationName("Ultimate DJ Downloader")
    app.setStyle("Fusion")
    ensure_dirs()
    theme = "space"
    for f in (SETTINGS_FILE, CONFIG_DIR / "settings2.json"):
        try:
            import json
            theme = json.loads(f.read_text("utf-8-sig")).get("Theme", "space")
            break
        except (OSError, ValueError):
            continue
    use_theme(theme)
    try:   # title bars follow the look (light for Y2K, dark for Space) on Windows 11 / macOS
        from .theme import light
        app.styleHints().setColorScheme(Qt.ColorScheme.Light if light() else Qt.ColorScheme.Dark)
    except Exception:
        pass
    load_fonts()
    app.setPalette(_palette())
    app.setStyleSheet(stylesheet())
    if not (sys.platform == "darwin" and getattr(sys, "frozen", False)):
        app.setWindowIcon(app_icon())   # the Mac app bundle has its own icon - setting one here would replace it

    from .dialogs import SetupDialog
    from .main_window import MainWindow
    from .runner import _ensure_pump
    _ensure_pump()
    w = MainWindow()
    w.show()
    w.start_music()          # music from the moment the window opens (also during the first-run setup)
    need = tools.missing()
    if need and SetupDialog(w, need).exec() != QDialog.Accepted:
        return 0
    w.startup()
    return app.exec()
