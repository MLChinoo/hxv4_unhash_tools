from pathlib import Path

import pytest

from core.hashing import get_file_hash, get_path_hash
from core.hxnames import HxNamesTable
from core.scan import IGNORED_FILES
from core.tools import (
    apply_flat_restore,
    check_environment,
    generate_clean_hxnames,
    merge_hxnames,
    plan_flat_restore,
    split_flat_name,
)
from tests.conftest import PROJECT_DIR


def _touch(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"")


def test_generate_clean_hxnames(tmp_path, hash_backend):
    root = tmp_path / "game"
    _touch(root / "data" / "bgimage" / "bg01.png")
    _touch(root / "data" / "bgimage" / "bg01_1_unique_salt.png")  # 重名改出来的，不在来源中
    _touch(root / "data" / "locale" / "cn" / "text.txt")          # locale/ 是中间目录
    _touch(root / "data" / get_path_hash("scn/") / get_file_hash("a.scn"))
    _touch(root / "data" / "startup.tjs")                         # 包根目录有文件 → 需要 "/"
    _touch(root / "data" / "unknown" / next(iter(IGNORED_FILES)))
    _touch(root / "voice" / "aya" / "aya_0001.ogg")

    source = HxNamesTable()
    source.add_names(
        ["/", "bgimage/", "locale/cn/", "aya/", "scn/", "unused/"],
        ["bg01.png", "text.txt", "startup.tjs", "aya_0001.ogg", "a.scn", "unused.png"],
    )
    result = generate_clean_hxnames(source, root)
    clean = result.table

    assert set(clean.path_hash_by_name) == {"/", "bgimage/", "locale/cn/", "aya/"}
    assert set(clean.file_hash_by_name) == {"bg01.png", "text.txt", "startup.tjs", "aya_0001.ogg"}
    assert clean.file_hash_by_name["bg01.png"] == get_file_hash("bg01.png")
    assert result.missing_filenames == ["bg01_1_unique_salt.png"]
    # unknown/ 只含忽略的文件，不算缺失；locale/ 是中间目录，也不算缺失
    assert result.missing_pathnames == []

    with pytest.raises(FileNotFoundError):
        generate_clean_hxnames(source, tmp_path / "nope")


def test_generate_clean_reports_missing_dirs(tmp_path, hash_backend):
    _touch(tmp_path / "game" / "data" / "video" / "op.mp4")
    result = generate_clean_hxnames(HxNamesTable(), tmp_path / "game")
    assert result.missing_pathnames == ["video/"]
    assert result.missing_filenames == ["op.mp4"]
    assert len(result.table) == 0


def test_merge_hxnames_recomputes_hashes(tmp_path, hash_backend):
    source_path = tmp_path / "other.lst"
    wrong = "0" * 64
    source_path.write_text(
        f"{get_path_hash('bgm/')}:bgm/\n"
        f"{get_file_hash('bgm01.ogg')}:bgm01.ogg\n"
        f"{wrong}:bgm02.ogg\n",
        encoding="utf-8",
    )
    target = HxNamesTable()
    target.add_names([], ["bgm01.ogg"])
    result = merge_hxnames(target, source_path)

    assert result.source_total == 3
    assert result.added.total == 2  # bgm01.ogg 已存在
    assert result.mismatched == 1
    assert target.file_hash_by_name["bgm02.ogg"] == get_file_hash("bgm02.ogg")
    assert target.path_hash_by_name["bgm/"] == get_path_hash("bgm/")


def test_split_flat_name(hash_backend):
    path_hash, file_hash = get_path_hash("bgm/"), get_file_hash("bgm01.ogg")
    assert split_flat_name(f"{path_hash}_{file_hash}") == ([path_hash], file_hash)
    assert split_flat_name(f"{path_hash}_{file_hash}.ogg") == ([path_hash], f"{file_hash}.ogg")
    assert split_flat_name("bg_01.png") is None
    assert split_flat_name(file_hash) is None
    assert split_flat_name(f"notahash_{file_hash}") is None


def test_flat_restore(tmp_path, hash_backend):
    root = tmp_path / "game"
    path_hash = get_path_hash("bgm/")
    files = [get_file_hash(f"bgm0{n}.ogg") for n in (1, 2)]
    for name in files:
        _touch(root / "bgm" / f"{path_hash}_{name}")
    _touch(root / "bgm" / "bg_01.png")
    _touch(root / "bgm" / path_hash / files[1])  # 目标已存在

    moves = plan_flat_restore(root)
    assert len(moves) == 2
    assert all(move.dst.parent == root / "bgm" / path_hash for move in moves)
    assert [move.conflict for move in moves] == [False, True] or [move.conflict for move in moves] == [True, False]

    result = apply_flat_restore(moves)
    assert result.moved == 1 and len(result.skipped) == 1
    assert (root / "bgm" / path_hash / files[0]).is_file()
    assert (root / "bgm" / "bg_01.png").is_file()
    assert (root / "bgm" / f"{path_hash}_{files[1]}").is_file()  # 冲突的保留原样


def test_check_environment(hash_backend):
    checks = {check.name: check for check in check_environment(PROJECT_DIR)}
    assert checks["哈希后端"].ok and checks["哈希后端"].detail == "python"
    assert checks["KrkrHxv4Hash.dll"].ok  # 仓库自带
    assert "Windows 环境" in checks
