"""
生成一个「被 hxv4 哈希过的」模拟游戏解包目录，用于在没有真实游戏文件时开发和测试界面。

目录结构仿照 KrkrExtractForCxdecV2 的输出：<包名>/<路径哈希>/<文件哈希>。
哈希由当前哈希后端计算（Linux 上默认为 fake），因此生成的目录只能用同一后端还原。

模拟数据刻意分成几类，用来体现多轮还原：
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
from pathlib import Path

from config import Config
from core.hashing import get_backend, get_file_hash, get_path_hash, set_hashlib
from plain_dict import PlainDict


logger = logging.getLogger(__name__)

PROJECT_DIR = Path(__file__).resolve().parents[1]
MANIFEST_NAME = "mock_manifest.json"
ENCODING = "utf-16le"

CGLIST_CSV = """﻿# cg 鉴赏列表（模拟数据）
thum_ev001,ev001a|ev001b
thum_ev002,ev002a
thum_sd001,sd001a01,sd001a02
"""

SOUNDLIST_CSV = """﻿# bgm 列表（模拟数据）
bgm01,日常
bgm02,夜
"""

SYSTRANS_INI = """﻿# 转场规则（模拟数据）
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

# 第一轮可直接知道的目录名（scn/、aya/、mio/ 刻意不在其中，保持哈希状态）
KNOWN_PATHNAMES = ["main/", "evimage/", "thum/", "sd/", "rule/", "bgm/"]
KNOWN_FILENAMES = ["cglist.csv", "soundlist.csv", "systrans.ini"]


def generate_mock_game(target_dir: Path, force: bool = False) -> dict[str, str]:
    """生成模拟目录，返回 {哈希相对路径: 明文相对路径} 并写入 mock_manifest.json。"""
    if get_backend() is None:
        raise RuntimeError("哈希后端尚未初始化，请先调用 set_hashlib()。")

    target_dir = Path(target_dir)
    if target_dir.exists() and any(target_dir.iterdir()):
        if not force:
            raise FileExistsError(f"目标目录非空：{target_dir}（使用 force=True 覆盖）")
        if not (target_dir / MANIFEST_NAME).is_file():
            raise FileExistsError(f"目标目录不是模拟目录，拒绝覆盖：{target_dir}")
        shutil.rmtree(target_dir)
    target_dir.mkdir(parents=True, exist_ok=True)

    manifest: dict[str, str] = {}
    for archive, dirs in MOCK_LAYOUT.items():
        for pathname, files in dirs.items():
            hashed_dir = target_dir / archive / get_path_hash(pathname)
            hashed_dir.mkdir(parents=True, exist_ok=True)
            for filename, content in files:
                hashed_file = hashed_dir / get_file_hash(filename)
                if content is None:
                    hashed_file.write_bytes(f"mock:{archive}/{pathname}{filename}".encode())
                else:
                    hashed_file.write_text(content, encoding=ENCODING)
                manifest[hashed_file.relative_to(target_dir).as_posix()] = f"{archive}/{pathname}{filename}"

    (target_dir / MANIFEST_NAME).write_text(
        json.dumps({"hash_backend": get_backend().name, "files": manifest}, ensure_ascii=False, indent=2),
        encoding="UTF-8",
    )
    return manifest


def build_round_dictionary(config: Config, round_no: int) -> PlainDict:
    """模拟数据各轮应使用的明文来源，相当于 Dracu 配置中各轮的链式调用。"""
    game_dir = config.rename_dir
    if round_no == 1:
        return PlainDict(config=config, pathnames=KNOWN_PATHNAMES, filenames=KNOWN_FILENAMES)
    if round_no == 2:
        main_dir = game_dir / "data" / "main"
        return (
            PlainDict(config=config)
            .from_cglist_csv(cglist_csv_filepath=main_dir / "cglist.csv", file_encoding=ENCODING)
            .from_soundlist_csv(soundlist_csv_filepath=main_dir / "soundlist.csv", file_encoding=ENCODING)
            .from_systrans_ini(systrans_ini_filepath=main_dir / "systrans.ini", file_encoding=ENCODING)
        )
    raise ValueError(f"模拟数据只有两轮，实际为：{round_no}")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="生成 hxv4 模拟游戏解包目录")
    parser.add_argument("target_dir", type=Path)
    parser.add_argument("--force", action="store_true", help="覆盖已有的模拟目录")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(message)s")
    set_hashlib(PROJECT_DIR / "binaries" / "KrkrHxv4Hash.dll")
    try:
        manifest = generate_mock_game(args.target_dir, force=args.force)
    except FileExistsError as error:
        logger.error(error)
        return 1
    logger.info(f"已生成 {len(manifest)} 个模拟文件：{args.target_dir.resolve()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
