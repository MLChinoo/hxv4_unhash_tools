import os

from core.hashing import get_file_hash, get_path_hash, is_file_hash, is_path_hash
from core.history import HistoryEntry, append_history, history_path_for, load_history
from core.pipeline import run_round
from core.project import Project
from core.scan import IGNORED_FILES, scan_stats, scan_tree, stats_of, top_hashed_dirs
from devtools.mock_game import generate_mock_game


def get_progress_percent(root_dir) -> float:
    """原 tools/get_progress_percent.py 的独立实现，用来交叉核对 scan_tree 的统计口径。"""
    total = hashed = 0
    for _root, dirs, files in os.walk(root_dir):
        total += len(dirs)
        hashed += sum(is_path_hash(d) for d in dirs)
        files = [f for f in files if f not in IGNORED_FILES]
        total += len(files)
        hashed += sum(is_file_hash(f) for f in files)
    return 1 - hashed / total


def test_scan_counts_match_progress_tool(hash_backend, tmp_path):
    mock = generate_mock_game(tmp_path / "mock")
    (mock.game_dir / next(iter(IGNORED_FILES))).write_text("junk")
    tree = scan_tree(mock.game_dir)
    stats = stats_of(tree)
    assert stats.total_files == len(mock.manifest) and stats.hashed_files == len(mock.manifest)
    assert stats.overall_ratio == get_progress_percent(str(mock.game_dir))

    run_round(Project.load(mock.project_path), 1, dry_run=False)
    after = scan_stats(mock.game_dir)
    # 6 个还原出的目录 + data/、bgm/、voice/ 三个本来就是明文的包目录
    assert after.restored_files == 3 and after.restored_dirs == 9
    assert after.overall_ratio == get_progress_percent(str(mock.game_dir))


def test_tree_find_and_top_dirs(hash_backend, tmp_path):
    root = tmp_path / "game"
    hashed = root / "data" / get_path_hash("x/")
    hashed.mkdir(parents=True)
    for name in ("a", "b", "c"):
        (hashed / get_file_hash(name)).write_text("")
    (root / "data" / "plain.txt").write_text("")
    (root / "data" / get_file_hash("d")).write_text("")

    tree = scan_tree(root)
    data = tree.find("data")
    assert data.total_files == 5 and data.hashed_files == 4
    assert data.total_dirs == 1 and data.hashed_dirs == 1
    assert data.restored_ratio == 1 - 5 / 6
    assert tree.find(f"data/{hashed.name}").hashed
    assert tree.find("nope") is None
    assert [n.rel for n in top_hashed_dirs(tree)] == [f"data/{hashed.name}", "data"]


def test_history_roundtrip(tmp_path):
    project_path = tmp_path / "game.hxproj"
    path = history_path_for(project_path)
    assert path.name == "game.history.json"
    assert load_history(path) == []

    stats = scan_stats(tmp_path)
    entry = HistoryEntry.now(round_no=1, added_hashes=5, renamed_files=3, renamed_dirs=1, errors=0, cancelled=False, stats=stats)
    append_history(path, entry)
    append_history(path, entry)
    loaded = load_history(path)
    assert len(loaded) == 2 and loaded[0] == entry

    path.write_text("not json", encoding="utf-8")
    assert load_history(path) == []
