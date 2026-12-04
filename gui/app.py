import sys
from pathlib import Path

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication, QMessageBox

from core.hashing import set_hashlib
from gui.log_panel import install_log_handler
from gui.main_window import APP_TITLE, MainWindow
from utils.logging_utils import configure_logging


PROJECT_DIR = Path(__file__).resolve().parents[1]
HASH_DLL = PROJECT_DIR / "binaries" / "KrkrHxv4Hash.dll"


def run() -> int:
    configure_logging()
    log_handler = install_log_handler()
    app = QApplication(sys.argv)
    app.setOrganizationName("hxv4_unhash_tools")
    app.setApplicationName(APP_TITLE)

    try:
        backend = set_hashlib(HASH_DLL)
    except Exception as error:
        QMessageBox.critical(None, "无法加载哈希后端", f"{HASH_DLL.name} 加载失败：\n{error}")
        return 1

    settings = QSettings(QSettings.Format.IniFormat, QSettings.Scope.UserScope, "hxv4_unhash_tools", "gui")
    window = MainWindow(hash_backend_name=backend.name, settings=settings, log_handler=log_handler)
    window.restore_last_project()
    window.show()
    return app.exec()
