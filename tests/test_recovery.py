import os
import sys
from unittest.mock import Mock

import pytest

from firmware_workbench import usb

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="Linux USB device nodes")


@pytest.fixture
def hardware(tmp_path, monkeypatch):
    import fcntl

    ioctl = Mock()
    monkeypatch.setattr(fcntl, "ioctl", ioctl)
    monkeypatch.setattr(usb, "USB", tmp_path / "bus")
    monkeypatch.setattr(usb, "TTY", tmp_path / "tty")
    monkeypatch.setattr(os, "geteuid", lambda: 1000)
    monkeypatch.setattr(os, "getuid", lambda: 1000)
    root = tmp_path / "2-3"
    interface = root / "2-3:1.0"
    (interface / "ttyUSB0").mkdir(parents=True)
    (interface / "bInterfaceClass").write_text("ff")
    (tmp_path / "cp210x").mkdir()
    (interface / "driver").symlink_to(tmp_path / "cp210x")
    port = tmp_path / "ttyUSB0"
    port.touch()
    serial = usb.TTY / "ttyUSB0"
    serial.mkdir(parents=True)
    (serial / "device").symlink_to(interface / "ttyUSB0")
    (serial / "dev").write_text("188:0")
    for name, value in {
        "idVendor": "10c4",
        "idProduct": "ea60",
        "serial": "abc",
        "busnum": "2",
        "devnum": "5",
        "dev": "189:132",
        "bDeviceClass": "00",
        "bNumInterfaces": "1",
    }.items():
        (root / name).write_text(value)
    node = usb.USB / "002/005"
    node.parent.mkdir(parents=True)
    node.touch()
    return str(port), root, node, ioctl


def test_refuse_non_device_node(hardware):
    port, root, node, ioctl = hardware
    with pytest.raises(ValueError, match="node"):
        usb.inspect_usb(port)
    ioctl.assert_not_called()


def test_usb_reset_target_and_permission(hardware, monkeypatch):
    port, root, node, ioctl = hardware
    monkeypatch.setattr(usb, "matches_node", lambda info, num: True)
    reviewed = usb.inspect_usb(port)
    assert reviewed.node == node
    monkeypatch.setattr(os, "access", lambda *a: False)
    with pytest.raises(PermissionError):
        usb.reset_usb(port, reviewed)
    ioctl.assert_not_called()
    monkeypatch.setattr(os, "access", lambda *a: True)
    (root / "serial").write_text("different")
    with pytest.raises(ValueError, match="changed"):
        usb.reset_usb(port, reviewed)
    ioctl.assert_not_called()
    (root / "serial").write_text("abc")
    usb.reset_usb(port, reviewed)
    assert ioctl.call_count == 1 and ioctl.call_args.args[1] == 0x5514


@pytest.mark.parametrize("danger", ["03", "08", "09", "e0", "ff"])
def test_reject_other_interfaces(hardware, monkeypatch, danger):
    port, root, node, ioctl = hardware
    monkeypatch.setattr(usb, "matches_node", lambda info, num: True)
    usb.inspect_usb(port)
    (root / "bNumInterfaces").write_text("2")
    extra = root / "2-3:1.1"
    extra.mkdir()
    (extra / "bInterfaceClass").write_text(danger)
    (extra / "driver").symlink_to(root / "2-3:1.0/driver")
    with pytest.raises(ValueError, match="dedicated"):
        usb.inspect_usb(port)
    ioctl.assert_not_called()


def test_wrong_tty_device_number_blocks_reset(hardware, monkeypatch):
    port, root, node, ioctl = hardware
    monkeypatch.setattr(usb, "matches_node", lambda info, num: num != os.makedev(188, 0))
    with pytest.raises(ValueError, match="node"):
        usb.inspect_usb(port)
    ioctl.assert_not_called()
