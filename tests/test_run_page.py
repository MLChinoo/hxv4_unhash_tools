import logging
import threading

import pytest
from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import QMessageBox

from core.pipeline import Cancelled
from devtools.mock_game import generate_mock_game
from gui.main_window import MainWindow
from gui.pages.run_page import EXT_ALL, FILTER_CONFLICTS, FILTER_DIRS


@pytest.fixture
def window(qtbot, tmp_path, hash_backend):
    settings = QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
    window = MainWindow(hash_backend_name="python", settings=settings)
    qtbot.addWidget(window)
    yield window
    window.runner.cancel()
    window.runner.wait()


@pytest.fixture
def mock(hash_backend, tmp_path):
    return generate_mock_game(tmp_path / "mock")


def _snapshot(directory):
    return sorted(p.relative_to(directory).as_posix() for p in directory.rglob("*"))


def _preview(qtbot, window):
    with qtbot.waitSignal(window.runner.stopped, timeout=15000):
        assert window.run_page.preview()


def _say_yes(monkeypatch):
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)


def test_preview_fills_tables_without_touching_files(qtbot, window, mock):
    window.open_project(mock.project_path)
    page = window.run_page
    assert page.selected_round() == 1
    before = _snapshot(mock.root)

    _preview(qtbot, window)

    assert _snapshot(mock.root) == before
    assert page.result is not None and page.result.round_no == 1
    assert page.steps_table.rowCount() == 2  # scan_unhashed_directory + duplicate_lower
    assert page.plan_model.rowCount() == len(page.result.plan.ops) > 0
    assert page.apply_button.isEnabled()
    assert "预览完成" in page.banner.text()


def test_plan_filters(qtbot, window, mock):
    window.open_project(mock.project_path)
    page = window.run_page
    _preview(qtbot, window)
    total = page.plan_model.rowCount()

    page.kind_filter.setCurrentText(FILTER_DIRS)
    assert 0 < page.plan_filter.rowCount() < total
    page.kind_filter.setCurrentText(FILTER_CONFLICTS)
    assert page.plan_filter.rowCount() == 0
    page.kind_filter.setCurrentIndex(0)

    page.ext_filter.setCurrentText(".csv")
    assert page.plan_filter.rowCount() == 2  # cglist.csv, soundlist.csv
    page.ext_filter.setCurrentText(EXT_ALL)
    page.text_filter.setText("systrans")
    assert page.plan_filter.rowCount() == 1
    assert "1 / " in page.plan_count.text()


def test_edit_makes_preview_stale(qtbot, window, mock):
    window.open_project(mock.project_path)
    page = window.run_page
    _preview(qtbot, window)
    window.document.update_settings(name="改名")
    assert page.stale and not page.apply_button.isEnabled()
    assert "过期" in page.banner.text()
    assert page.apply() is False


def test_apply_renames_and_moves_to_next_round(qtbot, window, mock, monkeypatch):
    window.open_project(mock.project_path)
    page = window.run_page
    _preview(qtbot, window)

    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.No)
    assert page.apply() is False
    assert not (mock.game_dir / "data" / "main").exists()

    _say_yes(monkeypatch)
    with qtbot.waitSignal(window.runner.stopped, timeout=15000):
        assert page.apply()
    assert (mock.game_dir / "data" / "main" / "cglist.csv").is_file()
    assert (mock.root / "HxNames.lst").is_file()
    assert page.selected_round() == 2
    assert not page.apply_button.isEnabled()
    assert "已重命名" in page.banner.text()

    # 流水线页的状态点已刷新：cglist.csv 已被还原出来
    tree = window.pipeline_page.tree
    step = next(s for s in window.document.project.steps if s.provider == "from_cglist_csv")
    assert "就绪" in tree.item_for_step(step).data(0, Qt.ItemDataRole.AccessibleDescriptionRole)

    _preview(qtbot, window)
    assert page.result.round_no == 2
    with qtbot.waitSignal(window.runner.stopped, timeout=15000):
        page.apply()
    assert (mock.game_dir / "data" / "evimage" / "ev001a.png").is_file()


def test_preview_requires_saved_project_and_existing_dir(qtbot, window, mock, monkeypatch):
    page = window.run_page
    window.document.new_from_template("dracu")
    monkeypatch.setattr(window, "save", lambda: False)
    assert page.preview() is False
    assert "保存" in page.banner.text()

    window.open_project(mock.project_path)
    window.document.update_settings(rename_dir="missing")
    assert page.preview() is False
    assert "不存在" in page.banner.text()


def test_log_panel_receives_worker_logs(qtbot, window, mock):
    window.open_project(mock.project_path)
    _preview(qtbot, window)
    panel = window.log_panel
    panel.flush()
    assert "运行 scan_unhashed_directory" in panel.visible_text()
    assert "pipeline" in [panel.source.itemText(i) for i in range(panel.source.count())]

    panel.level.setCurrentIndex(3)  # 仅错误
    assert "运行 scan_unhashed_directory" not in panel.visible_text()
    panel.level.setCurrentIndex(1)
    panel.search.setText("新增哈希")
    assert panel.visible_text().count("\n") == 0 and "新增哈希" in panel.visible_text()


def _blocking_run_round(started: threading.Event):
    def fake(project, round_no, dry_run, observer, is_cancelled):
        started.set()
        while not is_cancelled():
            threading.Event().wait(0.01)
        raise Cancelled()
    return fake


def test_cancel_preview(qtbot, window, mock, monkeypatch):
    started = threading.Event()
    monkeypatch.setattr("gui.runner.run_round", _blocking_run_round(started))
    window.open_project(mock.project_path)
    page = window.run_page
    assert page.preview()
    assert started.wait(5)
    assert page.cancel_button.isEnabled() and not page.preview_button.isEnabled()
    with qtbot.waitSignal(window.runner.stopped, timeout=5000):
        page.cancel_button.click()
    assert "已取消" in page.banner.text()
    assert page.preview_button.isEnabled()


def test_close_while_running_asks(qtbot, window, mock, monkeypatch):
    started = threading.Event()
    monkeypatch.setattr("gui.runner.run_round", _blocking_run_round(started))
    window.open_project(mock.project_path)
    window.run_page.preview()
    assert started.wait(5)

    assert window.confirm_stop_running() is False  # 默认回答不是「是」
    assert window.runner.is_running
    _say_yes(monkeypatch)
    assert window.confirm_stop_running() is True
    assert not window.runner.is_running


def test_apply_records_history(qtbot, window, mock, monkeypatch):
    from core.history import history_path_for, load_history

    window.open_project(mock.project_path)
    _preview(qtbot, window)
    _say_yes(monkeypatch)
    with qtbot.waitSignal(window.runner.stopped, timeout=15000):
        window.run_page.apply()
    entries = load_history(history_path_for(mock.project_path))
    assert len(entries) == 1
    assert entries[0].round_no == 1 and entries[0].renamed_files == 3
    assert entries[0].stats.restored_files == 3
