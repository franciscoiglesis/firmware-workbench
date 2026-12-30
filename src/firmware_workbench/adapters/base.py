"""External programmer processes use explicit argument lists and private working files."""

import re
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from ..runner import external_environment
from ..targets import TargetInfo


class TargetError(ValueError):
    """The selected target is ambiguous, incompatible or incorrectly configured."""


class ProgrammerExit(ValueError):
    def __init__(self, tool, returncode, detail):
        self.returncode = returncode
        self.detail = detail
        excerpt = detail if len(detail) <= 800 else detail[:400] + "\n…\n" + detail[-400:]
        status = f"{Path(tool).name} exited {returncode}"
        super().__init__(f"{status} · {excerpt}" if excerpt else status)


def invoke(args: list[str], folder: Path | None = None, *, raw_output=False) -> bytes:
    try:
        result = subprocess.run(
            args,
            cwd=folder,
            env=external_environment(),
            capture_output=True,
            stdin=subprocess.DEVNULL,
            timeout=180,
        )
    except subprocess.TimeoutExpired as error:
        raise ValueError("Programmer timeout. Inspect the device before retrying.") from error
    if result.returncode:
        # A probe may report the error on either stream. A memory read sends
        # device contents to stdout, even when it fails partway through.
        streams = (result.stderr,) if raw_output else (result.stderr, result.stdout)
        detail = b"\n".join(filter(None, streams)).decode(errors="replace").strip()
        raise ProgrammerExit(args[0], result.returncode, detail)
    # AVRDUDE may exit successfully even when no input mapped to flash.
    if any(":v:" in item for item in args) and re.search(
        rb"warning:|error:|verifying 0 bytes", result.stderr, re.I
    ):
        raise ValueError(result.stderr.decode(errors="replace").strip()[-800:])
    return result.stdout


class Adapter:
    executable = ""
    serial = False

    def __init__(self, target: TargetInfo, port: str):
        self.target = target
        self.port = port or target.port
        self.tool = shutil.which(self.executable) if self.executable else None
        self.sizes: dict[str, int] = {}
        self.masks: dict[str, int] = {}

    def reason(self, operation: str) -> str:
        if not self.executable:
            return "This upload protocol has no direct device adapter. Use PlatformIO for project tasks."
        if not self.tool:
            return f"Install {self.executable} on PATH to use this adapter."
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", self.target.mcu):
            return "Set board_build.mcu or install the board manifest."
        if self.serial and (
            not self.port
            or self.port.startswith("-")
            or any(x in self.port for x in ("*", "?", "[", "]", "$", "://", "net:"))
        ):
            return "Select a specific local programmer port in F3."
        if operation != "identify":
            return "This adapter supports identification only."
        return ""

    def identify(self) -> str:
        raise ValueError(self.reason("identify"))

    def read(self, memory: str) -> bytes:
        raise ValueError("This memory cannot be read with this adapter.")

    def write(self, memory: str, data: bytes):
        raise ValueError("This memory cannot be written with this adapter.")

    def verify(self, data: bytes, suffix: str):
        if not data or suffix != ".bin" or self.read("flash")[: len(data)] != data:
            raise ValueError("Flash verification failed. Check the binary and address.")


def image_command(args: list[str], data: bytes, filename: str):
    with TemporaryDirectory() as folder:
        path = Path(folder)
        (path / filename).write_bytes(data)
        invoke(args, path)
