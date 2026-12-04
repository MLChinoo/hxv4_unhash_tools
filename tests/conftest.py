import os
import sys
from pathlib import Path

# 测试一律在无窗口环境下运行，并使用纯 Python 哈希后端
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["HXV4_HASH_BACKEND"] = "python"

PROJECT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_DIR))

import pytest

from core.hashing import set_hashlib


@pytest.fixture
def hash_backend():
    return set_hashlib()


@pytest.fixture(autouse=True)
def no_modal_dialogs(monkeypatch):
    """测试中不允许弹出模态对话框（会卡住进程）：询问默认「放弃修改」，错误提示直接让测试失败。"""
    try:
        from PySide6.QtWidgets import QFileDialog, QInputDialog, QMessageBox
    except ImportError:
        return

    def fail(_parent, title, text, *args, **kwargs):
        raise AssertionError(f"意外的错误对话框：{title}：{text}")

    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Discard)
    monkeypatch.setattr(QMessageBox, "critical", fail)
    monkeypatch.setattr(QMessageBox, "warning", fail)

    def no_dialog(*args, **kwargs):
        raise AssertionError("测试中意外打开了文件 / 输入对话框")

    for name in ("getOpenFileName", "getSaveFileName", "getExistingDirectory"):
        monkeypatch.setattr(QFileDialog, name, no_dialog)
    for name in ("getItem", "getText"):
        monkeypatch.setattr(QInputDialog, name, no_dialog)
