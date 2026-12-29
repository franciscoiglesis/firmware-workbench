"""Read PlatformIO environment names without running any project scripts."""

import configparser
import glob
import os
import re
import shutil
from dataclasses import dataclass
from pathlib import Path

from .targets import TargetInfo, multi_values, section_options


def project_root(folder: str) -> Path:
    if not folder:
        raise ValueError("Choose a project folder with platformio.ini in Settings.")
    root = Path(folder).expanduser()
    return (root.parent if root.name == "platformio.ini" else root).resolve()


def expand_value(root: Path, config: configparser.ConfigParser, value: str) -> str:
    """Expand project settings without evaluating project code."""

    def expand(match):
        key = match[1]
        if key == "PROJECT_DIR":
            return str(root)
        group, _, field = key.partition(".")
        if group == "sysenv":
            return os.environ.get(field, match[0])
        if group == "platformio":
            override = os.getenv("PLATFORMIO_" + field.upper())
            if override:
                return override
            if field == "workspace_dir":
                return section_options(config, group).get(field, ".pio")
        return section_options(config, group).get(field, match[0])

    for _ in range(12):
        if "$" not in value:
            return value
        if len(value) > 8192:
            break
        value = re.sub(r"\$\{([^{}]+)\}", expand, value)
    raise ValueError("Cannot resolve a PlatformIO setting. Check variables and cycles.")


def project_path(root: Path, config: configparser.ConfigParser, value: str) -> Path:
    value = expand_value(root, config, value)
    if not value.strip():
        raise ValueError("Empty PlatformIO directory.")
    return root / Path(value).expanduser()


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
        config = configparser.ConfigParser(inline_comment_prefixes=("#", ";"))
        seen = set()
        expanded = set()

        def include(path: Path):
            canonical = path.resolve()
            if canonical in seen:
                return
            seen.add(canonical)
            with path.open(encoding="utf-8") as source:
                config.read_file(source)
            settings = section_options(config, "platformio")
            # One variable can expand to a list of files, each with its own targets.
            patterns = expand_value(root, config, settings.get("extra_configs", ""))
            for pattern in multi_values(patterns):
                # Escape literal brackets in the project path, leaving INI glob syntax intact.
                file_pattern = root / Path(pattern).expanduser()
                if file_pattern in expanded:
                    continue
                expanded.add(file_pattern)
                if file_pattern.is_relative_to(root):
                    query = os.path.join(
                        glob.escape(str(root)), str(file_pattern.relative_to(root))
                    )
                else:
                    query = str(file_pattern)
                for filename in glob.iglob(query, recursive=True):
                    if Path(filename).is_file():
                        include(Path(filename))

        try:
            include(root / "platformio.ini")
            # PlatformIO resolves %(name)s before following inherited settings.
            # Report malformed substitutions here, before opening a project.
            for name in config.sections():
                config.items(name)
        except (configparser.Error, OSError, UnicodeError) as error:
            raise ValueError(f"Cannot read platformio.ini · {error}") from error

        environments = {}
        for name in config.sections():
            if name.startswith("env:"):
                if not re.fullmatch(r"[a-zA-Z0-9_-]+", name[4:]):
                    raise ValueError(f"Invalid PlatformIO environment name · {name}")
                environments[name[4:]] = " · ".join(
                    config[name][key]
                    for key in ("board", "platform", "framework")
                    if key in config[name]
                )
        if not environments:
            raise ValueError("No [env:name] sections found in platformio.ini.")
        settings = section_options(config, "platformio")
        default = settings.get("default_envs", settings.get("env_default", ""))
        extra = os.getenv("PLATFORMIO_DEFAULT_ENVS") or os.getenv("PLATFORMIO_ENV_DEFAULT")
        if extra:
            default = f"{default}\n{extra}" if default else extra
        default = expand_value(root, config, default).strip()
        if any(item not in environments for item in multi_values(default)):
            raise ValueError("Unknown PlatformIO default environment.")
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

    def files(self, environment: str, *, for_upload: bool = False) -> list[Path]:
        self.check(environment)
        if not re.fullmatch(r"[\w.\-]+", environment) or environment in (".", ".."):
            raise ValueError("Unsafe build directory.")
        base = os.getenv("PLATFORMIO_BUILD_DIR") or section_options(self.config, "platformio").get(
            "build_dir", "${platformio.workspace_dir}/build"
        )
        folder = project_path(self.root, self.config, base) / environment
        if folder.is_symlink() or not folder.is_dir():
            return []
        files = []
        for file in folder.iterdir():
            suffix = file.suffix.lower()
            if suffix not in {".hex", ".elf", ".bin", ".map"}:
                continue
            if file.is_symlink():
                if for_upload and suffix != ".map":
                    raise ValueError(f"Cannot review linked firmware · {file.name}")
            elif file.is_file():
                files.append(file)
        return sorted(files)

    def artifacts(self, environment: str) -> str:
        files = self.files(environment)
        return (
            "\n".join(f"{file.name:<18} {file.stat().st_size:>10,} bytes" for file in files)
            or "No build files yet."
        )
