"""
从imagenamemap.txt文件中获取图片名和censored映射文件名
"""

from plain_dict import PlainDict
from plaintext_providers import register
from utils.file_utils import open_text


@register(name="from_imagenamemap_txt", round=2)
def collect(self: PlainDict, imagenamemap_txt_filepath, file_encoding: str = "utf-16le"):
    with open_text(imagenamemap_txt_filepath, encoding=file_encoding) as f:
        content = f.read()
        for line in content.splitlines():
            line = line.strip().replace("\ufeff", "")
            if not line or line.startswith("#"):
                continue
            parts = line.split("\t")
            for part in parts:
                part = part.strip()
                if part and not part.startswith("_"):
                    for extension in (".pimg", ".tlg", ".png", ".psb"):
                        self.filename_plaintexts.update([
                            f"{part}{extension}",
                            f"{part}_censored{extension}"
                        ])
    return self
