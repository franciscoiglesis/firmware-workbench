"""Read-only context from the selected project."""

import configparser
import json
import re
from dataclasses import dataclass
from pathlib import Path

from .commands import Settings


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
        if not script.strip():
            raise ValueError("Select a trusted script in Settings (F3).")
        path = Path(script).expanduser().resolve()
        root = path.parent
        if (root / "firmware/platformio.ini").is_file():
            root /= "firmware"
        if not (root / "platformio.ini").is_file():
            return cls(root)
        config = configparser.ConfigParser(interpolation=None)
        try:
            with (root / "platformio.ini").open(encoding="utf-8") as source:
                config.read_file(source)
            target = config.get("platformio", "default_envs", fallback="")
            if path.is_file():
                script_text = path.read_text(encoding="utf-8")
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
            level = section.get("custom_log_level", "").upper()
            baud = section.get("custom_debug_baud", "")
            fuses = "  ".join(
                f"{key.split('.')[1].upper()}={value}"
                for key, value in section.items()
                if key.startswith("board_fuses.")
            )
            return cls(
                root,
                level=level,
                baud=baud,
                level_source="platformio.ini" if level else "",
                baud_source="platformio.ini" if baud else "",
                fuses=fuses,
                environment=target,
            )
        except (OSError, configparser.Error, KeyError, ValueError) as error:
            return cls(root, error=f"Project defaults unavailable · {error}")

    def diagnostics(self, settings: Settings) -> str:
        level = settings.log_level or self.level or "script"
        baud = settings.debug_baud or self.baud or "script"
        level_source = "profile" if settings.log_level else self.level_source
        baud_source = "profile" if settings.debug_baud else self.baud_source
        return f"Log    {level:<7} {level_source}\nBaud   {baud:<7} {baud_source}"

    def artifacts(self) -> str:
        if not self.environment:
            return "Run Status for project information."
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
