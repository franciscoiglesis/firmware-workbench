"""Explicit application flash ranges for esptool and ST-Link."""

import re
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

from .base import Adapter, image_command, invoke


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
        if (
            not mac
            or not chip
            or chip[1].lower().replace("-", "").split("_")[0]
            != self.target.mcu.lower().replace("-", "")
        ):
            raise ValueError(
                "Unexpected ESP chip or missing MAC. Check board_build.mcu and the port."
            )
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

    def reason(self, operation):
        if issue := super().reason(operation):
            return issue
        if operation != "identify":
            if not self.target.chip_id:
                return "Set custom_fwbench_chip_id to the expected STM32 device ID first."
            if not shutil.which("st-flash"):
                return "Install st-flash to transfer images."
        return ""

    def identify(self):
        answer = invoke([self.tool, "--probe"]).decode(errors="replace")
        ids = re.findall(r"chipid:\s*(0x[\da-f]+)", answer, re.I)
        serials = re.findall(r"serial:\s*([\da-f]+)", answer, re.I)
        if len(ids) != 1 or len(serials) != 1 or not int(ids[0], 16):
            raise ValueError("Connect exactly one ST-Link with a readable target.")
        chip = int(ids[0], 16)
        if self.target.chip_id and chip != self.target.chip_id:
            raise ValueError("STM32 device ID mismatch.")
        self.probe = serials[0]
        return f"{chip:#x} · probe {self.probe}"

    def transfer(self, write):
        args = [shutil.which("st-flash"), "--serial", self.probe]
        if write:
            return [*args, "write", "image.bin", hex(self.address)]
        return [*args, "read", "image.bin", hex(self.address), hex(self.sizes["flash"])]
