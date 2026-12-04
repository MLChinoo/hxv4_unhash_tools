import json

import pytest
from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import QMessageBox

from core.project import Project
from devtools.mock_game import generate_mock_game
from gui.main_window import PAGES, MainWindow
from gui.pages.step_tree import KIND_GROUP, KIND_SETTINGS, KIND_STEP
from gui.widgets.path_edit import to_placeholder


@pytest.fixture
def settings(tmp_path):
    return QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)


@pytest.fixture
def window(qtbot, settings, hash_backend):
    window = MainWindow(hash_backend_name="python", settings=settings)
    qtbot.addWidget(window)
    return window


@pytest.fixture
def mock(hash_backend, tmp_path):
    return generate_mock_game(tmp_path / "mock")


def _group_texts(tree):
    return [tree.topLevelItem(i).text(0) for i in range(tree.topLevelItemCount())]


def _step(window, provider):
    return next(s for s in window.document.project.steps if s.provider == provider)


def test_pages_and_backend_label(window):
    assert window.nav.count() == window.pages.count() == len(PAGES)
    window.nav.setCurrentRow(2)
    assert window.pages.currentWidget().title == "预览与执行"
    assert "python" in window.backend_label.text()


def test_open_project_builds_round_groups(window, mock):
    assert window.open_project(mock.project_path)
    texts = _group_texts(window.pipeline_page.tree)
    assert texts == ["项目设置与初始明文", "第 1 轮 · 1 步", "第 2 轮 · 3 步", "第 3 轮（拖入步骤以新建）", "每轮最后执行 · 1 步"]
    assert not window.isWindowModified()
    assert window.recent_files() == [str(mock.project_path)]


def test_edit_param_marks_dirty_and_saves(window, mock, tmp_path):
    window.open_project(mock.project_path)
    page = window.pipeline_page
    step = _step(window, "from_cglist_csv")
    page.tree.rebuild(select=(KIND_STEP, step))
    assert page.editors.currentIndex() == 1

    path_edit = page.step_editor.param_widgets["cglist_csv_filepath"]
    path_edit.choose(str(mock.game_dir / "data" / "other.csv"))
    assert step.params["cglist_csv_filepath"] == "{rename_dir}/data/other.csv"
    assert window.isWindowModified()

    target = tmp_path / "copy.hxproj"
    assert window.save_project_as(target)
    assert not window.isWindowModified()
    saved = json.loads(target.read_text(encoding="utf-8"))
    assert any(s["params"].get("cglist_csv_filepath") == "{rename_dir}/data/other.csv" for s in saved["steps"])
    assert window.recent_files()[0] == str(target)


def test_toggle_enabled_from_tree(window, mock):
    window.open_project(mock.project_path)
    tree = window.pipeline_page.tree
    step = _step(window, "from_soundlist_csv")
    item = tree.item_for_step(step)
    item.setCheckState(0, Qt.CheckState.Unchecked)
    assert step.enabled is False
    assert window.document.dirty
    assert "未启用" in item.data(0, Qt.ItemDataRole.AccessibleDescriptionRole)


def test_drag_to_new_round_updates_project(window, mock):
    window.open_project(mock.project_path)
    tree = window.pipeline_page.tree
    step = _step(window, "from_systrans_ini")
    item = tree.item_for_step(step)
    item.parent().removeChild(item)
    tree.group_item(3).addChild(item)  # 模拟拖到「第 3 轮」
    tree.sync_order_from_tree(select=step)

    assert step.round == 3
    assert "第 3 轮 · 1 步" in _group_texts(tree)
    assert "第 4 轮（拖入步骤以新建）" in _group_texts(tree)
    assert tree.current_step() is step


def test_round_spinbox_and_every_round(window, mock):
    window.open_project(mock.project_path)
    page = window.pipeline_page
    step = _step(window, "from_cglist_csv")
    page.tree.rebuild(select=(KIND_STEP, step))
    page.step_editor.round.setValue(1)
    assert step.round == 1
    assert page.tree.current_step() is step
    page.step_editor.every_round.setChecked(True)
    assert step.round is None
    assert page.tree.item_for_step(step).parent() is page.tree.group_item(None)


def test_add_duplicate_move_remove(window, mock):
    window.open_project(mock.project_path)
    page = window.pipeline_page
    tree = page.tree

    tree.setCurrentItem(tree.group_item(2))
    added = page.add_step("from_scenelist_csv")
    assert added.round == 2 and tree.current_step() is added
    assert added.params == {"scenelist_csv_filepath": "", "file_encoding": "utf-16le"}

    tree.setCurrentItem(tree.topLevelItem(0))  # 未选中轮次时使用建议轮次
    assert page.add_step("scan_locale_files").round == 3

    copy = window.document.duplicate_step(added)
    assert window.document.project.steps.index(copy) == window.document.project.steps.index(added) + 1

    round2 = [s.provider for s in window.document.project.steps if s.round == 2]
    window.document.move_step(added, -1)
    moved = [s.provider for s in window.document.project.steps if s.round == 2]
    assert moved.index("from_scenelist_csv") == round2.index("from_scenelist_csv") - 1

    window.document.remove_step(copy)
    assert copy not in window.document.project.steps


def test_settings_editor_updates_status(window, mock):
    window.open_project(mock.project_path)
    page = window.pipeline_page
    tree = page.tree
    step = _step(window, "scan_unhashed_directory")
    assert "就绪" in tree.item_for_step(step).data(0, Qt.ItemDataRole.AccessibleDescriptionRole)

    page.settings_editor.rename_dir.choose(str(mock.root / "nope"))
    assert window.document.project.rename_dir.endswith("/nope")
    assert "尚未还原" in tree.item_for_step(step).data(0, Qt.ItemDataRole.AccessibleDescriptionRole)
    assert "不存在" in page.settings_editor.resolved.text()

    page.settings_editor.seed_filenames.setPlainText("a.csv\n\n b.csv ")
    assert window.document.project.seed_filenames == ["a.csv", "b.csv"]


def test_new_from_template_is_dirty_and_restore_last(window, settings, mock, qtbot):
    window.document.new_from_template("dracu")
    assert window.isWindowModified()
    assert window.document.path is None
    assert window.pipeline_page.tree.current_kind_and_object()[0] == KIND_SETTINGS

    settings.setValue("last_project", str(mock.project_path))
    other = MainWindow(hash_backend_name="python", settings=settings)
    qtbot.addWidget(other)
    other.restore_last_project()
    assert other.document.path == mock.project_path


def test_confirm_discard(window, mock, monkeypatch):
    window.open_project(mock.project_path)
    window.document.update_settings(name="改过")
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Cancel)
    assert window.confirm_discard() is False
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Discard)
    assert window.confirm_discard() is True
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Save)
    assert window.confirm_discard() is True
    assert Project.load(mock.project_path).name == "改过"


def test_group_selection_shows_info(window, mock):
    window.open_project(mock.project_path)
    page = window.pipeline_page
    page.tree.setCurrentItem(page.tree.group_item(None))
    assert page.editors.currentIndex() == 2
    assert page.tree.current_kind_and_object() == (KIND_GROUP, None)


def test_to_placeholder(tmp_path):
    project = Project(rename_dir="game", path=tmp_path / "p.hxproj")
    assert to_placeholder(tmp_path / "game" / "a" / "b.csv", project) == "{rename_dir}/a/b.csv"
    assert to_placeholder(tmp_path / "game", project) == "{rename_dir}"
    assert to_placeholder(tmp_path / "logs" / "x.log", project) == "{project_dir}/logs/x.log"
    outside = tmp_path.parent / "elsewhere"
    assert to_placeholder(outside, project) == outside.resolve().as_posix()
