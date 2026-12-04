"""辅助工具（原 tools/ 下的脚本）：生成干净的 HxNames、合并其他 HxNames、还原 GARbro 扁平输出的目录结构，以及运行环境检查。"""
from __future__ import annotations

import importlib.util
import logging
import os
import platform
import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from config import Config
from core.hashing import get_backend, is_file_hash, is_path_hash
from core.hxnames import AddResult, HxNamesTable
from core.scan import IGNORED_FILES


logger = logging.getLogger(__name__)

ROOT_PATHNAME = "/"


def _check(is_cancelled: Callable[[], bool] | None) -> None:
    if is_cancelled is not None and is_cancelled():
        raise InterruptedError("已取消")


# ---------- 生成干净的 HxNames ----------

@dataclass
class CleanResult:
    table: HxNamesTable
    # 目录中已还原、但在来源 HxNames 里找不到的名称（例如重名时追加了 _unique_salt 的文件），不会写入
    missing_pathnames: list[str] = field(default_factory=list)
    missing_filenames: list[str] = field(default_factory=list)

    @property
    def missing(self) -> int:
        return len(self.missing_pathnames) + len(self.missing_filenames)


def generate_clean_hxnames(
    source: HxNamesTable,
    unhashed_dir: Path,
    is_cancelled: Callable[[], bool] | None = None,
) -> CleanResult:
    """只保留解包目录中实际出现（且已还原）的名称。

    HxNames.lst 为了命中更多哈希会积累大量冗余条目；发布前可用它生成一份只含真实文件名的干净版本。
    unhashed_dir 下的每个子目录视为一个 xp3 包，目录名按相对于包的路径（如 ``locale/cn/``）计算。
    """
    unhashed_dir = Path(unhashed_dir)
    if not unhashed_dir.is_dir():
        raise FileNotFoundError(f"目录不存在：{unhashed_dir}")
    result = CleanResult(HxNamesTable())
    clean = result.table
    missing_paths: set[str] = set()
    missing_files: set[str] = set()

    for archive in sorted(p for p in unhashed_dir.iterdir() if p.is_dir()):
        for current, dirs, files in os.walk(archive):
            _check(is_cancelled)
            dirs.sort()
            rel = Path(current).relative_to(archive).as_posix()
            parts = [] if rel == "." else rel.split("/")
            real_files = [name for name in files if name not in IGNORED_FILES]

            # 目录：只有直接包含文件的目录在加密时被哈希过；中间目录在来源中有就保留
            if not any(is_path_hash(part) for part in parts):
                pathname = "/".join(parts) + "/" if parts else ROOT_PATHNAME
                known = source.path_hash_by_name.get(pathname)
                if known is not None and (parts or real_files):  # 包根目录 "/" 只在直接有文件时需要
                    clean.path_hash_by_name[pathname] = known
                elif known is None and real_files:
                    missing_paths.add(pathname)

            for name in real_files:
                if is_file_hash(name):
                    continue
                known = source.file_hash_by_name.get(name)
                if known is not None:
                    clean.file_hash_by_name[name] = known
                else:
                    missing_files.add(name)

    result.missing_pathnames = sorted(missing_paths)
    result.missing_filenames = sorted(missing_files)
    logger.info(
        f"干净的 HxNames：目录 {len(clean.path_hash_by_name)} 条，文件 {len(clean.file_hash_by_name)} 条；"
        f"来源中找不到、已忽略 {result.missing} 个名称"
    )
    return result


# ---------- 合并其他 HxNames ----------

@dataclass
class MergeResult:
    added: AddResult
    source_total: int
    # 来源文件中哈希与本工具算出的不一致的条目数（可能来自其他算法变体），已按重新计算的哈希加入
    mismatched: int


def merge_hxnames(target: HxNamesTable, source_path: Path) -> MergeResult:
    """把另一份 HxNames.lst 的明文加入 target。哈希一律重新计算，不信任来源文件中的哈希。"""
    source = HxNamesTable.load(Path(source_path))
    added = target.add_names(list(source.path_hash_by_name), list(source.file_hash_by_name))
    mismatched = sum(
        1 for name, hx_hash in added.new_pathnames.items() if source.path_hash_by_name.get(name) != hx_hash
    ) + sum(
        1 for name, hx_hash in added.new_filenames.items() if source.file_hash_by_name.get(name) != hx_hash
    )
    if mismatched:
        logger.warning(f"{source_path} 中有 {mismatched} 条哈希与重新计算的结果不一致，已按重新计算的哈希加入")
    logger.info(f"从 {source_path} 合并了 {added.total} 条新明文（来源共 {len(source)} 条）")
    return MergeResult(added=added, source_total=len(source), mismatched=mismatched)


# ---------- 还原 GARbro 的扁平目录 ----------

@dataclass(frozen=True)
class FlatMove:
    src: Path
    dst: Path

    @property
    def conflict(self) -> bool:
        return self.dst.exists()


def split_flat_name(filename: str) -> tuple[list[str], str] | None:
    """``<路径哈希>_<文件哈希>`` → (目录部分, 文件名)；不是这种形式时返回 None。"""
    stem, ext = os.path.splitext(filename)
    parts = stem.split("_")
    if len(parts) < 2 or not is_file_hash(parts[-1]) or not all(is_path_hash(p) for p in parts[:-1]):
        return None
    return parts[:-1], parts[-1] + ext


def plan_flat_restore(root: Path) -> list[FlatMove]:
    """GARbro 有时不按目录结构输出，而是把 ``94D4A97C61498621/00A9…`` 写成 ``94D4A97C61498621_00A9…``。

    检查 root 本身及其直接子目录（即每个 xp3 包）中的文件，找出这种形式的文件名。
    只处理由哈希组成的文件名，已还原的、本来就带下划线的文件名（如 ``bg_01.png``）不会被误拆。
    """
    root = Path(root)
    if not root.is_dir():
        raise FileNotFoundError(f"目录不存在：{root}")
    moves = []
    for folder in [root, *sorted(p for p in root.iterdir() if p.is_dir())]:
        for entry in sorted(folder.iterdir()):
            if not entry.is_file():
                continue
            split = split_flat_name(entry.name)
            if split is not None:
                dirs, name = split
                moves.append(FlatMove(entry, folder.joinpath(*dirs, name)))
    return moves


@dataclass
class FlatRestoreResult:
    moved: int = 0
    skipped: list[FlatMove] = field(default_factory=list)  # 目标已存在，未移动


def apply_flat_restore(moves: list[FlatMove]) -> FlatRestoreResult:
    result = FlatRestoreResult()
    for move in moves:
        if move.dst.exists() or not move.src.is_file():
            result.skipped.append(move)
            continue
        move.dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(move.src, move.dst)
        result.moved += 1
    if result.skipped:
        logger.warning(f"{len(result.skipped)} 个文件的目标已存在，未移动，例如：{result.skipped[0].src}")
    logger.info(f"已还原目录结构：移动 {result.moved} 个文件")
    return result


# ---------- 运行环境 ----------

@dataclass(frozen=True)
class EnvCheck:
    name: str
    ok: bool
    detail: str
    needed_by: str


def check_environment(app_dir: Path) -> list[EnvCheck]:
    """检查外部依赖是否就绪。缺少时只影响用到它的来源，不影响其余功能。"""
    config = Config(project_dir=app_dir, rename_dir=app_dir)
    checks = []
    backend = get_backend()
    checks.append(EnvCheck("哈希后端", backend is not None, backend.name if backend else "未初始化", "全部功能"))
    for name, path, needed_by in (
        ("KrkrHxv4Hash.dll", config.krkrhxv4hash_dll, "dll 哈希后端"),
        ("TjsParser.dll", config.tjsparser_dll, "解析 .tjs / .stage 的来源"),
        ("PsbDecompile.exe", config.psbdecompile_exe, "scan_psb_and_decompile 系列来源"),
        ("pbd2json.exe", config.pbd2json_exe, "读取 .pbd 的来源"),
    ):
        checks.append(EnvCheck(name, path.is_file(), str(path), needed_by))
    pythonnet = importlib.util.find_spec("pythonnet") is not None
    checks.append(EnvCheck(
        "pythonnet", pythonnet, "已安装" if pythonnet else "未安装（pip install pythonnet）", "TjsParser.dll"
    ))
    windows = sys.platform == "win32"
    checks.append(EnvCheck(
        "Windows 环境",
        windows,
        f"{platform.system()} {platform.release()}" + ("" if windows else "：.exe / .dll 需要在 Windows 或 Wine 中运行"),
        "TjsParser、PsbDecompile、pbd2json",
    ))
    return checks
