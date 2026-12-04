"""概览、目录浏览、HxNames 三个页面。"""
import pytest
from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import QMessageBox

from core.hashing import get_file_hash, get_path_hash
from core.hxnames import HxNamesTable
from devtools.mock_game import MOCK_LAYOUT, generate_mock_game
from gui.main_window import BROWSER_INDEX, HXNAMES_INDEX, OVERVIEW_INDEX, MainWindow
from gui.pages.hxnames_page import FILTER_FILES, FILTER_PATHS


TOTAL_FILES = sum(len(files) for dirs in MOCK_LAYOUT.values() for files in dirs.values())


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


def _apply_round_1(qtbot, window, monkeypatch):
    with qtbot.waitSignal(window.runner.stopped, timeout=15000):
        assert window.run_page.preview()
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    with qtbot.waitSignal(window.runner.stopped, timeout=15000):
        assert window.run_page.apply()


# ---------- 概览 ----------

def test_overview_metrics_and_top_dirs(window, mock):
    window.open_project(mock.project_path)
    page = window.overview_page
    page.refresh()
    assert page.stats.total_files == TOTAL_FILES
    assert page.stats.hashed_files == TOTAL_FILES
    assert page.file_card.value.text() == "0.0%"
    assert page.chart_empty.isVisibleTo(page) and not page.chart_view.isVisibleTo(page)
    assert page.history_table.rowCount() == 0
    # voice/aya 有 8 个哈希文件，排第一
    assert page.top_dirs.rowCount() > 0
    first = page.top_dirs.item(0, 0)
    assert first.text() == f"voice/{get_path_hash('aya/')}"
    assert page.top_dirs.item(0, 1).text() == "8"


def test_overview_history_after_apply(qtbot, window, mock, monkeypatch):
    window.open_project(mock.project_path)
    _apply_round_1(qtbot, window, monkeypatch)
    page = window.overview_page
    page.refresh()
    assert page.history_table.rowCount() == 1
    assert page.history_table.item(0, 1).text() == "1"
    assert page.chart_view.isVisibleTo(page)
    assert len(page.chart.series()) == 4
    assert page.stats.hashed_files == TOTAL_FILES - 3


def test_overview_without_rename_dir(window):
    window.document.new_empty()
    page = window.overview_page
    page.refresh()
    assert page.stats is None
    assert "未设置或不存在" in page.header.text()
    assert page.overall_card.value.text() == "—"
    assert page.top_dirs.rowCount() == 0


def test_overview_refreshes_when_shown(qtbot, window, mock):
    window.show()
    window.open_project(mock.project_path)
    assert window.overview_page.stale
    window.nav.setCurrentRow(OVERVIEW_INDEX)
    assert not window.overview_page.stale
    assert window.overview_page.stats is not None


def test_overview_opens_directory_in_browser(window, mock):
    window.show()
    window.open_project(mock.project_path)
    window.nav.setCurrentRow(OVERVIEW_INDEX)
    page = window.overview_page
    page.top_dirs.itemDoubleClicked.emit(page.top_dirs.item(0, 0))
    assert window.nav.currentRow() == BROWSER_INDEX
    browser = window.browser_page
    current = browser.proxy.mapToSource(browser.view.currentIndex()).internalPointer()
    assert current.rel == f"voice/{get_path_hash('aya/')}"


# ---------- 目录浏览 ----------

def test_browser_scan_and_known_names(window, mock):
    window.open_project(mock.project_path)
    page = window.browser_page
    assert page.rescan()
    assert page.model.rowCount() == 3  # bgm, data, voice
    assert "0.0%" in page.summary.text()

    # data/<main 的哈希> 在 HxNames 中还没有明文；先加入再扫描
    table = HxNamesTable()
    table.add_names(["main/"], ["cglist.csv"])
    table.save(window.document.project.resolved_hxnames_file())
    page.rescan()
    main_rel = f"data/{get_path_hash('main/')}"
    index = page.model.index_for_rel(main_rel)
    assert index.isValid()
    assert page.model.data(index.siblingAtColumn(4)) == "main/"
    cglist = page.model.index_for_rel(f"{main_rel}/{get_file_hash('cglist.csv')}")
    assert page.model.data(cglist.siblingAtColumn(4)) == "cglist.csv"
    assert page.model.data(cglist.siblingAtColumn(1)) == "哈希名"


def test_browser_filters(qtbot, window, mock, monkeypatch):
    window.open_project(mock.project_path)
    _apply_round_1(qtbot, window, monkeypatch)
    page = window.browser_page
    page.rescan()
    main = page.model.index_for_rel("data/main")
    assert main.isValid()  # 第 1 轮已还原 main/

    page.only_hashed.setChecked(True)
    # main 目录里还有 envinit.tjs 是哈希名，因此仍显示；但已还原的 cglist.csv 被过滤
    assert page.proxy.mapFromSource(main).isValid()
    cglist = page.model.index_for_rel("data/main/cglist.csv")
    assert cglist.isValid() and not page.proxy.mapFromSource(cglist).isValid()

    page.only_hashed.setChecked(False)
    page.search.setText("cglist")
    assert page.proxy.mapFromSource(cglist).isValid()
    assert not page.proxy.mapFromSource(page.model.index_for_rel("data/main/systrans.ini")).isValid()


def test_browser_reveal_clears_hiding_filter(window, mock, monkeypatch):
    window.open_project(mock.project_path)
    page = window.browser_page
    page.rescan()
    page.search.setText("no such name")
    rel = f"bgm/{get_path_hash('bgm/')}"
    assert page.reveal(rel)
    assert page.search.text() == ""
    assert "尚无对应明文" in page.details.text() or "HxNames 中已有明文" in page.details.text()
    assert not page.reveal("no/such/dir")


def test_browser_without_rename_dir(window):
    window.document.new_empty()
    assert not window.browser_page.rescan()
    assert window.browser_page.model.rowCount() == 0


# ---------- HxNames ----------

def test_hxnames_list_and_search(qtbot, window, mock, monkeypatch):
    window.open_project(mock.project_path)
    _apply_round_1(qtbot, window, monkeypatch)
    page = window.hxnames_page
    page.reload()
    total = page.model.rowCount()
    assert total > 0
    assert "共" in page.summary.text()

    page.kind_filter.setCurrentText(FILTER_PATHS)
    paths = page.proxy.rowCount()
    page.kind_filter.setCurrentText(FILTER_FILES)
    assert paths + page.proxy.rowCount() == total
    page.kind_filter.setCurrentIndex(0)

    # 用哈希反查明文
    page.search.setText(get_file_hash("cglist.csv").lower())
    page._search_timer.timeout.emit()
    assert page.proxy.rowCount() == 1
    assert page.proxy.index(0, 2).data() == "cglist.csv"
    assert page.count.text().startswith("1 / ")


def test_hxnames_calculator_and_add(qtbot, window, mock):
    window.open_project(mock.project_path)
    page = window.hxnames_page
    page.reload()
    assert page.model.rowCount() == 0
    assert "尚不存在" in page.summary.text()
    assert not page.add_button.isEnabled()

    page.input.setPlainText("scn/\n01_prologue.ks.scn\nbad/name.png\n01_prologue.ks.scn\n\n")
    assert page.results.rowCount() == 3  # 重复行和空行被忽略
    assert page.results.item(0, 2).text() == get_path_hash("scn/")
    assert page.results.item(1, 2).text() == get_file_hash("01_prologue.ks.scn")
    assert page.results.item(2, 3).text() == "文件名不能包含目录分隔符"
    assert page.add_button.text() == "加入 HxNames（2 条新）"

    with qtbot.waitSignal(page.hxnamesChanged):
        assert page.add_to_hxnames()
    table = HxNamesTable.load(window.document.project.resolved_hxnames_file())
    assert table.path_hash_by_name == {"scn/": get_path_hash("scn/")}
    assert table.file_hash_by_name == {"01_prologue.ks.scn": get_file_hash("01_prologue.ks.scn")}
    assert page.model.rowCount() == 2
    assert page.results.item(0, 3).text() == "已在 HxNames 中"
    assert not page.add_button.isEnabled()


def test_hxnames_add_marks_browser_stale(qtbot, window, mock):
    window.open_project(mock.project_path)
    window.browser_page.rescan()
    assert not window.browser_page.stale
    page = window.hxnames_page
    page.reload()
    page.input.setPlainText("aya/")
    page.add_to_hxnames()
    assert window.browser_page.stale
    window.browser_page.rescan()
    index = window.browser_page.model.index_for_rel(f"voice/{get_path_hash('aya/')}")
    assert window.browser_page.model.data(index.siblingAtColumn(4)) == "aya/"


def test_hxnames_page_shown_reloads(window, mock):
    window.show()
    window.open_project(mock.project_path)
    window.nav.setCurrentRow(HXNAMES_INDEX)
    assert not window.hxnames_page.stale
    assert window.hxnames_page.table is not None
