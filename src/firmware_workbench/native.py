"""Read PlatformIO environment names without running any project scripts."""

import configparser
import glob
import os
import re
import shutil
from dataclasses import dataclass
from pathlib import Path

from .targets import TargetInfo


def project_root(folder: str) -> Path:
    if not folder:
        raise ValueError("Choose a project folder with platformio.ini in Settings.")
    root = Path(folder).expanduser().resolve()
    return root.parent if root.name == "platformio.ini" else root


@dataclass(frozen=True)
class NativeProject:
    root: Path
    environments: dict[str, str]
    default: str
    config: configparser.ConfigParser

    def target(self, environment: str) -> TargetInfo:
        self.check(environment)
        return TargetInfo.read(self.root, self.config, environment)

    @classmethod
    def read(cls, folder: str) -> "NativeProject":
        root = project_root(folder)
        config = configparser.ConfigParser(
            interpolation=None, strict=False, inline_comment_prefixes=(";",)
        )
        try:
            with (root / "platformio.ini").open(encoding="utf-8") as source:
                config.read_file(source)
            extra = config.get("platformio", "extra_configs", fallback="")
            for pattern in re.split(r"[,\n]", extra):
                if pattern.strip():
                    files = glob.glob(
                        str(root / Path(pattern.strip()).expanduser()), recursive=True
                    )
                    config.read(sorted(files), encoding="utf-8")
        except (configparser.Error, OSError, UnicodeError) as error:
            raise ValueError(f"Cannot read platformio.ini · {error}") from error

        environments = {}
        for name in config.sections():
            if name.startswith("env:") and name[4:]:
                environments[name[4:]] = " · ".join(
                    config[name][key]
                    for key in ("board", "platform", "framework")
                    if key in config[name]
                )
        if not environments:
            raise ValueError("No [env:name] sections found in platformio.ini.")
        default = os.environ.get(
            "PLATFORMIO_DEFAULT_ENVS", config.get("platformio", "default_envs", fallback="")
        ).strip()
        if default not in environments:
            default = next(iter(environments)) if len(environments) == 1 else ""
        return cls(root, environments, default, config)

    def check(self, environment: str):
        if environment not in self.environments:
            raise ValueError("Choose a project environment in Settings.")

    def executable(self) -> str:
        for path in (".venv/bin/pio", ".venv/Scripts/pio.exe"):
            executable = self.root / path
            if executable.is_file() and os.access(executable, os.X_OK):
                return str(executable)
        return shutil.which("pio") or shutil.which("platformio") or "pio"

    def files(self, environment: str) -> list[Path]:
        self.check(environment)
        if not re.fullmatch(r"[\w.\-]+", environment) or environment in (".", ".."):
            raise ValueError("Unsafe build directory.")
        base = self.config.get("platformio", "build_dir", fallback=".pio/build")
        folder = self.root / base / environment
        if folder.is_symlink() or not folder.is_dir():
            return []
        return sorted(
            file
            for file in folder.iterdir()
            if file.suffix.lower() in {".hex", ".elf", ".bin", ".map"}
            and file.is_file()
            and not file.is_symlink()
        )

    def artifacts(self, environment: str) -> str:
        files = self.files(environment)
        return (
            "\n".join(f"{file.name:<18} {file.stat().st_size:>10,} bytes" for file in files)
            or "No build files yet."
        )
