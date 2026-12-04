"""HxNames 页：查看和搜索当前项目的 HxNames.lst，并可手动输入明文、即时计算哈希后加入。"""
from __future__ import annotations

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QSortFilterProxyModel, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFontDatabase
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTableView,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.hashing import get_file_hash, get_path_hash
from core.hxnames import (
    KIND_FILE,
    KIND_PATH,
    HxNamesTable,
    check_filename,
    check_pathname,
    guess_kind,
    normalize_name,
)
from gui.document import ProjectDocument
from gui.runner import PipelineRunner


KIND_TEXT = {KIND_PATH: "目录", KIND_FILE: "文件"}
FILTER_ALL = "全部"
FILTER_PATHS = "仅目录"
FILTER_FILES = "仅文件"


class HxNamesModel(QAbstractTableModel):
    HEADERS = ("类型", "哈希", "明文")

    def __init__(self, parent=None):
        super().__init__(parent)
        self.rows: list[tuple[str, str, str]] = []
        self.mono = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)

    def set_table(self, table: HxNamesTable | None) -> None:
        self.beginResetModel()
        self.rows = []
        if table is not None:
            self.rows += [(KIND_PATH, h, n) for n, h in table.path_hash_by_name.items()]
            self.rows += [(KIND_FILE, h, n) for n, h in table.file_hash_by_name.items()]
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.HEADERS)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return self.HEADERS[section]
        return None

    def data(self, index: QModelIndex, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        kind, hx_hash, name = self.rows[index.row()]
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.ToolTipRole):
            return (KIND_TEXT[kind], hx_hash, name)[index.column()]
        if role == Qt.ItemDataRole.FontRole and index.column() == 1:
            return self.mono
        return None


class HxNamesFilter(QSortFilterProxyModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.kind = FILTER_ALL
        self.text = ""

    def set_filters(self, kind: str, text: str) -> None:
        def change():
            self.kind, self.text = kind, text.strip().lower()
        if hasattr(self, "beginFilterChange"):  # Qt 6.10+
            self.beginFilterChange()
            change()
            self.endFilterChange(QSortFilterProxyModel.Direction.Rows)
        else:
            change()
            self.invalidateFilter()

    def filterAcceptsRow(self, row: int, parent: QModelIndex) -> bool:
        kind, hx_hash, name = self.sourceModel().rows[row]
        if self.kind == FILTER_PATHS and kind != KIND_PATH:
            return False
        if self.kind == FILTER_FILES and kind != KIND_FILE:
            return False
        return not self.text or self.text in name.lower() or self.text in hx_hash.lower()


class HxNamesPage(QWidget):
    title = "HxNames"
    # HxNames 文件被本页修改后发出，目录浏览等页面据此刷新
    hxnamesChanged = Signal()

    def __init__(self, document: ProjectDocument, runner: PipelineRunner, parent=None):
        super().__init__(parent)
        self.document = document
        self.runner = runner
        self.table: HxNamesTable | None = None
        self.stale = True

        # ---- 现有条目 ----
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        self.kind_filter = QComboBox()
        self.kind_filter.addItems((FILTER_ALL, FILTER_PATHS, FILTER_FILES))
        self.search = QLineEdit()
        self.search.setPlaceholderText("按明文或哈希搜索（可粘贴哈希反查明文）")
        self.search.setClearButtonEnabled(True)
        self.count = QLabel()
        self.reload_button = QPushButton("重新读取")
        self.reload_button.clicked.connect(self.reload)
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(200)
        self._search_timer.timeout.connect(self._apply_filters)
        self.search.textChanged.connect(lambda _: self._search_timer.start())
        self.kind_filter.currentIndexChanged.connect(self._apply_filters)

        filters = QHBoxLayout()
        filters.addWidget(self.kind_filter)
        filters.addWidget(self.search, 1)
        filters.addWidget(self.count)
        filters.addWidget(self.reload_button)

        self.model = HxNamesModel(self)
        self.proxy = HxNamesFilter(self)
        self.proxy.setSourceModel(self.model)
        self.view = QTableView()
        self.view.setModel(self.proxy)
        self.view.setSortingEnabled(True)
        self.view.sortByColumn(2, Qt.SortOrder.AscendingOrder)
        self.view.verticalHeader().setVisible(False)
        self.view.verticalHeader().setDefaultSectionSize(self.fontMetrics().height() + 8)
        self.view.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.view.setWordWrap(False)
        header = self.view.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)
        header.resizeSection(1, 470)
        header.setStretchLastSection(True)
        self._mono = self.model.mono

        table_box = QWidget()
        table_layout = QVBoxLayout(table_box)
        table_layout.setContentsMargins(0, 0, 0, 0)
        table_layout.addWidget(self.summary)
        table_layout.addLayout(filters)
        table_layout.addWidget(self.view, 1)

        # ---- 手动计算 ----
        self.input = QPlainTextEdit()
        self.input.setPlaceholderText("每行一个明文。以 / 结尾的按目录名计算（如 bgimage/），其余按文件名计算（如 bg01a.png）。")
        self.input.setMaximumHeight(self.fontMetrics().height() * 4 + 12)
        self.input.textChanged.connect(self.recalculate)
        self.results = QTableWidget(0, 4)
        self.results.setHorizontalHeaderLabels(("类型", "明文", "哈希", "状态"))
        self.results.verticalHeader().setVisible(False)
        self.results.verticalHeader().setDefaultSectionSize(self.fontMetrics().height() + 8)
        self.results.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        results_header = self.results.horizontalHeader()
        results_header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        results_header.setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)
        results_header.resizeSection(1, 220)
        results_header.setSectionResizeMode(2, QHeaderView.ResizeMode.Interactive)
        results_header.resizeSection(2, 470)
        results_header.setStretchLastSection(True)
        self.add_button = QPushButton("加入 HxNames")
        self.add_button.clicked.connect(self.add_to_hxnames)
        self.add_status = QLabel()
        self.add_status.setWordWrap(True)
        add_row = QHBoxLayout()
        add_row.addWidget(self.add_button)
        add_row.addWidget(self.add_status, 1)

        calc_box = QGroupBox("手动计算哈希")
        calc_layout = QVBoxLayout(calc_box)
        calc_layout.addWidget(self.input)
        calc_layout.addWidget(self.results, 1)
        calc_layout.addLayout(add_row)

        splitter = QSplitter(Qt.Orientation.Vertical)
        splitter.addWidget(table_box)
        splitter.addWidget(calc_box)
        splitter.setSizes([380, 380])

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(splitter)

        self._pending: list[tuple[str, str, str]] = []  # (kind, name, hash) 可加入的新条目
        document.projectReplaced.connect(self.mark_stale)
        document.settingsChanged.connect(self.mark_stale)
        document.pathChanged.connect(self.mark_stale)
        runner.applyFinished.connect(lambda *_: self.mark_stale())
        runner.started.connect(lambda _: self._update_add_button())
        runner.stopped.connect(lambda _: self._update_add_button())
        self.recalculate()

    # ---------- 读取 ----------

    def mark_stale(self) -> None:
        self.stale = True
        if self.isVisible():
            self.reload()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if self.stale:
            self.reload()

    def reload(self) -> None:
        path = self.document.project.resolved_hxnames_file()
        try:
            self.table = HxNamesTable.load(path)
            error = None
        except (OSError, ValueError) as exc:
            self.table, error = None, str(exc)
        self.model.set_table(self.table)
        self._apply_filters()
        if error:
            self.summary.setText(f"<span style='color:#c4372f'>无法读取 {path}：{error}</span>")
        elif not path.is_file():
            self.summary.setText(f"{path}<br>文件尚不存在，第一次执行重命名或手动加入条目时会创建。")
        else:
            self.summary.setText(
                f"{path}<br>共 {len(self.table):,} 条：目录 {len(self.table.path_hash_by_name):,}，"
                f"文件 {len(self.table.file_hash_by_name):,}"
            )
        self.stale = False
        self.recalculate()

    def _apply_filters(self) -> None:
        self.proxy.set_filters(self.kind_filter.currentText(), self.search.text())
        shown, total = self.proxy.rowCount(), self.model.rowCount()
        self.count.setText(f"{shown:,} / {total:,}" if shown != total else f"{total:,} 条")

    # ---------- 手动计算 ----------

    def recalculate(self) -> None:
        names = []
        for line in self.input.toPlainText().splitlines():
            name = normalize_name(line)
            if name and name not in names:
                names.append(name)
        self.results.setRowCount(len(names))
        self._pending = []
        for row, name in enumerate(names):
            kind = guess_kind(name)
            problem = check_pathname(name) if kind == KIND_PATH else check_filename(name)
            hx_hash = "" if problem else (get_path_hash(name) if kind == KIND_PATH else get_file_hash(name))
            existing = None
            if self.table is not None and not problem:
                mapping = self.table.path_hash_by_name if kind == KIND_PATH else self.table.file_hash_by_name
                existing = name in mapping
            if problem:
                status, color = problem, "#c4372f"
            elif existing:
                status, color = "已在 HxNames 中", "#777777"
            else:
                status, color = "新条目", "#2e7d46"
                self._pending.append((kind, name, hx_hash))
            cells = (KIND_TEXT[kind], name, hx_hash, status)
            for column, text in enumerate(cells):
                item = QTableWidgetItem(text)
                item.setToolTip(text)
                if column == 2:
                    item.setFont(self._mono)
                if column == 3:
                    item.setForeground(QColor(color))
                self.results.setItem(row, column, item)
        self._update_add_button()

    def _update_add_button(self) -> None:
        count = len(self._pending)
        self.add_button.setText(f"加入 HxNames（{count} 条新）" if count else "加入 HxNames")
        self.add_button.setEnabled(bool(count) and not self.runner.is_running)

    def add_to_hxnames(self) -> bool:
        if not self._pending or self.runner.is_running:
            return False
        path = self.document.project.resolved_hxnames_file()
        try:
            table = HxNamesTable.load(path)  # 以磁盘上的最新内容为准
            pathnames = [name for kind, name, _ in self._pending if kind == KIND_PATH]
            filenames = [name for kind, name, _ in self._pending if kind == KIND_FILE]
            added = table.add_names(pathnames, filenames)
            table.save(path)
        except (OSError, ValueError) as error:
            self.add_status.setText(f"<span style='color:#c4372f'>保存失败：{error}</span>")
            return False
        self.add_status.setText(
            f"已加入 {added.total} 条。到「预览与执行」中预览即可看到对应的重命名。"
        )
        self.reload()
        self.hxnamesChanged.emit()
        return True
