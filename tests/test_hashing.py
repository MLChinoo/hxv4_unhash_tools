from pathlib import Path

import pytest

from core import hashing


SAMPLES = Path(__file__).parent / "data" / "hxnames_samples.lst"


def _load_samples():
    entries = []
    for line in SAMPLES.read_text(encoding="utf-8").splitlines():
        if line and not line.startswith("#"):
            hx_hash, name = line.split(":", 1)
            entries.append((hx_hash, name))
    return entries


def test_samples_cover_both_kinds():
    entries = _load_samples()
    assert sum(hashing.is_path_hash(h) for h, _ in entries) >= 50
    assert sum(hashing.is_file_hash(h) for h, _ in entries) >= 500
    assert any(not name.isascii() for _, name in entries)


@pytest.mark.parametrize("hx_hash,name", _load_samples())
def test_python_backend_matches_published_hxnames(hash_backend, hx_hash, name):
    if hashing.is_path_hash(hx_hash):
        assert hashing.get_path_hash(name) == hx_hash.upper()
    else:
        assert hashing.get_file_hash(name) == hx_hash.upper()


def test_root_path_uses_suffix_only(hash_backend):
    assert hashing.get_path_hash("/") == hashing.get_path_hash("")


def test_invalid_backend_name_rejected(monkeypatch):
    monkeypatch.setenv(hashing.BACKEND_ENV_VAR, "fake")
    with pytest.raises(ValueError):
        hashing.default_backend_name()


def test_dll_backend_requires_path():
    with pytest.raises(TypeError):
        hashing.set_hashlib(None, backend_name="dll")
