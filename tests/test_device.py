import asyncio
import shutil

import pytest
from textual.widgets import Button, Select, Static

from firmware_workbench.app import Workbench
from firmware_workbench.commands import Settings
from firmware_workbench.profiles import Profiles


@pytest.fixture
def board(tmp_path):
    (tmp_path / "platformio.ini").write_text(
        "[env:test]\nplatform=atmelavr\nboard=uno\nboard_build.mcu=atmega328p\nupload_protocol=dryrun\n"
    )
    return Settings(driver="pio", project=str(tmp_path), environment="test")


def test_device_menu_no_silent_access(board, tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", "")

    async def scenario():
        app = Workbench(tmp_path / "prefs.json", project=tmp_path)
        async with app.run_test(size=(100, 32)) as pilot:
            await pilot.press("f8")
            assert len(app.screen.query("#operation")) == 1
            assert "avrdude" in str(app.screen.query_one("#capability", Static).content).lower()
            assert app.screen.query_one("#device-run", Button).disabled
            await pilot.press("escape", "down", "down", "down", "down", "down", "down", "f5")
            assert app.command == "upload"
            assert not app.job and not app.has_output
            assert "image" in str(app.query_one("#status", Static).content).lower()
            assert not (tmp_path / "history.jsonl").exists()
            assert not (tmp_path / "prefs.json.history.jsonl").exists()

    asyncio.run(scenario())


def test_simulated_avr_transaction_in_tui(board, tmp_path):
    if not shutil.which("avrdude"):
        pytest.skip("Requires AVRDUDE 8 with the dryrun simulator")
    profile = tmp_path / "prefs.json"
    Profiles.initial().save(profile, "Demo", board)

    async def scenario():
        app = Workbench(profile)
        async with app.run_test(size=(112, 35)) as pilot:
            await pilot.press("f8")
            assert len(app.screen.query("#operation")) == 1
            app.screen.query_one("#operation", Select).value = "read-fuses"
            await pilot.pause()
            await pilot.click("#device-run")
            await pilot.click("#confirm")
            await app.workers.wait_for_complete()
            await pilot.pause()
            assert "hfuse" in str(app.screen.query_one("#device-result", Static).content)
            await pilot.press("escape")

    asyncio.run(scenario())
    history = (tmp_path / "prefs.json.history.jsonl").read_text()
    assert "read-fuses" in history
    assert '"simulated": true' in history


def test_avrdude_simulator_memory_and_fuse_guards(board, tmp_path):
    if not shutil.which("avrdude"):
        pytest.skip("Requires AVRDUDE 8 with the dryrun simulator")
    assert hasattr(Workbench, "action_device")
    from firmware_workbench.devices import Device, Request

    session = Device(board, tmp_path / "backups")
    assert "1e950f" in session.prepare(Request("identify")).lower()
    assert "0000" in session.prepare(Request("read-eeprom"))
    assert "hfuse" in session.prepare(Request("read-fuses"))
    for key, size in (("flash", 32768), ("eeprom", 1024)):
        path = tmp_path / (key + ".fwb")
        session.prepare(Request("backup-" + key, str(path)))
        with pytest.raises(FileExistsError):
            session.prepare(Request("backup-" + key, str(path)))
        change = session.prepare(Request("restore-" + key, str(path)))
        assert len(change.payload) == size
        assert "verified" in session.commit(change).lower()
        path.write_text(path.read_text().replace("atmega328p", "attiny3217"))
        with pytest.raises(ValueError):
            session.prepare(Request("restore-" + key, str(path)))
    change = session.prepare(Request("edit-eeprom", address="0x04", value="00 FF 01"))
    assert change.payload[4:7] == b"\x00\xff\x01"
    assert "verified" in session.commit(change).lower()
    with pytest.raises(ValueError, match="range"):
        session.prepare(Request("edit-eeprom", address="1023", value="01 02"))
    with pytest.raises(ValueError, match="fuse"):
        session.prepare(Request("write-fuse", address="fuse42", value="FE"))
    with pytest.raises(ValueError, match="reserved"):
        session.prepare(Request("write-fuse", address="efuse", value="00"))
    change = session.prepare(Request("write-fuse", address="efuse", value="FE"))
    assert "verified" in session.commit(change).lower()
    assert list((tmp_path / "backups").glob("*.fwb"))
    (tmp_path / "app.bin").write_bytes(b"\xff" * 32)
    assert "verified" in session.prepare(Request("verify", str(tmp_path / "app.bin"))).lower()
    (tmp_path / "app.bin").write_bytes(b"\x01" * 32)
    with pytest.raises(ValueError):
        session.prepare(Request("verify", str(tmp_path / "app.bin")))


@pytest.mark.parametrize(
    ("platform", "chip", "protocol", "executable", "reply", "identifier"),
    [
        (
            "espressif32",
            "esp32",
            "esptool",
            "esptool",
            "Chip type: ESP32 (revision v1.0)\nMAC: aa:bb:cc:dd:ee:ff\n",
            "aa:bb:cc:dd:ee:ff",
        ),
        (
            "ststm32",
            "stm32f103c8t6",
            "stlink",
            "st-info",
            "Found 1 stlink programmers\n  serial: 11223344\n  chipid: 0x0410\n",
            "0x410",
        ),
        (
            "atmelmegaavr",
            "attiny3217",
            "pymcuprog",
            "pymcuprog",
            "Ping response: 1E9522\n",
            "1e9522",
        ),
    ],
)
def test_additional_programmer_adapters(
    board, tmp_path, monkeypatch, platform, chip, protocol, executable, reply, identifier
):
    import subprocess

    from firmware_workbench.devices import Device, Request

    source = tmp_path / "platformio.ini"
    source.write_text(
        f"[env:test]\nplatform={platform}\nboard=example\nboard_build.mcu={chip}\nupload_protocol={protocol}\nupload_port=COM5\n"
    )
    monkeypatch.setattr(shutil, "which", lambda cmd: cmd)
    calls = []
    data = b"\xaa" * 4096

    def fake(argv, **kwargs):
        calls.append(argv)
        if "read" in argv or "read-flash" in argv:
            (kwargs["cwd"] / "image.bin").write_bytes(data)
        if "write" in argv or "write-flash" in argv:
            assert (kwargs["cwd"] / "image.bin").read_bytes() == data
        return subprocess.CompletedProcess(argv, 0, reply.encode(), b"")

    monkeypatch.setattr(subprocess, "run", fake)
    dev = Device(board, tmp_path / "copies")
    assert dev.adapter.executable == executable
    assert identifier in dev.prepare(Request("identify"))
    assert dev.adapter.reason("read-eeprom")
    assert dev.adapter.reason("backup-flash")
    if protocol != "pymcuprog":
        address = "0x08000000" if protocol == "stlink" else "0x10000"
        source.write_text(
            source.read_text()
            + f"custom_fwbench_address={address}\ncustom_fwbench_length=4096\ncustom_fwbench_chip_id=0x410\n"
        )
        dev = Device(board, tmp_path / "copies")
        path = tmp_path / "copy.fwb"
        dev.prepare(Request("backup-flash", str(path)))
        change = dev.prepare(Request("restore-flash", str(path)))
        assert change.payload == data
        assert "verified" in dev.commit(change)
        assert any("write" in argv or "write-flash" in argv for argv in calls)
        assert all("--force" not in argv for argv in calls)


def test_preflight_rejects_changed_image_and_failed_identity(board, tmp_path, monkeypatch):
    from firmware_workbench.adapters.avr import Avr
    from firmware_workbench.preflight import Upload

    folder = tmp_path / ".pio/build/test"
    folder.mkdir(parents=True)
    image = folder / "firmware.hex"
    image.write_text(":01000000FF00\n:00000001FF\n")
    monkeypatch.setattr(shutil, "which", lambda value: value)
    preflight = Upload.inspect(board, "upload")
    image.write_text(":01000000FE01\n:00000001FF\n")
    with pytest.raises(ValueError, match="changed"):
        preflight.verify()

    def reject(self):
        raise ValueError("Signature mismatch")

    monkeypatch.setattr(Avr, "identify", reject)
    with pytest.raises(ValueError, match="Signature mismatch"):
        Upload.inspect(board, "upload").verify()


def test_review_write_cannot_be_bypassed(board, tmp_path):
    if not shutil.which("avrdude"):
        pytest.skip("AVRDUDE simulator unavailable")
    from textual.widgets import Input

    async def scenario():
        app = Workbench(tmp_path / "settings.json", project=tmp_path)
        async with app.run_test(size=(108, 35)) as pilot:
            await pilot.press("f8")
            panel = app.screen
            panel.query_one("#operation", Select).value = "edit-eeprom"
            await pilot.pause()
            panel.query_one("#dev-address", Input).value = "2"
            panel.query_one("#dev-value", Input).value = "55 AA"
            for commit in (False, True):
                await pilot.click("#device-run")
                await pilot.click("#confirm")
                async with asyncio.timeout(8):
                    while not (app.screen.query("#authorize") and app.screen.query("#confirm")):
                        await pilot.pause(0.05)
                assert app.screen.query_one("#confirm", Button).disabled
                assert not (tmp_path / "backups").exists()
                if commit:
                    app.screen.query_one("#authorize", Input).value = "atmega328p"
                    await pilot.pause()
                    await pilot.click("#confirm")
                else:
                    await pilot.press("escape")
                await app.workers.wait_for_complete()
                await pilot.pause()
                assert app.screen is panel
                assert (tmp_path / "backups").exists() == commit
            assert "verified" in str(panel.query_one("#device-result", Static).content)

    asyncio.run(scenario())


def test_firmware_must_match_reviewed_environment(board, tmp_path):
    if not shutil.which("avrdude"):
        pytest.skip("AVRDUDE simulator unavailable")
    from firmware_workbench.devices import Device, Request

    session = Device(board, tmp_path / "backups")
    change = session.prepare(Request("edit-eeprom", address="3", value="55"))
    (tmp_path / "platformio.ini").write_text(
        "[env:test]\nplatform=atmelavr\nboard_build.mcu=attiny85\nupload_protocol=dryrun\n"
    )
    with pytest.raises(ValueError, match="changed"):
        session.commit(change)
    assert not (tmp_path / "backups").exists()


def test_upload_rejects_non_firmware_and_corrupted_hex(board, tmp_path, monkeypatch):
    from firmware_workbench.preflight import Upload

    monkeypatch.setattr(shutil, "which", lambda name: name)
    folder = tmp_path / ".pio/build/test"
    folder.mkdir(parents=True)
    (folder / "partitions.bin").write_bytes(b"partition data")
    with pytest.raises(ValueError, match="image"):
        Upload.inspect(board, "upload")
    (folder / "firmware.hex").write_text(":01000000FF42\n:00000001FF\n")
    with pytest.raises(ValueError, match="HEX"):
        Upload.inspect(board, "upload")


def test_dry_run_never_probes_or_creates_backups(board, tmp_path, monkeypatch):
    from dataclasses import replace

    from firmware_workbench.devices import Device, Request

    monkeypatch.setattr(shutil, "which", lambda name: name)
    device = Device(replace(board, dry_run=True), tmp_path / "copies")
    monkeypatch.setattr(device.adapter, "identify", lambda: pytest.fail("unexpected device access"))
    result = device.prepare(Request("backup-flash", str(tmp_path / "test.fwb")))
    assert "Dry run" in result
    assert not (tmp_path / "test.fwb").exists() and not (tmp_path / "copies").exists()


def test_part_specific_fuse_names(board, tmp_path):
    if not shutil.which("avrdude"):
        pytest.skip("AVRDUDE simulator unavailable")
    from firmware_workbench.devices import Device, Request

    (tmp_path / "platformio.ini").write_text(
        "[env:test]\nplatform=atmelmegaavr\nboard=ATtiny3217\nupload_protocol=dryrun\n"
    )
    dev = Device(board, tmp_path / "copies")
    assert "1e9522" in dev.prepare(Request("identify"))
    fuses = dev.prepare(Request("read-fuses"))
    assert "fuse5" in fuses and "hfuse" not in fuses
    with pytest.raises(ValueError, match="fuse"):
        dev.prepare(Request("write-fuse", address="hfuse", value="01"))


def test_device_panel_rechecks_configuration_before_contact(board, tmp_path, monkeypatch):
    from firmware_workbench.devices import Device, Request

    monkeypatch.delenv("PLATFORMIO_UPLOAD_PORT", raising=False)
    monkeypatch.setattr(shutil, "which", lambda tool: tool)
    dev = Device(board, tmp_path / "copies")
    calls = []
    monkeypatch.setattr(dev.adapter, "identify", lambda: calls.append("identify") or "1e950f")
    monkeypatch.setenv("PLATFORMIO_UPLOAD_PORT", "COM8")
    with pytest.raises(ValueError, match="changed"):
        dev.prepare(Request("identify"))
    assert not calls


def test_configuration_change_during_final_read_cancels_write(board, tmp_path, monkeypatch):
    from firmware_workbench.devices import Device, Request

    monkeypatch.delenv("PLATFORMIO_UPLOAD_PORT", raising=False)
    dev = Device(board, tmp_path / "copies")
    change = dev.prepare(Request("edit-eeprom", address="1", value="42"))
    writes = []

    def concurrent_edit(memory):
        monkeypatch.setenv("PLATFORMIO_UPLOAD_PORT", "COM8")
        return change.original

    monkeypatch.setattr(dev.adapter, "read", concurrent_edit)
    monkeypatch.setattr(dev.adapter, "write", lambda *args: writes.append(args))
    with pytest.raises(ValueError, match="changed"):
        dev.commit(change)
    assert not writes
