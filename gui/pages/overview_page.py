"""概览页：当前项目的还原进度、每轮执行的历史曲线，以及哈希文件最多的目录。"""
from __future__ import annotations

from PySide6.QtCharts import QChart, QChartView, QLineSeries, QScatterSeries, QValueAxis
from PySide6.QtCore import QMargins, Qt, Signal
from PySide6.QtGui import QFont, QGuiApplication, QPainter
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.history import HistoryEntry, history_path_for, load_history
from core.hxnames import HxNamesTable
from core.scan import DirNode, ScanStats, scan_tree, stats_of, top_hashed_dirs
from gui.document import ProjectDocument
from gui.runner import PipelineRunner


TOP_DIR_LIMIT = 15
REL_ROLE = Qt.ItemDataRole.UserRole + 1


class MetricCard(QFrame):
    def __init__(self, title: str, parent=None):
        super().__init__(parent)
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.title = QLabel(title)
        self.value = QLabel("—")
        font = QFont(self.value.font())
        font.setPointSizeF(font.pointSizeF() * 1.8)
        font.setBold(True)
        self.value.setFont(font)
        self.detail = QLabel()
        self.detail.setWordWrap(True)
        text = self.palette().color(self.foregroundRole())
        self.title.setStyleSheet(f"color: rgba({text.red()}, {text.green()}, {text.blue()}, 170)")
        self.detail.setStyleSheet(self.title.styleSheet())
        layout = QVBoxLayout(self)
        layout.setSpacing(2)
        layout.addWidget(self.title)
        layout.addWidget(self.value)
        layout.addWidget(self.detail)

    def set(self, value: str, detail: str = "") -> None:
        self.value.setText(value)
        self.detail.setText(detail)


class OverviewPage(QWidget):
    title = "概览"
    # 双击「哈希文件最多的目录」中的一项时发出，参数为相对解包目录的路径
    openDirectory = Signal(str)

    def __init__(self, document: ProjectDocument, runner: PipelineRunner, parent=None):
        super().__init__(parent)
        self.document = document
        self.runner = runner
        self.tree: DirNode | None = None
        self.stats: ScanStats | None = None
        self.history: list[HistoryEntry] = []
        self.stale = True

        self.header = QLabel()
        self.header.setWordWrap(True)
        self.header.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.refresh_button = QPushButton("刷新")
        self.refresh_button.clicked.connect(self.refresh)
        head = QHBoxLayout()
        head.addWidget(self.header, 1)
        head.addWidget(self.refresh_button, 0, Qt.AlignmentFlag.AlignTop)

        self.overall_card = MetricCard("总体还原（文件 + 目录）")
        self.file_card = MetricCard("文件")
        self.dir_card = MetricCard("目录")
        self.hxnames_card = MetricCard("HxNames 条目")
        cards = QGridLayout()
        for column, card in enumerate((self.overall_card, self.file_card, self.dir_card, self.hxnames_card)):
            cards.addWidget(card, 0, column)
            cards.setColumnStretch(column, 1)

        # ---- 历史曲线 ----
        self.chart = QChart()
        self.chart.legend().setVisible(True)
        self.chart.legend().setAlignment(Qt.AlignmentFlag.AlignBottom)
        self.chart.setMargins(QMargins(4, 4, 4, 4))
        self.chart.setBackgroundRoundness(0)
        self.chart_view = QChartView(self.chart)
        self.chart_view.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.chart_view.setMinimumHeight(220)
        self.chart_empty = QLabel("还没有执行记录。在「预览与执行」中执行一轮重命名后，这里会显示每轮之后的还原进度。")
        self.chart_empty.setWordWrap(True)
        self.chart_empty.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.history_table = QTableWidget(0, 7)
        self.history_table.setHorizontalHeaderLabels(("时间", "轮次", "新增哈希", "重命名文件", "重命名目录", "错误", "总体进度"))
        self.history_table.verticalHeader().setVisible(False)
        self.history_table.verticalHeader().setDefaultSectionSize(self.fontMetrics().height() + 8)
        self.history_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.history_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.history_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.history_table.horizontalHeader().setStretchLastSection(True)

        history_box = QGroupBox("执行历史")
        history_layout = QVBoxLayout(history_box)
        history_layout.addWidget(self.chart_view, 3)
        history_layout.addWidget(self.chart_empty)
        history_layout.addWidget(self.history_table, 2)

        # ---- 哈希文件最多的目录 ----
        self.top_dirs = QTableWidget(0, 3)
        self.top_dirs.setHorizontalHeaderLabels(("目录", "哈希文件", "目录内文件"))
        self.top_dirs.verticalHeader().setVisible(False)
        self.top_dirs.verticalHeader().setDefaultSectionSize(self.fontMetrics().height() + 8)
        self.top_dirs.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.top_dirs.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        top_header = self.top_dirs.horizontalHeader()
        top_header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        top_header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        top_header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.top_dirs.itemDoubleClicked.connect(self._open_top_dir)
        top_hint = QLabel("双击跳到「目录浏览」。这些目录里的文件最值得补充明文来源。")
        top_hint.setWordWrap(True)
        top_box = QGroupBox("哈希文件最多的目录")
        top_layout = QVBoxLayout(top_box)
        top_layout.addWidget(self.top_dirs, 1)
        top_layout.addWidget(top_hint)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.addWidget(history_box)
        splitter.addWidget(top_box)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(head)
        layout.addLayout(cards)
        layout.addWidget(splitter, 1)

        document.projectReplaced.connect(self.mark_stale)
        document.settingsChanged.connect(self.mark_stale)
        document.pathChanged.connect(self.mark_stale)
        runner.applyFinished.connect(lambda *_: self.mark_stale())

    # ---------- 刷新 ----------

    def mark_stale(self) -> None:
        self.stale = True
        if self.isVisible():
            self.refresh()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if self.stale:
            self.refresh()

    def refresh(self) -> None:
        project = self.document.project
        root = project.resolved_rename_dir()
        path = self.document.path
        self.history = load_history(history_path_for(path)) if path is not None else []

        hxnames_path = project.resolved_hxnames_file()
        try:
            table = HxNamesTable.load(hxnames_path)
            self.hxnames_card.set(
                f"{len(table):,}",
                f"目录 {len(table.path_hash_by_name):,} · 文件 {len(table.file_hash_by_name):,}",
            )
        except (OSError, ValueError) as error:
            self.hxnames_card.set("—", f"无法读取：{error}")

        lines = [f"<b>{project.name or self.document.display_name()}</b>"]
        if self.runner.is_running:
            lines.append("正在预览或重命名，完成后自动刷新。")
            self.tree = None
        elif root is None or not root.is_dir():
            lines.append("解包输出目录未设置或不存在，请在「流水线 → 项目设置」中填写。")
            self.tree = None
        else:
            lines.append(f"解包输出目录：{root}")
            QGuiApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            try:
                self.tree = scan_tree(root)
            finally:
                QGuiApplication.restoreOverrideCursor()
        if path is None:
            lines.append("项目尚未保存，执行历史会在保存后记录到项目文件旁。")
        self.header.setText("<br>".join(lines))

        self.stats = stats_of(self.tree) if self.tree is not None else None
        self._fill_cards()
        self._fill_history()
        self._fill_top_dirs()
        self.stale = self.runner.is_running

    def _fill_cards(self) -> None:
        stats = self.stats
        if stats is None:
            for card in (self.overall_card, self.file_card, self.dir_card):
                card.set("—")
            return
        remaining = stats.hashed_files + stats.hashed_dirs
        self.overall_card.set(
            f"{stats.overall_ratio:.1%}",
            f"还剩 {remaining:,} 项哈希名" if remaining else "已全部还原",
        )
        self.file_card.set(
            f"{stats.file_ratio:.1%}",
            f"{stats.restored_files:,} / {stats.total_files:,} 已还原，剩 {stats.hashed_files:,}",
        )
        self.dir_card.set(
            f"{stats.dir_ratio:.1%}",
            f"{stats.restored_dirs:,} / {stats.total_dirs:,} 已还原，剩 {stats.hashed_dirs:,}",
        )

    def _fill_history(self) -> None:
        entries = self.history
        self.chart.removeAllSeries()
        for axis in self.chart.axes():
            self.chart.removeAxis(axis)
        self.chart_view.setVisible(bool(entries))
        self.chart_empty.setVisible(not entries)

        if entries:
            series = {
                "总体": QLineSeries(),
                "文件": QLineSeries(),
                "目录": QLineSeries(),
            }
            points = QScatterSeries()
            points.setMarkerSize(7)
            for x, entry in enumerate(entries, start=1):
                series["总体"].append(x, entry.stats.overall_ratio * 100)
                series["文件"].append(x, entry.stats.file_ratio * 100)
                series["目录"].append(x, entry.stats.dir_ratio * 100)
                points.append(x, entry.stats.overall_ratio * 100)
            axis_x = QValueAxis()
            axis_x.setLabelFormat("%d")
            axis_x.setTitleText("第几次执行")
            axis_x.setRange(0.5, len(entries) + 0.5)
            axis_x.setTickType(QValueAxis.TickType.TicksDynamic)
            axis_x.setTickAnchor(1)
            axis_x.setTickInterval(max(1, len(entries) // 10))
            axis_y = QValueAxis()
            axis_y.setLabelFormat("%d%%")
            low = min(min(e.stats.overall_ratio, e.stats.file_ratio, e.stats.dir_ratio) for e in entries) * 100
            axis_y.setRange(max(0, (int(low) // 10) * 10 - 10 if low < 100 else 90), 100)
            self.chart.addAxis(axis_x, Qt.AlignmentFlag.AlignBottom)
            self.chart.addAxis(axis_y, Qt.AlignmentFlag.AlignLeft)
            for name, line in series.items():
                line.setName(name)
                self.chart.addSeries(line)
                line.attachAxis(axis_x)
                line.attachAxis(axis_y)
            self.chart.addSeries(points)
            points.attachAxis(axis_x)
            points.attachAxis(axis_y)
            points.setColor(series["总体"].color())
            self.chart.legend().markers(points)[0].setVisible(False)

        self.history_table.setRowCount(len(entries))
        for row, entry in enumerate(reversed(entries)):  # 最新的在最上面
            cells = (
                entry.time.replace("T", " "),
                str(entry.round_no),
                f"{entry.added_hashes:,}",
                f"{entry.renamed_files:,}",
                f"{entry.renamed_dirs:,}",
                f"{entry.errors:,}" + ("（已取消）" if entry.cancelled else ""),
                f"{entry.stats.overall_ratio:.1%}",
            )
            for column, text in enumerate(cells):
                item = QTableWidgetItem(text)
                if column >= 1:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self.history_table.setItem(row, column, item)

    def _fill_top_dirs(self) -> None:
        nodes = top_hashed_dirs(self.tree, TOP_DIR_LIMIT) if self.tree is not None else []
        self.top_dirs.setRowCount(len(nodes))
        for row, node in enumerate(nodes):
            cells = (node.rel or "（解包目录根）", f"{node.own_hashed_files:,}", f"{len(node.files):,}")
            for column, text in enumerate(cells):
                item = QTableWidgetItem(text)
                item.setData(REL_ROLE, node.rel)
                item.setToolTip(node.rel)
                if column >= 1:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self.top_dirs.setItem(row, column, item)

    def _open_top_dir(self, item: QTableWidgetItem) -> None:
        self.openDirectory.emit(item.data(REL_ROLE))
