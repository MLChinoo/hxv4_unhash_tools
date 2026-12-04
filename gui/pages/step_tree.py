"""流水线步骤树：顶部是「项目设置」，下面按轮次分组列出步骤，可勾选启用、拖动排序或换轮次。"""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QAbstractItemView, QTreeWidget, QTreeWidgetItem

from core.project import STATUS_DISABLED, STATUS_INVALID, STATUS_READY, STATUS_WAITING, Step
from gui.document import ProjectDocument
from plaintext_providers import get_provider


KIND_ROLE = Qt.ItemDataRole.UserRole
OBJECT_ROLE = Qt.ItemDataRole.UserRole + 1

KIND_SETTINGS = "settings"
KIND_GROUP = "group"
KIND_STEP = "step"

STATUS_COLORS = {
    STATUS_READY: "#2e9d55",
    STATUS_WAITING: "#d79b1c",
    STATUS_INVALID: "#d0433b",
    STATUS_DISABLED: "#9a9a9a",
}
STATUS_TEXT = {
    STATUS_READY: "输入就绪",
    STATUS_WAITING: "输入文件尚未还原",
    STATUS_INVALID: "配置有误",
    STATUS_DISABLED: "未启用",
}

_icon_cache: dict[str, QIcon] = {}


def status_icon(status: str) -> QIcon:
    if status not in _icon_cache:
        pixmap = QPixmap(12, 12)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(STATUS_COLORS[status]))
        painter.drawEllipse(2, 2, 8, 8)
        painter.end()
        _icon_cache[status] = QIcon(pixmap)
    return _icon_cache[status]


def round_label(round_no: int | None) -> str:
    return "每轮最后执行" if round_no is None else f"第 {round_no} 轮"


class StepTree(QTreeWidget):
    # (kind, 对象)：kind 为 settings / group / step；group 的对象是轮次（int 或 None）
    selectionChangedTo = Signal(str, object)

    def __init__(self, document: ProjectDocument, parent=None):
        super().__init__(parent)
        self.document = document
        self.setHeaderHidden(True)
        self.setRootIsDecorated(False)
        self.setIndentation(14)
        self.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.invisibleRootItem().setFlags(Qt.ItemFlag.ItemIsEnabled)

        self._rebuilding = False
        self.currentItemChanged.connect(self._on_current_changed)
        self.itemChanged.connect(self._on_item_changed)

        document.projectReplaced.connect(lambda: self.rebuild(select=KIND_SETTINGS))
        document.stepsChanged.connect(self.rebuild)
        document.stepEdited.connect(self.refresh_step)
        document.settingsChanged.connect(self.refresh_statuses)
        self.rebuild(select=KIND_SETTINGS)

    # ---------- 查询 ----------

    def current_kind_and_object(self) -> tuple[str | None, object]:
        item = self.currentItem()
        if item is None:
            return None, None
        return item.data(0, KIND_ROLE), item.data(0, OBJECT_ROLE)

    def current_step(self) -> Step | None:
        kind, obj = self.current_kind_and_object()
        return obj if kind == KIND_STEP else None

    def current_round(self):
        """当前选中位置所属的轮次，用于「添加步骤」的默认位置；未选中轮次时返回 False。"""
        kind, obj = self.current_kind_and_object()
        if kind == KIND_STEP:
            return obj.round
        if kind == KIND_GROUP:
            return obj
        return False

    def step_items(self) -> list[QTreeWidgetItem]:
        items = []
        for i in range(self.topLevelItemCount()):
            group = self.topLevelItem(i)
            items.extend(group.child(j) for j in range(group.childCount()))
        return items

    def group_item(self, round_no) -> QTreeWidgetItem | None:
        for i in range(self.topLevelItemCount()):
            item = self.topLevelItem(i)
            if item.data(0, KIND_ROLE) == KIND_GROUP and item.data(0, OBJECT_ROLE) == round_no:
                return item
        return None

    def item_for_step(self, step: Step) -> QTreeWidgetItem | None:
        return next((item for item in self.step_items() if item.data(0, OBJECT_ROLE) is step), None)

    # ---------- 构建 ----------

    def rebuild(self, select=None) -> None:
        """按项目重新生成整棵树，尽量保持原来的选中项。"""
        previous = select or self.current_kind_and_object()
        project = self.document.project
        self._rebuilding = True
        self.clear()

        settings = QTreeWidgetItem(["项目设置与初始明文"])
        settings.setData(0, KIND_ROLE, KIND_SETTINGS)
        settings.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
        font = settings.font(0)
        font.setBold(True)
        settings.setFont(0, font)
        self.addTopLevelItem(settings)

        last_round = max(project.rounds(), default=0)
        # 多显示一个空的下一轮，作为拖入新轮次的目标
        for round_no in [*range(1, last_round + 2), None]:
            group = QTreeWidgetItem()
            group.setData(0, KIND_ROLE, KIND_GROUP)
            group.setData(0, OBJECT_ROLE, round_no)
            group.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsDropEnabled)
            group.setForeground(0, QColor("#777777"))
            self.addTopLevelItem(group)
            for step in project.steps:
                if step.round == round_no:
                    group.addChild(self._make_step_item(step))
            group.setExpanded(True)
            self._update_group_label(group)

        self._rebuilding = False
        self._restore_selection(previous)

    def _make_step_item(self, step: Step) -> QTreeWidgetItem:
        item = QTreeWidgetItem([step.provider])
        item.setData(0, KIND_ROLE, KIND_STEP)
        item.setData(0, OBJECT_ROLE, step)
        item.setFlags(
            Qt.ItemFlag.ItemIsEnabled
            | Qt.ItemFlag.ItemIsSelectable
            | Qt.ItemFlag.ItemIsDragEnabled
            | Qt.ItemFlag.ItemIsUserCheckable
        )
        self._update_step_item(item)
        return item

    def _update_group_label(self, group: QTreeWidgetItem) -> None:
        round_no = group.data(0, OBJECT_ROLE)
        count = group.childCount()
        if count:
            text = f"{round_label(round_no)} · {count} 步"
        elif round_no is None:
            text = f"{round_label(round_no)}（拖入步骤）"
        else:
            text = f"{round_label(round_no)}（拖入步骤以新建）"
        group.setText(0, text)

    def _update_step_item(self, item: QTreeWidgetItem) -> None:
        step: Step = item.data(0, OBJECT_ROLE)
        project = self.document.project
        status, messages = project.step_status(step)
        prerequisites = project.missing_prerequisites(step) if step.enabled else []

        was = self._rebuilding
        self._rebuilding = True
        item.setCheckState(0, Qt.CheckState.Checked if step.enabled else Qt.CheckState.Unchecked)
        item.setIcon(0, status_icon(status))
        item.setForeground(0, QColor("#9a9a9a") if not step.enabled else self.palette().text().color())
        info = get_provider(step.provider)
        tooltip = [step.provider, info.summary if info else "", f"状态：{STATUS_TEXT[status]}", *messages]
        if prerequisites:
            tooltip.append("需要先在更早的轮次运行：" + "、".join(prerequisites))
        item.setToolTip(0, "\n".join(line for line in tooltip if line))
        item.setData(0, Qt.ItemDataRole.AccessibleDescriptionRole, STATUS_TEXT[status])
        self._rebuilding = was

    def refresh_step(self, step: Step) -> None:
        item = self.item_for_step(step)
        if item is not None:
            self._update_step_item(item)

    def refresh_statuses(self) -> None:
        for item in self.step_items():
            self._update_step_item(item)

    def _restore_selection(self, previous) -> None:
        kind, obj = previous if isinstance(previous, tuple) else (previous, None)
        target = None
        if kind == KIND_STEP:
            target = self.item_for_step(obj)
        elif kind == KIND_GROUP:
            target = self.group_item(obj)
        if target is None:
            target = self.topLevelItem(0)
        self.setCurrentItem(target)
        self._on_current_changed(target, None)

    # ---------- 交互 ----------

    def _on_current_changed(self, current, _previous) -> None:
        if self._rebuilding or current is None:
            return
        self.selectionChangedTo.emit(current.data(0, KIND_ROLE), current.data(0, OBJECT_ROLE))

    def _on_item_changed(self, item: QTreeWidgetItem, _column: int) -> None:
        if self._rebuilding or item.data(0, KIND_ROLE) != KIND_STEP:
            return
        enabled = item.checkState(0) == Qt.CheckState.Checked
        step: Step = item.data(0, OBJECT_ROLE)
        if step.enabled != enabled:
            self.document.edit_step(step, enabled=enabled)

    def dropEvent(self, event) -> None:
        moved = self.current_step()
        super().dropEvent(event)
        self.sync_order_from_tree(select=moved)

    def sync_order_from_tree(self, select: Step | None = None) -> None:
        """把树中（拖动后）的顺序和分组写回项目。"""
        ordered = []
        for i in range(self.topLevelItemCount()):
            group = self.topLevelItem(i)
            if group.data(0, KIND_ROLE) != KIND_GROUP:
                continue
            round_no = group.data(0, OBJECT_ROLE)
            ordered.extend((group.child(j).data(0, OBJECT_ROLE), round_no) for j in range(group.childCount()))
        self.document.set_step_order(ordered)
        if select is not None:
            self._restore_selection((KIND_STEP, select))
