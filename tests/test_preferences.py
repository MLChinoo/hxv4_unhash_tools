import logging
import sys

import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QMessageBox

from core.hashing import get_backend
from gui import errors
from gui.main_window import MainWindow
from gui.preferences import (
    KEY_HASH_BACKEND,
    SettingsDialog,
    hash_backend_setting,
    restore_last_setting,
)


@pytest.fixture
def settings(tmp_path):
    return QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)


@pytest.fixture
def window(qtbot, settings, hash_backend):
    window = MainWindow(hash_backend_name="python", settings=settings)
    qtbot.addWidget(window)
    return window


def test_defaults(settings):
    assert hash_backend_setting(settings) == "python"
    assert restore_last_setting(settings) is True
    settings.setValue(KEY_HASH_BACKEND, "nonsense")
    assert hash_backend_setting(settings) == "python"


def test_dialog_saves(qtbot, settings):
    dialog = SettingsDialog(settings)
    qtbot.addWidget(dialog)
    dialog.restore_last.setChecked(False)
    dialog.save()
    assert restore_last_setting(settings) is False
    assert hash_backend_setting(settings) == "python"


@pytest.mark.skipif(sys.platform == "win32", reason="Windows 上 DLL 可以加载")
def test_switch_to_dll_fails_cleanly_on_linux(window, settings, monkeypatch):
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda _p, title, text, *a, **k: warnings.append(title))
    dialog = SettingsDialog(settings, window)
    dialog.hash_backend.setCurrentIndex(dialog.hash_backend.findData("dll"))
    assert not window.apply_settings(dialog)
    assert warnings == ["无法切换哈希后端"]
    assert get_backend().name == "python"
    assert window.hash_backend_name == "python"
    assert hash_backend_setting(settings) == "python"  # 失败时不保存


def test_switch_backend_updates_label(window, settings, monkeypatch):
    class FakeBackend:
        name = "dll"

    monkeypatch.setattr("gui.main_window.activate_hash_backend", lambda name: FakeBackend())
    dialog = SettingsDialog(settings, window)
    dialog.hash_backend.setCurrentIndex(dialog.hash_backend.findData("dll"))
    assert window.apply_settings(dialog)
    assert window.backend_label.text() == "哈希后端：dll"
    assert hash_backend_setting(settings) == "dll"


def test_excepthook_logs_and_reports(qtbot, monkeypatch, caplog):
    shown = []
    monkeypatch.setattr(QMessageBox, "exec", lambda self: shown.append((self.text(), self.detailedText())))
    try:
        raise RuntimeError("boom")
    except RuntimeError:
        info = sys.exc_info()
    with caplog.at_level(logging.ERROR, logger="gui.errors"):
        errors.report_exception(*info)
    assert "boom" in caplog.text
    assert shown and "RuntimeError: boom" in shown[0][0] and "Traceback" in shown[0][1]


def test_self_check_passes_from_source(hash_backend, monkeypatch, tmp_path):
    from gui.app import self_check

    monkeypatch.chdir(tmp_path)  # 日志写到临时目录
    assert self_check() == 0
