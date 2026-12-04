"""
hxv4 文件名 / 路径名哈希。

提供两种后端：
- dll：通过 ctypes 调用 binaries/KrkrHxv4Hash.dll，结果与游戏一致，仅能在 Windows（或 Wine）下使用；
- fake：纯 Python 替身，输出位数与格式与真实哈希一致（文件 64 位、路径 16 位大写十六进制），
  用于在 Linux 上开发界面和跑模拟数据，结果与游戏不一致。

后端由环境变量 HXV4_HASH_BACKEND（dll / fake）决定；未设置时 Windows 下用 dll，其余平台用 fake。
"""
import ctypes
import hashlib
import logging
import os
import sys
from pathlib import Path
from typing import Optional, Protocol

from config import Config


logger = logging.getLogger(__name__)

BACKEND_ENV_VAR = "HXV4_HASH_BACKEND"


class HashBackend(Protocol):
    name: str

    def file_hash(self, filename: str) -> str: ...

    def path_hash(self, pathname: str) -> str: ...


class DllHashBackend:
    name = "dll"

    def __init__(self, dll_path: Path):
        self._dll = ctypes.CDLL(str(Path(dll_path).resolve()))
        self._dll.get_filename_hash.argtypes = [ctypes.c_wchar_p]
        self._dll.get_filename_hash.restype = ctypes.POINTER(ctypes.c_uint8)
        self._dll.get_path_hash.argtypes = [ctypes.c_wchar_p]
        self._dll.get_path_hash.restype = ctypes.c_uint64

    @staticmethod
    def _str_to_utf16_ptr(s: str):
        utf16_bytes = s.encode("utf-16le") + b"\x00\x00"
        buf = ctypes.create_string_buffer(utf16_bytes)
        return ctypes.cast(buf, ctypes.c_wchar_p)

    def file_hash(self, filename: str) -> str:
        arr_ptr = self._dll.get_filename_hash(self._str_to_utf16_ptr(filename))
        return "".join(f"{arr_ptr[i]:02X}" for i in range(32))

    def path_hash(self, pathname: str) -> str:
        num = self._dll.get_path_hash(self._str_to_utf16_ptr(pathname))
        return f"{num:016X}"


class FakeHashBackend:
    """仅用于开发：格式与真实哈希一致，数值与游戏无关。"""

    name = "fake"

    def file_hash(self, filename: str) -> str:
        return hashlib.sha256(filename.encode("utf-16le")).hexdigest().upper()

    def path_hash(self, pathname: str) -> str:
        return hashlib.blake2b(pathname.encode("utf-16le"), digest_size=8).hexdigest().upper()


_backend: Optional[HashBackend] = None


def default_backend_name() -> str:
    name = os.environ.get(BACKEND_ENV_VAR, "").strip().lower()
    if name:
        if name not in ("dll", "fake"):
            raise ValueError(f"{BACKEND_ENV_VAR} 只能是 dll 或 fake，实际为：{name!r}")
        return name
    return "dll" if sys.platform == "win32" else "fake"


def set_hashlib(data, backend_name: Optional[str] = None) -> HashBackend:
    """初始化哈希后端。data 为 Config 或 KrkrHxv4Hash.dll 的路径。"""
    global _backend
    if isinstance(data, Config):
        dll_path = data.krkrhxv4hash_dll
    elif isinstance(data, Path):
        dll_path = data
    else:
        raise TypeError(data)

    backend_name = backend_name or default_backend_name()
    if backend_name == "dll":
        _backend = DllHashBackend(dll_path)
    else:
        _backend = FakeHashBackend()
        logger.warning("正在使用 fake 哈希后端：结果与游戏不一致，仅可用于开发和模拟数据。")
    return _backend


def get_backend() -> Optional[HashBackend]:
    return _backend


def _require_backend() -> HashBackend:
    if _backend is None:
        raise RuntimeError("哈希后端尚未初始化，请先调用 set_hashlib()。")
    return _backend


def get_file_hash(filename: str) -> str:
    return _require_backend().file_hash(filename)


def get_path_hash(pathname: str) -> str:
    return _require_backend().path_hash(pathname)


def is_file_hash(input: str) -> bool:
    return (
        len(input) == 64
        and all(char.lower() in "0123456789abcdef" for char in input)
    )


def is_path_hash(input: str) -> bool:
    return (
        len(input) == 16
        and all(char.lower() in "0123456789abcdef" for char in input)
    )
