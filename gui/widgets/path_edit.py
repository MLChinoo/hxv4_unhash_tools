"""路径输入控件：文本框 + 浏览按钮，选择的路径自动换成 {rename_dir} / {project_dir} 占位符。"""
from __future__ import annotations

from pathlib import Path
from typing import Callable

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from core.project import Project, ProjectError


ENCODINGS = ("utf-16le", "utf-16", "utf-8", "utf-8-sig", "cp932", "gbk")


def to_placeholder(path: Path | str, project: Project) -> str:
    """把绝对路径换成以占位符开头的形式（若位于解包目录或项目目录之下），统一使用 / 分隔。"""
    path = Path(path).resolve()
    candidates = []
    rename_dir = project.resolved_rename_dir()
    if rename_dir is not None:
        candidates.append(("{rename_dir}", rename_dir.resolve()))
    if project.path is not None:
        candidates.append(("{project_dir}", project.project_dir.resolve()))
    for token, base in candidates:
        if path == base:
            return token
        if base in path.parents:
            return f"{token}/{path.relative_to(base).as_posix()}"
    return path.as_posix()


def browse_start_dir(value: str, project: Project) -> str:
    try:
        expanded = Path(project.expand(value)) if value else None
    except ProjectError:
        expanded = None
    for candidate in (expanded, expanded.parent if expanded else None, project.resolved_rename_dir()):
        if candidate is not None and candidate.is_dir():
            return str(candidate)
    return ""


class PathEdit(QWidget):
    """单个文件或目录路径。mode 为 "file"（打开已有文件）、"save"（可为新文件）或 "dir"。"""

    valueChanged = Signal(str)

    def __init__(self, mode: str, project_getter: Callable[[], Project], use_placeholders: bool = True, parent=None):
        super().__init__(parent)
        self._mode = mode
        self._project = project_getter
        self._use_placeholders = use_placeholders

        self.line = QLineEdit()
        self.line.setPlaceholderText("{rename_dir}/data/main/…" if use_placeholders else "")
        self.line.textEdited.connect(self.valueChanged)
        self.browse_button = QPushButton("浏览…")
        self.browse_button.clicked.connect(self.browse)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.line, 1)
        layout.addWidget(self.browse_button)

    def value(self) -> str:
        return self.line.text()

    def set_value(self, value: str) -> None:
        if value != self.line.text():
            self.line.setText(value or "")

    def browse(self) -> None:
        start = browse_start_dir(self.value(), self._project())
        if self._mode == "dir":
            chosen = QFileDialog.getExistingDirectory(self, "选择目录", start)
        elif self._mode == "save":
            chosen, _ = QFileDialog.getSaveFileName(self, "选择文件", start)
        else:
            chosen, _ = QFileDialog.getOpenFileName(self, "选择文件", start)
        if chosen:
            self.choose(chosen)

    def choose(self, chosen: str) -> None:
        value = to_placeholder(chosen, self._project()) if self._use_placeholders else Path(chosen).as_posix()
        self.line.setText(value)
        self.valueChanged.emit(value)


class PathListEdit(QWidget):
    """目录列表：每行一个，可直接编辑。"""

    valueChanged = Signal(list)

    def __init__(self, project_getter: Callable[[], Project], parent=None):
        super().__init__(parent)
        self._project = project_getter

        self.list = QListWidget()
        self.list.setMaximumHeight(110)
        self.list.itemChanged.connect(lambda _: self._emit())
        add_button = QPushButton("添加目录…")
        add_button.clicked.connect(self.browse)
        remove_button = QPushButton("移除")
        remove_button.clicked.connect(self.remove_selected)

        buttons = QHBoxLayout()
        buttons.setContentsMargins(0, 0, 0, 0)
        buttons.addWidget(add_button)
        buttons.addWidget(remove_button)
        buttons.addStretch(1)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.list)
        layout.addLayout(buttons)

    def value(self) -> list[str]:
        return [self.list.item(i).text() for i in range(self.list.count()) if self.list.item(i).text().strip()]

    def set_value(self, values) -> None:
        if list(values or []) == self.value():
            return
        self.list.blockSignals(True)
        self.list.clear()
        for value in values or []:
            self._append(value)
        self.list.blockSignals(False)

    def _append(self, value: str) -> None:
        item = QListWidgetItem(value)
        item.setFlags(item.flags() | Qt.ItemFlag.ItemIsEditable)
        self.list.addItem(item)

    def _emit(self) -> None:
        self.valueChanged.emit(self.value())

    def browse(self) -> None:
        start = browse_start_dir("", self._project())
        chosen = QFileDialog.getExistingDirectory(self, "选择目录", start)
        if chosen:
            self.add(chosen)

    def add(self, chosen: str) -> None:
        self.list.blockSignals(True)
        self._append(to_placeholder(chosen, self._project()))
        self.list.blockSignals(False)
        self._emit()

    def remove_selected(self) -> None:
        for item in self.list.selectedItems():
            self.list.takeItem(self.list.row(item))
        self._emit()


class EncodingEdit(QComboBox):
    valueChanged = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setEditable(True)
        self.addItems(ENCODINGS)
        self.currentTextChanged.connect(self.valueChanged)

    def value(self) -> str:
        return self.currentText()

    def set_value(self, value: str) -> None:
        if value != self.currentText():
            self.blockSignals(True)
            self.setCurrentText(value or "")
            self.blockSignals(False)
