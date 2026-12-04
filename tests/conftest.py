import os
import sys
from pathlib import Path

# 测试一律在无窗口环境下运行，并使用纯 Python 哈希后端
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["HXV4_HASH_BACKEND"] = "python"

PROJECT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_DIR))

import pytest

from core.hashing import set_hashlib


@pytest.fixture
def hash_backend():
    return set_hashlib()
