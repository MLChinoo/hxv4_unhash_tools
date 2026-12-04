from pathlib import Path

import pytest

from core.hashing import get_file_hash, get_path_hash
from core.hxnames import HxNamesTable
from core.pipeline import (
    CONFLICT_MERGE,
    CONFLICT_RENAMED,
    Cancelled,
    Observer,
    build_plan,
    execute_plan,
    run_round,
)
from core.project import Project, ProjectError, Step
from devtools.mock_game import MANIFEST_NAME, generate_mock_game
from tools.get_progress_percent import get_progress_percent


def _snapshot(directory: Path) -> list[str]:
    return sorted(p.relative_to(directory).as_posix() for p in directory.rglob("*"))


@pytest.fixture
def mock(hash_backend, tmp_path):
    return generate_mock_game(tmp_path / "mock")


def test_generate_refuses_non_mock_dir(hash_backend, tmp_path):
    (tmp_path / "something").write_text("x")
    with pytest.raises(FileExistsError):
        generate_mock_game(tmp_path, force=True)


def test_dry_run_changes_nothing(mock):
    project = Project.load(mock.project_path)
    before = _snapshot(mock.root)
    result = run_round(project, 1, dry_run=True)
    assert _snapshot(mock.root) == before
    assert result.executed is None
    assert result.added.total > 0
    assert any(op.final.as_posix() == "data/main/cglist.csv" for op in result.plan.file_ops)


def test_two_rounds_restore_names(mock):
    project = Project.load(mock.project_path)
    progress = [get_progress_percent(str(mock.game_dir))]

    first = run_round(project, 1, dry_run=False)
    assert first.executed.errors == []
    progress.append(get_progress_percent(str(mock.game_dir)))
    assert (mock.game_dir / "data" / "main" / "cglist.csv").is_file()
    assert not (mock.game_dir / "data" / "evimage" / "ev001a.png").exists()
    # 第二轮的输入在第一轮时还不存在，应被跳过而非报错
    assert (mock.root / "HxNames.lst").is_file()

    second = run_round(project, 2, dry_run=False)
    assert second.collected.errors == []
    assert all(s.skipped is None for s in second.collected.steps)
    progress.append(get_progress_percent(str(mock.game_dir)))
    for name in ("data/evimage/ev001a.png", "data/sd/sd001a02.png", "bgm/bgm/bgm02.ogg", "data/rule/rule_wipe01.png"):
        assert (mock.game_dir / name).is_file(), name

    assert progress[0] < progress[1] < progress[2] < 1
    # 语音和场景目录没有来源，应保持哈希名
    assert not (mock.game_dir / "voice" / "aya").exists()
    # 剩下 scn/、aya/、mio/ 三个目录，以及 envinit.tjs、ev003a.png、2 个场景文件和 13 个语音
    assert (second.plan.hashed_dirs_left, second.plan.hashed_files_left) == (3, 17)
    files_left = sum(1 for p in mock.game_dir.rglob("*") if p.is_file())
    assert files_left == len(mock.manifest)


def test_round_reports_steps_to_observer_and_skips_missing_inputs(mock):
    project = Project.load(mock.project_path)
    events = []

    class Recorder(Observer):
        def stage_started(self, stage):
            events.append(("stage", stage))

        def step_finished(self, index, total, step, result):
            events.append(("step", step.provider, result.skipped is not None))

    run_round(project, 2, dry_run=True, observer=Recorder())
    assert ("stage", "collect") in events and ("stage", "plan") in events
    assert ("step", "from_cglist_csv", True) in events  # 第一轮之前 cglist.csv 仍是哈希名
    assert ("step", "duplicate_lower", False) in events


def test_cancel_stops_before_touching_files(mock):
    project = Project.load(mock.project_path)
    before = _snapshot(mock.root)
    with pytest.raises(Cancelled):
        run_round(project, 1, dry_run=False, is_cancelled=lambda: True)
    assert _snapshot(mock.root) == before


def test_provider_error_does_not_abort_round(mock):
    project = Project.load(mock.project_path)
    broken = mock.game_dir / "broken.csv"
    broken.write_bytes(b"\x00\xd8")  # 不完整的 UTF-16 代理对，读取时抛出 UnicodeDecodeError
    bad = Step.for_provider("from_cglist_csv", cglist_csv_filepath=str(broken))
    bad.round = 1
    project.steps.insert(0, bad)

    result = run_round(project, 1, dry_run=True)
    assert [s.provider for s in result.collected.errors] == ["from_cglist_csv"]
    assert "UnicodeDecodeError" in result.collected.errors[0].error
    assert result.added.total > 0  # 其它步骤和初始明文照常生效


def test_missing_rename_dir(tmp_path):
    with pytest.raises(ProjectError):
        run_round(Project(rename_dir="nope", path=tmp_path / "p.hxproj"), 1)


def test_plan_conflicts(hash_backend, tmp_path):
    root = tmp_path / "game"
    hashed_dir = root / "data" / get_path_hash("main/")
    hashed_dir.mkdir(parents=True)
    (hashed_dir / get_file_hash("a.csv")).write_text("new")
    (hashed_dir / "a.csv").write_text("old")  # 同名明文文件已存在
    (root / "data" / "main").mkdir()          # 目标目录已存在
    (root / "data" / "main" / "keep.txt").write_text("keep")

    table = HxNamesTable()
    table.add_names(["main/"], ["a.csv"])
    plan = build_plan(root, table)

    file_op, dir_op = plan.ops
    assert file_op.conflict == CONFLICT_RENAMED and file_op.dst.name == "a_1_unique_salt.csv"
    assert dir_op.conflict == CONFLICT_MERGE and dir_op.dst.as_posix() == "data/main"

    result = execute_plan(plan)
    assert result.errors == []
    merged = root / "data" / "main"
    assert sorted(p.name for p in merged.iterdir()) == ["a.csv", "a_1_unique_salt.csv", "keep.txt"]
    assert (merged / "a_1_unique_salt.csv").read_text() == "new"
    assert not hashed_dir.exists()


def test_plan_nested_path_and_root_marker(hash_backend, tmp_path):
    root = tmp_path / "game"
    nested = root / "data" / get_path_hash("locale/cn/")
    parent = root / "data" / get_path_hash("locale/")
    root_marker = root / "voice" / get_path_hash("/")
    for d in (nested, parent, root_marker):
        d.mkdir(parents=True)
    (nested / get_file_hash("t.txt")).write_text("cn")
    (parent / get_file_hash("u.txt")).write_text("locale")
    (root_marker / get_file_hash("v.ogg")).write_text("voice")

    table = HxNamesTable()
    table.add_names(["locale/cn/", "locale/", "/"], ["t.txt", "u.txt", "v.ogg"])
    result = execute_plan(build_plan(root, table))

    assert result.errors == []
    assert (root / "data" / "locale" / "cn" / "t.txt").read_text() == "cn"
    assert (root / "data" / "locale" / "u.txt").read_text() == "locale"
    assert (root / "voice" / "v.ogg").read_text() == "voice"


def test_final_paths_follow_later_dir_moves(hash_backend, tmp_path):
    root = tmp_path / "game"
    inner = root / "data" / get_path_hash("locale/") / get_path_hash("cn/")
    inner.mkdir(parents=True)
    (inner / get_file_hash("t.txt")).write_text("x")
    table = HxNamesTable()
    table.add_names(["locale/", "cn/"], ["t.txt"])
    plan = build_plan(root, table)
    finals = {op.final.as_posix() for op in plan.ops}
    assert finals == {"data/locale/cn/t.txt", "data/locale/cn", "data/locale"}
    execute_plan(plan)
    assert (root / "data" / "locale" / "cn" / "t.txt").is_file()
