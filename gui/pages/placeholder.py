from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget


class PlaceholderPage(QWidget):
    """尚未实现的页面，标明计划在哪个阶段完成。"""

    def __init__(self, title: str, phase: int, parent=None):
        super().__init__(parent)
        self.title = title
        self.phase = phase

        heading = QLabel(title)
        heading.setStyleSheet("font-size: 18px; font-weight: 500;")
        note = QLabel(f"此页面将在阶段 {phase} 实现。")
        note.setEnabled(False)

        layout = QVBoxLayout(self)
        layout.addWidget(heading)
        layout.addWidget(note)
        layout.addStretch(1)
        layout.setAlignment(Qt.AlignmentFlag.AlignTop)
