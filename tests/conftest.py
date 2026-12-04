import os
import sys
from pathlib import Path

# 测试一律在无窗口环境下运行，并强制使用 fake 哈希后端
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["HXV4_HASH_BACKEND"] = "fake"

PROJECT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_DIR))

import pytest

from core.hashing import set_hashlib


@pytest.fixture
def fake_hash():
    return set_hashlib(PROJECT_DIR / "binaries" / "KrkrHxv4Hash.dll")
