import pytest
from PySide6.QtCore import QSettings

from devtools.mock_game import generate_mock_game
from gui.document import MAX_UNDO, ProjectDocument
from gui.main_window import MainWindow
from gui.pages.step_tree import KIND_STEP


@pytest.fixture
def mock(hash_backend, tmp_path):
    return generate_mock_game(tmp_path / "mock")


@pytest.fixture
def document(qtbot, mock):
    document = ProjectDocument()
    document.open(mock.project_path)
    return document


def test_undo_redo_steps_keep_identity(document):
    steps = list(document.project.steps)
    first = steps[0]
    assert not document.can_undo()

    document.remove_step(first)
    assert first not in document.project.steps
    assert document.undo_text() == f"删除 {first.provider}"

    assert document.undo()
    assert document.project.steps == steps  # 同一批对象、同样顺序
    assert not document.dirty  # 回到了保存时的状态
    assert document.can_redo() and document.redo_text() == f"删除 {first.provider}"

    assert document.redo()
    assert first not in document.project.steps
    assert document.dirty
    assert not document.redo()


def test_param_typing_is_merged(document):
    step = next(s for s in document.project.steps if s.provider == "from_cglist_csv")
    original = step.params["cglist_csv_filepath"]
    for text in ("a", "ab", "abc"):
        document.set_param(step, "cglist_csv_filepath", text)
    document.edit_step(step, enabled=False)
    assert step.params["cglist_csv_filepath"] == "abc"

    document.undo()  # 撤销启用状态
    assert step.enabled and step.params["cglist_csv_filepath"] == "abc"
    document.undo()  # 一次撤销整段输入
    assert step.params["cglist_csv_filepath"] == original
    assert not document.can_undo()


def test_settings_and_new_edit_clears_redo(document):
    old = document.project.name
    document.update_settings(name="x")
    document.update_settings(name="xy")
    document.undo()
    assert document.project.name == old
    assert document.can_redo()
    document.update_settings(rename_dir="elsewhere")
    assert not document.can_redo()
    document.undo()
    assert document.project.rename_dir == "game"


def test_open_clears_history_and_limit(document, mock):
    step = document.project.steps[0]
    for index in range(MAX_UNDO + 20):
        document.edit_step(step, enabled=bool(index % 2))
    assert len(document._undo) == MAX_UNDO
    document.open(mock.project_path)
    assert not document.can_undo() and not document.can_redo()


def test_undo_from_window_reloads_editors(qtbot, tmp_path, mock):
    settings = QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
    window = MainWindow(hash_backend_name="python", settings=settings)
    qtbot.addWidget(window)
    window.open_project(mock.project_path)
    page = window.pipeline_page
    assert not window.undo_action.isEnabled()

    # 改项目设置，再撤销：设置编辑器应显示原值
    page.settings_editor.name.setText("新名字")
    page.settings_editor.name.textEdited.emit("新名字")
    assert window.document.project.name == "新名字"
    assert window.undo_action.isEnabled() and "修改项目设置" in window.undo_action.text()
    window.undo_action.trigger()
    assert page.settings_editor.name.text() == window.document.project.name != "新名字"

    # 选中一个步骤，停用后撤销：步骤编辑器的勾选框应恢复
    step = next(s for s in window.document.project.steps if s.provider == "from_cglist_csv")
    page.tree.setCurrentItem(page.tree.item_for_step(step))
    assert page.step_editor.step is step
    page.step_editor.enabled.setChecked(False)
    assert not step.enabled
    window.undo_action.trigger()
    assert step.enabled and page.step_editor.enabled.isChecked()
    assert page.tree.current_kind_and_object() == (KIND_STEP, step)

    # 添加步骤后撤销：树中不再有它
    added = page.add_step("from_savelist_csv")
    window.undo_action.trigger()
    assert added not in window.document.project.steps
    assert page.tree.item_for_step(added) is None
    window.redo_action.trigger()
    assert page.tree.item_for_step(added) is not None
