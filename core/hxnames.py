"""
HxNames.lst 读写：每行 ``哈希:明文``，16 位哈希为路径名（以 / 结尾），64 位哈希为文件名。
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path

from core.hashing import get_file_hash, get_path_hash, is_file_hash, is_path_hash


logger = logging.getLogger(__name__)


KIND_PATH = "path"
KIND_FILE = "file"


def normalize_name(name: str) -> str:
    return name.strip().replace("\ufeff", "")


def check_pathname(name: str) -> str | None:
    """返回路径名的问题描述；合法时返回 None。"""
    if not name.endswith("/"):
        return "目录名必须以 / 结尾"
    if ":" in name or "\n" in name:
        return "不能包含 : 或换行"
    return None


def check_filename(name: str) -> str | None:
    """返回文件名的问题描述；合法时返回 None。哈希只针对文件名本身，不含目录。"""
    if "/" in name or "\\" in name:
        return "文件名不能包含目录分隔符"
    if ":" in name or "\n" in name:
        return "不能包含 : 或换行"
    return None


def guess_kind(name: str) -> str:
    """以 / 结尾的视为目录名，其余视为文件名。"""
    return KIND_PATH if name.endswith("/") else KIND_FILE


@dataclass
class AddResult:
    new_pathnames: dict[str, str] = field(default_factory=dict)  # 明文 -> 哈希
    new_filenames: dict[str, str] = field(default_factory=dict)
    rejected: list[str] = field(default_factory=list)

    @property
    def total(self) -> int:
        return len(self.new_pathnames) + len(self.new_filenames)


class HxNamesTable:
    def __init__(self):
        self.path_hash_by_name: dict[str, str] = {}
        self.file_hash_by_name: dict[str, str] = {}
        self._name_by_path_hash: dict[str, str] | None = None
        self._name_by_file_hash: dict[str, str] | None = None

    def __len__(self) -> int:
        return len(self.path_hash_by_name) + len(self.file_hash_by_name)

    # ---------- 读写 ----------

    @classmethod
    def load(cls, path: Path) -> HxNamesTable:
        table = cls()
        path = Path(path)
        if not path.is_file():
            return table
        with path.open(encoding="utf-8-sig") as file:
            for line_no, line in enumerate(file, start=1):
                line = line.rstrip("\r\n")
                if not line.strip():
                    continue
                hx_hash, sep, name = line.partition(":")
                if not sep:
                    raise ValueError(f"{path}:{line_no} 格式错误：{line!r}")
                if is_path_hash(hx_hash):
                    table.path_hash_by_name[name] = hx_hash.upper()
                elif is_file_hash(hx_hash):
                    table.file_hash_by_name[name] = hx_hash.upper()
                else:
                    raise ValueError(f"{path}:{line_no} 不是有效的哈希：{hx_hash!r}")
        return table

    def save(self, path: Path) -> None:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        with tmp.open("w", encoding="utf-8", newline="\n") as file:
            for mapping in (self.path_hash_by_name, self.file_hash_by_name):
                for name, hx_hash in mapping.items():
                    file.write(f"{hx_hash}:{name}\n")
        tmp.replace(path)

    # ---------- 查询 ----------

    def name_for_path_hash(self, hx_hash: str) -> str | None:
        if self._name_by_path_hash is None:
            self._name_by_path_hash = {h: n for n, h in self.path_hash_by_name.items()}
        return self._name_by_path_hash.get(hx_hash.upper())

    def name_for_file_hash(self, hx_hash: str) -> str | None:
        if self._name_by_file_hash is None:
            self._name_by_file_hash = {h: n for n, h in self.file_hash_by_name.items()}
        return self._name_by_file_hash.get(hx_hash.upper())

    # ---------- 添加 ----------

    def add_names(self, pathnames, filenames, cancel=None) -> AddResult:
        """计算新明文的哈希并加入表中，返回新增条目。需已初始化哈希后端。"""
        result = AddResult()
        for raw in pathnames:
            name = normalize_name(raw)
            if not name or name in self.path_hash_by_name:
                continue
            if check_pathname(name):
                result.rejected.append(name)
                continue
            result.new_pathnames[name] = get_path_hash(name)
        for index, raw in enumerate(filenames):
            if cancel is not None and index % 2048 == 0:
                cancel()
            name = normalize_name(raw)
            if not name or name in self.file_hash_by_name:
                continue
            if check_filename(name):
                result.rejected.append(name)
                continue
            result.new_filenames[name] = get_file_hash(name)

        if result.rejected:
            logger.warning(f"忽略 {len(result.rejected)} 个不合法的明文，例如：{result.rejected[:5]}")
        self.path_hash_by_name.update(result.new_pathnames)
        self.file_hash_by_name.update(result.new_filenames)
        self._name_by_path_hash = None
        self._name_by_file_hash = None
        return result
