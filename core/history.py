"""运行历史：每次执行重命名后记录一条，保存在项目文件旁的 <项目名>.history.json 中。"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from core.scan import ScanStats


logger = logging.getLogger(__name__)

HISTORY_SUFFIX = ".history.json"


def history_path_for(project_path: Path) -> Path:
    project_path = Path(project_path)
    return project_path.with_name(project_path.stem + HISTORY_SUFFIX)


@dataclass(frozen=True)
class HistoryEntry:
    time: str
    round_no: int
    added_hashes: int
    renamed_files: int
    renamed_dirs: int
    errors: int
    cancelled: bool
    stats: ScanStats

    def to_json(self) -> dict:
        return {
            "time": self.time,
            "round": self.round_no,
            "added_hashes": self.added_hashes,
            "renamed_files": self.renamed_files,
            "renamed_dirs": self.renamed_dirs,
            "errors": self.errors,
            "cancelled": self.cancelled,
            "stats": self.stats.to_json(),
        }

    @classmethod
    def from_json(cls, data: dict) -> HistoryEntry:
        return cls(
            time=str(data.get("time", "")),
            round_no=int(data.get("round", 0)),
            added_hashes=int(data.get("added_hashes", 0)),
            renamed_files=int(data.get("renamed_files", 0)),
            renamed_dirs=int(data.get("renamed_dirs", 0)),
            errors=int(data.get("errors", 0)),
            cancelled=bool(data.get("cancelled", False)),
            stats=ScanStats.from_json(data.get("stats", {})),
        )

    @classmethod
    def now(cls, **fields) -> HistoryEntry:
        return cls(time=datetime.now().isoformat(timespec="seconds"), **fields)


def load_history(path: Path) -> list[HistoryEntry]:
    path = Path(path)
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return [HistoryEntry.from_json(item) for item in data.get("entries", [])]
    except (ValueError, TypeError, AttributeError) as error:
        logger.warning(f"运行历史无法读取，已忽略：{path}（{error}）")
        return []


def append_history(path: Path, entry: HistoryEntry) -> list[HistoryEntry]:
    entries = load_history(path) + [entry]
    path = Path(path)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(
        json.dumps({"entries": [e.to_json() for e in entries]}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    tmp.replace(path)
    return entries
