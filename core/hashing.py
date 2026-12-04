"""
hxv4 文件名 / 路径名哈希。

哈希只与名称字符串有关，与文件内容无关：
- 文件名：BLAKE2s-256( UTF-16LE(文件名 + "xp3hnp") )，64 位大写十六进制；
- 路径名：byteswap64( SipHash-2-4( UTF-16LE(路径名 + "xp3hnp")，密钥全 0 ) )，16 位大写十六进制。
  路径 "/" 代表包根目录，计算时只用后缀本身。

提供两种后端，结果一致：
- python（默认）：纯 Python 实现，任何平台可用；已用四个游戏共 21 万条已发布的 HxNames 条目校验；
- dll：通过 ctypes 调用 binaries/KrkrHxv4Hash.dll，仅 Windows（或 Wine）可用，用于交叉核对。

可用环境变量 HXV4_HASH_BACKEND（python / dll）指定后端。
"""
import ctypes
import hashlib
import os
from pathlib import Path
from typing import Optional, Protocol

from config import Config


BACKEND_ENV_VAR = "HXV4_HASH_BACKEND"
BACKEND_NAMES = ("python", "dll")
HASH_SUFFIX = "xp3hnp"

_MASK64 = 0xFFFFFFFFFFFFFFFF


class HashBackend(Protocol):
    name: str

    def file_hash(self, filename: str) -> str: ...

    def path_hash(self, pathname: str) -> str: ...


def _rotl64(x: int, b: int) -> int:
    return ((x << b) | (x >> (64 - b))) & _MASK64


def _siphash24(data: bytes, k0: int = 0, k1: int = 0) -> int:
    v0 = 0x736F6D6570736575 ^ k0
    v1 = 0x646F72616E646F6D ^ k1
    v2 = 0x6C7967656E657261 ^ k0
    v3 = 0x7465646279746573 ^ k1

    def rounds(count: int) -> None:
        nonlocal v0, v1, v2, v3
        for _ in range(count):
            v0 = (v0 + v1) & _MASK64
            v1 = _rotl64(v1, 13) ^ v0
            v0 = _rotl64(v0, 32)
            v2 = (v2 + v3) & _MASK64
            v3 = _rotl64(v3, 16) ^ v2
            v0 = (v0 + v3) & _MASK64
            v3 = _rotl64(v3, 21) ^ v0
            v2 = (v2 + v1) & _MASK64
            v1 = _rotl64(v1, 17) ^ v2
            v2 = _rotl64(v2, 32)

    length = len(data)
    tail_start = length - length % 8
    for i in range(0, tail_start, 8):
        m = int.from_bytes(data[i:i + 8], "little")
        v3 ^= m
        rounds(2)
        v0 ^= m

    b = ((length & 0xFF) << 56) | int.from_bytes(data[tail_start:], "little")
    v3 ^= b
    rounds(2)
    v0 ^= b

    v2 ^= 0xFF
    rounds(4)
    return (v0 ^ v1 ^ v2 ^ v3) & _MASK64


class PythonHashBackend:
    name = "python"

    def file_hash(self, filename: str) -> str:
        data = (filename + HASH_SUFFIX).encode("utf-16le")
        return hashlib.blake2s(data).hexdigest().upper()

    def path_hash(self, pathname: str) -> str:
        if pathname == "/":
            pathname = ""
        value = _siphash24((pathname + HASH_SUFFIX).encode("utf-16le"))
        return value.to_bytes(8, "little").hex().upper()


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


_backend: Optional[HashBackend] = None


def default_backend_name() -> str:
    name = os.environ.get(BACKEND_ENV_VAR, "").strip().lower() or "python"
    if name not in BACKEND_NAMES:
        raise ValueError(f"{BACKEND_ENV_VAR} 只能是 {' / '.join(BACKEND_NAMES)}，实际为：{name!r}")
    return name


def set_hashlib(data=None, backend_name: Optional[str] = None) -> HashBackend:
    """初始化哈希后端。dll 后端需要传入 Config 或 KrkrHxv4Hash.dll 的路径。"""
    global _backend
    backend_name = backend_name or default_backend_name()
    if backend_name == "python":
        _backend = PythonHashBackend()
        return _backend

    if isinstance(data, Config):
        dll_path = data.krkrhxv4hash_dll
    elif isinstance(data, Path):
        dll_path = data
    else:
        raise TypeError(f"dll 后端需要 Config 或 DLL 路径，实际为：{data!r}")
    _backend = DllHashBackend(dll_path)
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
