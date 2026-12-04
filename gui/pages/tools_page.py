"""工具页：生成干净的 HxNames、合并其他 HxNames、还原 GARbro 扁平目录，以及运行环境检查。"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QGuiApplication
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.hxnames import HxNamesTable
from core.pipeline import APP_DIR
from core.project import ProjectError
from core.tools import (
    FlatMove,
    apply_flat_restore,
    check_environment,
    generate_clean_hxnames,
    merge_hxnames,
    plan_flat_restore,
)
from gui.document import ProjectDocument
from gui.runner import PipelineRunner
from gui.widgets.path_edit import PathEdit


OK_COLOR = "#2e7d46"
ERROR_COLOR = "#c4372f"
MAX_FLAT_ROWS = 500


def _error(text: str) -> str:
    return f"<span style='color:{ERROR_COLOR}'>{text}</span>"


def _hint(text: str) -> QLabel:
    label = QLabel(text)
    label.setWordWrap(True)
    return label


class ToolsPage(QWidget):
    title = "工具"
    # 本页修改了项目的 HxNames.lst 后发出
    hxnamesChanged = Signal()

    def __init__(self, document: ProjectDocument, runner: PipelineRunner, app_dir: Path = APP_DIR, parent=None):
        super().__init__(parent)
        self.document = document
        self.runner = runner
        self.app_dir = app_dir
        self.flat_moves: list[FlatMove] = []
        project = lambda: self.document.project

        # ---- 生成干净的 HxNames ----
        self.clean_source = PathEdit("file", project)
        self.clean_source.line.setPlaceholderText("留空：项目的 HxNames 文件")
        self.clean_dir = PathEdit("dir", project)
        self.clean_dir.line.setPlaceholderText("留空：项目的解包输出目录")
        self.clean_output = PathEdit("save", project)
        self.clean_output.line.setPlaceholderText("留空：在项目 HxNames 旁生成 <文件名>-clean.lst")
        self.clean_button = QPushButton("生成")
        self.clean_button.clicked.connect(self.generate_clean)
        self.clean_status = _hint("")
        clean_box = QGroupBox("生成干净的 HxNames（用于发布）")
        clean_form = QFormLayout(clean_box)
        clean_form.addRow(_hint(
            "HxNames 为了命中更多哈希会积累大量猜测出的冗余条目。这里只保留解包目录中实际出现、且已还原的名称，"
            "生成一份可以发布的干净文件。重名时追加了 _unique_salt 的文件不会写入。"
        ))
        clean_form.addRow("来源 HxNames", self.clean_source)
        clean_form.addRow("已还原的目录", self.clean_dir)
        clean_form.addRow("输出文件", self.clean_output)
        clean_form.addRow(self._button_row(self.clean_button, self.clean_status))

        # ---- 合并其他 HxNames ----
        self.merge_source = PathEdit("file", project, use_placeholders=False)
        self.merge_source.line.setPlaceholderText("其他项目或他人发布的 HxNames.lst")
        self.merge_button = QPushButton("合并到项目的 HxNames")
        self.merge_button.clicked.connect(self.merge)
        self.merge_status = _hint("")
        merge_box = QGroupBox("合并其他 HxNames")
        merge_form = QFormLayout(merge_box)
        merge_form.addRow(_hint(
            "同一引擎的游戏常有相同的文件名。把别的 HxNames 中的明文加入当前项目，哈希会重新计算，不信任来源文件中的哈希。"
        ))
        merge_form.addRow("来源文件", self.merge_source)
        merge_form.addRow(self._button_row(self.merge_button, self.merge_status))

        # ---- 还原 GARbro 扁平目录 ----
        self.flat_dir = PathEdit("dir", project)
        self.flat_dir.line.setPlaceholderText("留空：项目的解包输出目录")
        self.flat_scan_button = QPushButton("扫描")
        self.flat_scan_button.clicked.connect(self.scan_flat)
        self.flat_apply_button = QPushButton("移动文件")
        self.flat_apply_button.setEnabled(False)
        self.flat_apply_button.clicked.connect(self.apply_flat)
        self.flat_status = _hint("")
        self.flat_table = QTableWidget(0, 2)
        self.flat_table.setHorizontalHeaderLabels(("原文件", "移动到"))
        self.flat_table.verticalHeader().setVisible(False)
        self.flat_table.verticalHeader().setDefaultSectionSize(self.fontMetrics().height() + 8)
        self.flat_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.flat_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.flat_table.setTextElideMode(Qt.TextElideMode.ElideMiddle)  # 哈希路径很长，保留首尾
        self.flat_table.setWordWrap(False)
        self.flat_table.setMinimumHeight(160)
        self.flat_table.setVisible(False)
        flat_box = QGroupBox("还原 GARbro 扁平输出的目录结构")
        flat_form = QFormLayout(flat_box)
        flat_form.addRow(_hint(
            "GARbro 有时不按目录输出，而是把 <路径哈希>/<文件哈希> 写成 <路径哈希>_<文件哈希> 放在同一个目录里。"
            "这里检查所选目录及其下每个包目录，把这种文件移回子目录。只处理由哈希组成的文件名；"
            "KrkrExtractForCxdecV2 的输出不需要这一步。"
        ))
        flat_form.addRow("目录", self.flat_dir)
        flat_buttons = QHBoxLayout()
        flat_buttons.addWidget(self.flat_scan_button)
        flat_buttons.addWidget(self.flat_apply_button)
        flat_buttons.addWidget(self.flat_status, 1)
        flat_form.addRow(flat_buttons)
        flat_form.addRow(self.flat_table)
        self.flat_dir.valueChanged.connect(lambda _: self._clear_flat())

        # ---- 运行环境 ----
        self.env_table = QTableWidget(0, 4)
        self.env_table.setHorizontalHeaderLabels(("项目", "状态", "详情", "用于"))
        self.env_table.verticalHeader().setVisible(False)
        self.env_table.verticalHeader().setDefaultSectionSize(self.fontMetrics().height() + 8)
        self.env_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        env_header = self.env_table.horizontalHeader()
        env_header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        env_header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        env_refresh = QPushButton("重新检查")
        env_refresh.clicked.connect(self.check_environment)
        env_box = QGroupBox("运行环境")
        env_layout = QVBoxLayout(env_box)
        env_layout.addWidget(_hint("缺少某项时，只有用到它的来源会失败，其余功能不受影响。"))
        env_layout.addWidget(self.env_table)
        env_layout.addWidget(env_refresh, 0, Qt.AlignmentFlag.AlignLeft)

        content = QWidget()
        content_layout = QVBoxLayout(content)
        for box in (clean_box, merge_box, flat_box, env_box):
            content_layout.addWidget(box)
        content_layout.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setWidget(content)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(scroll)

        self.action_buttons = (self.clean_button, self.merge_button, self.flat_scan_button)
        runner.started.connect(lambda _: self._update_enabled())
        runner.stopped.connect(lambda _: self._update_enabled())
        document.projectReplaced.connect(self._clear_flat)
        self.check_environment()

    @staticmethod
    def _button_row(button: QPushButton, status: QLabel) -> QHBoxLayout:
        row = QHBoxLayout()
        row.addWidget(button)
        row.addWidget(status, 1)
        return row

    def _update_enabled(self) -> None:
        idle = not self.runner.is_running
        for button in self.action_buttons:
            button.setEnabled(idle)
        self.flat_apply_button.setEnabled(idle and bool(self.flat_moves))

    # ---------- 路径 ----------

    def _resolve(self, edit: PathEdit, default: Path | None, what: str) -> Path:
        value = edit.value().strip()
        if not value:
            if default is None:
                raise ProjectError(f"{what}未填写，项目中也没有设置")
            return default
        return Path(self.document.project.expand(value))

    def _busy(self):
        page = self

        class Busy:
            def __enter__(self):
                QGuiApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)

            def __exit__(self, *exc):
                QGuiApplication.restoreOverrideCursor()
                page._update_enabled()
                return False

        return Busy()

    # ---------- 生成干净的 HxNames ----------

    def generate_clean(self) -> bool:
        if self.runner.is_running:
            return False
        project = self.document.project
        try:
            source_path = self._resolve(self.clean_source, project.resolved_hxnames_file(), "来源 HxNames")
            unhashed_dir = self._resolve(self.clean_dir, project.resolved_rename_dir(), "已还原的目录")
            output = self._resolve(
                self.clean_output, source_path.with_name(f"{source_path.stem}-clean{source_path.suffix}"), "输出文件"
            )
            if not source_path.is_file():
                raise ProjectError(f"来源 HxNames 不存在：{source_path}")
            if output.resolve() == source_path.resolve():
                raise ProjectError("输出文件不能与来源 HxNames 相同")
            with self._busy():
                source = HxNamesTable.load(source_path)
                result = generate_clean_hxnames(source, unhashed_dir)
                result.table.save(output)
        except (OSError, ValueError, ProjectError) as error:
            self.clean_status.setText(_error(f"生成失败：{error}"))
            return False
        clean = result.table
        text = (
            f"已生成 {output}：目录 {len(clean.path_hash_by_name):,} 条，文件 {len(clean.file_hash_by_name):,} 条"
            f"（来源共 {len(source):,} 条）。"
        )
        if result.missing:
            examples = "、".join((result.missing_pathnames + result.missing_filenames)[:5])
            text += f"<br>有 {result.missing:,} 个已还原的名称在来源中找不到，未写入，例如：{examples}"
        self.clean_status.setText(text)
        return True

    # ---------- 合并 ----------

    def merge(self) -> bool:
        if self.runner.is_running:
            return False
        source_value = self.merge_source.value().strip()
        if not source_value:
            self.merge_status.setText(_error("请先选择来源文件。"))
            return False
        if not Path(source_value).is_file():
            self.merge_status.setText(_error(f"来源文件不存在：{source_value}"))
            return False
        target_path = self.document.project.resolved_hxnames_file()
        try:
            with self._busy():
                target = HxNamesTable.load(target_path)
                result = merge_hxnames(target, Path(source_value))
                if result.added.total:
                    target.save(target_path)
        except (OSError, ValueError) as error:
            self.merge_status.setText(_error(f"合并失败：{error}"))
            return False
        text = f"来源共 {result.source_total:,} 条，新加入 {result.added.total:,} 条到 {target_path}。"
        if result.mismatched:
            text += f"<br>其中 {result.mismatched:,} 条的哈希与重新计算的不一致，已按重新计算的哈希加入。"
        if result.added.rejected:
            text += f"<br>忽略 {len(result.added.rejected):,} 条不合法的明文。"
        self.merge_status.setText(text)
        if result.added.total:
            self.hxnamesChanged.emit()
        return True

    # ---------- 扁平目录 ----------

    def _clear_flat(self) -> None:
        self.flat_moves = []
        self.flat_table.setRowCount(0)
        self.flat_table.setVisible(False)
        self.flat_status.clear()
        self._update_enabled()

    def scan_flat(self) -> bool:
        self._clear_flat()
        try:
            root = self._resolve(self.flat_dir, self.document.project.resolved_rename_dir(), "目录")
            with self._busy():
                moves = plan_flat_restore(root)
        except (OSError, ProjectError) as error:
            self.flat_status.setText(_error(f"扫描失败：{error}"))
            return False
        self.flat_moves = moves
        conflicts = sum(move.conflict for move in moves)
        if not moves:
            self.flat_status.setText("没有找到 <路径哈希>_<文件哈希> 形式的文件，不需要还原。")
        else:
            text = f"找到 {len(moves):,} 个需要移动的文件"
            if conflicts:
                text += f"，其中 {conflicts:,} 个的目标已存在，会跳过"
            if len(moves) > MAX_FLAT_ROWS:
                text += f"（下表只列出前 {MAX_FLAT_ROWS} 个）"
            self.flat_status.setText(text + "。")
        shown = moves[:MAX_FLAT_ROWS]
        self.flat_table.setRowCount(len(shown))
        for row, move in enumerate(shown):
            for column, path in enumerate((move.src, move.dst)):
                text = path.relative_to(root).as_posix()
                item = QTableWidgetItem(text)
                item.setToolTip(text)
                if column == 1 and move.conflict:
                    item.setForeground(QColor(ERROR_COLOR))
                    item.setToolTip(f"{text}\n目标已存在，会跳过")
                self.flat_table.setItem(row, column, item)
        self.flat_table.setVisible(bool(moves))
        self._update_enabled()
        return True

    def apply_flat(self) -> bool:
        if not self.flat_moves or self.runner.is_running:
            return False
        answer = QMessageBox.question(
            self,
            "移动文件",
            f"将移动 {len(self.flat_moves):,} 个文件到对应的子目录（目标已存在的会跳过）。确定继续吗？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return False
        moves = self.flat_moves
        try:
            with self._busy():
                result = apply_flat_restore(moves)
        except OSError as error:
            self.flat_status.setText(_error(f"移动中断：{error}。已移动的文件保留在新位置，可重新扫描后继续。"))
            self.flat_moves = []
            self._update_enabled()
            return False
        self._clear_flat()
        text = f"已移动 {result.moved:,} 个文件。"
        if result.skipped:
            text += f"跳过 {len(result.skipped):,} 个目标已存在的文件。"
        self.flat_status.setText(f"<span style='color:{OK_COLOR}'>{text}</span>")
        return True

    # ---------- 运行环境 ----------

    def check_environment(self) -> None:
        checks = check_environment(self.app_dir)
        self.env_table.setRowCount(len(checks))
        for row, check in enumerate(checks):
            status = QTableWidgetItem("✓ 就绪" if check.ok else "✗ 不可用")
            status.setForeground(QColor(OK_COLOR if check.ok else ERROR_COLOR))
            for column, item in enumerate((QTableWidgetItem(check.name), status, QTableWidgetItem(check.detail), QTableWidgetItem(check.needed_by))):
                item.setToolTip(item.text())
                self.env_table.setItem(row, column, item)
        self.env_table.setFixedHeight(
            self.env_table.horizontalHeader().height() + self.env_table.verticalHeader().defaultSectionSize() * len(checks) + 4
        )
