from config import Config
from plain_dict import PlainDict
from tests.conftest import PROJECT_DIR


def test_cglist_csv_ev_names(tmp_path):
    csv_path = tmp_path / "cglist.csv"
    csv_path.write_text("﻿#comment\nthum_ev001,ev001a\n", encoding="utf-16le")
    config = Config(project_dir=PROJECT_DIR, rename_dir=tmp_path)

    names = PlainDict(config=config).from_cglist_csv(cglist_csv_filepath=csv_path).filename_plaintexts

    # 曾因漏写逗号被拼接成 "ev001a_censored.pngthum_ev001a.png"
    assert "ev001a_censored.png" in names
    assert "thum_ev001a.png" in names
    assert not any(".pngthum_" in name for name in names)
