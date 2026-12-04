"""
还原流水线：收集 → 哈希 → 计划 → 执行。

- collect：按项目配置运行某一轮的 provider，得到候选明文；
- hash_names：计算新明文的哈希并并入 HxNames 表（仅内存）；
- build_plan：遍历解包目录，生成重命名计划，不修改任何文件；
- execute_plan：按计划重命名文件和目录。

run_round 把四步串起来；dry_run=True 时只做到计划为止，不写任何文件。
所有函数都不依赖 Qt；界面通过 observer 和 cancel 参与。
"""
from __future__ import annotations

import logging
import os
import shutil
import traceback
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import utils.tjs_parser
from config import Config
from core.hashing import is_file_hash, is_path_hash
from core.hxnames import AddResult, HxNamesTable
from core.project import Project, ProjectError, Step
from plain_dict import PlainDict
from plaintext_providers import get_provider
from utils.file_utils import get_unique_name, merge_dir


logger = logging.getLogger(__name__)

APP_DIR = Path(__file__).resolve().parents[1]


class Cancelled(Exception):
    """用户取消了运行。"""


CancelCheck = Callable[[], None]


def make_cancel_check(is_cancelled: Callable[[], bool] | None) -> CancelCheck:
    def check() -> None:
        if is_cancelled is not None and is_cancelled():
            raise Cancelled()
    return check


class Observer:
    """运行进度回调，界面按需覆盖。默认什么都不做。"""

    def stage_started(self, stage: str) -> None: ...

    def step_started(self, index: int, total: int, step: Step) -> None: ...

    def step_finished(self, index: int, total: int, step: Step, result: StepResult) -> None: ...

    def progress(self, stage: str, done: int, total: int) -> None: ...


# ---------- 环境 ----------

def make_config(project: Project, app_dir: Path = APP_DIR) -> Config:
    rename_dir = project.resolved_rename_dir()
    if rename_dir is None:
        raise ProjectError("项目未设置 rename_dir（解包输出目录）")
    return Config(project_dir=app_dir, rename_dir=rename_dir, hxnames_file=project.resolved_hxnames_file())


def run_provider(dictionary: PlainDict, provider_name: str, **params) -> None:
    info = get_provider(provider_name)
    if info is None:
        raise ProjectError(f"未知的 provider：{provider_name}")
    info.function(dictionary, **params)


# ---------- 1. 收集 ----------

@dataclass
class StepResult:
    provider: str
    added_pathnames: int = 0
    added_filenames: int = 0
    error: str | None = None
    skipped: str | None = None


@dataclass
class CollectResult:
    dictionary: PlainDict
    steps: list[StepResult] = field(default_factory=list)

    @property
    def errors(self) -> list[StepResult]:
        return [s for s in self.steps if s.error]


def collect(
    project: Project,
    config: Config,
    round_no: int,
    observer: Observer | None = None,
    cancel: CancelCheck | None = None,
) -> CollectResult:
    """运行第 round_no 轮的步骤。单个步骤出错不会中断整轮，错误记录在结果中。"""
    observer = observer or Observer()
    cancel = cancel or make_cancel_check(None)
    observer.stage_started("collect")
    utils.tjs_parser.initialize(config)

    dictionary = PlainDict(config=config, pathnames=project.seed_pathnames, filenames=project.seed_filenames)
    result = CollectResult(dictionary=dictionary)
    steps = project.steps_for_round(round_no)
    for index, step in enumerate(steps):
        cancel()
        observer.step_started(index, len(steps), step)
        step_result = StepResult(provider=step.provider)
        before = (len(dictionary.pathname_plaintexts), len(dictionary.filename_plaintexts))

        problems = project.step_problems(step)
        missing = [] if problems else project.missing_inputs(step)
        if problems:
            step_result.error = "配置有误：" + "；".join(problems)
            logger.error(f"跳过 {step.provider}：{step_result.error}")
        elif missing:
            step_result.skipped = "输入不存在：" + "、".join(missing)
            logger.warning(f"跳过 {step.provider}：{step_result.skipped}")
        else:
            logger.info(f"运行 {step.provider}")
            try:
                run_provider(dictionary, step.provider, **project.expanded_params(step))
            except Cancelled:
                raise
            except Exception as error:
                step_result.error = f"{type(error).__name__}: {error}"
                logger.error(f"{step.provider} 出错：{step_result.error}\n{traceback.format_exc()}")

        step_result.added_pathnames = len(dictionary.pathname_plaintexts) - before[0]
        step_result.added_filenames = len(dictionary.filename_plaintexts) - before[1]
        result.steps.append(step_result)
        observer.step_finished(index, len(steps), step, step_result)
    return result


# ---------- 2. 哈希 ----------

def hash_names(dictionary: PlainDict, table: HxNamesTable, cancel: CancelCheck | None = None) -> AddResult:
    added = table.add_names(dictionary.pathname_plaintexts, dictionary.filename_plaintexts, cancel=cancel)
    logger.info(f"新增哈希 {added.total} 条（目录 {len(added.new_pathnames)}，文件 {len(added.new_filenames)}）")
    return added


# ---------- 3. 计划 ----------

OP_FILE = "file"
OP_DIR = "dir"

CONFLICT_RENAMED = "renamed"  # 目标文件已存在，改用唯一名称
CONFLICT_MERGE = "merge"      # 目标目录已存在，合并内容


@dataclass
class RenameOp:
    kind: str
    src: Path        # 相对 rename_dir；按计划顺序执行到本操作时有效
    dst: Path        # 相对 rename_dir；同上
    conflict: str | None = None
    # 整个计划执行完后该文件/目录所在位置（之后的目录移动会改变它），用于预览展示
    final: Path | None = None

    @property
    def hashed_name(self) -> str:
        return self.src.name


@dataclass
class RenamePlan:
    rename_dir: Path
    ops: list[RenameOp] = field(default_factory=list)
    hashed_files_left: int = 0
    hashed_dirs_left: int = 0

    @property
    def file_ops(self) -> list[RenameOp]:
        return [op for op in self.ops if op.kind == OP_FILE]

    @property
    def dir_ops(self) -> list[RenameOp]:
        return [op for op in self.ops if op.kind == OP_DIR]

    @property
    def conflicts(self) -> list[RenameOp]:
        return [op for op in self.ops if op.conflict]


def _unique_path(path: Path, taken: set[Path]) -> Path:
    """与 utils.file_utils.get_unique_name 相同的命名规则，同时避开本次计划已占用的名称。"""
    if not path.exists() and path not in taken:
        return path
    base, ext = os.path.splitext(str(path))
    counter = 1
    while True:
        candidate = Path(f"{base}_{counter}_unique_salt{ext}")
        if not candidate.exists() and candidate not in taken:
            return candidate
        counter += 1


def build_plan(rename_dir: Path, table: HxNamesTable, cancel: CancelCheck | None = None) -> RenamePlan:
    """自底向上遍历目录：先文件后目录，与执行顺序一致。"""
    cancel = cancel or make_cancel_check(None)
    rename_dir = Path(rename_dir)
    plan = RenamePlan(rename_dir=rename_dir)
    taken_files: set[Path] = set()
    created_dirs: set[Path] = set()

    for root, dirs, files in os.walk(rename_dir, topdown=False):
        cancel()
        root_path = Path(root)
        for filename in sorted(files):
            name = filename if is_file_hash(filename) else None
            plain = table.name_for_file_hash(name) if name else None
            if plain is None:
                plan.hashed_files_left += 1 if name else 0
                continue
            target = root_path / plain
            unique = _unique_path(target, taken_files)
            taken_files.add(unique)
            plan.ops.append(RenameOp(
                OP_FILE,
                (root_path / filename).relative_to(rename_dir),
                unique.relative_to(rename_dir),
                CONFLICT_RENAMED if unique != target else None,
            ))

        for dirname in sorted(dirs):
            name = dirname if is_path_hash(dirname) else None
            plain = table.name_for_path_hash(name) if name else None
            if plain is None:
                plan.hashed_dirs_left += 1 if name else 0
                continue
            target = (root_path / plain.rstrip("/")) if plain != "/" else root_path
            exists = target.exists() or target in created_dirs
            created_dirs.add(target)
            created_dirs.update(p for p in target.parents if rename_dir in p.parents or p == rename_dir)
            plan.ops.append(RenameOp(
                OP_DIR,
                (root_path / dirname).relative_to(rename_dir),
                target.relative_to(rename_dir),
                CONFLICT_MERGE if exists else None,
            ))
    _fill_final_paths(plan)
    logger.info(
        f"重命名计划：文件 {len(plan.file_ops)} 个，目录 {len(plan.dir_ops)} 个，冲突 {len(plan.conflicts)} 个；"
        f"仍为哈希名：文件 {plan.hashed_files_left} 个，目录 {plan.hashed_dirs_left} 个"
    )
    return plan


def _fill_final_paths(plan: RenamePlan) -> None:
    """从后往前累积目录移动，得到每个操作对象的最终位置。"""
    later_moves: list[tuple[Path, Path]] = []  # (移动前, 移动后)，按执行顺序
    for op in reversed(plan.ops):
        final = op.dst
        for src, dst in later_moves:
            if final == src or src in final.parents:
                final = dst / final.relative_to(src)
        op.final = final
        if op.kind == OP_DIR:
            later_moves.insert(0, (op.src, op.dst))


# ---------- 4. 执行 ----------

@dataclass
class ExecuteResult:
    renamed_files: int = 0
    renamed_dirs: int = 0
    errors: list[tuple[RenameOp, str]] = field(default_factory=list)
    # 执行中途被取消；已完成的重命名保留，剩余操作未执行
    cancelled: bool = False
    remaining: int = 0


def execute_plan(
    plan: RenamePlan,
    observer: Observer | None = None,
    cancel: CancelCheck | None = None,
) -> ExecuteResult:
    observer = observer or Observer()
    cancel = cancel or make_cancel_check(None)
    observer.stage_started("execute")
    result = ExecuteResult()
    root = plan.rename_dir
    total = len(plan.ops)

    for index, op in enumerate(plan.ops):
        try:
            cancel()
        except Cancelled:
            result.cancelled = True
            result.remaining = total - index
            logger.warning(f"已取消：剩余 {result.remaining} 个重命名操作未执行")
            break
        src = root / op.src
        dst = root / op.dst
        try:
            if op.kind == OP_FILE:
                dst = Path(get_unique_name(str(dst)))
                os.rename(src, dst)
                result.renamed_files += 1
            else:
                dst.parent.mkdir(parents=True, exist_ok=True)
                if dst.exists():
                    merge_dir(str(src), str(dst))
                else:
                    shutil.move(str(src), str(dst))
                result.renamed_dirs += 1
            logger.info(f"{'文件' if op.kind == OP_FILE else '目录'}重命名：{op.src} -> {dst.relative_to(root)}")
        except Exception as error:
            result.errors.append((op, str(error)))
            logger.error(f"重命名失败：{op.src} -> {op.dst}，原因：{error}")
        if index % 256 == 0 or index == total - 1:
            observer.progress("execute", index + 1, total)

    logger.info(f"重命名完成：文件 {result.renamed_files} 个，目录 {result.renamed_dirs} 个，失败 {len(result.errors)} 个")
    return result


# ---------- 串联 ----------

@dataclass
class RoundResult:
    round_no: int
    collected: CollectResult
    added: AddResult
    plan: RenamePlan
    # 已并入新哈希的 HxNames 表（尚未保存）及其保存位置，供 apply_round 使用
    table: HxNamesTable
    hxnames_file: Path
    executed: ExecuteResult | None = None


def apply_round(
    result: RoundResult,
    observer: Observer | None = None,
    is_cancelled: Callable[[], bool] | None = None,
) -> ExecuteResult:
    """把一次预览的结果落地：先保存 HxNames，再按计划重命名。同一结果只能应用一次。"""
    if result.executed is not None:
        raise RuntimeError("该预览结果已经执行过")
    cancel = make_cancel_check(is_cancelled)
    cancel()
    result.table.save(result.hxnames_file)
    logger.info(f"已保存 HxNames：{result.hxnames_file}（共 {len(result.table)} 条）")
    result.executed = execute_plan(result.plan, observer=observer, cancel=cancel)
    return result.executed


def run_round(
    project: Project,
    round_no: int,
    dry_run: bool = True,
    observer: Observer | None = None,
    is_cancelled: Callable[[], bool] | None = None,
    app_dir: Path = APP_DIR,
) -> RoundResult:
    """运行一轮。dry_run 时不写 HxNames、不重命名；否则先保存 HxNames 再按计划重命名。

    调用前需已初始化哈希后端。
    """
    observer = observer or Observer()
    cancel = make_cancel_check(is_cancelled)
    config = make_config(project, app_dir)
    if not config.rename_dir.is_dir():
        raise ProjectError(f"解包输出目录不存在：{config.rename_dir}")
    config.temp_dir.mkdir(parents=True, exist_ok=True)

    collected = collect(project, config, round_no, observer=observer, cancel=cancel)

    observer.stage_started("hash")
    table = HxNamesTable.load(config.hxnames_file)
    added = hash_names(collected.dictionary, table, cancel=cancel)

    observer.stage_started("plan")
    plan = build_plan(config.rename_dir, table, cancel=cancel)
    result = RoundResult(
        round_no=round_no, collected=collected, added=added, plan=plan,
        table=table, hxnames_file=config.hxnames_file,
    )
    if not dry_run:
        apply_round(result, observer=observer, is_cancelled=is_cancelled)
    return result
