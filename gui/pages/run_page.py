"""预览与执行页：先预览一轮（不改动任何文件），确认重命名计划后再执行。"""
from __future__ import annotations

from collections.abc import Callable
from pathlib import PurePosixPath

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QSortFilterProxyModel, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSplitter,
    QTableView,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.history import history_path_for
from core.pipeline import CONFLICT_MERGE, CONFLICT_RENAMED, OP_DIR, ExecuteResult, RenameOp, RoundResult, StepResult
from gui.document import ProjectDocument
from gui.runner import STAGE_LABELS, PipelineRunner


CONFLICT_TEXT = {
    CONFLICT_RENAMED: "同名文件已存在，改用唯一名称",
    CONFLICT_MERGE: "目标目录已存在，合并内容",
}
FILTER_ALL = "全部"
FILTER_FILES = "仅文件"
FILTER_DIRS = "仅目录"
FILTER_CONFLICTS = "仅冲突"
EXT_ALL = "全部扩展名"
EXT_DIR = "(目录)"


def op_extension(op: RenameOp) -> str:
    if op.kind == OP_DIR:
        return EXT_DIR
    return PurePosixPath(op.final.as_posix()).suffix.lower() or "(无扩展名)"


class RenamePlanModel(QAbstractTableModel):
    HEADERS = ("类型", "还原后路径", "原路径", "说明")

    def __init__(self, parent=None):
        super().__init__(parent)
        self.ops: list[RenameOp] = []

    def set_ops(self, ops: list[RenameOp]) -> None:
        self.beginResetModel()
        self.ops = list(ops)
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.ops)

    def columnCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.HEADERS)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return self.HEADERS[section]
        return None

    def data(self, index: QModelIndex, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        op = self.ops[index.row()]
        column = index.column()
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.ToolTipRole):
            if column == 0:
                return "目录" if op.kind == OP_DIR else "文件"
            if column == 1:
                return op.final.as_posix()
            if column == 2:
                return op.src.as_posix()
            if column == 3:
                return CONFLICT_TEXT.get(op.conflict, "")
        if role == Qt.ItemDataRole.ForegroundRole and op.conflict and column == 3:
            return QColor("#b07800")
        return None


class RenamePlanFilter(QSortFilterProxyModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.kind = FILTER_ALL
        self.extension = EXT_ALL
        self.text = ""

    def set_filters(self, kind: str, extension: str, text: str) -> None:
        if hasattr(self, "beginFilterChange"):  # Qt 6.10+
            self.beginFilterChange()
            self.kind, self.extension, self.text = kind, extension, text.strip().lower()
            self.endFilterChange(QSortFilterProxyModel.Direction.Rows)
        else:
            self.kind, self.extension, self.text = kind, extension, text.strip().lower()
            self.invalidateFilter()

    def filterAcceptsRow(self, row: int, parent: QModelIndex) -> bool:
        op: RenameOp = self.sourceModel().ops[row]
        if self.kind == FILTER_FILES and op.kind == OP_DIR:
            return False
        if self.kind == FILTER_DIRS and op.kind != OP_DIR:
            return False
        if self.kind == FILTER_CONFLICTS and not op.conflict:
            return False
        if self.extension != EXT_ALL and op_extension(op) != self.extension:
            return False
        if self.text and self.text not in op.final.as_posix().lower() and self.text not in op.src.as_posix().lower():
            return False
        return True


class RunPage(QWidget):
    title = "预览与执行"

    def __init__(
        self,
        document: ProjectDocument,
        runner: PipelineRunner,
        save_project: Callable[[], bool],
        parent=None,
    ):
        super().__init__(parent)
        self.document = document
        self.runner = runner
        self.save_project = save_project
        self.result: RoundResult | None = None
        self.stale = False

        # ---- 顶部操作栏 ----
        self.round_combo = QComboBox()
        self.round_combo.setMinimumContentsLength(8)
        self.preview_button = QPushButton("预览本轮")
        self.preview_button.clicked.connect(self.preview)
        self.apply_button = QPushButton("执行重命名")
        self.apply_button.clicked.connect(self.apply)
        self.cancel_button = QPushButton("取消")
        self.cancel_button.clicked.connect(self.runner.cancel)
        self.stage = QLabel()
        self.progress = QProgressBar()
        self.progress.setMaximumWidth(220)
        self.progress.setTextVisible(True)

        bar = QHBoxLayout()
        bar.addWidget(QLabel("轮次"))
        bar.addWidget(self.round_combo)
        bar.addWidget(self.preview_button)
        bar.addWidget(self.apply_button)
        bar.addWidget(self.cancel_button)
        bar.addSpacing(12)
        bar.addWidget(self.stage)
        bar.addWidget(self.progress)
        bar.addStretch(1)

        self.banner = QLabel()
        self.banner.setWordWrap(True)
        self.banner.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)

        # ---- 步骤结果 ----
        self.steps_table = QTableWidget(0, 4)
        self.steps_table.setHorizontalHeaderLabels(("步骤", "新增目录名", "新增文件名", "结果"))
        self.steps_table.verticalHeader().setVisible(False)
        self.steps_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.steps_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        header = self.steps_table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)

        # ---- 重命名计划 ----
        self.plan_model = RenamePlanModel(self)
        self.plan_filter = RenamePlanFilter(self)
        self.plan_filter.setSourceModel(self.plan_model)
        self.plan_view = QTableView()
        self.plan_view.setModel(self.plan_filter)
        self.plan_view.setSortingEnabled(True)
        self.plan_view.sortByColumn(1, Qt.SortOrder.AscendingOrder)
        self.plan_view.verticalHeader().setVisible(False)
        self.plan_view.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.plan_view.setWordWrap(False)
        plan_header = self.plan_view.horizontalHeader()
        plan_header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        plan_header.setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)
        plan_header.resizeSection(1, 360)
        plan_header.setSectionResizeMode(2, QHeaderView.ResizeMode.Interactive)
        plan_header.resizeSection(2, 300)
        plan_header.setStretchLastSection(True)

        self.kind_filter = QComboBox()
        self.kind_filter.addItems((FILTER_ALL, FILTER_FILES, FILTER_DIRS, FILTER_CONFLICTS))
        self.ext_filter = QComboBox()
        self.ext_filter.addItem(EXT_ALL)
        self.text_filter = QLineEdit()
        self.text_filter.setPlaceholderText("按路径筛选，例如 data/main/ 或 .ogg")
        self.text_filter.setClearButtonEnabled(True)
        self.plan_count = QLabel()
        for signal in (self.kind_filter.currentIndexChanged, self.ext_filter.currentIndexChanged, self.text_filter.textChanged):
            signal.connect(self._apply_filters)
        filters = QHBoxLayout()
        filters.setContentsMargins(0, 0, 0, 0)
        filters.addWidget(QLabel("重命名计划"))
        filters.addWidget(self.kind_filter)
        filters.addWidget(self.ext_filter)
        filters.addWidget(self.text_filter, 1)
        filters.addWidget(self.plan_count)

        plan_box = QWidget()
        plan_layout = QVBoxLayout(plan_box)
        plan_layout.setContentsMargins(0, 0, 0, 0)
        plan_layout.addLayout(filters)
        plan_layout.addWidget(self.plan_view, 1)

        splitter = QSplitter(Qt.Orientation.Vertical)
        splitter.addWidget(self.steps_table)
        splitter.addWidget(plan_box)
        splitter.setSizes([180, 420])

        row_height = self.fontMetrics().height() + 8
        for table in (self.steps_table, self.plan_view):
            table.verticalHeader().setDefaultSectionSize(row_height)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(bar)
        layout.addWidget(self.banner)
        layout.addWidget(splitter, 1)

        # ---- 信号 ----
        runner.started.connect(self._on_started)
        runner.stageChanged.connect(self._on_stage)
        runner.stepStarted.connect(self._on_step_started)
        runner.stepFinished.connect(self._on_step_finished)
        runner.progress.connect(self._on_progress)
        runner.previewFinished.connect(self._on_preview_finished)
        runner.applyFinished.connect(self._on_apply_finished)
        runner.cancelled.connect(self._on_cancelled)
        runner.failed.connect(self._on_failed)
        runner.stopped.connect(self._on_stopped)

        document.projectReplaced.connect(self._on_project_replaced)
        document.stepsChanged.connect(self._on_project_edited)
        document.stepsChanged.connect(self._fill_rounds)
        document.stepEdited.connect(lambda _: self._on_project_edited())
        document.settingsChanged.connect(self._on_project_edited)

        self._fill_rounds()
        self._set_banner("选择轮次后点击「预览本轮」。预览只会读取文件，不会改动任何内容。")
        self._update_controls()

    # ---------- 状态 ----------

    def selected_round(self) -> int | None:
        return self.round_combo.currentData()

    def can_apply(self) -> bool:
        return (
            self.result is not None
            and self.result.executed is None
            and not self.stale
            and not self.runner.is_running
            and bool(self.result.plan.ops or self.result.added.total)
        )

    def _update_controls(self) -> None:
        running = self.runner.is_running
        self.preview_button.setEnabled(not running and self.round_combo.count() > 0)
        self.round_combo.setEnabled(not running)
        self.apply_button.setEnabled(self.can_apply())
        self.cancel_button.setEnabled(running)
        self.progress.setVisible(running)

    def _set_banner(self, html: str, level: str = "info") -> None:
        color = {"info": "palette(text)", "warn": "#b07800", "error": "#c4372f", "ok": "#2e7d46"}[level]
        self.banner.setText(f"<span style='color:{color}'>{html}</span>")

    def _fill_rounds(self) -> None:
        previous = self.selected_round()
        rounds = self.document.project.rounds()
        self.round_combo.blockSignals(True)
        self.round_combo.clear()
        for round_no in rounds:
            self.round_combo.addItem(f"第 {round_no} 轮", round_no)
        if previous in rounds:
            self.round_combo.setCurrentIndex(rounds.index(previous))
        self.round_combo.blockSignals(False)
        self._update_controls()

    def select_round(self, round_no: int) -> None:
        index = self.round_combo.findData(round_no)
        if index >= 0:
            self.round_combo.setCurrentIndex(index)

    def _on_project_replaced(self) -> None:
        self._fill_rounds()
        if self.round_combo.count():
            self.round_combo.setCurrentIndex(0)
        self._clear_result()
        self._set_banner("选择轮次后点击「预览本轮」。预览只会读取文件，不会改动任何内容。")

    def _on_project_edited(self) -> None:
        if self.result is not None and self.result.executed is None and not self.stale:
            self.stale = True
            self._set_banner("项目已修改，下面的预览已过期。请重新预览后再执行。", "warn")
            self._update_controls()

    def _clear_result(self) -> None:
        self.result = None
        self.stale = False
        self.steps_table.setRowCount(0)
        self.plan_model.set_ops([])
        self._refresh_extensions()
        self._apply_filters()
        self._update_controls()

    # ---------- 操作 ----------

    def preview(self) -> bool:
        project = self.document.project
        round_no = self.selected_round()
        if round_no is None or self.runner.is_running:
            return False
        if project.path is None:
            self._set_banner("请先保存项目：HxNames 等相对路径以项目文件所在目录为基准。", "warn")
            if not self.save_project():
                return False
        rename_dir = project.resolved_rename_dir()
        if rename_dir is None or not rename_dir.is_dir():
            self._set_banner("解包输出目录未设置或不存在，请在「流水线 → 项目设置」中填写。", "error")
            return False
        self._clear_result()
        self.runner.start_preview(project, round_no)
        return True

    def apply(self) -> bool:
        if not self.can_apply():
            return False
        plan = self.result.plan
        answer = QMessageBox.question(
            self,
            "执行重命名",
            f"将在\n{plan.rename_dir}\n中重命名文件 {len(plan.file_ops)} 个、目录 {len(plan.dir_ops)} 个"
            f"（冲突 {len(plan.conflicts)} 个），并把新增的 {self.result.added.total} 条哈希写入 HxNames。\n\n"
            "重命名会直接修改磁盘上的文件，无法自动撤销。是否继续？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return False
        path = self.document.path
        self.runner.start_apply(self.result, history_path=history_path_for(path) if path else None)
        return True

    # ---------- 运行中 ----------

    def _on_started(self, kind: str) -> None:
        self.progress.setRange(0, 0)
        self.stage.setText("正在预览…" if kind == "preview" else "正在执行…")
        self._set_banner("运行中，可随时取消。" if kind == "preview" else "正在重命名，取消后已完成的部分会保留。")
        self._update_controls()

    def _on_stage(self, stage: str) -> None:
        self.stage.setText(STAGE_LABELS.get(stage, stage) + "…")
        if stage != "collect":
            self.progress.setRange(0, 0)

    def _on_step_started(self, index: int, total: int, provider: str) -> None:
        self.progress.setRange(0, total)
        self.progress.setValue(index)
        self.stage.setText(f"收集明文：{provider}（{index + 1}/{total}）")
        row = self.steps_table.rowCount()
        self.steps_table.insertRow(row)
        self.steps_table.setItem(row, 0, QTableWidgetItem(provider))
        self.steps_table.setItem(row, 3, QTableWidgetItem("运行中…"))

    def _on_step_finished(self, index: int, total: int, result: StepResult) -> None:
        row = self.steps_table.rowCount() - 1
        self.progress.setValue(index + 1)
        self.steps_table.setItem(row, 1, self._number_item(result.added_pathnames))
        self.steps_table.setItem(row, 2, self._number_item(result.added_filenames))
        if result.error:
            text, color = f"出错：{result.error}", "#c4372f"
        elif result.skipped:
            text, color = f"跳过：{result.skipped}", "#b07800"
        else:
            text, color = "完成", "#2e7d46"
        item = QTableWidgetItem(text)
        item.setToolTip(text)
        item.setForeground(QColor(color))
        self.steps_table.setItem(row, 3, item)

    @staticmethod
    def _number_item(value: int) -> QTableWidgetItem:
        item = QTableWidgetItem(f"{value:,}")
        item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        return item

    def _on_progress(self, stage: str, done: int, total: int) -> None:
        self.progress.setRange(0, max(total, 1))
        self.progress.setValue(done)
        self.stage.setText(f"{STAGE_LABELS.get(stage, stage)}：{done:,}/{total:,}")

    # ---------- 结束 ----------

    def _on_preview_finished(self, result: RoundResult) -> None:
        self.result = result
        self.stale = False
        self.plan_model.set_ops(result.plan.ops)
        self._refresh_extensions()
        self._apply_filters()
        plan = result.plan
        errors = len(result.collected.errors)
        skipped = sum(1 for s in result.collected.steps if s.skipped)
        parts = [
            f"第 {result.round_no} 轮预览完成：新增哈希 <b>{result.added.total:,}</b> 条"
            f"（目录 {len(result.added.new_pathnames):,}，文件 {len(result.added.new_filenames):,}）",
            f"计划重命名文件 <b>{len(plan.file_ops):,}</b> 个、目录 <b>{len(plan.dir_ops):,}</b> 个，冲突 {len(plan.conflicts):,} 个",
            f"执行后仍为哈希名：文件 {plan.hashed_files_left:,} 个、目录 {plan.hashed_dirs_left:,} 个",
        ]
        if skipped or errors:
            parts.append(f"{skipped} 个步骤被跳过，{errors} 个步骤出错，详见上表和日志")
        if not plan.ops and not result.added.total:
            parts.append("没有需要执行的内容")
        level = "error" if errors else ("warn" if skipped else "ok")
        self._set_banner("<br>".join(parts), level)

    def _on_apply_finished(self, result: RoundResult, executed: ExecuteResult) -> None:
        parts = [f"已重命名文件 <b>{executed.renamed_files:,}</b> 个、目录 <b>{executed.renamed_dirs:,}</b> 个，HxNames 已保存"]
        level = "ok"
        if executed.cancelled:
            parts.append(f"已取消，剩余 {executed.remaining:,} 个操作未执行；重新预览可以继续")
            level = "warn"
        if executed.errors:
            parts.append(f"{len(executed.errors)} 个操作失败，例如：")
            parts += [f"{op.src.as_posix()}：{message}" for op, message in executed.errors[:5]]
            level = "error"
        rounds = self.document.project.rounds()
        later = [r for r in rounds if r > result.round_no]
        if later and not executed.cancelled:
            self.select_round(later[0])
            parts.append(f"可以继续预览第 {later[0]} 轮")
        self._set_banner("<br>".join(parts), level)

    def _on_cancelled(self, kind: str) -> None:
        self._set_banner("已取消，没有改动任何文件。" if kind == "preview" else "已取消。", "warn")

    def _on_failed(self, kind: str, message: str) -> None:
        first_line = message.splitlines()[0] if message else "未知错误"
        self._set_banner(f"{'预览' if kind == 'preview' else '执行'}失败：{first_line}（完整信息见日志）", "error")

    def _on_stopped(self, _kind: str) -> None:
        self.stage.setText("")
        self._update_controls()

    # ---------- 筛选 ----------

    def _refresh_extensions(self) -> None:
        current = self.ext_filter.currentText()
        extensions = sorted({op_extension(op) for op in self.plan_model.ops})
        self.ext_filter.blockSignals(True)
        self.ext_filter.clear()
        self.ext_filter.addItem(EXT_ALL)
        self.ext_filter.addItems(extensions)
        index = self.ext_filter.findText(current)
        self.ext_filter.setCurrentIndex(max(index, 0))
        self.ext_filter.blockSignals(False)

    def _apply_filters(self) -> None:
        self.plan_filter.set_filters(self.kind_filter.currentText(), self.ext_filter.currentText(), self.text_filter.text())
        shown, total = self.plan_filter.rowCount(), self.plan_model.rowCount()
        self.plan_count.setText(f"{shown:,} / {total:,}" if shown != total else f"{total:,} 项")
