from __future__ import annotations

from pathlib import Path

import logging

from PySide6.QtCore import QSettings, Qt
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (
    QDockWidget,
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QListWidget,
    QMainWindow,
    QMessageBox,
    QStackedWidget,
    QWidget,
)

from core.project import PROJECT_SUFFIX, ProjectError, list_templates
from gui.document import ProjectDocument
from gui.log_panel import LogPanel, QueueLogHandler, install_log_handler
from gui.pages.browser_page import BrowserPage
from gui.pages.hxnames_page import HxNamesPage
from gui.pages.overview_page import OverviewPage
from gui.pages.pipeline_page import PipelinePage
from gui.pages.run_page import RunPage
from gui.pages.tools_page import ToolsPage
from gui.preferences import SettingsDialog, activate_hash_backend
from gui.runner import PipelineRunner


APP_TITLE = "hxv4 unhash tools"
MAX_RECENT = 8
PROJECT_FILTER = f"hxv4 项目 (*{PROJECT_SUFFIX});;所有文件 (*)"

PAGES = ("概览", "流水线", "预览与执行", "目录浏览", "HxNames", "工具")
OVERVIEW_INDEX = 0
PIPELINE_INDEX = 1
RUN_INDEX = 2
BROWSER_INDEX = 3
HXNAMES_INDEX = 4
TOOLS_INDEX = 5


class MainWindow(QMainWindow):
    def __init__(
        self,
        hash_backend_name: str,
        settings: QSettings | None = None,
        log_handler: QueueLogHandler | None = None,
        parent=None,
    ):
        super().__init__(parent)
        self.settings = settings or QSettings()
        self.document = ProjectDocument(self)
        self.runner = PipelineRunner(self)
        if log_handler is None:
            log_handler = install_log_handler()
            self.destroyed.connect(lambda *_: logging.getLogger().removeHandler(log_handler))
        self.resize(1180, 820)

        self.nav = QListWidget()
        self.nav.setFixedWidth(130)
        self.pages = QStackedWidget()
        self.pipeline_page = PipelinePage(self.document)
        self.run_page = RunPage(self.document, self.runner, save_project=lambda: self.save())
        self.overview_page = OverviewPage(self.document, self.runner)
        self.browser_page = BrowserPage(self.document, self.runner)
        self.hxnames_page = HxNamesPage(self.document, self.runner)
        self.tools_page = ToolsPage(self.document, self.runner)
        implemented = {
            OVERVIEW_INDEX: self.overview_page,
            PIPELINE_INDEX: self.pipeline_page,
            RUN_INDEX: self.run_page,
            BROWSER_INDEX: self.browser_page,
            HXNAMES_INDEX: self.hxnames_page,
            TOOLS_INDEX: self.tools_page,
        }
        for index, title in enumerate(PAGES):
            page = implemented[index]
            assert page.title == title, (page.title, title)
            self.nav.addItem(title)
            self.pages.addWidget(page)
        self.nav.currentRowChanged.connect(self.pages.setCurrentIndex)
        self.nav.setCurrentRow(PIPELINE_INDEX)

        central = QWidget()
        layout = QHBoxLayout(central)
        layout.addWidget(self.nav)
        layout.addWidget(self.pages, 1)
        self.setCentralWidget(central)

        self.backend_label = QLabel()
        self.statusBar().addPermanentWidget(self.backend_label)
        self.set_hash_backend_name(hash_backend_name)

        self.log_panel = LogPanel(log_handler)
        self.log_dock = QDockWidget("日志", self)
        self.log_dock.setObjectName("log_dock")
        self.log_dock.setWidget(self.log_panel)
        self.log_dock.setFeatures(QDockWidget.DockWidgetFeature.DockWidgetMovable | QDockWidget.DockWidgetFeature.DockWidgetClosable)
        self.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea, self.log_dock)
        self.resizeDocks([self.log_dock], [200], Qt.Orientation.Vertical)

        # 执行重命名后，文件名变了，流水线页的状态点需要重新检查
        self.runner.applyFinished.connect(lambda *_: self.pipeline_page.refresh())
        self.overview_page.openDirectory.connect(self.show_directory)
        self.hxnames_page.hxnamesChanged.connect(self.browser_page.mark_stale)
        self.hxnames_page.hxnamesChanged.connect(self.overview_page.mark_stale)
        self.tools_page.hxnamesChanged.connect(self.hxnames_page.mark_stale)
        self.tools_page.hxnamesChanged.connect(self.browser_page.mark_stale)
        self.tools_page.hxnamesChanged.connect(self.overview_page.mark_stale)
        self.runner.started.connect(lambda kind: self.statusBar().showMessage("正在预览…" if kind == "preview" else "正在执行重命名…"))
        self.runner.stopped.connect(lambda _: self.statusBar().clearMessage())

        self._build_menus()
        self.document.dirtyChanged.connect(self._update_title)
        self.document.pathChanged.connect(self._update_title)
        self.document.settingsChanged.connect(self._update_title)
        self._update_title()

    # ---------- 菜单 ----------

    def _action(self, text: str, slot, shortcut=None) -> QAction:
        action = QAction(text, self)
        action.triggered.connect(slot)
        if shortcut is not None:
            action.setShortcut(shortcut)
        return action

    def _build_menus(self) -> None:
        file_menu = self.menuBar().addMenu("文件(&F)")
        file_menu.addAction(self._action("新建空项目", self.new_empty, QKeySequence.StandardKey.New))
        file_menu.addAction(self._action("从模板新建…", self.new_from_template))
        file_menu.addAction(self._action("打开…", self.open_dialog, QKeySequence.StandardKey.Open))
        self.recent_menu = file_menu.addMenu("最近打开")
        self.recent_menu.aboutToShow.connect(self._fill_recent_menu)
        file_menu.addSeparator()
        file_menu.addAction(self._action("保存", self.save, QKeySequence.StandardKey.Save))
        file_menu.addAction(self._action("另存为…", self.save_as_dialog, QKeySequence.StandardKey.SaveAs))
        file_menu.addSeparator()
        file_menu.addAction(self._action("设置…", self.open_settings, QKeySequence.StandardKey.Preferences))
        file_menu.addSeparator()
        file_menu.addAction(self._action("退出", self.close, QKeySequence.StandardKey.Quit))

        edit_menu = self.menuBar().addMenu("编辑(&E)")
        self.undo_action = self._action("撤销", self.document.undo, QKeySequence.StandardKey.Undo)
        self.redo_action = self._action("重做", self.document.redo, QKeySequence.StandardKey.Redo)
        edit_menu.addAction(self.undo_action)
        edit_menu.addAction(self.redo_action)
        self.document.undoStateChanged.connect(self._update_undo_actions)
        self._update_undo_actions()

        view_menu = self.menuBar().addMenu("视图(&V)")
        view_menu.addAction(self._action("刷新步骤状态", self.pipeline_page.refresh, QKeySequence.StandardKey.Refresh))
        view_menu.addAction(self.log_dock.toggleViewAction())

    def _fill_recent_menu(self) -> None:
        self.recent_menu.clear()
        recent = self.recent_files()
        if not recent:
            action = self.recent_menu.addAction("（无）")
            action.setEnabled(False)
            return
        for path in recent:
            self.recent_menu.addAction(path, lambda p=path: self.open_project(p) if self.confirm_discard() else None)
        self.recent_menu.addSeparator()
        self.recent_menu.addAction("清除列表", lambda: self.settings.setValue("recent_files", []))

    # ---------- 最近文件 ----------

    def recent_files(self) -> list[str]:
        value = self.settings.value("recent_files", [])
        if isinstance(value, str):
            value = [value]
        return [str(v) for v in value or []]

    def _remember(self, path: Path) -> None:
        path_str = str(path)
        recent = [p for p in self.recent_files() if p != path_str]
        self.settings.setValue("recent_files", [path_str, *recent][:MAX_RECENT])
        self.settings.setValue("last_project", path_str)

    def restore_last_project(self) -> None:
        last = self.settings.value("last_project", "")
        if last and Path(str(last)).is_file():
            try:
                self.open_project(str(last))
            except (OSError, ProjectError) as error:
                self.statusBar().showMessage(f"无法打开上次的项目：{error}", 8000)

    # ---------- 文件操作 ----------

    def confirm_discard(self) -> bool:
        """有未保存的修改时询问。返回 True 表示可以继续（已保存或放弃修改）。"""
        if not self.document.dirty:
            return True
        answer = QMessageBox.question(
            self,
            "未保存的修改",
            f"「{self.document.display_name()}」有未保存的修改，是否保存？",
            QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
        )
        if answer == QMessageBox.StandardButton.Save:
            return self.save()
        return answer == QMessageBox.StandardButton.Discard

    def new_empty(self) -> None:
        if self.confirm_discard():
            self.document.new_empty()

    def new_from_template(self) -> None:
        templates = list_templates()
        if not templates or not self.confirm_discard():
            return
        names = list(templates.values())
        name, ok = QInputDialog.getItem(self, "从模板新建", "模板：", names, 0, False)
        if ok:
            template_id = next(key for key, value in templates.items() if value == name)
            self.document.new_from_template(template_id)
            self.statusBar().showMessage("已从模板新建，请先在「项目设置」中填写解包输出目录。", 8000)

    def open_dialog(self) -> None:
        if not self.confirm_discard():
            return
        path, _ = QFileDialog.getOpenFileName(self, "打开项目", self._dialog_dir(), PROJECT_FILTER)
        if path:
            self.open_project(path)

    def open_project(self, path: str | Path) -> bool:
        try:
            self.document.open(path)
        except (OSError, ProjectError) as error:
            QMessageBox.critical(self, "无法打开项目", f"{path}\n\n{error}")
            return False
        self._remember(self.document.path)
        return True

    def save(self) -> bool:
        if self.document.path is None:
            return self.save_as_dialog()
        return self.save_project_as(self.document.path)

    def save_as_dialog(self) -> bool:
        suggested = str(Path(self._dialog_dir()) / f"{self.document.display_name()}{PROJECT_SUFFIX}")
        path, _ = QFileDialog.getSaveFileName(self, "保存项目", suggested, PROJECT_FILTER)
        if not path:
            return False
        if not path.endswith(PROJECT_SUFFIX):
            path += PROJECT_SUFFIX
        return self.save_project_as(path)

    def save_project_as(self, path: str | Path) -> bool:
        try:
            saved = self.document.save(path)
        except (OSError, ProjectError) as error:
            QMessageBox.critical(self, "保存失败", str(error))
            return False
        self._remember(saved)
        self.statusBar().showMessage(f"已保存：{saved}", 4000)
        return True

    def _dialog_dir(self) -> str:
        if self.document.path is not None:
            return str(self.document.path.parent)
        recent = self.recent_files()
        return str(Path(recent[0]).parent) if recent else ""

    # ---------- 设置 ----------

    def open_settings(self) -> bool:
        dialog = SettingsDialog(self.settings, self)
        if dialog.exec() != SettingsDialog.DialogCode.Accepted:
            return False
        return self.apply_settings(dialog)

    def apply_settings(self, dialog: SettingsDialog) -> bool:
        backend = dialog.selected_hash_backend()
        if backend != self.hash_backend_name:
            if self.runner.is_running:
                QMessageBox.warning(self, "无法切换哈希后端", "预览或重命名正在进行，请完成后再切换。")
                return False
            try:
                activate_hash_backend(backend)
            except Exception as error:  # DLL 加载失败的异常类型因平台而异
                QMessageBox.warning(self, "无法切换哈希后端", f"{backend} 后端加载失败，仍使用 {self.hash_backend_name}：\n{error}")
                return False
            self.set_hash_backend_name(backend)
            self.tools_page.check_environment()
            self.hxnames_page.recalculate()
        dialog.save()
        return True

    def set_hash_backend_name(self, name: str) -> None:
        self.hash_backend_name = name
        self.backend_label.setText(f"哈希后端：{name}")

    def _update_undo_actions(self) -> None:
        undo, redo = self.document.undo_text(), self.document.redo_text()
        self.undo_action.setEnabled(self.document.can_undo())
        self.undo_action.setText(f"撤销「{undo}」" if undo else "撤销")
        self.redo_action.setEnabled(self.document.can_redo())
        self.redo_action.setText(f"重做「{redo}」" if redo else "重做")

    # ---------- 页面 ----------

    def show_directory(self, rel: str) -> None:
        self.nav.setCurrentRow(BROWSER_INDEX)
        if not self.browser_page.reveal(rel):
            self.statusBar().showMessage(f"目录浏览中找不到：{rel}", 5000)

    # ---------- 窗口 ----------

    def _update_title(self, *_args) -> None:
        location = f" — {self.document.path}" if self.document.path else ""
        self.setWindowTitle(f"{self.document.display_name()}{location}[*] - {APP_TITLE}")
        self.setWindowModified(self.document.dirty)

    def confirm_stop_running(self) -> bool:
        """有任务在运行时询问是否取消并退出。返回 True 表示可以关闭。"""
        if not self.runner.is_running:
            return True
        answer = QMessageBox.question(
            self,
            "正在运行",
            "预览或重命名仍在进行。退出会先取消任务（已完成的重命名会保留）。确定退出吗？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return False
        self.runner.cancel()
        self.runner.wait()
        return True

    def closeEvent(self, event) -> None:
        if self.confirm_stop_running() and self.confirm_discard():
            event.accept()
        else:
            event.ignore()
