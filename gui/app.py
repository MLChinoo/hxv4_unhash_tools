import sys
from pathlib import Path

from PySide6.QtWidgets import QApplication, QMessageBox

from core.hashing import set_hashlib
from gui.main_window import MainWindow
from utils.logging_utils import configure_logging


PROJECT_DIR = Path(__file__).resolve().parents[1]
HASH_DLL = PROJECT_DIR / "binaries" / "KrkrHxv4Hash.dll"


def run() -> int:
    configure_logging()
    app = QApplication(sys.argv)
    app.setApplicationName("hxv4 unhash tools")

    try:
        backend = set_hashlib(HASH_DLL)
    except Exception as error:
        QMessageBox.critical(None, "无法加载哈希后端", f"{HASH_DLL.name} 加载失败：\n{error}")
        return 1

    window = MainWindow(hash_backend_name=backend.name)
    window.show()
    return app.exec()
