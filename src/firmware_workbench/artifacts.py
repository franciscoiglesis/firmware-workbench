"""Browse local build outputs without executing a toolchain."""

import hashlib
import json
import re
import stat
import struct
from pathlib import Path

from rich.text import Text
from textual import on
from textual.containers import Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import OptionList, Static

from .targets import TargetInfo


def digest(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def memory(path: Path) -> tuple[int, int]:
    """Estimate image and static RAM bytes from allocated ELF sections."""
    with path.open("rb") as file:
        header = file.read(64)
        if (
            len(header) < 64
            or header[:4] != b"\x7fELF"
            or header[4] not in (1, 2)
            or header[5] not in (1, 2)
        ):
            raise ValueError("Unrecognized ELF")
        little = "<" if header[5] == 1 else ">"
        wide = header[4] == 2
        offset = struct.unpack_from(little + ("Q" if wide else "I"), header, 40 if wide else 32)[0]
        stride, count = struct.unpack_from(little + "HH", header, 58 if wide else 46)
        layout = struct.Struct(little + ("IIQQQQ" if wide else "IIIIII"))
        if (
            not 0 < count <= 8192
            or not layout.size <= stride <= 256
            or offset + stride * count > path.stat().st_size
        ):
            raise ValueError("Invalid section table")
        file.seek(offset)
        flash = ram = 0
        for _ in range(count):
            _, kind, flags, address, _, size = layout.unpack_from(file.read(stride))
            if not flags & 2:
                continue
            # AVR ELF places EEPROM and configuration bytes in separate address ranges.
            if struct.unpack_from(little + "H", header, 18)[0] == 83 and address >= 0x810000:
                continue
            if kind != 8:
                flash += size
            if flags & 1:
                ram += size
        return flash, ram


def image_key(files):
    elf = next((f for f in files if f.name == "firmware.elf"), None)
    if not elf:
        return ""
    try:
        return f"{elf}:{digest(elf)}"
    except OSError:
        return ""


def parameter_stamp(parameters):
    return hashlib.sha256(json.dumps(parameters).encode()).hexdigest()


def build_outputs(files):
    """Prefer application HEX or BIN, keeping companion files in the fingerprint."""
    extensions = {".hex", ".bin"}
    if not any(f.suffix.lower() in extensions for f in application_images(files)):
        extensions.add(".elf")
    return sorted(f for f in files if f.suffix.lower() in extensions)


def output_versions(files):
    versions = {}
    for path in application_images(build_outputs(files)):
        info = path.stat()
        versions[path] = (info.st_ino, info.st_mtime_ns, info.st_ctime_ns, info.st_size)
    return versions


def build_hashes(files):
    return {path: digest(path) for path in build_outputs(files)}


def build_identity(files, parameters):
    return fingerprint(build_hashes(files), parameters)


def fingerprint(hashes, parameters):
    """Keep raw parameter values out of the activity journal."""
    if not hashes:
        return None
    pairs = [(str(f), value) for f, value in hashes.items()]
    key = hashlib.sha256(json.dumps(pairs).encode()).hexdigest()
    return "parameters/" + key, parameter_stamp(parameters)


def build_report(files, lines):
    key = image_key(files)
    found = dict()
    for name, used, total in re.findall(
        r"(RAM|Flash):[^\n]*?\(used (\d{1,12}) bytes from (\d{1,12}) bytes\)", "\n".join(lines)
    ):
        if int(total):
            found[name] = label(int(used), int(total))
    if key and "Flash" in found and "RAM" in found:
        return key, f"PlatformIO · Flash {found['Flash']}   RAM {found['RAM']}"
    return None


def label(used, total):
    if used is None:
        return "unknown"
    return f"{used:,} B" + (f" / {total:,} B ({used / total:.1%})" if total else "")


def usage(files: list[Path], target: TargetInfo, reports=None) -> str:
    if reports and (report := reports.get(image_key(files))):
        return report
    elf = next((file for file in files if file.name == "firmware.elf"), None)
    if not elf:
        elf = next((file for file in files if file.suffix.lower() == ".elf"), None)
    try:
        flash, ram = memory(elf) if elf else (None, None)
    except (OSError, ValueError, struct.error):
        flash = ram = None

    return f"ELF estimate · Flash {label(flash, target.flash)}   RAM {label(ram, target.ram)}"


class Artifacts(ModalScreen):
    BINDINGS = [("escape", "dismiss", "Close")]

    def __init__(self, files, target, reports):
        super().__init__()
        self.files = files
        self.target = target
        self.reports = reports

    def compose(self):
        visible = []
        rows = []
        for path in self.files:
            try:
                info = path.lstat()
            except OSError:
                continue
            if not stat.S_ISREG(info.st_mode):
                continue
            visible.append(path)
            rows.append(Text(f"{path.name}    {info.st_size:,} B"))
        missing = len(visible) != len(self.files)
        self.files = visible
        with Vertical(classes="dialog wide", id="file-panel"):
            yield Static("Build files · Esc to close", classes="heading")
            if self.files:
                yield Static(usage(self.files, self.target, self.reports), markup=False)
            if missing:
                yield Static("Build files changed. Reopen F9 to refresh.", classes="warning")
            if rows:
                yield OptionList(*rows, id="files")
            with VerticalScroll(id="file-content"):
                yield Static("Build this environment to see files.", id="file-detail", markup=False)

    @on(OptionList.OptionHighlighted, "#files")
    def highlight_file(self, event):
        path = self.files[event.option_index]
        try:
            if not stat.S_ISREG(path.lstat().st_mode):
                raise OSError("Build files changed. Reopen F9 to refresh.")
            with path.open("rb") as file:
                prefix = file.read(48)
                file.seek(0)
                checksum = hashlib.file_digest(file, "sha256").hexdigest()
            sample = (
                prefix.hex(" ")
                if path.suffix.lower() in (".bin", ".elf")
                else prefix.decode("utf-8", "replace")
            )
            detail = f"{path}\nSHA-256   {checksum}\n{sample}"
        except OSError as error:
            detail = str(error)
        self.query_one("#file-detail", Static).update(detail)
        self.query_one("#file-content").scroll_home(animate=False)


def validate_hex(data: bytes, capacity: int = 0) -> int:
    """Count non-overlapping data bytes at their absolute Intel HEX addresses."""
    end = False
    base = 0
    ranges = []
    for line in data.splitlines():
        try:
            row = bytes.fromhex(line[1:].decode("ascii"))
        except ValueError as error:
            raise ValueError("Invalid Intel HEX encoding.") from error
        if (
            end
            or not line.startswith(b":")
            or len(line) != 1 + 2 * len(row)
            or len(row) < 5
            or len(row) != row[0] + 5
            or sum(row) % 256
            or row[3] > 5
        ):
            raise ValueError("Invalid Intel HEX length, type or checksum.")
        kind = row[3]
        if kind == 0:
            start = base + int.from_bytes(row[1:3], "big")
            stop = start + row[0]
            if stop > (capacity or 1 << 32):
                raise ValueError("Intel HEX data outside the selected flash region.")
            if row[0]:
                ranges.append((start, stop))
        elif row[1:3] != b"\x00\x00" or row[0] != {1: 0, 2: 2, 3: 4, 4: 2, 5: 4}[kind]:
            raise ValueError("Invalid Intel HEX address record.")
        elif kind in (2, 4):
            base = int.from_bytes(row[4:6], "big") << (4 if kind == 2 else 16)
        end = kind == 1
    if not end or not ranges:
        raise ValueError("Intel HEX is empty or missing its end record.")
    previous = total = 0
    for start, stop in sorted(ranges):
        if start < previous:
            raise ValueError("Overlapping Intel HEX addresses.")
        total += stop - start
        previous = stop
    return total


def application_images(files):
    candidates = [
        path
        for path in files
        if path.suffix.lower() in (".hex", ".bin", ".elf")
        and path.stem.lower()
        not in {"partitions", "bootloader", "boot_app0", "otadata", "metadata"}
    ]
    if any(p.stem == "firmware" for p in candidates):
        candidates = [p for p in candidates if p.stem == "firmware"]
    return candidates


def image_hashes(files: list[Path], capacity: int = 0) -> dict[Path, str]:
    if len({p.stem for p in application_images(files)}) != 1:
        raise ValueError(
            "No unambiguous firmware image found. Build the selected environment first."
        )
    result = {}
    # Partition tables and other companion images can be uploaded alongside the application.
    for path in files:
        suffix = path.suffix.lower()
        if suffix not in (".hex", ".bin", ".elf"):
            continue
        size = path.stat().st_size
        if not size:
            raise ValueError(f"Empty firmware image · {path.name}")
        if suffix == ".hex":
            if size > 32 * 1024 * 1024:
                raise ValueError("HEX image exceeds the 32 MiB inspection limit.")
            data = path.read_bytes()
            validate_hex(data, capacity)
            result[path] = hashlib.sha256(data).hexdigest()
            continue
        if suffix == ".bin" and capacity and size > capacity:
            raise ValueError("Firmware is larger than flash.")
        if suffix == ".elf":
            memory(path)
        result[path] = digest(path)
    return result
