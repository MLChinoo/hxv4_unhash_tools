from config import Config


class PlainDict:
    """一轮收集中得到的候选明文：目录名（以 / 结尾）和文件名。provider 直接向这两个集合添加内容。"""

    def __init__(self, config: Config, pathnames=None, filenames=None):
        self.config = config
        self.pathname_plaintexts: set[str] = set(pathnames or ())
        self.filename_plaintexts: set[str] = set(filenames or ())
