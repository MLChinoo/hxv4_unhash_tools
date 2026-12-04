import pytest

from core.hxnames import HxNamesTable


def test_add_save_load(hash_backend, tmp_path):
    table = HxNamesTable()
    added = table.add_names(["main/", "bad", "\ufeffbgm/ "], ["cglist.csv", "a/b.png", "", "x:y"])
    assert set(added.new_pathnames) == {"main/", "bgm/"}
    assert set(added.new_filenames) == {"cglist.csv"}
    assert sorted(added.rejected) == ["a/b.png", "bad", "x:y"]

    again = table.add_names(["main/"], ["cglist.csv"])
    assert again.total == 0

    path = tmp_path / "HxNames.lst"
    table.save(path)
    loaded = HxNamesTable.load(path)
    assert loaded.path_hash_by_name == table.path_hash_by_name
    assert loaded.name_for_file_hash(table.file_hash_by_name["cglist.csv"].lower()) == "cglist.csv"


def test_load_missing_file_is_empty(tmp_path):
    assert len(HxNamesTable.load(tmp_path / "none.lst")) == 0


def test_load_rejects_garbage(tmp_path):
    path = tmp_path / "HxNames.lst"
    path.write_text("nothash:name\n", encoding="utf-8")
    with pytest.raises(ValueError):
        HxNamesTable.load(path)
