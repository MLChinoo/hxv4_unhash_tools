import json

import pytest

from config import Config
from core.legacy import run_legacy
from devtools.mock_game import MANIFEST_NAME, build_round_dictionary, generate_mock_game
from tests.conftest import PROJECT_DIR
from tools.get_progress_percent import get_progress_percent


def _progress(game_dir):
    # manifest 本身不是游戏文件，不计入进度
    manifest = game_dir / MANIFEST_NAME
    data = manifest.read_bytes()
    manifest.unlink()
    try:
        return get_progress_percent(str(game_dir))
    finally:
        manifest.write_bytes(data)


def test_generate_refuses_non_mock_dir(hash_backend, tmp_path):
    (tmp_path / "something").write_text("x")
    with pytest.raises(FileExistsError):
        generate_mock_game(tmp_path, force=True)


def test_two_rounds_restore_names(hash_backend, tmp_path):
    game_dir = tmp_path / "game"
    manifest = generate_mock_game(game_dir)
    assert json.loads((game_dir / MANIFEST_NAME).read_text(encoding="UTF-8"))["hash_backend"] == "python"

    config = Config(project_dir=PROJECT_DIR, rename_dir=game_dir, hxnames_file=tmp_path / "HxNames.lst")
    before = _progress(game_dir)

    run_legacy(config, build_round_dictionary(config, 1))
    after_round1 = _progress(game_dir)
    assert (game_dir / "data" / "main" / "cglist.csv").is_file()
    assert not (game_dir / "data" / "evimage" / "ev001a.png").exists()

    run_legacy(config, build_round_dictionary(config, 2))
    after_round2 = _progress(game_dir)
    for name in ("data/evimage/ev001a.png", "data/sd/sd001a02.png", "bgm/bgm/bgm02.ogg", "data/rule/rule_wipe01.png"):
        assert (game_dir / name).is_file(), name

    assert before < after_round1 < after_round2 < 1
    # 语音和场景目录没有来源，应保持哈希名
    assert not (game_dir / "voice" / "aya").exists()
    assert len(manifest) == sum(1 for p in game_dir.rglob("*") if p.is_file()) - 1
