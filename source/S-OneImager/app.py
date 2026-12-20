"""S-One Imager entry point (``--engine`` runs S-Imager's acquisition engine process)."""
import os
import sys

sys.dont_write_bytecode = True
if not getattr(sys, "frozen", False):
    _here = os.path.dirname(os.path.abspath(__file__))
    sys.path[:0] = [os.path.join(_here, "src"), os.path.join(os.path.dirname(_here), "src")]


def elevate_if_needed() -> str:
    """Development launch: restart elevated (the EXE elevates through its manifest).
    "" = already elevated / not needed, "started" = the elevated copy runs, "refused" = it could not be started."""
    import ctypes
    if getattr(sys, "frozen", False) or "--no-elevate" in sys.argv or "--elevated" in sys.argv:
        return ""
    if ctypes.windll.shell32.IsUserAnAdmin():
        return ""
    script = os.path.abspath(__file__)
    args = " ".join(f'"{a}"' for a in [script] + sys.argv[1:] + ["--elevated"])
    shell = ctypes.WinDLL("shell32")
    shell.ShellExecuteW.restype = ctypes.c_void_p
    rc = shell.ShellExecuteW(None, "runas", sys.executable, args, os.path.dirname(script), 1) or 0
    return "started" if rc > 32 else "refused"


def main() -> int:
    import multiprocessing
    multiprocessing.freeze_support()
    if "--engine" in sys.argv:
        from simager.engine.main import main as engine_main
        return engine_main()
    import soneimager
    from simager import i18n
    i18n.set_language(soneimager.org_language())
    elevated = elevate_if_needed()
    if elevated == "started":
        return 0
    if elevated == "refused":
        import ctypes
        from soneimager.i18n import tr
        ctypes.windll.user32.MessageBoxW(None, tr("管理者として起動できなかったため、終了します。もう一度起動して「はい」を選んでください。"),
                                         "S-One Imager", 0x30)
        return 1
    from simager import audit, config, crashlog
    from soneimager import plan as pl
    audit.install("oneimager")
    crash = None
    if pl.started_from_usb(soneimager.app_root()):     # never a byte on the PC's own disks
        config.redirect_temp(soneimager.work_dir())
        crash = crashlog.open_file(os.path.join(soneimager.log_dir(), "crash"), f"oneimager_{os.getpid()}.txt")
    if crash is not None:
        crashlog.enable(crash)
        crashlog.log_unhandled(crash)
    if not getattr(sys, "frozen", False):  # the EXE is grouped by its own path, with the icon inside it
        import ctypes
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("SImager.OneImager")
        except (AttributeError, OSError):
            pass
    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import QApplication
    from simager.gui import theme
    from soneimager.window import ProvisionWindow
    app = QApplication(sys.argv)
    app.setApplicationName("S-One Imager")
    app.setWindowIcon(QIcon(config.asset_path("s_imager.ico")))
    theme.apply(app)
    w = ProvisionWindow()
    from simager.gui.winicon import set_class_icon
    set_class_icon(w, config.asset_path("s_imager.ico"))
    w.show()
    rc = app.exec()
    audit.stage("exit")
    crashlog.disable()
    crashlog.close_file(crash)
    return rc


if __name__ == "__main__":
    sys.exit(main())
