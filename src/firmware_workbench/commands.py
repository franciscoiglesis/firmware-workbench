"""Shared form values and validation. Each adapter builds its own command line."""

import math
import os
from dataclasses import dataclass, field, fields
from pathlib import Path

from .adapters import platformio, script
from .native import project_root
from .operations import LEVELS, RATES, SERIAL_RATES, Invocation


@dataclass(frozen=True)
class Settings:
    driver: str = ""
    project: str = ""
    environment: str = ""
    script: str = ""
    port: str = ""
    upload_speed: str = ""
    log_level: str = ""
    debug_baud: str = ""
    debug_port: str = ""
    baud: str = "115200"
    duration: str = "0"
    output: str = ""
    hex_view: bool = False
    quiet: bool = False
    follow: bool = True
    verbose: bool = False
    dry_run: bool = False
    parameters: dict[str, str] = field(default_factory=dict)

    def __post_init__(self):
        if not self.driver:
            object.__setattr__(self, "driver", "script" if self.script else "pio")

    @property
    def adapter(self):
        return platformio if self.driver == "pio" else script

    @property
    def catalog(self):
        return self.adapter.COMMANDS

    @property
    def target(self) -> str:
        return self.project if self.driver == "pio" else self.script

    def target_path(self) -> Path:
        if self.driver == "pio":
            return project_root(self.project)
        return Path(self.script).expanduser().resolve()

    def validate(self, command: str | None = None) -> None:
        """Allow incomplete profiles, checking required ports only at invocation."""
        for entry in fields(self):
            value = getattr(self, entry.name)
            if entry.name == "parameters":
                if not isinstance(value, dict) or not all(
                    isinstance(k, str)
                    and isinstance(v, str)
                    and k.isidentifier()
                    and len(k) <= 96
                    and len(v) <= 256
                    and v.isprintable()
                    for k, v in value.items()
                ):
                    raise ValueError("Invalid build parameters.")
                continue
            if type(value) is not type(entry.default):
                raise ValueError(f"Invalid type for {entry.name}.")
            if isinstance(value, str) and not value.isprintable() and value:
                raise ValueError(f"Invalid control character in {entry.name}.")
        if self.driver not in ("pio", "script"):
            raise ValueError("Unsupported project type. Choose 'pio' or 'script'.")
        if command and command not in self.catalog:
            raise ValueError("Command unavailable for this project type.")
        if self.driver == "script" and not self.script.strip():
            raise ValueError("Set the external script path in Settings.")
        options = self.catalog[command].options if command else ()
        if self.driver == "script" and "port" in options and not self.port.strip():
            raise ValueError("Choose the programmer port.")
        if not command or "upload_speed" in options:
            if self.upload_speed and (
                not self.upload_speed.isdecimal() or int(self.upload_speed) < 1
            ):
                raise ValueError("Upload speed must be a positive integer or blank.")
        if not command or "log_level" in options:
            if self.log_level and self.log_level not in LEVELS:
                raise ValueError("Choose a valid log level.")
            if self.debug_baud and self.debug_baud not in RATES:
                raise ValueError("Choose a valid build baud rate.")
        if not command or command == "monitor":
            if self.baud not in (SERIAL_RATES if self.driver == "pio" else RATES):
                raise ValueError("Choose a valid monitor baud rate.")
            try:
                duration = float(self.duration)
            except ValueError:
                duration = math.nan
            if not math.isfinite(duration) or duration < 0:
                raise ValueError("Duration must be a finite number of seconds, 0 or more.")
            if self.quiet and not self.output.strip():
                raise ValueError("Quiet mode requires a new capture file.")
            if command and not self.debug_port.strip():
                raise ValueError("Choose the dedicated UART port.")
            if (
                self.driver == "script"
                and self.port
                and self.debug_port
                and same_device(self.port, self.debug_port)
            ):
                raise ValueError("Use a separate UART adapter from the programmer port.")

    def plan(self, command: str, topic: str = "") -> Invocation:
        self.validate(command)
        return self.adapter.plan(self, command, topic)

    def flags(self, options: tuple[str, ...]):
        for key in options:
            if key == "topic":
                continue
            value = getattr(self, key)
            flag = "--" + key.replace("_", "-")
            if value is True:
                yield flag
            elif value:
                if key == "output":
                    value = str(Path(value).expanduser())
                    if not self.dry_run and os.path.lexists(value):
                        raise ValueError("Capture already exists. Choose a new output file.")
                yield f"{flag}={value}"


def same_device(a: str, b: str) -> bool:
    try:
        return os.path.samefile(a, b)
    except OSError:
        return os.path.normcase(a) == os.path.normcase(b)
