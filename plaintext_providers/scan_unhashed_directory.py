"""
从已有的目录名和文件名提取filename和pathname
此来源多用于从同游戏的体验版或加密较弱的初始发行版的明文目录结构获取明文信息
"""

import os
from core.hashing import is_path_hash, is_file_hash

from plain_dict import PlainDict
from plaintext_providers import register


@register(name="scan_unhashed_directory", round=1)
def collect(self: PlainDict, base_dir: str):
    for root, dirs, files in os.walk(base_dir):
        rel_path = os.path.relpath(root, base_dir).replace("\\", "/")
        if rel_path == ".":
            rel_path = ""
        else:
            rel_path += "/"

        levels = rel_path.strip("/").split("/") if rel_path else []

        full_path = ""
        for level in levels:
            full_path += level + "/"
            if not is_path_hash(level):
                self.pathname_plaintexts.add(full_path)
            else:
                break

        for i in range(len(levels)):
            suffix_levels = levels[i:]
            if all(not is_path_hash(l) for l in suffix_levels):
                self.pathname_plaintexts.add("/".join(suffix_levels) + "/")

        for file in files:
            if not is_file_hash(file.split(".")[0]):
                self.filename_plaintexts.add(file)

    return self
