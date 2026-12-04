from pathlib import Path


class Config:
    def __init__(self, project_dir, rename_dir, hxnames_file=None):
        self.project_dir = Path(project_dir).resolve()
        self.rename_dir = Path(rename_dir)

        binaries_dir = self.project_dir / "binaries"
        self.psbdecompile_exe = binaries_dir / "psb_decompile" / "PsbDecompile.exe"
        self.pbd2json_exe = binaries_dir / "pbd2json.exe"
        self.krkrhxv4hash_dll = binaries_dir / "KrkrHxv4Hash.dll"
        self.tjsparser_dll = binaries_dir / "TjsParser.dll"

        self.temp_dir = self.project_dir / "temp"
        self.psb_type_cache_pkl = self.temp_dir / "psb_type_cache.pkl"
        self.hxnames_file = Path(hxnames_file) if hxnames_file else self.project_dir / "HxNames.lst"

    def validate(self):
        if not self.rename_dir.is_dir():
            raise FileNotFoundError(f"待处理目录不存在：{self.rename_dir}")

        for filepath in (
            self.psbdecompile_exe,
            self.pbd2json_exe,
            self.krkrhxv4hash_dll,
            self.tjsparser_dll,
        ):
            if not filepath.is_file():
                raise FileNotFoundError(
                    f"文件不存在：{filepath}"
                )

        self.temp_dir.mkdir(parents=True, exist_ok=True)
        self.psb_type_cache_pkl.touch(exist_ok=True)
        self.hxnames_file.parent.mkdir(parents=True, exist_ok=True)
        self.hxnames_file.touch(exist_ok=True)
