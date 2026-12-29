"""Read-only context from the selected project."""

import configparser
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path

from .commands import LEVELS, Settings


@dataclass(frozen=True)
class Project:
    directory: Path
    level: str = ""
    baud: str = ""
    level_source: str = ""
    baud_source: str = ""
    fuses: str = ""
    error: str = ""
    environment: str = ""

    @classmethod
    def read(cls, script: str) -> "Project":
        root = Path(script).expanduser().resolve().parent / "firmware"
        config = configparser.ConfigParser(interpolation=None)
        try:
            with (root / "platformio.ini").open(encoding="utf-8") as source:
                config.read_file(source)
            target = config.get("platformio", "default_envs", fallback="")
            if Path(script).expanduser().is_file():
                script_text = Path(script).expanduser().read_text(encoding="utf-8")
                match = re.search(
                    r"""^ENVIRONMENT\s*=\s*['"]([A-Za-z0-9_.-]+)['"]""", script_text, re.M
                )
                if match:
                    target = match[1]
            if not target:
                names = [name[4:] for name in config.sections() if name.startswith("env:")]
                if len(names) == 1:
                    target = names[0]
            if not re.fullmatch(r"[a-zA-Z0-9_.-]+", target) or target in (".", ".."):
                raise ValueError("Cannot identify the script environment.")
            section = config[f"env:{target}"]
            header = (root / "src/config/build_options.hpp").read_text(encoding="utf-8")

            def setting(key: str) -> tuple[str, str]:
                variable = "LC_" + key.upper()
                if variable in os.environ:
                    return os.environ[variable].upper(), variable
                if "custom_" + key in section:
                    return section["custom_" + key].upper(), "platformio.ini"
                match = re.search(rf"^#define\s+{variable}\s+(\d+)\s*$", header, re.M)
                if not match:
                    raise ValueError(f"Missing {variable} default.")
                number = match[1]
                return (LEVELS[int(number)] if key == "log_level" else number), "build_options.hpp"

            level, level_source = setting("log_level")
            baud, baud_source = setting("debug_baud")
            fuses = "  ".join(
                f"{key.split('.')[1].upper()}={value}"
                for key, value in section.items()
                if key.startswith("board_fuses.")
            )
            return cls(root, level, baud, level_source, baud_source, fuses, environment=target)
        except (OSError, configparser.Error, KeyError, IndexError, ValueError) as error:
            return cls(root, error=f"Project defaults unavailable · {error}")

    def diagnostics(self, settings: Settings) -> str:
        level = settings.log_level or self.level or "?"
        baud = settings.debug_baud or self.baud or "?"
        level_source = "profile" if settings.log_level else self.level_source
        baud_source = "profile" if settings.debug_baud else self.baud_source
        return f"Log    {level:<7} {level_source}\nBaud   {baud:<7} {baud_source}"

    def artifacts(self) -> str:
        if not self.environment:
            return "Select a compatible utool.py."
        folder = self.directory / ".pio/build" / self.environment
        lines = []
        for suffix in ("hex", "elf", "map"):
            path = folder / ("firmware." + suffix)
            try:
                value = f"{path.stat().st_size:,} bytes"
            except OSError:
                value = "unavailable"
            lines.append(f"{path.name:<16} {value:>15}")
        try:
            data = json.loads((folder / "firmware.build.json").read_text(encoding="utf-8"))
            lines.append(
                f"\nLast manifest · {data['log_level']} / {data['debug_baud']}\n"
                f"Source tag     {data['source_tag']}"
            )
        except (OSError, ValueError, KeyError, TypeError):
            lines.append("\nNo readable build manifest.")
        return "\n".join(lines)


def serial_ports(output: str = "") -> list[str]:
    """Offer local serial paths and headings from the last successful pio device list."""
    paths = set(re.findall(r"(?m)^(COM\d+|/dev/[^\r\n]+)\r?$", output))
    for pattern in ("serial/by-id/*", "ttyUSB*", "ttyACM*", "cu.*", "ttyAMA*"):
        paths.update(str(path) for path in Path("/dev").glob(pattern))
    return sorted(paths)
