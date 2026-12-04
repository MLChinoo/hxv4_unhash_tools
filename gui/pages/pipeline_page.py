"""流水线页：左侧步骤树 + 工具栏，右侧为当前选中项的编辑区。"""
from __future__ import annotations

from collections import defaultdict

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QMenu,
    QScrollArea,
    QSplitter,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from core.project import Step
from gui.document import DEFAULT_ROUND, ProjectDocument
from gui.pages.step_editor import ProjectSettingsEditor, StepEditor
from gui.pages.step_tree import KIND_GROUP, KIND_SETTINGS, KIND_STEP, StepTree, round_label
from plaintext_providers import get_all_providers


def _scrollable(widget: QWidget) -> QScrollArea:
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setFrameShape(QScrollArea.Shape.NoFrame)
    area.setWidget(widget)
    return area


class PipelinePage(QWidget):
    title = "流水线"

    def __init__(self, document: ProjectDocument, parent=None):
        super().__init__(parent)
        self.document = document

        self.tree = StepTree(document)
        self.tree.selectionChangedTo.connect(self._show)

        self.add_button = QToolButton()
        self.add_button.setText("添加步骤")
        self.add_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.add_button.setMenu(self._build_add_menu())
        self.duplicate_button = self._tool_button("复制", self._duplicate)
        self.remove_button = self._tool_button("删除", self._remove)
        self.up_button = self._tool_button("上移", lambda: self._move(-1))
        self.down_button = self._tool_button("下移", lambda: self._move(1))
        self.refresh_button = self._tool_button("刷新状态", self.refresh)
        self.refresh_button.setToolTip("重新检查各步骤的输入文件是否存在")

        toolbar = QHBoxLayout()
        toolbar.setContentsMargins(0, 0, 0, 0)
        for button in (self.add_button, self.duplicate_button, self.remove_button, self.up_button, self.down_button):
            toolbar.addWidget(button)
        toolbar.addStretch(1)
        toolbar.addWidget(self.refresh_button)

        legend = QLabel(
            "<span style='color:#2e9d55'>●</span> 输入就绪　"
            "<span style='color:#d79b1c'>●</span> 输入尚未还原　"
            "<span style='color:#d0433b'>●</span> 配置有误　"
            "<span style='color:#9a9a9a'>●</span> 未启用"
        )
        legend.setStyleSheet("font-size: 11px;")

        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.addLayout(toolbar)
        left_layout.addWidget(self.tree, 1)
        left_layout.addWidget(legend)

        self.settings_editor = ProjectSettingsEditor(document)
        self.step_editor = StepEditor(document)
        self.group_info = QLabel()
        self.group_info.setWordWrap(True)
        self.group_info.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.editors = QStackedWidget()
        self.editors.addWidget(_scrollable(self.settings_editor))
        self.editors.addWidget(_scrollable(self.step_editor))
        self.editors.addWidget(self.group_info)

        splitter = QSplitter()
        splitter.addWidget(left)
        splitter.addWidget(self.editors)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([320, 680])

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(splitter)

        document.stepsChanged.connect(self._update_buttons)
        self._show(*self.tree.current_kind_and_object())

    def _tool_button(self, text: str, slot) -> QToolButton:
        button = QToolButton()
        button.setText(text)
        button.clicked.connect(slot)
        return button

    def _build_add_menu(self) -> QMenu:
        menu = QMenu(self)
        by_round: dict = defaultdict(list)
        for info in get_all_providers().values():
            by_round[info.default_round].append(info)
        rounds = sorted((r for r in by_round if r is not None)) + ([None] if None in by_round else [])
        for round_no in rounds:
            submenu = menu.addMenu(f"建议{round_label(round_no)}")
            for info in sorted(by_round[round_no], key=lambda i: i.name):
                action = submenu.addAction(info.name)
                action.setToolTip(info.summary)
                action.setStatusTip(info.summary)
                action.triggered.connect(lambda _=False, name=info.name: self.add_step(name))
            submenu.setToolTipsVisible(True)
        return menu

    # ---------- 操作 ----------

    def add_step(self, provider: str) -> Step:
        """加到当前选中的轮次；未选中轮次时使用 provider 的建议轮次。"""
        current_round = self.tree.current_round()
        round_no = DEFAULT_ROUND if current_round is False else current_round
        step = self.document.add_step(provider, round_no=round_no, after=self.tree.current_step())
        self.tree.rebuild(select=(KIND_STEP, step))
        return step

    def _duplicate(self) -> None:
        step = self.tree.current_step()
        if step is not None:
            copy = self.document.duplicate_step(step)
            self.tree.rebuild(select=(KIND_STEP, copy))

    def _remove(self) -> None:
        step = self.tree.current_step()
        if step is not None:
            self.document.remove_step(step)

    def _move(self, offset: int) -> None:
        step = self.tree.current_step()
        if step is not None:
            self.document.move_step(step, offset)

    def refresh(self) -> None:
        self.tree.refresh_statuses()
        self.step_editor.refresh_status()
        self.settings_editor.refresh_derived()

    # ---------- 显示 ----------

    def _show(self, kind, obj) -> None:
        if kind == KIND_STEP:
            self.step_editor.set_step(obj)
            self.editors.setCurrentIndex(1)
        elif kind == KIND_GROUP:
            steps = [s for s in self.document.project.steps if s.round == obj]
            text = f"<h3>{round_label(obj)}</h3>"
            if obj is None:
                text += "<p>这些步骤会在每一轮的最后执行，例如为所有明文补充小写副本。</p>"
            else:
                text += f"<p>本轮共 {len(steps)} 个步骤，{sum(s.enabled for s in steps)} 个启用。</p>"
                text += "<p>同一轮内按列表顺序执行。完成一轮的重命名后，后续轮次才能读取被还原出来的文件。</p>"
            text += "<p>选中此分组时添加的步骤会放进这一轮；也可以把步骤拖到其它轮次。</p>"
            self.group_info.setText(text)
            self.editors.setCurrentIndex(2)
        else:
            self.editors.setCurrentIndex(0)
        self._update_buttons()

    def _update_buttons(self) -> None:
        has_step = self.tree.current_step() is not None
        for button in (self.duplicate_button, self.remove_button, self.up_button, self.down_button):
            button.setEnabled(has_step)
