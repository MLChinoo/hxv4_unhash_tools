"""
旧版 main.py 的执行流程：计算哈希、更新 HxNames.lst、重命名文件和目录。

阶段 1 会把它拆成「收集 → 哈希 → 计划 → 执行」四步，届时删除本文件。
"""
import logging
import os
import shutil
from pathlib import Path

from config import Config
from core.hashing import get_file_hash, get_path_hash, is_path_hash, is_file_hash
from plain_dict import PlainDict
from utils.file_utils import get_unique_name, merge_dir


logger = logging.getLogger(__name__)


def run_legacy(current_config: Config, dictionary: PlainDict) -> tuple[int, int]:
    """返回 (重命名文件数, 重命名目录数)。调用前需已初始化哈希后端。"""
    path_hash_map = {}
    file_hash_map = {}
    if not current_config.hxnames_file.exists():
        current_config.hxnames_file.touch()

    with current_config.hxnames_file.open(
        mode="r",
        encoding="UTF-8",
    ) as h:
        for line in h.readlines():
            if line.strip() == "":
                continue
            assert len(splitted := line.replace("\n", "").split(":")) == 2, line
            hx_hash, hx_name = splitted
            if is_path_hash(hx_hash):  # path
                path_hash_map[hx_name] = hx_hash
            elif is_file_hash(hx_hash):  # file
                file_hash_map[hx_name] = hx_hash
            else:
                raise Exception(hx_hash)

    path_to_hash = (
        dictionary.pathname_plaintexts - set(path_hash_map.keys())
    )
    file_to_hash = (
        dictionary.filename_plaintexts - set(file_hash_map.keys())
    )

    logger.info("新增hash：")
    for to_hash in (path_to_hash, file_to_hash):
        for item in to_hash:
            logger.info(item)

    for pathname in path_to_hash:
        pathname = pathname.strip().replace("\ufeff", "")  # remove bom
        if pathname != "":
            assert "/" in pathname
        path_hash_map[pathname] = get_path_hash(pathname)

    for filename in file_to_hash:
        filename = filename.strip().replace("\ufeff", "")  # remove bom
        file_hash_map[filename] = get_file_hash(filename)

    with current_config.hxnames_file.open(
        mode="w",
        encoding="UTF-8",
    ) as h:
        for hash_map in (path_hash_map, file_hash_map):
            for name, hx_hash in hash_map.items():
                if name.strip() == "":
                    continue
                h.write(f"{hx_hash}:{name}\n")

    renamed_file_count = 0
    renamed_dir_count = 0
    hash_path_map = {
        value: key for key, value in path_hash_map.items()
    }
    hash_file_map = {
        value: key for key, value in file_hash_map.items()
    }

    for root, dirs, files in os.walk(
        current_config.rename_dir,
        topdown=False,
    ):
        for filename in files:
            filepath = os.path.join(root, filename)
            if filename in hash_file_map.keys():
                new_name = hash_file_map[filename]
                new_path = os.path.join(root, new_name)
                new_path = get_unique_name(new_path)
                try:
                    os.rename(filepath, new_path)
                    renamed_file_count += 1
                    logger.info(
                        "文件重命名成功: "
                        f"{Path(filepath).relative_to(current_config.rename_dir)}"
                        " -> "
                        f"{Path(new_path).relative_to(current_config.rename_dir)}"
                    )
                except Exception as error:
                    logger.error(
                        "文件重命名失败: "
                        f"{Path(filepath).relative_to(current_config.rename_dir)}"
                        " -> "
                        f"{Path(new_path).relative_to(current_config.rename_dir)}，"
                        f"原因: {error}"
                    )

        for dirname in dirs:
            dirpath = os.path.join(root, dirname)
            if dirname in hash_path_map.keys():
                assert hash_path_map[dirname][-1] == "/"
                target_rel_path = hash_path_map[dirname].rstrip("/\\")
                dest_path = os.path.join(root, target_rel_path)

                parent_dir = os.path.dirname(dest_path)
                os.makedirs(parent_dir, exist_ok=True)

                try:
                    if os.path.exists(dest_path):
                        merge_dir(dirpath, dest_path)
                    else:
                        shutil.move(dirpath, dest_path)
                    renamed_dir_count += 1
                    logger.info(
                        "目录重命名成功: "
                        f"{Path(dirpath).relative_to(current_config.rename_dir)}"
                        " -> "
                        f"{Path(dest_path).relative_to(current_config.rename_dir)}"
                    )
                except Exception as error:
                    logger.error(
                        "目录重命名失败: "
                        f"{Path(dirpath).relative_to(current_config.rename_dir)}"
                        " -> "
                        f"{Path(dest_path).relative_to(current_config.rename_dir)}，"
                        f"原因: {error}"
                    )

    logger.info(
        "重命名完成："
        f"共重命名文件 {renamed_file_count} 个，"
        f"目录 {renamed_dir_count} 个"
    )

    return renamed_file_count, renamed_dir_count
