"""Review and program flash through a supported adapter."""

from dataclasses import dataclass

from .images import parse_hex
from .jtag2updi import Jtag2Updi


@dataclass(frozen=True)
class Part:
    signature: str
    flash: int
    page: int
    eeprom_page: int
    flash_base: int = 0x8000
    signature_base: int = 0x1100


PARTS = {
    "attiny3217": Part("1e9522", 32768, 128, 64),
    "attiny1616": Part("1e9421", 16384, 64, 32),
}


PROGRAMMERS = {"jtag2updi": Jtag2Updi}


def pages(image, part):
    """Split records across pages without filling gaps with guessed values."""
    patches = {}
    for address, data in parse_hex(image.raw, part.flash):
        while data:
            offset, index = divmod(address, part.page)
            chunk = data[: part.page - index]
            patches.setdefault(offset * part.page, []).append((index, chunk))
            data = data[len(chunk) :]
            address += len(chunk)
    return patches


def perform(port, action, mcu, protocol, image, reviewed_sha, progress, stopped):
    if action not in ("identify", "verify", "upload"):
        raise ValueError("Unsupported programmer operation.")
    if mcu not in PARTS or protocol not in PROGRAMMERS:
        raise ValueError("Unsupported MCU or programmer.")
    part = PARTS[mcu]
    if (
        image
        and image.metadata
        and (image.metadata["mcu"], image.metadata["protocol"]) != (mcu, protocol)
    ):
        raise ValueError("Target differs from the firmware package.")
    if action != "identify":
        if not image or image.sha256 != reviewed_sha:
            raise ValueError("Firmware changed. Review the image again.")
        patches = pages(image, part)

    def checkpoint():
        if stopped():
            raise InterruptedError("Stopped. Check the device before retrying.")

    device = PROGRAMMERS[protocol](port, part)

    def identify():
        if device.identify() != part.signature:
            raise ValueError(f"Signature mismatch. Expected {mcu} ({part.signature}).")

    checkpoint()
    with device.session():
        identify()
        if action == "identify":
            return f"{mcu} · {part.signature}"
        expected = {}
        total = len(patches)
        for i, (offset, changes) in enumerate(patches.items()):
            checkpoint()
            progress("Programming" if action == "upload" else "Verifying", i, total)
            original = device.read_page(offset)
            page = bytearray(original)
            for start, chunk in changes:
                page[start : start + len(chunk)] = chunk
            if page != original:
                if action == "verify":
                    raise ValueError(f"Verification failed at page {offset:#x}.")
                identify()
                checkpoint()
                # Cancellation is deferred from page erase until readback.
                device.write_page(offset, bytes(page))
                if device.read_page(offset) != page:
                    raise ValueError(f"Verification failed after writing page {offset:#x}.")
            expected[offset] = page
        if action == "upload":
            checkpoint()
            identify()
            for i, (offset, page) in enumerate(expected.items()):
                checkpoint()
                progress("Verifying", i, total)
                if device.read_page(offset) != page:
                    raise ValueError(f"Verification failed at page {offset:#x}.")
        checkpoint()
        progress("Verified", total, total)
    return f"Verified {total} pages · {mcu} · {reviewed_sha[:12]}"


def run_usb(port, action, mcu, protocol, image, digest):
    """Expose an operation to a host which supplies progress and cancellation callbacks."""
    return perform(port, action, mcu, protocol, image, digest, port.progress, port.stopped)
