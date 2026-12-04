"""当前打开的项目及其修改状态。界面对项目的所有修改都经由这里，以便统一标记「未保存」并通知各页面。"""
from __future__ import annotations

import copy
import json
from dataclasses import dataclass, field
from pathlib import Path

from PySide6.QtCore import QObject, Signal

from core.project import Project, Step, new_project_from_template


DEFAULT_ROUND = object()
MAX_UNDO = 200
SETTINGS_FIELDS = ("name", "rename_dir", "hxnames_file", "seed_pathnames", "seed_filenames")


@dataclass
class _Snapshot:
    """撤销点：项目设置的副本，以及每个步骤对象及其内容。

    保留步骤对象本身（而不是重建），这样撤销后界面上持有的步骤引用仍然有效。"""
    label: str
    key: object
    settings: dict
    steps: list = field(default_factory=list)  # [(Step, dict)]


class ProjectDocument(QObject):
    # 换了一个项目（新建 / 打开）
    projectReplaced = Signal()
    # 步骤列表的结构变化（增删、排序、换轮次）
    stepsChanged = Signal()
    # 某个步骤的内容变化（参数、启用、备注），参数为步骤对象
    stepEdited = Signal(object)
    # 项目设置变化（名称、目录、初始明文）
    settingsChanged = Signal()
    dirtyChanged = Signal(bool)
    pathChanged = Signal()
    # 撤销 / 重做后发出，编辑器据此重新载入内容
    restored = Signal()
    # 可撤销 / 可重做的状态或其说明变化
    undoStateChanged = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._project = Project(name="未命名项目")
        self._dirty = False
        self._undo: list[_Snapshot] = []
        self._redo: list[_Snapshot] = []
        self._saved_state: str | None = self._state()

    # ---------- 状态 ----------

    @property
    def project(self) -> Project:
        return self._project

    @property
    def path(self) -> Path | None:
        return self._project.path

    @property
    def dirty(self) -> bool:
        return self._dirty

    def display_name(self) -> str:
        if self._project.name:
            return self._project.name
        return self.path.stem if self.path else "未命名项目"

    def _set_dirty(self, dirty: bool) -> None:
        if dirty != self._dirty:
            self._dirty = dirty
            self.dirtyChanged.emit(dirty)

    def _replace(self, project: Project, dirty: bool) -> None:
        self._project = project
        self._undo.clear()
        self._redo.clear()
        self._saved_state = None if dirty else self._state()
        self.undoStateChanged.emit()
        self.projectReplaced.emit()
        self.pathChanged.emit()
        self._dirty = not dirty  # 确保 dirtyChanged 一定发出，让标题刷新
        self._set_dirty(dirty)

    # ---------- 新建 / 打开 / 保存 ----------

    def new_empty(self) -> None:
        self._replace(Project(name="未命名项目"), dirty=False)

    def new_from_template(self, template_id: str) -> None:
        self._replace(new_project_from_template(template_id), dirty=True)

    def open(self, path: Path | str) -> None:
        self._replace(Project.load(path), dirty=False)

    def save(self, path: Path | str | None = None) -> Path:
        old_path = self.path
        saved = self._project.save(path)
        if saved != old_path:
            self.pathChanged.emit()
            # 相对路径相对于项目文件所在目录，换位置后状态可能变化
            self.settingsChanged.emit()
        self._saved_state = self._state()
        self._set_dirty(False)
        return saved

    # ---------- 撤销 / 重做 ----------

    def _state(self) -> str:
        return json.dumps(self._project.to_json(), ensure_ascii=False, sort_keys=True)

    def _snapshot(self, label: str, key: object = None) -> _Snapshot:
        project = self._project
        settings = {name: getattr(project, name) for name in SETTINGS_FIELDS}
        settings = {name: list(value) if isinstance(value, list) else value for name, value in settings.items()}
        return _Snapshot(label, key, settings, [(step, copy.deepcopy(step.to_json())) for step in project.steps])

    def _before_change(self, label: str, key: object = None) -> None:
        """在修改之前调用。连续对同一处的修改（如逐字输入同一个参数）合并为一个撤销点。"""
        if key is not None and self._undo and self._undo[-1].key == key and not self._redo:
            return
        self._undo.append(self._snapshot(label, key))
        del self._undo[:-MAX_UNDO]
        self._redo.clear()
        self.undoStateChanged.emit()

    def _restore(self, snapshot: _Snapshot) -> None:
        project = self._project
        for name, value in snapshot.settings.items():
            setattr(project, name, list(value) if isinstance(value, list) else value)
        for step, data in snapshot.steps:
            restored = Step.from_json(copy.deepcopy(data))
            step.provider, step.round, step.enabled = restored.provider, restored.round, restored.enabled
            step.params, step.note = restored.params, restored.note
        project.steps[:] = [step for step, _ in snapshot.steps]
        self._set_dirty(self._state() != self._saved_state)
        self.stepsChanged.emit()
        self.settingsChanged.emit()
        self.restored.emit()
        self.undoStateChanged.emit()

    def can_undo(self) -> bool:
        return bool(self._undo)

    def can_redo(self) -> bool:
        return bool(self._redo)

    def undo_text(self) -> str:
        return self._undo[-1].label if self._undo else ""

    def redo_text(self) -> str:
        return self._redo[-1].label if self._redo else ""

    def undo(self) -> bool:
        if not self._undo:
            return False
        snapshot = self._undo.pop()
        self._redo.append(self._snapshot(snapshot.label))
        self._restore(snapshot)
        return True

    def redo(self) -> bool:
        if not self._redo:
            return False
        snapshot = self._redo.pop()
        self._undo.append(self._snapshot(snapshot.label))
        self._restore(snapshot)
        return True

    # ---------- 修改 ----------

    def update_settings(self, **fields) -> None:
        for name in fields:
            if name not in SETTINGS_FIELDS:
                raise AttributeError(name)
        changed = {name: value for name, value in fields.items() if getattr(self._project, name) != value}
        if not changed:
            return
        key = ("settings", tuple(sorted(changed)))
        self._before_change("修改项目设置", key)
        for name, value in changed.items():
            setattr(self._project, name, value)
        self._set_dirty(True)
        self.settingsChanged.emit()

    def edit_step(self, step: Step, **fields) -> None:
        """修改步骤的 enabled / note / round；参数请用 set_param。"""
        structural = "round" in fields and fields["round"] != step.round
        changed = {name: value for name, value in fields.items() if getattr(step, name) != value}
        if changed:
            if set(changed) == {"note"}:
                self._before_change(f"修改 {step.provider} 的备注", ("note", id(step)))
            elif set(changed) == {"enabled"}:
                self._before_change(f"{'启用' if changed['enabled'] else '停用'} {step.provider}")
            else:
                self._before_change(f"修改 {step.provider}")
            for name, value in changed.items():
                setattr(step, name, value)
            self._set_dirty(True)
            if structural:
                self.stepsChanged.emit()
            else:
                self.stepEdited.emit(step)

    def set_param(self, step: Step, name: str, value) -> None:
        if step.params.get(name) != value:
            self._before_change(f"修改 {step.provider} 的参数 {name}", ("param", id(step), name))
            step.params[name] = value
            self._set_dirty(True)
            self.stepEdited.emit(step)

    def add_step(self, provider: str, round_no=DEFAULT_ROUND, after: Step | None = None) -> Step:
        """添加步骤；round_no 省略时使用 provider 的默认轮次，None 表示每轮。"""
        step = Step.for_provider(provider)
        self._before_change(f"添加 {provider}")
        if round_no is not DEFAULT_ROUND:
            step.round = round_no
        steps = self._project.steps
        if after is not None and after in steps:
            steps.insert(steps.index(after) + 1, step)
        else:
            steps.append(step)
        self._set_dirty(True)
        self.stepsChanged.emit()
        return step

    def duplicate_step(self, step: Step) -> Step:
        copy = Step.from_json(step.to_json())
        self._before_change(f"复制 {step.provider}")
        self._project.steps.insert(self._project.steps.index(step) + 1, copy)
        self._set_dirty(True)
        self.stepsChanged.emit()
        return copy

    def remove_step(self, step: Step) -> None:
        self._before_change(f"删除 {step.provider}")
        self._project.steps.remove(step)
        self._set_dirty(True)
        self.stepsChanged.emit()

    def set_step_order(self, ordered: list[tuple[Step, int | None]]) -> None:
        """按界面上的新顺序重排步骤，并同步每个步骤所属的轮次。"""
        if {id(s) for s, _ in ordered} != {id(s) for s in self._project.steps} or len(ordered) != len(self._project.steps):
            raise ValueError("新顺序必须恰好包含现有的全部步骤")
        new_steps = [step for step, _ in ordered]
        changed = new_steps != self._project.steps or any(step.round != r for step, r in ordered)
        if changed:
            self._before_change("调整步骤顺序")
        for step, round_no in ordered:
            step.round = round_no
        self._project.steps[:] = new_steps
        if changed:
            self._set_dirty(True)
            self.stepsChanged.emit()

    def move_step(self, step: Step, offset: int) -> None:
        """在同一轮内上移 / 下移。"""
        same_round = [s for s in self._project.steps if s.round == step.round]
        position = same_round.index(step) + offset
        if not 0 <= position < len(same_round):
            return
        other = same_round[position]
        self._before_change(f"移动 {step.provider}")
        steps = self._project.steps
        i, j = steps.index(step), steps.index(other)
        steps[i], steps[j] = steps[j], steps[i]
        self._set_dirty(True)
        self.stepsChanged.emit()
