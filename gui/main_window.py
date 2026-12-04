from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSettings
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (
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
from gui.pages.pipeline_page import PipelinePage
from gui.pages.placeholder import PlaceholderPage


APP_TITLE = "hxv4 unhash tools"
MAX_RECENT = 8
PROJECT_FILTER = f"hxv4 项目 (*{PROJECT_SUFFIX});;所有文件 (*)"

# (导航名称, 计划实现的阶段)；流水线页已实现
PAGES = (
    ("概览", 4),
    ("流水线", 2),
    ("预览与执行", 3),
    ("目录浏览", 4),
    ("HxNames", 4),
    ("工具", 5),
)
PIPELINE_INDEX = 1


class MainWindow(QMainWindow):
    def __init__(self, hash_backend_name: str, settings: QSettings | None = None, parent=None):
        super().__init__(parent)
        self.settings = settings or QSettings()
        self.document = ProjectDocument(self)
        self.resize(1180, 760)

        self.nav = QListWidget()
        self.nav.setFixedWidth(130)
        self.pages = QStackedWidget()
        self.pipeline_page = PipelinePage(self.document)
        for index, (title, phase) in enumerate(PAGES):
            self.nav.addItem(title)
            self.pages.addWidget(self.pipeline_page if index == PIPELINE_INDEX else PlaceholderPage(title, phase))
        self.nav.currentRowChanged.connect(self.pages.setCurrentIndex)
        self.nav.setCurrentRow(PIPELINE_INDEX)

        central = QWidget()
        layout = QHBoxLayout(central)
        layout.addWidget(self.nav)
        layout.addWidget(self.pages, 1)
        self.setCentralWidget(central)

        self.backend_label = QLabel(f"哈希后端：{hash_backend_name}")
        self.statusBar().addPermanentWidget(self.backend_label)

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
        file_menu.addAction(self._action("退出", self.close, QKeySequence.StandardKey.Quit))

        view_menu = self.menuBar().addMenu("视图(&V)")
        view_menu.addAction(self._action("刷新步骤状态", self.pipeline_page.refresh, QKeySequence.StandardKey.Refresh))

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

    # ---------- 窗口 ----------

    def _update_title(self, *_args) -> None:
        location = f" — {self.document.path}" if self.document.path else ""
        self.setWindowTitle(f"{self.document.display_name()}{location}[*] - {APP_TITLE}")
        self.setWindowModified(self.document.dirty)

    def closeEvent(self, event) -> None:
        if self.confirm_discard():
            event.accept()
        else:
            event.ignore()
