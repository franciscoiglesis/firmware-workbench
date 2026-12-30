"""Backend-independent command descriptions and process invocation."""

import shlex
import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path

LEVELS = ("OFF", "INFO", "DEBUG", "TRACE")
RATES = ("9600", "19200", "38400", "57600", "115200")
SERIAL_RATES = ("1200", "2400", "4800", *RATES, "230400", "460800", "921600", "1000000", "2000000")


@dataclass(frozen=True)
class Command:
    title: str
    description: str
    options: tuple[str, ...] = ()
    warning: str = ""


BUILD = ("log_level", "debug_baud")
PROGRAMMER = ("port", "upload_speed")
UART = ("debug_port", "baud", "duration", "output", "quiet")
FLAGS = ("verbose", "dry_run")
RESET = "Programmer access may reset the board and activate its outputs."


@dataclass(frozen=True)
class Invocation:
    script: Path
    args: tuple[str, ...]
    native_command: str = ""
    cwd: Path | None = None
    simulate: bool = False
    warning: str = ""
    parameters: tuple[tuple[str, str], ...] = ()
    updates: tuple[tuple[str, str], ...] = ()
    project_config: str = field(default="", repr=False)

    @property
    def command(self) -> str:
        return self.native_command or self.args[0]

    @property
    def argv(self) -> list[str]:
        if self.cwd is not None:
            return [str(self.script), *self.args]
        python = sys.executable
        if getattr(sys, "frozen", False):
            if self.native_command:
                return [sys.executable, "--serial-rx", *self.args]
            python = shutil.which("python3") or shutil.which("python")
            if not python:
                raise ValueError("Install Python 3 on PATH to run external scripts.")
        return [python, "-u", str(self.script), *self.args]

    @property
    def preview(self) -> str:
        prefix = "[dry-run] " if self.simulate else ""
        description = prefix + shlex.join([self.script.name, *self.args])
        if self.project_config:
            description += " --project-conf <temporary>"
        links = [f"{k}={v}" for k, v in self.updates if (k, v) not in self.parameters]
        if links:
            description += " · Programmer " + "  ".join(links)
        if self.parameters:
            description += "\nBuild · " + "  ".join(
                f"{key}={value}" for key, value in self.parameters
            )
        return description
