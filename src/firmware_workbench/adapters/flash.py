"""Explicit application flash ranges for esptool and ST-Link."""

import re
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

from .base import Adapter, TargetError, image_command, invoke


class FlashRegion(Adapter):
    start = 0
    limit = 0

    def __init__(self, target, port):
        super().__init__(target, port)
        self.address = target.address
        self.sizes["flash"] = target.length

    def reason(self, operation):
        if issue := super().reason("identify"):
            return issue
        if operation == "identify":
            return ""
        if operation not in ("verify", "backup-flash", "restore-flash"):
            return "This adapter operates on application flash only."
        length = self.sizes["flash"]
        if (
            not (self.start <= self.address < self.address + length <= self.limit)
            or self.address % 4096
            or length % 4096
        ):
            return "Set custom_fwbench_address and custom_fwbench_length to a 4 KiB aligned application region."
        if self.target.flash and length > self.target.flash:
            return "Selected region exceeds the board's application capacity."
        return ""

    def transfer(self, write: bool) -> list[str]:
        raise NotImplementedError

    def read(self, memory):
        with TemporaryDirectory() as folder:
            invoke(self.transfer(False), Path(folder))
            data = (Path(folder) / "image.bin").read_bytes()
        if len(data) != self.sizes["flash"]:
            raise ValueError("Incomplete flash read.")
        return data

    def write(self, memory, data):
        if memory != "flash" or len(data) != self.sizes["flash"]:
            raise ValueError("Incompatible firmware region.")
        image_command(self.transfer(True), data, "image.bin")
        if self.read(memory) != data:
            raise ValueError("Flash readback differs. Keep the automatic backup.")


class Esp(FlashRegion):
    executable = "esptool"
    serial = True
    start = 0x10000
    limit = 0x1000000

    def identify(self):
        answer = invoke([self.tool, "--chip", "auto", "--port", self.port, "read-mac"]).decode(
            errors="replace"
        )
        chip = re.search(r"Chip (?:type:|is)\s*([\w-]+)", answer, re.I)
        mac = re.search(r"MAC:\s*((?:[\da-f]{2}:){5}[\da-f]{2})", answer, re.I)
        model = chip[1].lower().replace("-", "").split("_")[0] if chip else ""
        if re.fullmatch(r"esp32(?:[ds]0wd(?:q6|r2)?(?:v3)?|u4wdh|pico(?:d4|v3|v302))", model):
            model = "esp32"
        if chip and model != self.target.mcu.lower().replace("-", ""):
            raise TargetError("Unexpected ESP chip. Check board_build.mcu and the port.")
        if not chip or not mac:
            raise ValueError("Missing ESP chip ID or MAC. Check the port.")
        return mac[1].lower()

    def transfer(self, write):
        args = [self.tool, "--chip", self.target.mcu.lower(), "--port", self.port]
        if write:
            return [*args, "write-flash", hex(self.address), "image.bin"]
        return [*args, "read-flash", hex(self.address), hex(self.sizes["flash"]), "image.bin"]


class StLink(FlashRegion):
    executable = "st-info"
    start = 0x08000000
    limit = 0x08400000

    def whole_sectors(self):
        """Only permit known MCU, product ID and flash density combinations."""
        mcu = self.target.mcu.lower()
        start = self.address - self.start
        end = start + self.sizes["flash"]
        if self.target.chip_id == 0x410 and re.fullmatch(r"stm32f103[crvt][8b]\w*", mcu):
            # Medium density F103 uses 1 KiB pages. The region also requires 4 KiB alignment.
            capacity = 64 if mcu[10] == "8" else 128
            return 0 <= start < end <= capacity * 1024 and not (start % 1024 or end % 1024)
        if self.target.chip_id == 0x413 and re.fullmatch(r"stm32f407[vzi][eg]\w*", mcu):
            capacity = 512 if mcu[10] == "e" else 1024
            # RM0090, single-bank F407. Four 16 KiB sectors, one 64 KiB, then 128 KiB.
            boundaries = {0, 16, 32, 48, 64, *range(128, capacity + 1, 128)}
            return start < end and all(n in {k * 1024 for k in boundaries} for n in (start, end))
        return False

    def reason(self, operation):
        if problem := self.target.chip_problem:
            return problem
        if issue := super().reason(operation):
            return issue
        if operation != "identify":
            if not self.target.chip_id:
                return "Set custom_fwbench_chip_id to the expected STM32 device ID first."
            if not shutil.which("st-flash"):
                return "Install st-flash to transfer images."
            if operation == "restore-flash" and not self.whole_sectors():
                return "Restore requires a known STM32 layout and complete erase sectors."
        return ""

    def identify(self):
        answer = invoke([self.tool, "--probe"]).decode(errors="replace")
        ids = re.findall(r"chipid:\s*(0x[\da-f]+)", answer, re.I)
        serials = re.findall(r"serial:\s*([\da-f]+)", answer, re.I)
        if len(ids) > 1 or len(serials) > 1:
            raise TargetError("Connect exactly one ST-Link with a readable target.")
        if not ids or not serials or not int(ids[0], 16):
            raise ValueError("No readable ST-Link target. Check the connection.")
        chip = int(ids[0], 16)
        if self.target.chip_id and chip != self.target.chip_id:
            raise TargetError("STM32 device ID mismatch.")
        self.probe = serials[0]
        return f"{chip:#x} · probe {self.probe}"

    def transfer(self, write):
        args = [shutil.which("st-flash"), "--serial", self.probe]
        if write:
            return [*args, "write", "image.bin", hex(self.address)]
        return [*args, "read", "image.bin", hex(self.address), hex(self.sizes["flash"])]
