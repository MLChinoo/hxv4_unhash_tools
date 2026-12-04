"""应用级设置（与项目无关）：哈希后端、启动时是否打开上次的项目。保存在 QSettings 中。"""
from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtCore import QSettings, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
)

from config import Config
from core.hashing import BACKEND_ENV_VAR, BACKEND_NAMES, HashBackend, set_hashlib
from core.pipeline import APP_DIR


KEY_HASH_BACKEND = "hash_backend"
KEY_RESTORE_LAST = "restore_last_project"
DEFAULT_HASH_BACKEND = "python"
BACKEND_TEXT = {
    "python": "python（纯 Python，跨平台，默认）",
    "dll": "dll（KrkrHxv4Hash.dll，需要 Windows 或 Wine）",
}


def env_hash_backend() -> str | None:
    """环境变量指定的后端优先于设置；未指定时返回 None。"""
    value = os.environ.get(BACKEND_ENV_VAR, "").strip().lower()
    return value or None


def hash_backend_setting(settings: QSettings) -> str:
    value = str(settings.value(KEY_HASH_BACKEND, DEFAULT_HASH_BACKEND) or DEFAULT_HASH_BACKEND)
    return value if value in BACKEND_NAMES else DEFAULT_HASH_BACKEND


def restore_last_setting(settings: QSettings) -> bool:
    return bool(settings.value(KEY_RESTORE_LAST, True, type=bool))


def activate_hash_backend(name: str, app_dir: Path = APP_DIR) -> HashBackend:
    """切换全局哈希后端；加载失败时抛出异常，原后端保持不变。"""
    return set_hashlib(Config(project_dir=app_dir, rename_dir=app_dir), backend_name=name)


def logs_dir() -> Path:
    return Path.cwd() / "logs"


class SettingsDialog(QDialog):
    def __init__(self, settings: QSettings, parent=None):
        super().__init__(parent)
        self.setWindowTitle("设置")
        self.settings = settings

        self.hash_backend = QComboBox()
        for name in BACKEND_NAMES:
            self.hash_backend.addItem(BACKEND_TEXT.get(name, name), name)
        self.hash_backend.setCurrentIndex(max(0, self.hash_backend.findData(hash_backend_setting(settings))))
        backend_note = QLabel("两种后端的结果完全相同，已用公开的 HxNames 数据验证。")
        backend_note.setWordWrap(True)
        env = env_hash_backend()
        if env:
            backend_note.setText(
                backend_note.text() + f"<br><b>当前由环境变量 {BACKEND_ENV_VAR}={env} 指定，"
                "启动时以环境变量为准。</b>"
            )

        self.restore_last = QCheckBox("启动时打开上次的项目")
        self.restore_last.setChecked(restore_last_setting(settings))

        open_logs = QPushButton("打开日志文件夹")
        open_logs.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(logs_dir()))))

        form = QFormLayout()
        form.addRow("哈希后端", self.hash_backend)
        form.addRow("", backend_note)
        form.addRow("", self.restore_last)
        logs_row = QHBoxLayout()
        logs_row.addWidget(open_logs)
        logs_row.addStretch(1)
        form.addRow("日志", logs_row)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(buttons)
        self.resize(460, self.sizeHint().height())

    def selected_hash_backend(self) -> str:
        return self.hash_backend.currentData()

    def save(self) -> None:
        self.settings.setValue(KEY_HASH_BACKEND, self.selected_hash_backend())
        self.settings.setValue(KEY_RESTORE_LAST, self.restore_last.isChecked())
