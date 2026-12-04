import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QMessageBox

from core.hashing import get_file_hash, get_path_hash
from core.hxnames import HxNamesTable
from devtools.mock_game import generate_mock_game
from gui.main_window import TOOLS_INDEX, MainWindow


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


def test_tools_page_is_wired(window):
    window.nav.setCurrentRow(TOOLS_INDEX)
    assert window.pages.currentWidget() is window.tools_page
    assert window.tools_page.env_table.rowCount() >= 6


def test_generate_clean_with_project_defaults(window, mock):
    window.open_project(mock.project_path)
    project = window.document.project
    table = HxNamesTable()
    table.add_names(["main/", "unused/"], ["cglist.csv", "unused.png"])
    table.save(project.resolved_hxnames_file())
    # 手动还原一个目录和一个文件，模拟执行后的状态
    data = project.resolved_rename_dir() / "data"
    main = data / get_path_hash("main/")
    main.rename(data / "main")
    (data / "main" / get_file_hash("cglist.csv")).rename(data / "main" / "cglist.csv")

    page = window.tools_page
    assert page.generate_clean()
    output = mock.root / "HxNames-clean.lst"
    clean = HxNamesTable.load(output)
    assert set(clean.path_hash_by_name) == {"main/"}
    assert set(clean.file_hash_by_name) == {"cglist.csv"}
    assert "已生成" in page.clean_status.text()


def test_generate_clean_errors(window, mock):
    window.open_project(mock.project_path)
    page = window.tools_page
    assert not page.generate_clean()  # 项目的 HxNames 还不存在
    assert "不存在" in page.clean_status.text()

    HxNamesTable().save(window.document.project.resolved_hxnames_file())
    page.clean_output.set_value("{project_dir}/HxNames.lst")
    assert not page.generate_clean()
    assert "不能与来源" in page.clean_status.text()


def test_merge_into_project(qtbot, window, mock, tmp_path):
    window.open_project(mock.project_path)
    other = tmp_path / "other.lst"
    other.write_text(f"{get_path_hash('aya/')}:aya/\n{'0' * 64}:aya_0001.ogg\n", encoding="utf-8")
    page = window.tools_page

    page.merge_source.set_value(str(tmp_path / "missing.lst"))
    assert not page.merge()

    page.merge_source.set_value(str(other))
    window.browser_page.rescan()
    with qtbot.waitSignal(page.hxnamesChanged):
        assert page.merge()
    table = HxNamesTable.load(window.document.project.resolved_hxnames_file())
    assert table.path_hash_by_name == {"aya/": get_path_hash("aya/")}
    assert table.file_hash_by_name == {"aya_0001.ogg": get_file_hash("aya_0001.ogg")}
    assert "1 条的哈希" in page.merge_status.text()
    assert window.browser_page.stale and window.hxnames_page.stale


def test_flat_restore(window, mock, monkeypatch, tmp_path):
    window.open_project(mock.project_path)
    page = window.tools_page
    flat = tmp_path / "flat"
    path_hash, file_hash = get_path_hash("bgm/"), get_file_hash("bgm01.ogg")
    (flat / "bgm").mkdir(parents=True)
    (flat / "bgm" / f"{path_hash}_{file_hash}").write_bytes(b"x")

    page.flat_dir.set_value(str(flat))
    assert page.scan_flat()
    assert page.flat_table.rowCount() == 1
    assert page.flat_apply_button.isEnabled()

    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.No)
    assert not page.apply_flat()
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    assert page.apply_flat()
    assert (flat / "bgm" / path_hash / file_hash).is_file()
    assert not page.flat_apply_button.isEnabled()
    assert "已移动 1 个" in page.flat_status.text()

    # 模拟游戏是正常的目录结构，不需要还原
    page.flat_dir.set_value("")
    assert page.scan_flat()
    assert "不需要还原" in page.flat_status.text()
