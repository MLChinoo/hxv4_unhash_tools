from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QListWidget,
    QMainWindow,
    QStackedWidget,
    QWidget,
)

from gui.pages.placeholder import PlaceholderPage


# (导航名称, 计划实现的阶段)
PAGES = (
    ("概览", 4),
    ("流水线", 2),
    ("预览与执行", 3),
    ("目录浏览", 4),
    ("HxNames", 4),
    ("工具", 5),
)


class MainWindow(QMainWindow):
    def __init__(self, hash_backend_name: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle("hxv4 unhash tools")
        self.resize(1100, 720)

        self.nav = QListWidget()
        self.nav.setFixedWidth(150)
        self.pages = QStackedWidget()
        for title, phase in PAGES:
            self.nav.addItem(title)
            self.pages.addWidget(PlaceholderPage(title, phase))
        self.nav.currentRowChanged.connect(self.pages.setCurrentIndex)
        self.nav.setCurrentRow(1)

        central = QWidget()
        layout = QHBoxLayout(central)
        layout.addWidget(self.nav)
        layout.addWidget(self.pages, 1)
        self.setCentralWidget(central)

        self.backend_label = QLabel(f"哈希后端：{hash_backend_name}")
        if hash_backend_name == "fake":
            self.backend_label.setText("哈希后端：fake（仅供开发，结果与游戏不一致）")
            self.backend_label.setStyleSheet("color: #a35a00;")
        self.statusBar().addPermanentWidget(self.backend_label)
