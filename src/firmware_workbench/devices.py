"""Review device operations in two stages and recheck the target before a write."""

import base64
import hashlib
import json
import os
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from .adapters.avr import PROTOCOLS, Avr, SerialUpdi
from .adapters.base import Adapter
from .adapters.flash import Esp, StLink
from .artifacts import validate_hex
from .commands import Settings
from .native import NativeProject

OPERATIONS = {
    "identify": "Identify device",
    "verify": "Verify flash against image",
    "backup-flash": "Back up firmware",
    "restore-flash": "Restore firmware",
    "read-eeprom": "Read EEPROM",
    "backup-eeprom": "Back up EEPROM",
    "edit-eeprom": "Edit EEPROM bytes",
    "restore-eeprom": "Restore EEPROM",
    "read-fuses": "Inspect fuses",
    "write-fuse": "Write one fuse",
}


@dataclass(frozen=True)
class Request:
    operation: str
    path: str = ""
    address: str = ""
    value: str = ""


@dataclass(frozen=True)
class Change:
    identity: str
    memory: str
    original: bytes
    payload: bytes
    detail: str


def checksum(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def backup(path: Path, labels: dict, data: bytes):
    body = {**labels, "data": base64.b64encode(data).decode("ascii")}
    body["sha256"] = checksum(json.dumps(body, sort_keys=True).encode())
    with open(
        path, "x", encoding="utf-8", opener=lambda p, flags: os.open(p, flags, 0o600)
    ) as handle:
        json.dump(body, handle, indent=2)
        handle.write("\n")


def restore(path: Path, labels: dict) -> bytes:
    if path.stat().st_size > labels["size"] * 2 + 4096:
        raise ValueError("Backup exceeds device capacity.")
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.pop("sha256", None) != checksum(
        json.dumps(data, sort_keys=True).encode()
    ):
        raise ValueError("Invalid or damaged backup.")
    value = data.pop("data", None)
    if data.get("version") == 1 and labels.get("version") == 2:
        raise ValueError("Legacy AVR backup has no recorded origin. Create a fresh device backup.")
    if data != labels or not isinstance(value, str):
        raise ValueError("The backup does not match this device and memory.")
    raw = base64.b64decode(value, validate=True)
    if len(raw) != labels["size"]:
        raise ValueError("Backup size mismatch.")
    return raw


def adapter_for(target, port):
    protocol = target.protocol.lower()
    if target.architecture == "AVR":
        if protocol in PROTOCOLS:
            return Avr(target, port)
        if protocol == "pymcuprog":
            return SerialUpdi(target, port)
    if target.platform == "espressif32" and protocol == "esptool":
        return Esp(target, port)
    if target.platform == "ststm32" and protocol == "stlink":
        return StLink(target, port)
    return Adapter(target, port)


class Device:
    def __init__(self, settings: Settings, directory: Path):
        if settings.driver != "pio":
            raise ValueError("Choose a PlatformIO project to use device adapters.")
        self.settings = settings
        self.project = NativeProject.read(settings.project)
        self.target = self.project.target(settings.environment)
        self.adapter = adapter_for(self.target, settings.port)
        self.directory = directory

    @property
    def label(self):
        region = (
            f" · {self.target.address:#x} + {self.target.length:#x}" if self.target.length else ""
        )
        return f"{self.project.root.name} · {self.settings.environment} · {self.target.summary(self.settings.port)}{region}"

    @property
    def simulated(self):
        return (
            self.settings.dry_run
            or isinstance(self.adapter, Avr)
            and self.target.protocol.lower() == "dryrun"
        )

    def labels(self, memory, identity):
        labels = dict(
            version=1,
            identity=identity,
            mcu=self.target.mcu.lower(),
            board=self.target.board,
            memory=memory,
            size=self.adapter.sizes[memory],
            address=getattr(self.adapter, "address", 0),
        )

        if isinstance(self.adapter, Avr):
            labels.update(version=2, origin="simulator" if self.simulated else "device")
        return labels

    def check_target(self):
        current = NativeProject.read(self.settings.project)
        if current != self.project or current.target(self.settings.environment) != self.target:
            raise ValueError("Target changed. Reopen the device panel.")

    def prepare(self, request: Request) -> str | Change:
        action = request.operation
        if action not in OPERATIONS:
            raise ValueError("Unknown device operation.")
        problem = self.adapter.reason(action)
        if problem:
            raise ValueError(problem)
        path = Path(request.path).expanduser()
        if action.startswith(("backup-", "restore-")):
            if path.suffix.lower() != ".fwb":
                raise ValueError("Choose a .fwb backup path.")
            if action.startswith("backup-") and os.path.lexists(path):
                raise FileExistsError("Backup exists. Choose a new file.")
            if action.startswith("restore-") and not path.is_file():
                raise ValueError("Choose an existing .fwb backup.")
        if action == "verify":
            suffix = path.suffix.lower()
            if (
                not path.is_file()
                or suffix not in (".hex", ".bin")
                or not 0 < path.stat().st_size <= 32 * 1024 * 1024
            ):
                raise ValueError("Choose a non-empty .hex or .bin firmware image.")
            if suffix == ".hex" and not isinstance(self.adapter, Avr):
                raise ValueError("Choose a raw .bin file for this flash region.")
            image = path.read_bytes()
            if suffix == ".hex":
                validate_hex(image)
        if action in ("write-fuse", "edit-eeprom"):
            try:
                value = request.value.strip()
                data = bytes.fromhex(value[2:] if value.lower().startswith("0x") else value)
            except ValueError as error:
                raise ValueError("Use hex byte pairs such as 01 FE.") from error
            if action == "write-fuse":
                memory = request.address.strip().lower()
                if not re.fullmatch(r"[lhe]?fuse[0-9]*", memory) or len(data) != 1:
                    raise ValueError("Enter a fuse name and one hex byte.")
            else:
                address = request.address.strip().lower()
                if not re.fullmatch(r"(?:0x[0-9a-f]+|[0-9]+)", address) or not 1 <= len(data) <= 64:
                    raise ValueError(
                        "EEPROM edit out of range. Enter a decimal or 0x offset and 1–64 bytes."
                    )
                offset = int(address, 16 if address.startswith("0x") else 10)
        if self.settings.dry_run:
            return f"Dry run · {self.label}\n{OPERATIONS[action]} · {request.path}\nNo device access or file writes."
        self.check_target()
        identity = self.adapter.identify()
        if action == "identify":
            return f"{self.label}\nDevice ID · {identity}"
        if action == "verify":
            if not image or path.read_bytes() != image:
                raise ValueError(
                    "Image is empty or changed during identification. Review it again."
                )
            capacity = self.adapter.sizes.get("flash", 0)
            if capacity <= 0:
                raise ValueError("Unknown flash capacity.")
            compared = validate_hex(image, capacity) if suffix == ".hex" else len(image)
            if compared > capacity:
                raise ValueError("Firmware is larger than the selected flash region.")
            self.adapter.verify(image, suffix)
            return f"Flash verified · {path.name} · {compared:,} bytes compared\nSHA-256 {checksum(image)}"
        if action == "read-fuses":
            if not self.adapter.masks:
                raise ValueError("No readable fuse bytes in the part definition.")
            return "\n".join(
                f"{name:<10} 0x{self.adapter.read(name)[0]:02X}   mask 0x{mask:02X}"
                for name, mask in self.adapter.masks.items()
            )
        if action == "write-fuse":
            if memory not in self.adapter.masks:
                raise ValueError("Unknown fuse. Inspect the fuse names for this MCU first.")
        else:
            memory = action.rsplit("-", 1)[1]
        original = self.adapter.read(memory)
        if action == "read-eeprom":
            return "\n".join(
                f"0x{i:04X}  {original[i : i + 16].hex(' ').upper()}"
                for i in range(0, len(original), 16)
            )
        if action.startswith("backup-"):
            backup(path, self.labels(memory, identity), original)
            return f"Saved {len(original):,} bytes to {path}\nSHA-256 {checksum(original)}"
        if action.startswith("restore-"):
            payload = restore(path, self.labels(memory, identity))
            detail = (
                f"Restore {memory} · {path}\n{len(payload):,} bytes · SHA-256 {checksum(payload)}"
            )
            if memory == "flash":
                detail += "\nReplaces the selected flash region. A chip erase may also clear EEPROM and lock bits."
        else:
            if action == "write-fuse":
                mask = self.adapter.masks[memory]
                if (original[0] ^ data[0]) & ~mask:
                    raise ValueError(f"Cannot change reserved bits. Mask 0x{mask:02X}.")
                payload = data
                detail = f"{memory} · {original.hex()} → {payload.hex()}\nChanging clock, reset or programming pins can disable access."
            else:
                if offset + len(data) > len(original):
                    raise ValueError("EEPROM edit out of range. Enter 1–64 bytes inside memory.")
                end = offset + len(data)
                payload = original[:offset] + data + original[end:]
                detail = (
                    f"EEPROM at {offset:#x} · {original[offset:end].hex(' ')} → {data.hex(' ')}"
                )
        return Change(identity, memory, original, payload, detail)

    def commit(self, change: Change) -> str:
        self.check_target()
        operation = (
            "restore-" + change.memory if change.memory in ("flash", "eeprom") else "write-fuse"
        )
        if problem := self.adapter.reason(operation):
            raise ValueError(problem)
        if self.settings.dry_run or self.adapter.identify() != change.identity:
            raise ValueError("Device identity changed. Write cancelled.")
        if self.adapter.read(change.memory) != change.original:
            raise ValueError("Memory changed since review. Read and review it again.")
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        prefix = datetime.now(UTC).strftime("%Y%m%d-%H%M%S-%f")

        def snapshot(memory, data):
            backup(
                self.directory / f"{prefix}-{memory}.fwb",
                self.labels(memory, change.identity),
                data,
            )

        snapshot(change.memory, change.original)
        if change.memory == "flash" and "eeprom" in self.adapter.sizes:
            snapshot("eeprom", self.adapter.read("eeprom"))
        self.check_target()
        self.adapter.write(change.memory, change.payload)
        return f"{change.memory} written and verified · {len(change.payload):,} bytes\nPrevious contents · {self.directory / prefix}-{change.memory}.fwb"
