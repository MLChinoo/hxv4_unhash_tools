# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller 打包配置（目录模式）。

用法（在项目根目录、已安装 requirements.txt 和 pyinstaller 的环境中）：

    pyinstaller hxv4_unhash_tools.spec

输出在 dist/hxv4_unhash_tools/。程序目录需要可写：PsbDecompile 的缓存写在 _internal/temp，
日志写在启动时的当前目录下的 logs/。
"""
from pathlib import Path


ROOT = Path(SPECPATH)

# 来源模块通过 pkgutil 动态加载，静态分析找不到，需要全部列出。
# 直接按文件列出：collect_submodules 在独立进程中导入包，找不到项目目录时会静默返回空列表。
hiddenimports = sorted(
    f"plaintext_providers.{path.stem}"
    for path in (ROOT / "plaintext_providers").glob("*.py")
    if not path.stem.startswith("_")
)

datas = [
    (str(ROOT / "binaries"), "binaries"),  # KrkrHxv4Hash.dll、TjsParser.dll、PsbDecompile 等
    (str(ROOT / "core" / "templates"), "core/templates"),
]

a = Analysis(
    [str(ROOT / "main.py")],
    pathex=[str(ROOT)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["pytest", "pytestqt", "devtools", "tests", "tkinter"],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="hxv4_unhash_tools",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="hxv4_unhash_tools",
)
