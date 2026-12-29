"""utool argument mapping. Hardware and build operations stay in the original script."""

import math
import os
import shlex
import shutil
import sys
from dataclasses import dataclass, fields
from pathlib import Path

from .native import NativeProject

LEVELS = ("OFF", "INFO", "DEBUG", "TRACE")
RATES = ("9600", "19200", "38400", "57600", "115200")
SERIAL_RATES = ("1200", "2400", "4800", *RATES, "230400", "460800", "921600", "1000000", "2000000")


def default_script() -> str:
    current = Path.cwd() / "utool.py"
    if current.is_file():
        return str(current)
    sketches = Path.home() / "Arduino"
    matches = [
        file
        for file in sketches.glob("*/utool.py")
        if (file.parent / "firmware/platformio.ini").is_file()
    ]
    if len(matches) == 1:
        return str(Path("~") / matches[0].relative_to(Path.home()))
    return str(current)


DEFAULT_SCRIPT = default_script()


@dataclass(frozen=True)
class Command:
    title: str
    description: str
    options: tuple[str, ...] = ()
    warning: str = ""


BUILD = ("log_level", "debug_baud")
UPDI = ("port", "upload_speed")
UART = ("debug_port", "baud", "duration", "output", "quiet")
FLAGS = ("verbose", "dry_run")
RESET = "UPDI may reset the board and trigger automatic optical output."
COMMANDS = {
    "status": Command("Status", "Inspect tools, build identity and hashes without device access."),
    "ports": Command("List ports", "List serial adapters with PlatformIO.", ("dry_run",)),
    "report": Command(
        "Artifact report", "Audit the existing HEX, ELF and map files.", ("dry_run",)
    ),
    "build": Command("Build", "Compile the project environment with PlatformIO.", BUILD + FLAGS),
    "build-upload": Command(
        "Build + upload",
        "Upload only if the new build succeeds. Verification stays enabled.",
        UPDI + BUILD + FLAGS,
        "Build and write the new firmware to flash. " + RESET,
    ),
    "upload": Command(
        "Upload HEX",
        "Use the existing HEX without rebuilding. Check its identity first.",
        UPDI + FLAGS,
        "Write the existing HEX, which may be out of date. " + RESET,
    ),
    "diagnose": Command(
        "Diagnose",
        "Read fuses and verify flash against the existing HEX. No writes.",
        UPDI + ("dry_run",),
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
        "Receive only · Linux 8N1. Use a dedicated adapter. 0 s runs until stopped.",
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
        "CLI help", "Show the original utool usage or help for one command.", ("topic",)
    ),
}


NATIVE_COMMANDS = {
    "status": Command(
        "Packages", "List platform, framework and tools for the selected environment.", ("dry_run",)
    ),
    "ports": COMMANDS["ports"],
    "report": Command("Size report", "Run the size target. This may trigger a build.", FLAGS),
    "build": Command("Build", "Compile the selected project environment.", FLAGS),
    "build-upload": Command(
        "Build + upload",
        "Build and upload the selected environment.",
        ("port",) + FLAGS,
        "Write firmware to the selected target. A reset may start the device.",
    ),
    "upload": Command(
        "Upload only",
        "Upload existing artifacts using the nobuild target.",
        ("port",) + FLAGS,
        "Write the existing image. Check the environment and image first.",
    ),
    "monitor": Command(
        "Serial monitor",
        "Receive only · 8N1. Opening a port may reset the board. 0 s runs until stopped.",
        UART + ("dry_run",),
    ),
    "check": Command("Static checks", "Run project static analysis with pio check.", FLAGS),
    "clean": COMMANDS["clean"],
    "help": Command("CLI help", "Display PlatformIO command help.", ("topic",)),
}

NATIVE_TOOLS = {
    "status": ("pkg", "list"),
    "ports": ("device", "list"),
    "check": ("check",),
}


@dataclass(frozen=True)
class Settings:
    driver: str = "utool"
    project: str = ""
    environment: str = ""
    script: str = DEFAULT_SCRIPT
    port: str = ""
    upload_speed: str = ""
    log_level: str = ""
    debug_baud: str = ""
    debug_port: str = ""
    baud: str = "115200"
    duration: str = "0"
    output: str = ""
    quiet: bool = False
    verbose: bool = False
    dry_run: bool = False

    @property
    def catalog(self):
        return NATIVE_COMMANDS if self.driver == "pio" else COMMANDS

    def validate(self, command: str | None = None) -> None:
        """Allow incomplete profiles, checking required ports only at invocation."""
        for field in fields(self):
            value = getattr(self, field.name)
            if type(value) is not type(field.default):
                raise ValueError(f"Invalid type for {field.name}.")
            if isinstance(value, str) and not value.isprintable() and value:
                raise ValueError(f"Invalid control character in {field.name}.")
        if self.driver not in ("pio", "utool"):
            raise ValueError("Choose a supported project type.")
        if command and command not in self.catalog:
            raise ValueError("This command requires the utool backend.")
        if self.driver == "utool" and not self.script.strip():
            raise ValueError("Set the path to utool.py in Settings.")
        options = self.catalog[command].options if command else ()
        if self.driver == "utool" and "port" in options and not self.port.strip():
            raise ValueError("Choose the UPDI programmer port.")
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
                self.driver == "utool"
                and self.port
                and self.debug_port
                and same_device(self.port, self.debug_port)
            ):
                raise ValueError("Use a separate UART adapter from the UPDI port.")

    def plan(self, command: str, topic: str = "") -> "Invocation":
        self.validate(command)
        if self.driver == "pio":
            return self.native_plan(command, topic)
        script = Path(self.script).expanduser().absolute()
        if not script.is_file():
            raise ValueError(f"utool.py not found. Check Settings (F3) · {script}")
        args = [command]
        if command == "help" and topic:
            if topic not in COMMANDS or topic == "help":
                raise ValueError("Invalid help topic.")
            args.append(topic)
        args.extend(self.flags(COMMANDS[command].options))
        return Invocation(script, tuple(args))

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

    def native_plan(self, command: str, topic: str) -> "Invocation":
        project = NativeProject.read(self.project)
        project.check(self.environment)
        simulate = self.dry_run and command != "help"
        if command == "monitor":
            return Invocation(
                Path(__file__).with_name("serial_rx.py"),
                tuple(self.flags(UART)),
                command,
                simulate=simulate,
            )
        if command == "help":
            if topic == "monitor":
                return Invocation(Path(__file__).with_name("serial_rx.py"), ("--help",), "help")
            args = list(NATIVE_TOOLS.get(topic, ("run",))) if topic else []
            args.append("--help")
        else:
            args = list(NATIVE_TOOLS.get(command, ("run",)))
            if command != "ports":
                args += ["-e", self.environment]
            if self.verbose and "verbose" in self.catalog[command].options:
                args.append("-v")
            if command in ("upload", "build-upload"):
                if command == "upload":
                    args += ["-t", "nobuild"]
                args += ["-t", "upload"]
                if self.port:
                    args.append(f"--upload-port={self.port}")
            elif command in ("clean", "report"):
                args += ["-t", "size" if command == "report" else "clean"]
        return Invocation(Path(project.executable()), tuple(args), command, project.root, simulate)


def same_device(a: str, b: str) -> bool:
    try:
        return os.path.samefile(a, b)
    except OSError:
        return os.path.normcase(a) == os.path.normcase(b)


@dataclass(frozen=True)
class Invocation:
    script: Path
    args: tuple[str, ...]
    native_command: str = ""
    cwd: Path | None = None
    simulate: bool = False

    @property
    def command(self) -> str:
        return self.native_command or self.args[0]

    @property
    def warning(self) -> str:
        if self.native_command:
            return "" if self.simulate else NATIVE_COMMANDS[self.command].warning
        return "" if "--dry-run" in self.args else COMMANDS[self.command].warning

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
                raise ValueError("Install Python 3 on PATH to run utool.py.")
        return [python, "-u", str(self.script), *self.args]

    @property
    def preview(self) -> str:
        prefix = "[dry-run] " if self.simulate else ""
        return prefix + shlex.join([self.script.name, *self.args])
