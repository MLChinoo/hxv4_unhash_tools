import pytest

from config import Config
from core.pipeline import run_provider
from plain_dict import PlainDict
from plaintext_providers import PARAM_KIND_DIRS, PARAM_KIND_ENCODING, PARAM_KIND_FILE, get_all_providers, get_provider
from tests.conftest import PROJECT_DIR
from utils.file_utils import open_text


def test_cglist_csv_ev_names(tmp_path):
    csv_path = tmp_path / "cglist.csv"
    csv_path.write_text("\ufeff#comment\nthum_ev001,ev001a\n", encoding="utf-16le")
    dictionary = PlainDict(config=Config(project_dir=PROJECT_DIR, rename_dir=tmp_path))

    run_provider(dictionary, "from_cglist_csv", cglist_csv_filepath=csv_path)
    names = dictionary.filename_plaintexts

    # 曾因漏写逗号被拼接成 "ev001a_censored.pngthum_ev001a.png"
    assert "ev001a_censored.png" in names
    assert "thum_ev001a.png" in names
    assert not any(".pngthum_" in name for name in names)
    # 首行带 BOM 的注释不能被当成 cg 名
    assert not any("comment" in name for name in names)


def test_soundlist_csv_skips_bom_comment(tmp_path):
    csv_path = tmp_path / "soundlist.csv"
    csv_path.write_text("\ufeff# bgm list\nbgm01,day\n", encoding="utf-16le")
    dictionary = PlainDict(config=Config(project_dir=PROJECT_DIR, rename_dir=tmp_path))

    run_provider(dictionary, "from_soundlist_csv", soundlist_csv_filepath=csv_path)

    assert "bgm01.ogg" in dictionary.filename_plaintexts
    assert not any(name.startswith(("#", "\ufeff")) for name in dictionary.filename_plaintexts)


@pytest.mark.parametrize(
    "encoding, text",
    [
        ("utf-16le", "\ufeff#a\nb\n"),
        ("utf-16le", "#a\nb\n"),
        ("utf-8", "\ufeff#a\nb\n"),
        ("utf-8", ""),
    ],
)
def test_open_text_skips_bom(tmp_path, encoding, text):
    path = tmp_path / "f.txt"
    path.write_text(text, encoding=encoding)
    with open_text(path, encoding) as file:
        assert file.read() == text.removeprefix("\ufeff")


def test_all_providers_have_metadata():
    providers = get_all_providers()
    assert len(providers) == 32
    for info in providers.values():
        assert info.summary, info.name
        assert info.default_round in (None, 1, 2, 3, 4), info.name
        for required in info.requires:
            assert required in providers, (info.name, required)


def test_param_kinds_inferred():
    cglist = get_provider("from_cglist_csv")
    assert cglist.param("cglist_csv_filepath").kind == PARAM_KIND_FILE
    assert cglist.param("file_encoding").kind == PARAM_KIND_ENCODING
    assert cglist.param("file_encoding").default == "utf-16le"
    assert get_provider("scan_missing_voices").param("voice_dirs").kind == PARAM_KIND_DIRS
    assert get_provider("duplicate_lower").default_round is None
