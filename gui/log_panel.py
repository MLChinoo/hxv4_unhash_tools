"""日志面板：把 logging 记录（可能来自后台线程）汇总显示，支持按级别、来源和关键字过滤。"""
from __future__ import annotations

import logging
import queue
from dataclasses import dataclass
from datetime import datetime

from PySide6.QtCore import QTimer
from PySide6.QtGui import QColor, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)


MAX_RECORDS = 20000
FLUSH_INTERVAL_MS = 100

LEVELS = (("全部级别", logging.DEBUG), ("信息及以上", logging.INFO), ("警告及以上", logging.WARNING), ("仅错误", logging.ERROR))
LEVEL_COLORS = {logging.WARNING: "#b07800", logging.ERROR: "#c4372f", logging.CRITICAL: "#c4372f"}
ALL_SOURCES = "全部来源"


@dataclass(frozen=True)
class LogEntry:
    time: str
    level: int
    source: str
    message: str

    def format(self) -> str:
        level = logging.getLevelName(self.level)
        return f"{self.time} {level:<7} [{self.source}] {self.message}"


def source_of(record: logging.LogRecord) -> str:
    """logger 名称取最后一段，如 plaintext_providers.from_cglist_csv -> from_cglist_csv。"""
    return record.name.rsplit(".", 1)[-1]


class QueueLogHandler(logging.Handler):
    """线程安全：只把记录放进队列，由界面线程定时取出。"""

    def __init__(self, level=logging.INFO):
        super().__init__(level)
        self.queue: queue.SimpleQueue[LogEntry] = queue.SimpleQueue()

    def emit(self, record: logging.LogRecord) -> None:
        try:
            message = record.getMessage()
            if record.exc_info:
                message += "\n" + logging.Formatter().formatException(record.exc_info)
            time = datetime.fromtimestamp(record.created).strftime("%H:%M:%S")
            self.queue.put(LogEntry(time, record.levelno, source_of(record), message))
        except Exception:
            self.handleError(record)


def install_log_handler(level=logging.INFO) -> QueueLogHandler:
    handler = QueueLogHandler(level)
    root = logging.getLogger()
    root.addHandler(handler)
    if root.level > level or root.level == logging.NOTSET:
        root.setLevel(level)
    return handler


class LogPanel(QWidget):
    def __init__(self, handler: QueueLogHandler, parent=None):
        super().__init__(parent)
        self.handler = handler
        self.entries: list[LogEntry] = []
        self._sources: set[str] = set()

        self.level = QComboBox()
        for label, level in LEVELS:
            self.level.addItem(label, level)
        self.level.setCurrentIndex(1)
        self.source = QComboBox()
        self.source.addItem(ALL_SOURCES)
        self.source.setMinimumContentsLength(18)
        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索日志")
        self.search.setClearButtonEnabled(True)
        clear = QPushButton("清空")
        clear.clicked.connect(self.clear)
        for signal in (self.level.currentIndexChanged, self.source.currentIndexChanged, self.search.textChanged):
            signal.connect(self.rerender)

        controls = QHBoxLayout()
        controls.setContentsMargins(0, 0, 0, 0)
        controls.addWidget(self.level)
        controls.addWidget(self.source)
        controls.addWidget(self.search, 1)
        controls.addWidget(clear)

        self.view = QPlainTextEdit()
        self.view.setReadOnly(True)
        self.view.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.view.setMaximumBlockCount(MAX_RECORDS)
        font = self.view.font()
        font.setFamily("monospace")
        self.view.setFont(font)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.addLayout(controls)
        layout.addWidget(self.view, 1)

        self.timer = QTimer(self)
        self.timer.setInterval(FLUSH_INTERVAL_MS)
        self.timer.timeout.connect(self.flush)
        self.timer.start()

    # ---------- 过滤 ----------

    def _matches(self, entry: LogEntry) -> bool:
        if entry.level < self.level.currentData():
            return False
        source = self.source.currentText()
        if source != ALL_SOURCES and entry.source != source:
            return False
        needle = self.search.text().strip().lower()
        return not needle or needle in entry.message.lower()

    def visible_text(self) -> str:
        return self.view.toPlainText()

    # ---------- 更新 ----------

    def flush(self) -> None:
        new = []
        while True:
            try:
                new.append(self.handler.queue.get_nowait())
            except queue.Empty:
                break
        if not new:
            return
        self.entries.extend(new)
        if len(self.entries) > MAX_RECORDS:
            del self.entries[: len(self.entries) - MAX_RECORDS]
        for entry in new:
            if entry.source not in self._sources:
                self._sources.add(entry.source)
                self.source.addItem(entry.source)
        self._append([e for e in new if self._matches(e)])

    def _append(self, entries: list[LogEntry]) -> None:
        if not entries:
            return
        scrollbar = self.view.verticalScrollBar()
        at_bottom = scrollbar.value() >= scrollbar.maximum() - 4
        cursor = QTextCursor(self.view.document())
        cursor.movePosition(QTextCursor.MoveOperation.End)
        default = QTextCharFormat()
        for entry in entries:
            fmt = default
            if entry.level in LEVEL_COLORS:
                fmt = QTextCharFormat()
                fmt.setForeground(QColor(LEVEL_COLORS[entry.level]))
            if not self.view.document().isEmpty():
                cursor.insertBlock()
            cursor.insertText(entry.format(), fmt)
        if at_bottom:
            scrollbar.setValue(scrollbar.maximum())

    def rerender(self) -> None:
        self.view.clear()
        self._append([e for e in self.entries if self._matches(e)])

    def clear(self) -> None:
        self.flush()
        self.entries.clear()
        self.view.clear()
