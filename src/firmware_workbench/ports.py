"""Serial port suggestions for the shared form."""

import re
from pathlib import Path


def serial_ports(output: str = "") -> list[str]:
    """Offer local serial paths and headings from the last successful pio device list."""
    paths = set(re.findall(r"(?m)^(COM\d+|/dev/[^\r\n]+)\r?$", output))
    for pattern in ("serial/by-id/*", "ttyUSB*", "ttyACM*", "cu.*", "ttyAMA*"):
        paths.update(str(path) for path in Path("/dev").glob(pattern))
    return sorted(paths)
