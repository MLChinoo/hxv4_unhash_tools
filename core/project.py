"""
项目文件（.hxproj，JSON）模型。

一个项目对应一个游戏的一次还原工作，记录：
- rename_dir：解包输出目录（被重命名的目录）；
- hxnames_file：HxNames.lst 的位置；
- seed：每轮都会加入的初始明文；
- steps：明文来源步骤，每步指定 provider、所属轮次、是否启用和参数。

路径参数支持两个占位符，运行时展开：
- {rename_dir}：解包输出目录；
- {project_dir}：项目文件所在目录。
rename_dir / hxnames_file 若为相对路径，则相对于项目文件所在目录。
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from plaintext_providers import (
    PARAM_KIND_DIR,
    PARAM_KIND_DIRS,
    PARAM_KIND_FILE,
    get_provider,
)


FORMAT_VERSION = 1

STATUS_DISABLED = "disabled"  # 已停用
STATUS_INVALID = "invalid"    # 配置有误（未知 provider、缺参数等）
STATUS_WAITING = "waiting"    # 输入文件尚不存在，通常要等前面的轮次完成重命名
STATUS_READY = "ready"        # 可以运行
PROJECT_SUFFIX = ".hxproj"
TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"


class ProjectError(ValueError):
    """项目文件格式错误。"""


@dataclass(eq=False)
class Step:
    """一个明文来源步骤。按对象身份比较：内容相同的两个步骤（如复制出的步骤）仍是不同的步骤。"""

    provider: str
    # None 表示每一轮都运行（在该轮其它步骤之后，按列表顺序）
    round: int | None = 1
    enabled: bool = True
    params: dict[str, Any] = field(default_factory=dict)
    note: str = ""

    def runs_in_round(self, round_no: int) -> bool:
        return self.enabled and (self.round is None or self.round == round_no)

    def to_json(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "provider": self.provider,
            "round": self.round,
            "enabled": self.enabled,
            "params": self.params,
        }
        if self.note:
            data["note"] = self.note
        return data

    @classmethod
    def from_json(cls, data: Any) -> Step:
        if not isinstance(data, dict) or not isinstance(data.get("provider"), str):
            raise ProjectError(f"步骤格式错误：{data!r}")
        round_no = data.get("round", 1)
        if round_no is not None and (not isinstance(round_no, int) or isinstance(round_no, bool) or round_no < 1):
            raise ProjectError(f"步骤 {data['provider']} 的轮次必须是正整数或 null：{round_no!r}")
        params = data.get("params", {})
        if not isinstance(params, dict):
            raise ProjectError(f"步骤 {data['provider']} 的 params 必须是对象")
        return cls(
            provider=data["provider"],
            round=round_no,
            enabled=bool(data.get("enabled", True)),
            params=dict(params),
            note=str(data.get("note", "")),
        )

    @classmethod
    def for_provider(cls, provider_name: str, **params: Any) -> Step:
        """按 provider 的默认轮次和默认参数创建步骤。"""
        info = get_provider(provider_name)
        if info is None:
            raise ProjectError(f"未知的 provider：{provider_name}")
        unknown = set(params) - {p.name for p in info.params}
        if unknown:
            raise ProjectError(f"{provider_name} 没有参数：{', '.join(sorted(unknown))}")
        # 按函数签名顺序排列；必填参数未给出时留空，便于界面直接显示
        values = {p.name: params.get(p.name, "" if p.required else p.default) for p in info.params}
        return cls(provider=provider_name, round=info.default_round, params=values)


@dataclass
class Project:
    name: str = ""
    rename_dir: str = ""
    hxnames_file: str = "HxNames.lst"
    seed_pathnames: list[str] = field(default_factory=list)
    seed_filenames: list[str] = field(default_factory=list)
    steps: list[Step] = field(default_factory=list)
    # 项目文件所在位置；新建且未保存的项目为 None
    path: Path | None = None

    # ---------- 路径 ----------

    @property
    def project_dir(self) -> Path:
        return self.path.parent if self.path else Path.cwd()

    def _resolve(self, value: str) -> Path:
        path = Path(value).expanduser()
        return path if path.is_absolute() else self.project_dir / path

    def resolved_rename_dir(self) -> Path | None:
        return self._resolve(self.rename_dir) if self.rename_dir else None

    def resolved_hxnames_file(self) -> Path:
        return self._resolve(self.hxnames_file or "HxNames.lst")

    def expand(self, value: Any) -> Any:
        """展开参数中的占位符；列表逐项展开，其它类型原样返回。"""
        if isinstance(value, list):
            return [self.expand(item) for item in value]
        if not isinstance(value, str):
            return value
        rename_dir = self.resolved_rename_dir()
        if "{rename_dir}" in value:
            if rename_dir is None:
                raise ProjectError("项目未设置 rename_dir，无法展开 {rename_dir}")
            value = value.replace("{rename_dir}", str(rename_dir))
        value = value.replace("{project_dir}", str(self.project_dir))
        return str(Path(value)) if value else value

    def expanded_params(self, step: Step) -> dict[str, Any]:
        return {name: self.expand(value) for name, value in step.params.items()}

    # ---------- 轮次 ----------

    def rounds(self) -> list[int]:
        """项目中出现的所有轮次（不含「每轮」步骤）。"""
        return sorted({step.round for step in self.steps if step.round is not None})

    def steps_for_round(self, round_no: int) -> list[Step]:
        """某一轮要执行的步骤：先是本轮步骤，再是「每轮」步骤，各自保持列表顺序。"""
        own = [s for s in self.steps if s.enabled and s.round == round_no]
        every = [s for s in self.steps if s.enabled and s.round is None]
        return own + every

    # ---------- 校验 ----------

    def step_problems(self, step: Step) -> list[str]:
        """步骤本身的配置问题（与文件是否存在无关）。停用的步骤不检查必填参数。"""
        info = get_provider(step.provider)
        if info is None:
            return ["未知的 provider"]
        problems = []
        known = {p.name for p in info.params}
        for unknown in sorted(set(step.params) - known):
            problems.append(f"未知参数 {unknown}")
        if step.enabled:
            for param in info.params:
                value = step.params.get(param.name)
                if param.required and value in (None, "", []):
                    problems.append(f"缺少参数 {param.name}")
        return problems

    def step_status(self, step: Step) -> tuple[str, list[str]]:
        """返回 (状态, 说明)。状态为 STATUS_* 之一，供界面显示状态点。"""
        problems = self.step_problems(step)
        if not step.enabled:
            return STATUS_DISABLED, problems
        if problems:
            return STATUS_INVALID, problems
        missing = self.missing_inputs(step)
        if missing:
            return STATUS_WAITING, [f"输入尚不存在：{path}" for path in missing]
        return STATUS_READY, []

    def missing_prerequisites(self, step: Step) -> list[str]:
        """step 依赖的 provider 中，没有在更早轮次启用的那些。"""
        info = get_provider(step.provider)
        if info is None or not info.requires:
            return []
        earlier = {
            s.provider for s in self.steps
            if s.enabled and s.round is not None and (step.round is None or s.round < step.round)
        }
        return [name for name in info.requires if name not in earlier]

    def validate(self) -> list[str]:
        """检查项目结构问题（不检查文件是否存在），返回问题描述列表。"""
        issues = []
        if not self.rename_dir:
            issues.append("未设置 rename_dir（解包输出目录）")
        for index, step in enumerate(self.steps, start=1):
            issues.extend(f"步骤 {index}（{step.provider}）：{problem}" for problem in self.step_problems(step))
        return issues

    def missing_inputs(self, step: Step) -> list[str]:
        """返回步骤中尚不存在的输入文件或目录（展开后的路径）。

        常见原因是该文件仍是哈希名，需要先完成前面的轮次。
        """
        info = get_provider(step.provider)
        if info is None:
            return []
        missing = []
        for param in info.params:
            value = step.params.get(param.name)
            if value in (None, "", []):
                continue
            try:
                expanded = self.expand(value)
            except ProjectError:
                continue
            if param.kind == PARAM_KIND_FILE and not Path(expanded).is_file():
                missing.append(expanded)
            elif param.kind == PARAM_KIND_DIR and not Path(expanded).is_dir():
                missing.append(expanded)
            elif param.kind == PARAM_KIND_DIRS:
                missing.extend(p for p in expanded if not Path(p).is_dir())
        return missing

    # ---------- 读写 ----------

    def to_json(self) -> dict[str, Any]:
        return {
            "format_version": FORMAT_VERSION,
            "name": self.name,
            "rename_dir": self.rename_dir,
            "hxnames_file": self.hxnames_file,
            "seed": {"pathnames": self.seed_pathnames, "filenames": self.seed_filenames},
            "steps": [step.to_json() for step in self.steps],
        }

    @classmethod
    def from_json(cls, data: Any, path: Path | None = None) -> Project:
        if not isinstance(data, dict):
            raise ProjectError("项目文件顶层必须是对象")
        version = data.get("format_version")
        if version != FORMAT_VERSION:
            raise ProjectError(f"不支持的项目文件版本：{version!r}（当前为 {FORMAT_VERSION}）")
        seed = data.get("seed", {})
        steps = data.get("steps", [])
        if not isinstance(seed, dict) or not isinstance(steps, list):
            raise ProjectError("seed 必须是对象，steps 必须是数组")
        return cls(
            name=str(data.get("name", "")),
            rename_dir=str(data.get("rename_dir", "")),
            hxnames_file=str(data.get("hxnames_file", "HxNames.lst")),
            seed_pathnames=[str(n) for n in seed.get("pathnames", [])],
            seed_filenames=[str(n) for n in seed.get("filenames", [])],
            steps=[Step.from_json(step) for step in steps],
            path=path,
        )

    @classmethod
    def load(cls, path: Path | str) -> Project:
        path = Path(path)
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as error:
            raise ProjectError(f"项目文件不是合法的 JSON：{error}") from error
        return cls.from_json(data, path=path.resolve())

    def save(self, path: Path | str | None = None) -> Path:
        target = Path(path) if path else self.path
        if target is None:
            raise ProjectError("新项目需要指定保存路径")
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(target.name + ".tmp")
        tmp.write_text(json.dumps(self.to_json(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        tmp.replace(target)
        self.path = target.resolve()
        return self.path


# ---------- 模板 ----------

def list_templates() -> dict[str, str]:
    """返回 {模板 ID: 显示名称}。"""
    templates = {}
    for file in sorted(TEMPLATES_DIR.glob(f"*{PROJECT_SUFFIX}")):
        data = json.loads(file.read_text(encoding="utf-8"))
        templates[file.stem] = data.get("name") or file.stem
    return templates


def new_project_from_template(template_id: str, rename_dir: str = "") -> Project:
    file = TEMPLATES_DIR / f"{template_id}{PROJECT_SUFFIX}"
    if not file.is_file():
        raise ProjectError(f"模板不存在：{template_id}")
    project = Project.from_json(json.loads(file.read_text(encoding="utf-8")))
    project.rename_dir = rename_dir
    return project
