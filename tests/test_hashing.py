import pytest

from core import hashing


def test_fake_backend_matches_real_format(fake_hash):
    assert fake_hash.name == "fake"
    file_hash = hashing.get_file_hash("cglist.csv")
    path_hash = hashing.get_path_hash("main/")
    assert hashing.is_file_hash(file_hash) and file_hash == file_hash.upper()
    assert hashing.is_path_hash(path_hash) and path_hash == path_hash.upper()


def test_fake_backend_is_deterministic(fake_hash):
    assert hashing.get_file_hash("bgm01.ogg") == hashing.get_file_hash("bgm01.ogg")
    assert hashing.get_file_hash("bgm01.ogg") != hashing.get_file_hash("bgm02.ogg")


def test_invalid_backend_name_rejected(monkeypatch):
    monkeypatch.setenv(hashing.BACKEND_ENV_VAR, "md5")
    with pytest.raises(ValueError):
        hashing.default_backend_name()
