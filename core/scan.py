"""扫描解包目录，统计哪些文件 / 目录仍是哈希名，供概览和目录浏览使用。"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterator

from core.hashing import is_file_hash, is_path_hash


# 未知文件，与游戏无关，疑似为 GARbro 提取时的 bug（沿用 tools/get_progress_percent.py 的处理）
IGNORED_FILES = frozenset({"2EA4AAEC6A09F9D17E2A5A7AC422FB64B6A42195C55CF6772FB30C0FA0120C8D"})


@dataclass(eq=False)
class DirNode:
    name: str
    rel: str                      # 相对解包目录，以 / 分隔；根目录为 ""
    hashed: bool
    parent: DirNode | None = None
    dirs: list[DirNode] = field(default_factory=list)
    files: list[str] = field(default_factory=list)
    # 以下为包含子目录在内的累计数（不含自身这个目录）
    total_files: int = 0
    hashed_files: int = 0
    total_dirs: int = 0
    hashed_dirs: int = 0

    @property
    def own_hashed_files(self) -> int:
        return sum(1 for name in self.files if is_file_hash(name))

    @property
    def restored_ratio(self) -> float:
        """子树中已还原的比例（文件与目录合计）；空目录视为 1。"""
        total = self.total_files + self.total_dirs
        return 1.0 if total == 0 else 1 - (self.hashed_files + self.hashed_dirs) / total

    def walk(self) -> Iterator[DirNode]:
        yield self
        for child in self.dirs:
            yield from child.walk()

    def find(self, rel: str) -> DirNode | None:
        rel = rel.strip("/")
        node = self
        for part in rel.split("/") if rel else []:
            node = next((d for d in node.dirs if d.name == part), None)
            if node is None:
                return None
        return node


@dataclass(frozen=True)
class ScanStats:
    total_files: int
    hashed_files: int
    total_dirs: int
    hashed_dirs: int

    @property
    def restored_files(self) -> int:
        return self.total_files - self.hashed_files

    @property
    def restored_dirs(self) -> int:
        return self.total_dirs - self.hashed_dirs

    @staticmethod
    def _ratio(hashed: int, total: int) -> float:
        return 1.0 if total == 0 else 1 - hashed / total

    @property
    def file_ratio(self) -> float:
        return self._ratio(self.hashed_files, self.total_files)

    @property
    def dir_ratio(self) -> float:
        return self._ratio(self.hashed_dirs, self.total_dirs)

    @property
    def overall_ratio(self) -> float:
        """与 tools/get_progress_percent.py 相同的口径：文件和目录合计。"""
        return self._ratio(self.hashed_files + self.hashed_dirs, self.total_files + self.total_dirs)

    def to_json(self) -> dict:
        return {
            "total_files": self.total_files,
            "hashed_files": self.hashed_files,
            "total_dirs": self.total_dirs,
            "hashed_dirs": self.hashed_dirs,
        }

    @classmethod
    def from_json(cls, data: dict) -> ScanStats:
        return cls(**{key: int(data.get(key, 0)) for key in ("total_files", "hashed_files", "total_dirs", "hashed_dirs")})


def scan_tree(root: Path, is_cancelled: Callable[[], bool] | None = None) -> DirNode:
    root = Path(root)
    if not root.is_dir():
        raise FileNotFoundError(f"目录不存在：{root}")
    tree = DirNode(name=root.name, rel="", hashed=False)

    def visit(node: DirNode, path: str) -> None:
        if is_cancelled is not None and is_cancelled():
            raise InterruptedError("扫描已取消")
        try:
            entries = sorted(os.scandir(path), key=lambda e: e.name)
        except OSError:
            return
        for entry in entries:
            if entry.is_dir(follow_symlinks=False):
                rel = f"{node.rel}/{entry.name}" if node.rel else entry.name
                child = DirNode(name=entry.name, rel=rel, hashed=is_path_hash(entry.name), parent=node)
                node.dirs.append(child)
                visit(child, entry.path)
            elif entry.name not in IGNORED_FILES:
                node.files.append(entry.name)
        node.total_files = len(node.files) + sum(d.total_files for d in node.dirs)
        node.hashed_files = node.own_hashed_files + sum(d.hashed_files for d in node.dirs)
        node.total_dirs = len(node.dirs) + sum(d.total_dirs for d in node.dirs)
        node.hashed_dirs = sum(d.hashed for d in node.dirs) + sum(d.hashed_dirs for d in node.dirs)

    visit(tree, str(root))
    return tree


def stats_of(node: DirNode) -> ScanStats:
    return ScanStats(node.total_files, node.hashed_files, node.total_dirs, node.hashed_dirs)


def scan_stats(root: Path) -> ScanStats:
    return stats_of(scan_tree(root))


def top_hashed_dirs(tree: DirNode, limit: int = 10) -> list[DirNode]:
    """直接包含最多哈希文件的目录（不含子目录），便于决定下一步补充哪类来源。"""
    candidates = [node for node in tree.walk() if node.own_hashed_files]
    candidates.sort(key=lambda n: (-n.own_hashed_files, n.rel))
    return candidates[:limit]
