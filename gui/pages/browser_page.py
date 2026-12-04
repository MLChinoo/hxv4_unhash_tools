"""目录浏览页：以树形展示解包目录，哈希名置灰，标注每个目录的还原比例，帮助找出还原不完整的地方。"""
from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QAbstractItemModel, QModelIndex, QSortFilterProxyModel, Qt, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QStyle,
    QTreeView,
    QVBoxLayout,
    QWidget,
)

from core.hashing import is_file_hash
from core.hxnames import HxNamesTable
from core.scan import DirNode, scan_tree, stats_of
from gui.document import ProjectDocument
from gui.runner import PipelineRunner


SORT_ROLE = Qt.ItemDataRole.UserRole + 10
HASHED_COLOR = QColor("#9a9a9a")


@dataclass(eq=False)
class FileItem:
    name: str
    parent: DirNode

    @property
    def hashed(self) -> bool:
        return is_file_hash(self.name)

    @property
    def rel(self) -> str:
        return f"{self.parent.rel}/{self.name}" if self.parent.rel else self.name


class DirTreeModel(QAbstractItemModel):
    HEADERS = ("名称", "还原进度", "哈希项", "总项数", "HxNames 中的明文")

    def __init__(self, parent=None):
        super().__init__(parent)
        self.root: DirNode | None = None
        self.table: HxNamesTable | None = None
        self._children: dict[int, list] = {}
        self._parents: dict[int, object] = {}
        style = QApplication.style()
        self._dir_icon = style.standardIcon(QStyle.StandardPixmap.SP_DirIcon)
        self._file_icon = style.standardIcon(QStyle.StandardPixmap.SP_FileIcon)

    def set_tree(self, root: DirNode | None, table: HxNamesTable | None) -> None:
        self.beginResetModel()
        self.root, self.table = root, table
        self._children.clear()
        self._parents.clear()
        self.endResetModel()

    # ---------- 结构 ----------

    def _kids(self, node: DirNode) -> list:
        key = id(node)
        if key not in self._children:
            kids = list(node.dirs) + [FileItem(name, node) for name in node.files]
            for kid in kids:
                self._parents[id(kid)] = node
            self._children[key] = kids
        return self._children[key]

    def _item(self, index: QModelIndex):
        return index.internalPointer() if index.isValid() else self.root

    def index(self, row: int, column: int, parent=QModelIndex()) -> QModelIndex:
        node = self._item(parent)
        if not isinstance(node, DirNode):
            return QModelIndex()
        kids = self._kids(node)
        if not 0 <= row < len(kids):
            return QModelIndex()
        return self.createIndex(row, column, kids[row])

    def parent(self, index: QModelIndex = QModelIndex()) -> QModelIndex:
        if not index.isValid():
            return QModelIndex()
        parent = self._parents.get(id(index.internalPointer()))
        if parent is None or parent is self.root:
            return QModelIndex()
        grand = self._parents.get(id(parent), self.root)
        return self.createIndex(self._kids(grand).index(parent), 0, parent)

    def rowCount(self, parent=QModelIndex()) -> int:
        if self.root is None or (parent.isValid() and parent.column() != 0):
            return 0
        node = self._item(parent)
        return len(self._kids(node)) if isinstance(node, DirNode) else 0

    def columnCount(self, parent=QModelIndex()) -> int:
        return len(self.HEADERS)

    def hasChildren(self, parent=QModelIndex()) -> bool:
        node = self._item(parent)
        return isinstance(node, DirNode) and bool(node.dirs or node.files)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return self.HEADERS[section]
        return None

    # ---------- 数据 ----------

    def known_name(self, item) -> str | None:
        if self.table is None or not item.hashed:
            return None
        if isinstance(item, DirNode):
            return self.table.name_for_path_hash(item.name)
        return self.table.name_for_file_hash(item.name)

    def data(self, index: QModelIndex, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        item = index.internalPointer()
        column = index.column()
        is_dir = isinstance(item, DirNode)

        if role == Qt.ItemDataRole.DisplayRole:
            if column == 0:
                return item.name
            if column == 1:
                if is_dir:
                    return f"{item.restored_ratio:.1%}"
                return "哈希名" if item.hashed else "已还原"
            if column == 2 and is_dir:
                return f"{item.hashed_files + item.hashed_dirs:,}"
            if column == 3 and is_dir:
                return f"{item.total_files + item.total_dirs:,}"
            if column == 4:
                return self.known_name(item) or ""
        elif role == SORT_ROLE:
            if column == 0:
                return (0 if is_dir else 1, item.name.lower())
            if column == 1:
                return item.restored_ratio if is_dir else (0.0 if item.hashed else 1.0)
            if column == 2:
                return item.hashed_files + item.hashed_dirs if is_dir else int(item.hashed)
            if column == 3:
                return item.total_files + item.total_dirs if is_dir else 1
            return self.known_name(item) or ""
        elif role == Qt.ItemDataRole.ForegroundRole and column == 0 and item.hashed:
            return HASHED_COLOR
        elif role == Qt.ItemDataRole.DecorationRole and column == 0:
            return self._dir_icon if is_dir else self._file_icon
        elif role == Qt.ItemDataRole.ToolTipRole:
            return item.rel
        elif role == Qt.ItemDataRole.TextAlignmentRole and column in (1, 2, 3):
            return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        return None

    def index_for_rel(self, rel: str) -> QModelIndex:
        """按相对路径找到条目（目录或文件）。"""
        if self.root is None:
            return QModelIndex()
        index = QModelIndex()
        node = self.root
        for part in [p for p in rel.strip("/").split("/") if p]:
            if not isinstance(node, DirNode):
                return QModelIndex()
            kids = self._kids(node)
            row = next((i for i, kid in enumerate(kids) if kid.name == part), None)
            if row is None:
                return QModelIndex()
            index = self.index(row, 0, index)
            node = kids[row]
        return index


class DirTreeFilter(QSortFilterProxyModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.only_hashed = False
        self.text = ""
        self.setRecursiveFilteringEnabled(True)
        self.setSortRole(SORT_ROLE)

    def set_filters(self, only_hashed: bool, text: str) -> None:
        def change():
            self.only_hashed, self.text = only_hashed, text.strip().lower()
        if hasattr(self, "beginFilterChange"):  # Qt 6.10+
            self.beginFilterChange()
            change()
            self.endFilterChange(QSortFilterProxyModel.Direction.Rows)
        else:
            change()
            self.invalidateFilter()

    def filterAcceptsRow(self, row: int, parent: QModelIndex) -> bool:
        index = self.sourceModel().index(row, 0, parent)
        item = index.internalPointer()
        if self.only_hashed:
            if isinstance(item, DirNode):
                if not item.hashed and not item.hashed_files and not item.hashed_dirs:
                    return False
            elif not item.hashed:
                return False
        if self.text:
            known = self.sourceModel().known_name(item) or ""
            return self.text in item.name.lower() or self.text in known.lower()
        return True

    def lessThan(self, left: QModelIndex, right: QModelIndex) -> bool:
        return self.sourceModel().data(left, SORT_ROLE) < self.sourceModel().data(right, SORT_ROLE)


class BrowserPage(QWidget):
    title = "目录浏览"

    def __init__(self, document: ProjectDocument, runner: PipelineRunner, parent=None):
        super().__init__(parent)
        self.document = document
        self.runner = runner
        self.tree: DirNode | None = None
        self.stale = True

        self.summary = QLabel()
        self.summary.setWordWrap(True)
        self.rescan_button = QPushButton("重新扫描")
        self.rescan_button.clicked.connect(self.rescan)
        self.only_hashed = QCheckBox("只看仍有哈希名的项")
        self.search = QLineEdit()
        self.search.setPlaceholderText("按名称或 HxNames 中的明文搜索")
        self.search.setClearButtonEnabled(True)
        self.only_hashed.toggled.connect(self._apply_filters)
        self.search.textChanged.connect(self._apply_filters)

        top = QHBoxLayout()
        top.addWidget(self.only_hashed)
        top.addWidget(self.search, 1)
        top.addWidget(self.rescan_button)

        self.model = DirTreeModel(self)
        self.proxy = DirTreeFilter(self)
        self.proxy.setSourceModel(self.model)
        self.view = QTreeView()
        self.view.setModel(self.proxy)
        self.view.setSortingEnabled(True)
        self.view.sortByColumn(0, Qt.SortOrder.AscendingOrder)
        self.view.setUniformRowHeights(True)
        self.view.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        header = self.view.header()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        header.resizeSection(0, 420)
        for column in (1, 2, 3):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        header.setStretchLastSection(True)
        self.view.selectionModel().currentChanged.connect(self._on_current)
        self.view.doubleClicked.connect(self._open_in_file_manager)

        self.details = QLabel()
        self.details.setWordWrap(True)
        self.details.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.summary)
        layout.addLayout(top)
        layout.addWidget(self.view, 1)
        layout.addWidget(self.details)

        document.projectReplaced.connect(self.mark_stale)
        document.settingsChanged.connect(self.mark_stale)
        document.pathChanged.connect(self.mark_stale)
        runner.applyFinished.connect(lambda *_: self.mark_stale())
        self.summary.setText("切换到此页时会扫描解包目录。")

    # ---------- 扫描 ----------

    def mark_stale(self) -> None:
        self.stale = True
        if self.isVisible():
            self.rescan()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if self.stale:
            self.rescan()

    def rescan(self) -> bool:
        if self.runner.is_running:
            self.summary.setText("正在预览或重命名，完成后再扫描。")
            return False
        project = self.document.project
        root = project.resolved_rename_dir()
        if root is None or not root.is_dir():
            self.tree = None
            self.model.set_tree(None, None)
            self.summary.setText("解包输出目录未设置或不存在，请在「流水线 → 项目设置」中填写。")
            self.stale = False
            return False

        QGuiApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            self.tree = scan_tree(root)
            try:
                table = HxNamesTable.load(project.resolved_hxnames_file())
            except (OSError, ValueError):
                table = None
        finally:
            QGuiApplication.restoreOverrideCursor()
        self.model.set_tree(self.tree, table)
        self._apply_filters()
        stats = stats_of(self.tree)
        self.summary.setText(
            f"<b>{root}</b><br>"
            f"文件 {stats.restored_files:,}/{stats.total_files:,} 已还原（{stats.file_ratio:.1%}），"
            f"目录 {stats.restored_dirs:,}/{stats.total_dirs:,} 已还原（{stats.dir_ratio:.1%}）。"
            "灰色为仍是哈希名的项；双击可在文件管理器中打开。"
        )
        self.stale = False
        return True

    def _apply_filters(self) -> None:
        self.proxy.set_filters(self.only_hashed.isChecked(), self.search.text())
        if self.only_hashed.isChecked() or self.search.text():
            self.view.expandToDepth(1)

    # ---------- 选中 ----------

    def reveal(self, rel: str) -> bool:
        """展开并选中某个相对路径（来自概览页的「目录」链接）。"""
        if self.stale:
            self.rescan()
        source = self.model.index_for_rel(rel)
        if not source.isValid():
            return False
        if not self.proxy.mapFromSource(source).isValid():
            self.only_hashed.setChecked(False)
            self.search.clear()
        index = self.proxy.mapFromSource(source)
        parent = index.parent()
        while parent.isValid():
            self.view.expand(parent)
            parent = parent.parent()
        self.view.setCurrentIndex(index)
        self.view.scrollTo(index, QAbstractItemView.ScrollHint.PositionAtCenter)
        return True

    def _on_current(self, current: QModelIndex, _previous) -> None:
        if not current.isValid():
            self.details.clear()
            return
        item = self.proxy.mapToSource(current).internalPointer()
        lines = [f"<b>{item.rel}</b>"]
        if item.hashed:
            known = self.model.known_name(item)
            if known:
                lines.append(f"HxNames 中已有明文「{known}」：在「预览与执行」中预览并执行即可还原。")
            else:
                lines.append("尚无对应明文。可在「HxNames」页手动计算并加入，或为流水线补充相应的来源。")
        if isinstance(item, DirNode):
            lines.append(
                f"子树中：文件 {item.total_files - item.hashed_files:,}/{item.total_files:,} 已还原，"
                f"目录 {item.total_dirs - item.hashed_dirs:,}/{item.total_dirs:,} 已还原"
            )
        self.details.setText("<br>".join(lines))

    def _open_in_file_manager(self, index: QModelIndex) -> None:
        root = self.document.project.resolved_rename_dir()
        if root is None or not index.isValid():
            return
        item = self.proxy.mapToSource(index).internalPointer()
        target = root / item.rel
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(target if isinstance(item, DirNode) else target.parent)))
