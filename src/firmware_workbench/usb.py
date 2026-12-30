"""Targeted Linux USB recovery. Never write to sysfs or change access permissions."""

import os
import re
import stat
import sys
from dataclasses import dataclass
from pathlib import Path

TTY = Path("/sys/class/tty")
USB = Path("/dev/bus/usb")


@dataclass(frozen=True)
class UsbDevice:
    node: Path
    location: Path
    vid_pid: str
    serial: str
    device_number: int
    inode: int


def inspect_usb(port: str) -> UsbDevice:
    if sys.platform != "linux" or os.uname().machine not in {"x86_64", "aarch64", "i686", "armv7l"}:
        raise ValueError("Individual USB reset is unavailable on this system.")
    if os.geteuid() == 0 or os.getuid() != os.geteuid():
        raise ValueError("Run Firmware Workbench as a regular user.")
    tty = Path(port).resolve(strict=True)
    if not re.fullmatch(r"tty(?:USB|ACM)\d+", tty.name):
        raise ValueError("Select a local USB serial adapter.")
    serial = TTY / tty.name
    tty_number = os.makedev(*map(int, (serial / "dev").read_text().split(":")))
    if not matches_node(tty.lstat(), tty_number):
        raise ValueError("Serial device node does not match the selected adapter.")
    device = (serial / "device").resolve(strict=True)
    interface = next(
        (part for part in (device, *device.parents) if (part / "bInterfaceClass").is_file()), None
    )
    if interface is None:
        raise ValueError("Cannot identify the USB interface.")
    root = interface.parent

    def read(key):
        return (root / key).read_text().strip()

    interfaces = list(root.glob(root.name + ":*"))
    classes = sorted((item / "bInterfaceClass").read_text().strip().lower() for item in interfaces)
    drivers = {(item / "driver").resolve(strict=True).name for item in interfaces}
    # A CDC ACM function has one control and one data interface.
    single = classes == ["ff"] and drivers <= {
        "ftdi_sio",
        "cp210x",
        "ch341",
        "pl2303",
        "usbserial_generic",
    }
    acm = classes == ["02", "0a"] and drivers == {"cdc_acm"}
    if (
        not (single or acm)
        or int(read("bNumInterfaces")) != len(interfaces)
        or interface not in interfaces
        or read("bDeviceClass").lower() not in {"00", "02", "ef", "ff"}
    ):
        raise ValueError("Reset requires a dedicated serial adapter without unrelated interfaces.")
    node = USB / f"{int(read('busnum')):03d}" / f"{int(read('devnum')):03d}"
    major, minor = map(int, read("dev").split(":"))
    info = node.lstat()
    if not matches_node(info, os.makedev(major, minor)) or major != 189:
        raise ValueError("USB device node does not match the selected adapter.")
    if not os.access(node, os.W_OK):
        raise PermissionError("USB reset access unavailable. Reconnect the cable manually.")
    return UsbDevice(
        node,
        root,
        read("idVendor") + ":" + read("idProduct"),
        read("serial") if (root / "serial").is_file() else "",
        info.st_rdev,
        info.st_ino,
    )


def matches_node(info, number):
    return stat.S_ISCHR(info.st_mode) and info.st_rdev == number


def reset_usb(port: str, reviewed: UsbDevice):
    import fcntl

    if inspect_usb(port) != reviewed:
        raise ValueError("USB device changed. Scan again.")
    fd = os.open(reviewed.node, os.O_WRONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        info = os.fstat(fd)
        if (
            not matches_node(info, reviewed.device_number)
            or info.st_ino != reviewed.inode
            or inspect_usb(port) != reviewed
        ):
            raise ValueError("USB device changed. Scan again.")
        fcntl.ioctl(fd, 0x5514)  # USBDEVFS_RESET = _IO('U', 20) on supported Linux architectures.
    finally:
        os.close(fd)
