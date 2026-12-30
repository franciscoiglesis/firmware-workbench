"""AVRDUDE reads its own part definitions, checks signatures and verifies writes."""

import re

from .base import Adapter, TargetError, image_command, invoke

SERIAL = {
    "arduino",
    "wiring",
    "stk500",
    "stk500v1",
    "stk500v2",
    "jtag2updi",
    "serialupdi",
    "avr109",
    "avrisp",
}
USB = {
    "usbasp",
    "usbtiny",
    "avrispmkii",
    "atmelice_isp",
    "atmelice_updi",
    "jtag3updi",
    "pickit4_updi",
    "pickit5_updi",
    "snap_updi",
}
PROTOCOLS = SERIAL | USB | {"dryrun"}


class Avr(Adapter):
    executable = "avrdude"
    signature = b""

    def reason(self, operation):
        protocol = self.target.protocol.lower()
        self.serial = protocol in SERIAL
        message = super().reason("identify")
        if message:
            return message
        if self.target.custom or protocol not in PROTOCOLS:
            return (
                "Custom upload instructions cannot be translated to standalone AVRDUDE operations."
            )
        if protocol in {"arduino", "wiring", "avr109"} and operation not in {"identify", "verify"}:
            return "This connection supports identification and application verification only."
        if protocol in USB and self.port and not re.fullmatch("usb(:[A-Za-z0-9_-]+)?", self.port):
            return "Use an empty port or a USB programmer selector."
        if self.signature:
            if operation.endswith("-eeprom") and "eeprom" not in self.sizes:
                return "No EEPROM in this AVR part definition."
            if operation in ("write-fuse", "read-fuses") and not self.masks:
                return "No fuse bytes in this AVR part definition."
        return ""

    def describe(self):
        if self.signature:
            return
        part = self.target.mcu.lower()
        info = invoke([self.tool, "-p", part + "/S"]).decode(errors="replace")
        names = re.findall(r'^\s*(?:desc|id)\s*=\s*"([^"]+)"', info, re.M)
        signature = re.findall(r"^\s*signature\s*=\s*((?:0x[\da-fA-F]{2}\s*){3});", info, re.M)
        if len(signature) != 1 or part not in [n.lower() for n in names]:
            raise TargetError("An exact part definition from AVRDUDE 8 or later is required.")
        for name, block in re.findall(r'memory "(\w+)"(.*?)^\s*;', info, re.S | re.M):
            if not re.fullmatch(r"flash|eeprom|[hle]?fuse\d*", name):
                continue
            attrs = dict(re.findall(r"^\s*(size|bitmask)\s*=\s*(\w+);", block, re.M))
            size = int(attrs.get("size", "0"), 0)
            if name in ("flash", "eeprom") and 0 < size <= 16 * 1024 * 1024:
                self.sizes[name] = size
            elif size == 1:
                self.masks[name] = int(attrs.get("bitmask", "0xff"), 0) & 255
                self.sizes[name] = 1
        self.signature = bytes(int(v, 16) for v in signature[0].split())

    def command(self):
        protocol = self.target.protocol.lower()
        args = [self.tool, "-p", self.target.mcu, "-c", protocol, "-q", "-q", "-A"]
        if self.port and protocol != "dryrun":
            args.extend(["-P", self.port])
        if protocol in SERIAL and self.target.speed:
            args.extend(["-b", str(self.target.speed)])
        return args

    def identify(self):
        self.describe()
        data = invoke([*self.command(), "-n", "-U", "signature:r:-:r"])
        if not data:
            raise ValueError("No AVR signature was returned.")
        if data != self.signature:
            raise TargetError(
                f"Signature mismatch · expected {self.signature.hex()}, received {data.hex()}"
            )
        return data.hex()

    def read(self, memory):
        if memory not in self.sizes:
            raise ValueError("Unknown memory or fuse for the selected MCU.")
        data = invoke([*self.command(), "-n", "-U", f"{memory}:r:-:r"], raw_output=True)
        if len(data) != self.sizes[memory]:
            raise ValueError(f"Incomplete {memory} read. Check the device and programmer.")
        return data

    def write(self, memory, data):
        if self.sizes.get(memory) != len(data):
            raise ValueError("Image size does not match device memory.")
        args = [*self.command(), "-U", f"{memory}:w:image.bin:r", "-U", f"{memory}:v:image.bin:r"]
        image_command(args, data, "image.bin")

    def verify(self, data, suffix):
        fmt = {".hex": "i", ".bin": "r"}[suffix]
        args = [*self.command(), "-n", "-U", f"flash:v:image{suffix}:{fmt}"]
        image_command(args, data, "image" + suffix)


class SerialUpdi(Adapter):
    executable = "pymcuprog"
    serial = True

    def identify(self):
        output = invoke(
            [self.tool, "ping", "-t", "uart", "-u", self.port, "-d", self.target.mcu]
        ).decode(errors="replace")
        found = re.search(r"Ping response:\s*([0-9a-fA-F]{6})\b", output)
        if not found:
            raise ValueError("No AVR signature was returned.")
        return found[1].lower()
