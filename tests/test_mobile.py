"""Offline firmware exchange between desktop and Android."""

import asyncio
import hashlib
import json

import pytest
from textual.widgets import Input

from firmware_workbench.app import Workbench
from firmware_workbench.artifacts import build_identity, validate_hex
from firmware_workbench.commands import Settings

HEX = b":0400020001020304F0\n:00000001FF\n"


def test_portable_hex_and_serial():
    from firmware_workbench import artifacts

    assert validate_hex(HEX) == 4
    assert validate_hex.__module__ == "fwbench_core.images"
    from fwbench_core.images import parse_hex
    from fwbench_core.serial import encode

    assert parse_hex(HEX) == [(2, b"\x01\x02\x03\x04")]
    assert artifacts.validate_hex(HEX, 6) == 4
    with pytest.raises(ValueError, match="outside"):
        parse_hex(HEX, 5)
    assert encode("hex", "01 ff") == b"\x01\xff"
    assert encode("line", "ñ") == "ñ\n".encode()
    assert encode("text", "abc") == b"abc"
    for value in ("", "ff f", "ff" * 4097):
        with pytest.raises(ValueError):
            encode("hex", value)


@pytest.fixture
def output(tmp_path):
    (tmp_path / "platformio.ini").write_text(
        "[env:dev]\nplatform=atmelmegaavr\nboard=ATtiny3217\nupload_protocol=jtag2updi\n"
    )
    image = tmp_path / ".pio/build/dev/firmware.hex"
    image.parent.mkdir(parents=True)
    image.write_bytes(HEX)
    return image


def test_f9_exports_recorded_firmware(output):
    root = output.parents[3]
    destination = root / "trial.fwpack"
    app = Workbench(root / "prefs.json", project=root)
    settings = Settings(project=str(root), environment="dev")
    values = (("LEVEL", "9"),)
    app.builds.save(settings, build_identity([output], values), values)

    async def scenario():
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.press("f9")
            assert app.screen.query("Button#export-mobile")
            assert await pilot.click("#export-mobile")
            app.screen.query_one("#package-path", Input).value = str(destination)
            assert await pilot.click("#save-package")
            await pilot.pause()
            assert destination.exists()
            assert not app.screen.query("#save-package")

    asyncio.run(scenario())
    from fwbench_core.images import load_image

    image = load_image(destination.name, destination.read_bytes())
    assert image.raw == HEX
    assert image.sha256 == hashlib.sha256(HEX).hexdigest()
    assert image.metadata["parameters"] == {"LEVEL": "9"}
    assert image.metadata["mcu"] == "attiny3217"
    assert image.metadata["environment"] == "dev"
    assert image.metadata["built"]
    assert str(root) not in destination.read_text()
    assert destination.stat().st_mode & 0o077 == 0


def test_mobile_input_validation(output):
    from fwbench_core.images import load_image, pack

    info = dict(
        project="Station",
        environment="dev",
        board="demo",
        mcu="attiny3217",
        protocol="jtag2updi",
        built="",
        parameters={},
    )
    blob = pack(HEX, info)
    assert load_image("external.HEX", HEX).metadata == {}
    assert load_image("package.fwpack", blob).metadata == info
    for changes in ({"sha256": "0" * 64}, {"version": 2}, {"data": "!!"}, {"metadata": {}}):
        with pytest.raises(ValueError):
            load_image("test.fwpack", json.dumps(json.loads(blob) | changes).encode())
    for name, data in (
        ("bad.bin", HEX),
        ("empty.hex", b""),
        ("bad.fwpack", b"[]"),
        ("big.hex", b" " * 4194305),
        ("bad.hex", HEX.replace(b"F0", b"00")),
    ):
        with pytest.raises(ValueError):
            load_image(name, data)
    for fields in (
        {"project": str(output)},
        {"parameters": {"API_TOKEN": "private"}},
        {"parameters": {"FOLDER": "/home/user"}},
        {"mcu": ""},
    ):
        with pytest.raises(ValueError):
            pack(HEX, info | fields)


def test_export_rechecks_review_and_never_overwrites(output):
    from firmware_workbench.mobile import prepare_export, save_export

    root = output.parents[3]
    settings = Settings(project=str(root), environment="dev")
    app = Workbench(root / "prefs.json", project=root)
    reviewed = prepare_export(settings, app.builds, output)
    assert json.loads(reviewed)["metadata"]["parameters"] == {}
    destination = root / "test.fwpack"
    destination.write_bytes(b"keep")
    with pytest.raises(FileExistsError):
        save_export(destination, reviewed, settings, app.builds, output)
    assert destination.read_bytes() == b"keep"
    destination = root / "new.fwpack"
    output.write_bytes(HEX.replace(b"01020304F0", b"01020305EF"))
    with pytest.raises(ValueError, match="changed"):
        save_export(destination, reviewed, settings, app.builds, output)
    output.unlink()
    output.symlink_to(root / "test.fwpack")
    with pytest.raises(ValueError):
        prepare_export(settings, app.builds, output)
    assert not destination.exists()


def test_android_review_shows_real_ranges_and_protocol():
    from fwbench_core import images
    from fwbench_core.programming import PARTS

    image = images.load_image("demo.hex", HEX)
    assert hasattr(image, "review")
    info = json.loads(image.review())
    assert info["ranges"] == ["0x0002–0x0005"]
    assert info["size"] == 4 and info["sha256"] == image.sha256
    assert PARTS["attiny3217"].page != PARTS["attiny1616"].page


def test_package_integrity_covers_the_intended_target():
    from fwbench_core.images import load_image, pack

    meta = dict(
        project="demo",
        environment="dev",
        board="board",
        built="",
        parameters={},
        mcu="attiny3217",
        protocol="jtag2updi",
    )
    exported = json.loads(pack(HEX, meta))
    exported["metadata"]["mcu"] = "attiny1616"
    with pytest.raises(ValueError, match="checksum"):
        load_image("altered.fwpack", json.dumps(exported).encode())


def test_export_rejects_non_application_hex(output):
    from firmware_workbench.mobile import prepare_export

    root = output.parents[3]
    settings = Settings(project=str(root), environment="dev")
    bootloader = output.with_name("bootloader.hex")
    bootloader.write_bytes(HEX)
    with pytest.raises(ValueError, match="application"):
        prepare_export(settings, Workbench(root / "prefs.json", project=root).builds, bootloader)
