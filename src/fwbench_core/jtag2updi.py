"""JTAGICE mkII serial commands supported by the jtag2updi bridge (AVR067)."""

import struct
from contextlib import contextmanager, suppress

HEADER = struct.Struct("<BHIB")
OK, MEMORY, SIGN_ON = 0x80, 0x82, 0x86
FLASH, SIGNATURE = 0xC0, 0xB4
ERASE_APP_PAGE = 4


def crc16(data):
    value = 0xFFFF
    for byte in data:
        value ^= byte
        for _ in range(8):
            value = (value >> 1) ^ (0x8408 if value & 1 else 0)
    return value.to_bytes(2, "little")


class Jtag2Updi:
    """A session owns one 19200 8N1 serial port with bounded reads and writes."""

    def __init__(self, port, part):
        self.port = port
        self.part = part
        self.sequence = 0

    def read_exact(self, count):
        data = bytearray()
        while len(data) < count:
            chunk = bytes(self.port.read(count - len(data)))
            if not chunk:
                raise TimeoutError("No complete jtag2updi reply. Check the channel and wiring.")
            data.extend(chunk)
        return bytes(data)

    def request(self, body, expected=OK, count=0):
        sequence = self.sequence
        self.sequence += 1
        frame = HEADER.pack(0x1B, sequence, len(body), 0x0E) + body
        self.port.write(frame + crc16(frame))
        header = self.read_exact(HEADER.size)
        start, seq, size, token = HEADER.unpack(header)
        if (start, seq, token) != (0x1B, sequence, 0x0E) or not 1 <= size <= 700:
            raise ValueError("Invalid programmer frame. Reconnect the programmer.")
        reply = self.read_exact(size)
        if self.read_exact(2) != crc16(header + reply):
            raise ValueError("Programmer CRC error. Check the USB connection.")
        if reply[0] != expected:
            raise ValueError(
                f"Programmer rejected command (0x{reply[0]:02x}). Check target power and UPDI."
            )
        if len(reply) != count + 1:
            raise ValueError("Incomplete programmer response.")
        return reply[1:]

    @contextmanager
    def session(self):
        identity = self.request(b"\x01", SIGN_ON, 28)
        if not identity.endswith(b"JTAGICE mkII\0"):
            raise ValueError("Expected a JTAGICE mkII compatible programmer.")
        try:
            self.request(b"\x02\x03\x06")  # Select XMEGA PDI emulation.
            self.request(b"\x0f")  # Synchronize before changing the serial rate.
            self.request(b"\x02\x05\x07")
            self.port.setBaud(115200)
            # jtag2updi reads flash and EEPROM page sizes at these descriptor offsets.
            descriptor = bytearray(299)
            descriptor[0] = 0x0C
            struct.pack_into("<HB", descriptor, 244, self.part.page, self.part.eeprom_page)
            self.request(descriptor)
            self.request(b"\x0b\x01")
            self.request(b"\x14")
            yield
            self.request(b"\x15")
            self.request(b"\x08")
        except Exception:
            # Sign-off also releases a connected target. Preserve the original error.
            with suppress(Exception):
                self.request(b"\0")
            raise
        self.request(b"\0")

    def read(self, kind, address, length):
        return self.request(struct.pack("<BBII", 5, kind, length, address), MEMORY, length)

    def identify(self):
        return self.read(SIGNATURE, self.part.signature_base, 3).hex()

    def page_address(self, offset):
        if offset % self.part.page or not 0 <= offset <= self.part.flash - self.part.page:
            raise ValueError("Invalid flash page.")
        return self.part.flash_base + offset

    def read_page(self, offset):
        return self.read(FLASH, self.page_address(offset), self.part.page)

    def write_page(self, offset, data):
        address = self.page_address(offset)
        if len(data) != self.part.page:
            raise ValueError("Expected a complete flash page.")
        self.request(struct.pack("<BBI", 0x34, ERASE_APP_PAGE, address))
        self.request(struct.pack("<BBII", 4, FLASH, len(data), address) + data)
