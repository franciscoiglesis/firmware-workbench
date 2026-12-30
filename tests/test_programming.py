"""Exercise the real JTAGICE mkII host against an in-memory jtag2updi target."""

import hashlib
import struct

import pytest


def checksum(data):
    crc = 65535
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ (0x8408 if crc & 1 else 0)
    return struct.pack("<H", crc)


class Bridge:
    def __init__(self, signature="1e9522", page=128):
        self.signature = bytes.fromhex(signature)
        self.page = page
        self.memory = bytearray(b"\x5a" * 32768)
        self.commands = []
        self.reply = b""
        self.corrupt = False
        self.fault = ""
        self.pulses = []

    def write(self, packet):
        assert checksum(packet[:-2]) == packet[-2:]
        if not self.commands:
            # First frame observed on AVRDUDE's serial link to a simulated programmer.
            assert packet.hex() == "1b0000010000000e01f397"
        body = packet[8:-2]
        cmd = body[0]
        self.commands.append(cmd)
        assert int.from_bytes(packet[3:7], "little") == len(body)
        response = b"\x80"
        if cmd == 1:
            response = b"\x86\x01" + bytes(14) + b"JTAGICE mkII\x00"
        elif cmd == 12:
            assert len(body) == 299
            assert struct.unpack_from("<HB", body, 244) == (self.page, self.page // 2)
        elif cmd == 5:
            count, addr = struct.unpack_from("<II", body, 2)
            if body[1] == 0xB4:
                assert addr == 0x1100 and count == 3
                response = b"\x82" + self.signature
            else:
                assert body[1] == 0xC0
                assert addr >= 0x8000 and count == self.page
                offset = addr - 0x8000
                response = b"\x82" + self.memory[offset : offset + count]
        elif cmd == 0x34:
            assert body[1] == 4
            offset = int.from_bytes(body[2:], "little") - 0x8000
            assert offset % self.page == 0 and 0 <= offset < len(self.memory)
            self.memory[offset : offset + self.page] = b"\xff" * self.page
        elif cmd == 4:
            count, addr = struct.unpack_from("<II", body, 2)
            assert body[1] == 0xC0 and count == self.page == len(body) - 10
            offset = addr - 0x8000
            assert self.memory[offset : offset + count] == b"\xff" * count
            if not self.corrupt:
                self.memory[offset : offset + count] = body[10:]
        else:
            assert cmd in (0, 2, 8, 11, 15, 20, 21)
        if self.fault == "error":
            response = b"\xab"
        data = packet[:3] + struct.pack("<I", len(response)) + b"\x0e" + response
        if self.fault == "sequence":
            data = b"\x1b\xff\xff" + data[3:]
        self.reply = data + checksum(data)
        if self.fault == "crc":
            self.reply = self.reply[:-1] + bytes([self.reply[-1] ^ 1])
        if self.fault == "short":
            self.reply = self.reply[:4]

    def read(self, n):
        # Model packets split across arbitrary USB reads.
        n = min(n, 11)
        result, self.reply = self.reply[:n], self.reply[n:]
        return result

    def setBaud(self, baud):
        self.pulses.append(baud)


def firmware(addr=62):
    def row(start, data):
        content = struct.pack(">BHB", len(data), start, 0) + data
        return b":" + (content + bytes([-sum(content) % 256])).hex().encode() + b"\n"

    return row(addr, b"1234") + row(addr + 7, b"567") + b":00000001FF\n"


def operate(port, mode, *, mcu="attiny3217", raw=None, digest=None, stopped=lambda: False):
    from fwbench_core.images import load_image
    from fwbench_core.programming import perform

    raw = raw or firmware()
    return perform(
        port,
        mode,
        mcu,
        "jtag2updi",
        load_image("one.hex", raw),
        digest or hashlib.sha256(raw).hexdigest(),
        lambda *args: None,
        stopped,
    )


@pytest.mark.parametrize(
    "mcu,signature,page", [("attiny3217", "1e9522", 128), ("attiny1616", "1e9421", 64)]
)
def test_safe_page_programming_and_independent_verify(mcu, signature, page):
    port = Bridge(signature, page)
    before = port.memory[:]
    assert signature in operate(port, "identify", mcu=mcu)
    assert port.commands[-1] == 0 and 4 not in port.commands
    port.commands.clear()
    assert "verified" in operate(port, "upload", mcu=mcu).lower()
    assert port.commands.count(4) == (1 if page == 128 else 2)
    before[62:66] = b"1234"
    before[69:72] = b"567"
    assert port.memory == before
    port.commands.clear()
    assert "verified" in operate(port, "verify", mcu=mcu).lower()
    assert 4 not in port.commands and 0x34 not in port.commands
    port.memory[63] = 1
    port.commands.clear()
    with pytest.raises(ValueError, match="Verification"):
        operate(port, "verify", mcu=mcu)


@pytest.mark.parametrize("fault", ["crc", "short", "sequence", "error", "signature"])
def test_invalid_response_never_writes(fault):
    port = Bridge("1e9421")
    port.fault = fault
    with pytest.raises((ValueError, TimeoutError)):
        operate(port, "upload")
    assert 4 not in port.commands and 0x34 not in port.commands


@pytest.mark.parametrize(
    "args",
    [{"digest": "other"}, {"mcu": "unknown"}, {"raw": firmware(32766)}, {"stopped": lambda: True}],
)
def test_bad_review_never_opens_programmer(args):
    port = Bridge()
    with pytest.raises((ValueError, InterruptedError)):
        operate(port, "upload", **args)
    assert not port.commands


def test_write_verifies_and_stop_completes_the_current_page():
    port = Bridge()
    port.corrupt = True
    with pytest.raises(ValueError, match="Verification"):
        operate(port, "upload")
    assert port.commands.count(4) == 1
    port = Bridge("1e9421", 64)
    with pytest.raises(InterruptedError):
        operate(port, "upload", mcu="attiny1616", stopped=lambda: 0x34 in port.commands)
    assert port.commands.count(4) == 1 and port.commands[-1] == 0


def test_packaged_target_is_binding():
    from fwbench_core.images import load_image, pack
    from fwbench_core.programming import perform

    meta = dict(
        project="demo",
        environment="dev",
        board="demo",
        built="",
        parameters={},
        mcu="attiny1616",
        protocol="jtag2updi",
    )
    image = load_image("file.fwpack", pack(firmware(), meta))
    port = Bridge()
    with pytest.raises(ValueError, match="package"):
        perform(
            port, "upload", "attiny3217", "jtag2updi", image, image.sha256, print, lambda: False
        )
    assert not port.commands
