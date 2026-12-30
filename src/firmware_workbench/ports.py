"""Fresh local serial discovery and filtering for PlatformIO-compatible listings."""

import os
import re
from pathlib import Path

from serial.tools import list_ports

RECORD = re.compile(
    r"^(COM\d+|/dev/[^\n]+)\n-+\nHardware ID:[ \t]*(.*)\nDescription:[ \t]*(.*)$",
    re.M | re.I,
)


def valid(value: str | None) -> bool:
    if not isinstance(value, str) or not value.isprintable():
        return False
    normalized = re.sub(r"[\W_]+", "", value.casefold())
    return normalized not in {
        "",
        "na",
        "none",
        "null",
        "unknown",
        "invalid",
        "notavailable",
        "notapplicable",
    }


def adapters(output: str | None = None) -> dict[str, tuple[str, str]]:
    if output is None:
        records = list_ports.comports()
    else:
        records = [(p, d, h) for p, h, d in RECORD.findall(output.replace("\r\n", "\n"))]
    aliases = {}
    if os.name == "posix":
        for link in sorted(Path("/dev/serial/by-id").glob("*")):
            if link.is_symlink() and str(link).isprintable():
                aliases.setdefault(os.path.realpath(link), str(link))
    result = {}
    for path, description, hwid in records:
        if not (valid(path) and valid(description) and valid(hwid)):
            continue
        key = os.path.realpath(path) if os.path.isabs(path) else path.upper()
        result[aliases.get(key, key)] = (description.strip(), hwid.strip())
    return dict(sorted(result.items()))


def serial_ports(output: str | None = None) -> list[str]:
    return list(adapters(output))


def listing(output: str | None = None) -> str:
    return (
        "\n".join(
            f"{path}\nHardware ID: {hwid}\nDescription: {desc}\n"
            for path, (desc, hwid) in adapters(output).items()
        )
        or "No serial ports with valid hardware ID and description.\n"
    )
