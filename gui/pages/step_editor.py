"""右侧编辑区：步骤参数表单（按 provider 签名自动生成）和项目设置。"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from core.project import STATUS_READY, Step
from gui.document import ProjectDocument
from gui.pages.step_tree import STATUS_COLORS, STATUS_TEXT, round_label
from gui.widgets.path_edit import EncodingEdit, PathEdit, PathListEdit
from plaintext_providers import (
    PARAM_KIND_BOOL,
    PARAM_KIND_DIR,
    PARAM_KIND_DIRS,
    PARAM_KIND_ENCODING,
    PARAM_KIND_FILE,
    ProviderParam,
    get_provider,
)


def _heading(text: str) -> QLabel:
    label = QLabel(text)
    label.setStyleSheet("font-size: 16px; font-weight: 600;")
    label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return label


def _muted(text: str = "") -> QLabel:
    label = QLabel(text)
    label.setWordWrap(True)
    label.setStyleSheet("color: palette(placeholder-text);")
    label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return label


class StepEditor(QWidget):
    def __init__(self, document: ProjectDocument, parent=None):
        super().__init__(parent)
        self.document = document
        self.step: Step | None = None
        self.param_widgets: dict[str, QWidget] = {}
        self._loading = False

        self.title = _heading("")
        self.summary = _muted()
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)

        self.enabled = QCheckBox("启用")
        self.enabled.toggled.connect(lambda on: self._edit(enabled=on))
        self.round = QSpinBox()
        self.round.setRange(1, 99)
        self.round.setPrefix("第 ")
        self.round.setSuffix(" 轮")
        self.round.setKeyboardTracking(False)
        self.round.valueChanged.connect(lambda value: self._edit(round=value))
        self.every_round = QCheckBox("每轮最后执行")
        self.every_round.toggled.connect(self._on_every_round)
        run_row = QHBoxLayout()
        run_row.addWidget(self.enabled)
        run_row.addSpacing(16)
        run_row.addWidget(self.round)
        run_row.addWidget(self.every_round)
        run_row.addStretch(1)

        self.params_box = QGroupBox("参数")
        self.params_form = QFormLayout(self.params_box)
        self.params_form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.no_params = _muted("此来源没有参数。")

        self.note = QPlainTextEdit()
        self.note.setPlaceholderText("备注（可选）")
        self.note.setMaximumHeight(70)
        self.note.textChanged.connect(lambda: self._edit(note=self.note.toPlainText()))

        self.description = _muted()

        layout = QVBoxLayout(self)
        layout.addWidget(self.title)
        layout.addWidget(self.summary)
        layout.addWidget(self.status)
        layout.addLayout(run_row)
        layout.addWidget(self.params_box)
        layout.addWidget(QLabel("备注"))
        layout.addWidget(self.note)
        layout.addWidget(QLabel("说明"))
        layout.addWidget(self.description)
        layout.addStretch(1)

        document.stepEdited.connect(self._on_step_edited)
        document.settingsChanged.connect(self.refresh_status)
        document.restored.connect(self._reload)

    # ---------- 加载 ----------

    def set_step(self, step: Step) -> None:
        info = get_provider(step.provider)
        self._loading = True
        if step is not self.step:
            self.step = step
            self._build_params(info.params if info else ())
        self.title.setText(step.provider)
        self.summary.setText(info.summary if info else "未知的 provider")
        self.description.setText(info.description if info else "")
        self.enabled.setChecked(step.enabled)
        self.every_round.setChecked(step.round is None)
        self.round.setEnabled(step.round is not None)
        if step.round is not None:
            self.round.setValue(step.round)
        if self.note.toPlainText() != step.note:
            self.note.setPlainText(step.note)
        for name, widget in self.param_widgets.items():
            self._set_widget_value(widget, step.params.get(name))
        self._loading = False
        self.refresh_status()

    def _reload(self) -> None:
        """撤销 / 重做后重新载入当前步骤（若它仍在项目中）。"""
        if self.step is not None and self.step in self.document.project.steps:
            self.set_step(self.step)

    def _build_params(self, params: tuple[ProviderParam, ...]) -> None:
        while self.params_form.rowCount():
            self.params_form.removeRow(0)
        self.param_widgets = {}
        if not params:
            self.params_form.addRow(self.no_params)
            self.no_params = _muted("此来源没有参数。")  # removeRow 会删除旧控件
            return
        for param in params:
            widget = self._make_param_widget(param)
            self.param_widgets[param.name] = widget
            label = QLabel(param.name + (" *" if param.required else ""))
            label.setToolTip("必填" if param.required else f"默认值：{param.default!r}")
            self.params_form.addRow(label, widget)

    def _make_param_widget(self, param: ProviderParam) -> QWidget:
        project_getter = lambda: self.document.project
        if param.kind in (PARAM_KIND_FILE, PARAM_KIND_DIR):
            widget = PathEdit("file" if param.kind == PARAM_KIND_FILE else "dir", project_getter)
        elif param.kind == PARAM_KIND_DIRS:
            widget = PathListEdit(project_getter)
        elif param.kind == PARAM_KIND_ENCODING:
            widget = EncodingEdit()
        elif param.kind == PARAM_KIND_BOOL:
            widget = QCheckBox()
            widget.toggled.connect(lambda on, n=param.name: self._set_param(n, on))
            return widget
        else:
            widget = QLineEdit()
            widget.textEdited.connect(lambda text, n=param.name: self._set_param(n, text))
            return widget
        widget.valueChanged.connect(lambda value, n=param.name: self._set_param(n, value))
        return widget

    @staticmethod
    def _set_widget_value(widget: QWidget, value) -> None:
        if isinstance(widget, QCheckBox):
            widget.setChecked(bool(value))
        elif isinstance(widget, QLineEdit):
            if widget.text() != (value or ""):
                widget.setText("" if value is None else str(value))
        else:
            widget.set_value(value)

    # ---------- 编辑 ----------

    def _edit(self, **fields) -> None:
        if not self._loading and self.step is not None:
            self.document.edit_step(self.step, **fields)

    def _set_param(self, name: str, value) -> None:
        if not self._loading and self.step is not None:
            self.document.set_param(self.step, name, value)

    def _on_every_round(self, on: bool) -> None:
        self.round.setEnabled(not on)
        self._edit(round=None if on else self.round.value())

    def _on_step_edited(self, step: Step) -> None:
        if step is self.step:
            self.refresh_status()

    def refresh_status(self) -> None:
        if self.step is None:
            return
        project = self.document.project
        status, messages = project.step_status(self.step)
        prerequisites = project.missing_prerequisites(self.step) if self.step.enabled else []
        lines = [f"<b style='color:{STATUS_COLORS[status]}'>● {STATUS_TEXT[status]}</b>"]
        lines += [m.replace("<", "&lt;") for m in messages]
        if prerequisites:
            lines.append("需要先在更早的轮次运行：" + "、".join(prerequisites))
        info = get_provider(self.step.provider)
        if info and info.default_round != self.step.round:
            lines.append(f"建议轮次：{round_label(info.default_round)}")
        self.status.setText("<br>".join(lines))
        self.status.setProperty("status", status)


class ProjectSettingsEditor(QWidget):
    def __init__(self, document: ProjectDocument, parent=None):
        super().__init__(parent)
        self.document = document
        self._loading = False
        project_getter = lambda: document.project

        self.name = QLineEdit()
        self.name.textEdited.connect(lambda text: self._update(name=text))
        self.rename_dir = PathEdit("dir", project_getter, use_placeholders=False)
        self.rename_dir.line.setPlaceholderText("解包输出目录，例如 KrkrExtract 的 Extractor_Output")
        self.rename_dir.valueChanged.connect(lambda value: self._update(rename_dir=value))
        self.hxnames_file = PathEdit("save", project_getter, use_placeholders=False)
        self.hxnames_file.valueChanged.connect(lambda value: self._update(hxnames_file=value))
        self.resolved = _muted()

        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        form.addRow("项目名称", self.name)
        form.addRow("解包输出目录 *", self.rename_dir)
        form.addRow("HxNames 文件", self.hxnames_file)
        form.addRow("", self.resolved)

        self.seed_pathnames = QPlainTextEdit()
        self.seed_pathnames.setPlaceholderText("main/\nbgimage/")
        self.seed_pathnames.textChanged.connect(lambda: self._update(seed_pathnames=self._lines(self.seed_pathnames)))
        self.seed_filenames = QPlainTextEdit()
        self.seed_filenames.setPlaceholderText("cglist.csv\nsoundlist.csv")
        self.seed_filenames.textChanged.connect(lambda: self._update(seed_filenames=self._lines(self.seed_filenames)))
        seeds = QHBoxLayout()
        for title, edit in (("目录名（以 / 结尾）", self.seed_pathnames), ("文件名", self.seed_filenames)):
            column = QVBoxLayout()
            column.addWidget(QLabel(title))
            column.addWidget(edit)
            seeds.addLayout(column)
        seeds_box = QGroupBox("初始明文（每轮都会加入，每行一个）")
        seeds_box.setLayout(seeds)

        self.issues = QLabel()
        self.issues.setWordWrap(True)
        self.issues.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)

        layout = QVBoxLayout(self)
        layout.addWidget(_heading("项目设置"))
        layout.addLayout(form)
        layout.addWidget(seeds_box, 1)
        layout.addWidget(self.issues)

        document.projectReplaced.connect(self.load)
        document.restored.connect(self.load)
        document.settingsChanged.connect(self.refresh_derived)
        document.stepsChanged.connect(self.refresh_derived)
        document.stepEdited.connect(lambda _: self.refresh_derived())
        self.load()

    @staticmethod
    def _lines(edit: QPlainTextEdit) -> list[str]:
        return [line.strip() for line in edit.toPlainText().splitlines() if line.strip()]

    def _update(self, **fields) -> None:
        if not self._loading:
            self.document.update_settings(**fields)

    def load(self) -> None:
        project = self.document.project
        self._loading = True
        self.name.setText(project.name)
        self.rename_dir.set_value(project.rename_dir)
        self.hxnames_file.set_value(project.hxnames_file)
        self.seed_pathnames.setPlainText("\n".join(project.seed_pathnames))
        self.seed_filenames.setPlainText("\n".join(project.seed_filenames))
        self._loading = False
        self.refresh_derived()

    def refresh_derived(self) -> None:
        project = self.document.project
        rename_dir = project.resolved_rename_dir()
        lines = []
        if rename_dir is not None:
            exists = "" if rename_dir.is_dir() else "（不存在）"
            lines.append(f"解包输出目录：{rename_dir}{exists}")
        lines.append(f"HxNames：{project.resolved_hxnames_file()}")
        if project.path is None:
            lines.append("相对路径将以项目文件所在目录为基准；项目尚未保存。")
        self.resolved.setText("\n".join(lines))

        issues = project.validate()
        waiting = sum(1 for s in project.steps if project.step_status(s)[0] not in (STATUS_READY,) and s.enabled)
        summary = [f"共 {len(project.steps)} 个步骤，{sum(s.enabled for s in project.steps)} 个启用。"]
        if waiting:
            summary.append(f"{waiting} 个启用的步骤暂时无法运行（输入未就绪或配置有误）。")
        if issues:
            summary.append("<b>需要处理的问题：</b><br>" + "<br>".join(i.replace("<", "&lt;") for i in issues))
        self.issues.setText("<br>".join(summary))
