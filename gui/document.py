"""当前打开的项目及其修改状态。界面对项目的所有修改都经由这里，以便统一标记「未保存」并通知各页面。"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QObject, Signal

from core.project import Project, Step, new_project_from_template


DEFAULT_ROUND = object()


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

    def __init__(self, parent=None):
        super().__init__(parent)
        self._project = Project(name="未命名项目")
        self._dirty = False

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
        self._set_dirty(False)
        return saved

    # ---------- 修改 ----------

    def update_settings(self, **fields) -> None:
        changed = False
        for name, value in fields.items():
            if not hasattr(self._project, name):
                raise AttributeError(name)
            if getattr(self._project, name) != value:
                setattr(self._project, name, value)
                changed = True
        if changed:
            self._set_dirty(True)
            self.settingsChanged.emit()

    def edit_step(self, step: Step, **fields) -> None:
        """修改步骤的 enabled / note / round；参数请用 set_param。"""
        structural = "round" in fields and fields["round"] != step.round
        changed = structural
        for name, value in fields.items():
            if getattr(step, name) != value:
                setattr(step, name, value)
                changed = True
        if changed:
            self._set_dirty(True)
            if structural:
                self.stepsChanged.emit()
            else:
                self.stepEdited.emit(step)

    def set_param(self, step: Step, name: str, value) -> None:
        if step.params.get(name) != value:
            step.params[name] = value
            self._set_dirty(True)
            self.stepEdited.emit(step)

    def add_step(self, provider: str, round_no=DEFAULT_ROUND, after: Step | None = None) -> Step:
        """添加步骤；round_no 省略时使用 provider 的默认轮次，None 表示每轮。"""
        step = Step.for_provider(provider)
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
        self._project.steps.insert(self._project.steps.index(step) + 1, copy)
        self._set_dirty(True)
        self.stepsChanged.emit()
        return copy

    def remove_step(self, step: Step) -> None:
        self._project.steps.remove(step)
        self._set_dirty(True)
        self.stepsChanged.emit()

    def set_step_order(self, ordered: list[tuple[Step, int | None]]) -> None:
        """按界面上的新顺序重排步骤，并同步每个步骤所属的轮次。"""
        if {id(s) for s, _ in ordered} != {id(s) for s in self._project.steps} or len(ordered) != len(self._project.steps):
            raise ValueError("新顺序必须恰好包含现有的全部步骤")
        new_steps = [step for step, _ in ordered]
        changed = new_steps != self._project.steps or any(step.round != r for step, r in ordered)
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
        steps = self._project.steps
        i, j = steps.index(step), steps.index(other)
        steps[i], steps[j] = steps[j], steps[i]
        self._set_dirty(True)
        self.stepsChanged.emit()
