"""未捕获异常的统一处理：记入日志，并提示用户，而不是让程序静默崩溃。"""
from __future__ import annotations

import logging
import sys
import traceback

from PySide6.QtWidgets import QApplication, QMessageBox


logger = logging.getLogger("gui.errors")


def report_exception(exc_type, exc, tb) -> None:
    if issubclass(exc_type, KeyboardInterrupt):
        sys.__excepthook__(exc_type, exc, tb)
        return
    details = "".join(traceback.format_exception(exc_type, exc, tb))
    logger.error(f"未处理的错误：\n{details}")
    if QApplication.instance() is None or getattr(report_exception, "_showing", False):
        return
    report_exception._showing = True  # 避免对话框中再出错时反复弹出
    try:
        box = QMessageBox(QApplication.activeWindow())
        box.setIcon(QMessageBox.Icon.Critical)
        box.setWindowTitle("出现错误")
        box.setText(f"操作失败：{exc_type.__name__}: {exc}")
        box.setInformativeText("完整信息已写入日志面板和 logs 文件夹。当前项目未受影响，可以继续使用；如有未保存的修改，建议先保存。")
        box.setDetailedText(details)
        box.exec()
    finally:
        report_exception._showing = False


def install_excepthook() -> None:
    sys.excepthook = report_exception
