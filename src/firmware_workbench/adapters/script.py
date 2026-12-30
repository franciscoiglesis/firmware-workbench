"""Adapter for compatible Python project scripts and their build metadata."""

from __future__ import annotations

import configparser
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from ..operations import BUILD, FLAGS, PROGRAMMER, RESET, UART, Command, Invocation

if TYPE_CHECKING:
    from ..commands import Settings

COMMANDS = {
    "status": Command("Status", "Tools, build identity and hashes"),
    "ports": Command("List ports", "Connected serial adapters", ("dry_run",)),
    "report": Command(
        "Artifact report", "Audit the existing HEX, ELF and map files.", ("dry_run",)
    ),
    "build": Command("Build", "Compile the project environment with PlatformIO.", BUILD + FLAGS),
    "build-upload": Command(
        "Build + upload",
        "Compile, write and verify firmware",
        PROGRAMMER + BUILD + FLAGS,
        "Build and write the new firmware to flash. " + RESET,
    ),
    "upload": Command(
        "Upload HEX",
        "Write the last HEX. Check its identity first.",
        PROGRAMMER + FLAGS,
        "Write the existing HEX, which may be out of date. " + RESET,
    ),
    "diagnose": Command(
        "Diagnose",
        "Read fuses and verify flash against the existing HEX. No writes.",
        PROGRAMMER + ("dry_run",),
        RESET,
    ),
    "fuses": Command(
        "Program fuses",
        "Write and verify the production fuses defined in platformio.ini.",
        ("port",) + FLAGS,
        "Change device fuses. Check the service setup and target. " + RESET,
    ),
    "monitor": Command(
        "UART monitor",
        "Receive only · 8N1 · Opening the port may reset the board.",
        UART + ("dry_run",),
    ),
    "check": Command(
        "Host checks", "Run tests, sanitizers, formatting and static analysis.", ("dry_run",)
    ),
    "clean": Command(
        "Clean",
        "Clean generated target files through PlatformIO.",
        FLAGS,
        "Remove target build artifacts. A new build will be needed before upload.",
    ),
    "help": Command(
        "CLI help", "Show the external script usage or help for one command.", ("topic",)
    ),
}


def plan(settings: Settings, command: str, topic: str) -> Invocation:
    script = Path(settings.script).expanduser().absolute()
    if not script.is_file():
        raise ValueError(f"Script not found. Check Settings (F3) · {script}")
    args = [command]
    if command == "help" and topic:
        if topic not in COMMANDS or topic == "help":
            raise ValueError("Invalid help topic.")
        args.append(topic)
    args.extend(settings.flags(COMMANDS[command].options))
    return Invocation(
        script, tuple(args), warning="" if "--dry-run" in args else COMMANDS[command].warning
    )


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
    def read(cls, script: str) -> Project:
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
            manifest = folder / "firmware.build.json"
            if manifest.is_symlink() or not manifest.is_file():
                raise ValueError("Expected a regular build manifest.")
            data = json.loads(manifest.read_text(encoding="utf-8"))
            lines.append(
                f"\nLast manifest · {data['log_level']} / {data['debug_baud']}\n"
                f"Source tag     {data['source_tag']}"
            )
        except (OSError, ValueError, KeyError, TypeError, RecursionError):
            lines.append("\nNo readable build manifest.")
        return "\n".join(lines)
