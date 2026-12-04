"""
从filegain.csv文件中获取音效和BGM文件名
"""

import csv

from plain_dict import PlainDict
from plaintext_providers import register
from utils.file_utils import open_text


@register(name="from_filegain_csv", round=2)
def collect(self: PlainDict, filegain_csv_filepath, file_encoding: str):
    with open_text(filegain_csv_filepath, encoding=file_encoding) as f:
        filegain_csv = csv.reader(f)
        for row in filegain_csv:
            if not row:
                continue
            sound_name = row[0].replace("\ufeff", "").strip()
            if sound_name.startswith("#") or not sound_name:
                continue
            for extension in (".ogg", ".ogg.sli", ".opus", ".opus.sli", ".mchx", ".mchx.sli"):
                self.filename_plaintexts.add(f"{sound_name}{extension}")
    return self
