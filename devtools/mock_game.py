"""
生成一个「被 hxv4 哈希过的」模拟游戏解包目录和对应的项目文件，用于在没有真实游戏文件时开发和测试界面。

输出结构：
    <输出目录>/
        game/                 解包输出目录（rename_dir），结构仿照 KrkrExtractForCxdecV2：<包名>/<路径哈希>/<文件哈希>
        mock.hxproj           项目文件
        mock_manifest.json    哈希路径与明文路径的对照，供测试核对

哈希与真实游戏一致（哈希只取决于名称字符串）。模拟数据刻意分成几类，用来体现多轮还原：
- 第一轮：已知的目录名和数据表文件名（cglist.csv 等）可直接还原；
- 第二轮：读取第一轮还原出的数据表，推导出 CG、SD、BGM、转场图片等文件名；
- 始终无法还原：语音、场景文件等需要真实依赖（PSB 反编译）才能获得的文件，保留哈希名。

用法：
    python -m devtools.mock_game <输出目录> [--force]
"""
import argparse
import json
import logging
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

from core.hashing import get_backend, get_file_hash, get_path_hash, set_hashlib
from core.project import Project, Step


logger = logging.getLogger(__name__)

GAME_DIR_NAME = "game"
PROJECT_NAME = "mock.hxproj"
MANIFEST_NAME = "mock_manifest.json"
ENCODING = "utf-16le"

CGLIST_CSV = """\ufeff# cg 鉴赏列表（模拟数据）
thum_ev001,ev001a|ev001b
thum_ev002,ev002a
thum_sd001,sd001a01,sd001a02
"""

SOUNDLIST_CSV = """\ufeff# bgm 列表（模拟数据）
bgm01,日常
bgm02,夜
"""

SYSTRANS_INI = """\ufeff# 转场规则（模拟数据）
fade=rule_fade01:500
wipe=rule_wipe01:300
"""

# 包名 -> 包内目录 -> [(文件名, 文本内容或 None)]
MOCK_LAYOUT: dict[str, dict[str, list[tuple[str, str | None]]]] = {
    "data": {
        "main/": [
            ("cglist.csv", CGLIST_CSV),
            ("soundlist.csv", SOUNDLIST_CSV),
            ("systrans.ini", SYSTRANS_INI),
            ("envinit.tjs", None),
        ],
        "evimage/": [
            ("ev001a.png", None),
            ("ev001b.png", None),
            ("ev002a.png", None),
            ("ev003a.png", None),
        ],
        "thum/": [
            ("thum_ev001.png", None),
            ("thum_ev002.png", None),
            ("savethum_ev001.png", None),
        ],
        "sd/": [
            ("sd001.psb", None),
            ("sd001a01.png", None),
            ("sd001a02.png", None),
        ],
        "rule/": [
            ("rule_fade01.png", None),
            ("rule_wipe01.png", None),
        ],
        "scn/": [
            ("01_prologue.ks.scn", None),
            ("02_common.ks.scn", None),
        ],
    },
    "bgm": {
        "bgm/": [
            ("bgm01.ogg", None),
            ("bgm02.ogg", None),
        ],
    },
    "voice": {
        "aya/": [(f"aya_{n:04d}.ogg", None) for n in range(1, 9)],
        "mio/": [(f"mio_{n:04d}.ogg", None) for n in range(1, 6)],
    },
}

# 初始明文：已知目录名（scn/、aya/、mio/ 刻意不在其中，保持哈希状态）和数据表文件名
KNOWN_PATHNAMES = ["main/", "evimage/", "thum/", "sd/", "rule/", "bgm/"]
KNOWN_FILENAMES = ["cglist.csv", "soundlist.csv", "systrans.ini"]




@dataclass
class MockGame:
    root: Path
    game_dir: Path
    project_path: Path
    manifest: dict[str, str]  # 哈希相对路径 -> 明文相对路径（均相对 game_dir）


def build_mock_project() -> Project:
    def step(provider, round_no, **params):
        result = Step.for_provider(provider, **params)
        result.round = round_no
        return result

    main_dir = "{rename_dir}/data/main"
    return Project(
        name="模拟游戏",
        rename_dir=GAME_DIR_NAME,
        seed_pathnames=list(KNOWN_PATHNAMES),
        seed_filenames=list(KNOWN_FILENAMES),
        steps=[
            step("scan_unhashed_directory", 1, base_dir="{rename_dir}"),
            step("from_cglist_csv", 2, cglist_csv_filepath=f"{main_dir}/cglist.csv", file_encoding=ENCODING),
            step("from_soundlist_csv", 2, soundlist_csv_filepath=f"{main_dir}/soundlist.csv", file_encoding=ENCODING),
            step("from_systrans_ini", 2, systrans_ini_filepath=f"{main_dir}/systrans.ini", file_encoding=ENCODING),
            Step.for_provider("duplicate_lower"),
        ],
    )


def generate_mock_game(target_dir: Path, force: bool = False) -> MockGame:
    """生成模拟目录和项目文件。目标目录非空时，只有 force=True 且它本身是模拟目录才会覆盖。"""
    if get_backend() is None:
        raise RuntimeError("哈希后端尚未初始化，请先调用 set_hashlib()。")

    root = Path(target_dir).resolve()
    if root.exists() and any(root.iterdir()):
        if not force:
            raise FileExistsError(f"目标目录非空：{root}（使用 --force 覆盖）")
        if not (root / MANIFEST_NAME).is_file():
            raise FileExistsError(f"目标目录不是模拟目录，拒绝覆盖：{root}")
        shutil.rmtree(root)
    game_dir = root / GAME_DIR_NAME
    game_dir.mkdir(parents=True)

    manifest: dict[str, str] = {}
    for archive, dirs in MOCK_LAYOUT.items():
        for pathname, files in dirs.items():
            hashed_dir = game_dir / archive / get_path_hash(pathname)
            hashed_dir.mkdir(parents=True, exist_ok=True)
            for filename, content in files:
                hashed_file = hashed_dir / get_file_hash(filename)
                if content is None:
                    hashed_file.write_bytes(f"mock:{archive}/{pathname}{filename}".encode())
                else:
                    hashed_file.write_text(content, encoding=ENCODING)
                manifest[hashed_file.relative_to(game_dir).as_posix()] = f"{archive}/{pathname}{filename}"

    (root / MANIFEST_NAME).write_text(
        json.dumps({"hash_backend": get_backend().name, "files": manifest}, ensure_ascii=False, indent=2),
        encoding="UTF-8",
    )
    project_path = build_mock_project().save(root / PROJECT_NAME)
    return MockGame(root=root, game_dir=game_dir, project_path=project_path, manifest=manifest)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="生成 hxv4 模拟游戏解包目录和项目文件")
    parser.add_argument("target_dir", type=Path)
    parser.add_argument("--force", action="store_true", help="覆盖已有的模拟目录")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(message)s")
    set_hashlib()
    try:
        mock = generate_mock_game(args.target_dir, force=args.force)
    except FileExistsError as error:
        logger.error(error)
        return 1
    logger.info(f"已生成 {len(mock.manifest)} 个模拟文件，项目文件：{mock.project_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
