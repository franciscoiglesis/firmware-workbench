"""Safety boundaries and positive controls for workbench operations."""

import os
from dataclasses import replace
from pathlib import Path

import pytest

from firmware_workbench.commands import Settings
from firmware_workbench.native import NativeProject
from firmware_workbench.preflight import Upload

AVR = "platform=atmelavr\nboard_build.mcu=atmega328p\nupload_protocol=dryrun\n"


@pytest.fixture
def board(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    for key in list(os.environ):
        if key.startswith("PLATFORMIO_"):
            monkeypatch.delenv(key)
    Path("platformio.ini").write_text("[env:lab]\n" + AVR)
    return Settings(project=str(tmp_path), environment="lab")


def test_inherited_defaults_pin_build_and_port(board, monkeypatch):
    Path("platformio.ini").write_text(
        "[env]\ntargets=upload, monitor\n[env:lab]\n"
        + AVR.replace("dryrun", "arduino")
        + "upload_port=COM3\n"
    )
    monkeypatch.setenv("PLATFORMIO_UPLOAD_PORT", "COM7")
    assert board.plan("build").args[-2:] == ("-t", "buildprog")
    assert "--upload-port=COM7" in board.plan("build-upload").args
    assert "--upload-port=COM3" in replace(board, port="COM3").plan("upload").args


def test_inheritance_cycle_is_reported(board):
    Path("platformio.ini").write_text("[base]\nextends=env:lab\n[env:lab]\nextends=base\n" + AVR)
    with pytest.raises(ValueError, match="cycl"):
        board.plan("build")


def test_build_path_interpolation_and_includes(board, monkeypatch):
    Path("platformio.ini").write_text(
        "[platformio]\nextra_configs=${PROJECT_DIR}/board.ini\nbuild_dir=${platformio.workspace_dir}/out\n"
    )
    Path("board.ini").write_text("[platformio]\nextra_configs=platformio.ini\n[env:lab]\n" + AVR)
    monkeypatch.setenv("PLATFORMIO_WORKSPACE_DIR", "cache")
    path = Path.cwd() / "cache/out/lab/firmware.bin"
    path.parent.mkdir(parents=True)
    path.write_bytes(b"a")
    assert NativeProject.read(board.project).files("lab") == [path]


def test_upload_flags_changed_after_review(board):
    ini = Path("platformio.ini")
    ini.write_text(ini.read_text() + "upload_flags=-v\n")
    check = Upload.inspect(board, "build-upload")
    ini.write_text(ini.read_text().replace("-v", "-q"))
    with pytest.raises(ValueError, match="changed"):
        check.verify()


def test_preflight_rejects_out_of_bounds_avr_image(board):
    path = Path(".pio/build/lab/firmware.hex")
    path.parent.mkdir(parents=True)
    path.write_text(":018005000179\n:00000001FF\n")
    with pytest.raises(ValueError, match="outside"):
        Upload.inspect(board, "upload").verify()


def test_hex_extended_segment_crosses_flash(board):
    from firmware_workbench.artifacts import validate_hex

    with pytest.raises(ValueError, match="outside"):
        validate_hex(b":020000020800F4\n:01000000FF00\n:00000001FF\n", 32768)


def test_verification_displays_bytes_compared(board):
    from firmware_workbench.devices import Device, Request

    dev = Device(board, Path("copies"))
    Path("valid.hex").write_text(":01000000FF00\n:00000001FF\n")
    assert "1 byte" in dev.prepare(Request("verify", "valid.hex"))


def test_firmware_dry_run_checks_hex_without_probe(board, monkeypatch):
    from firmware_workbench.devices import Device, Request

    dev = Device(replace(board, dry_run=True), Path("copies"))
    monkeypatch.setattr(
        dev.adapter, "identify", lambda: pytest.fail("unexpected programmer access")
    )
    Path("bad.hex").write_text(":00000001FF\n")
    with pytest.raises(ValueError, match="HEX"):
        dev.prepare(Request("verify", "bad.hex"))


@pytest.mark.parametrize(
    "start,length,accepted",
    [
        (0, 0x4000, True),
        (0x4000, 0x4000, True),
        (0x1000, 0x4000, False),
        (0x10000, 0x10000, True),
        (0x10000, 0x4000, False),
        (0x20000, 0x20000, True),
        (0xE0000, 0x40000, False),
    ],
)
def test_stm32_restore_whole_sectors(board, monkeypatch, start, length, accepted):
    from firmware_workbench.devices import Device

    monkeypatch.setattr("shutil.which", lambda name: name)
    Path("platformio.ini").write_text(
        "[env:lab]\nplatform=ststm32\nboard_build.mcu=stm32f407vgt6\nupload_protocol=stlink\n"
        f"custom_fwbench_chip_id=0x413\ncustom_fwbench_address={0x08000000 + start}\ncustom_fwbench_length={length}\n"
    )
    adapter = Device(board, Path("copies")).adapter
    assert (not adapter.reason("restore-flash")) == accepted


def test_stm32_unknown_geometry_blocks_only_restore(board, monkeypatch):
    from firmware_workbench.devices import Device

    monkeypatch.setattr("shutil.which", lambda name: name)
    Path("platformio.ini").write_text(
        "[env:lab]\nplatform=ststm32\nboard_build.mcu=stm32other\nupload_protocol=stlink\n"
        "custom_fwbench_chip_id=0x777\ncustom_fwbench_address=0x8000000\ncustom_fwbench_length=4096\n"
    )
    adapter = Device(board, Path("copies")).adapter
    assert not adapter.reason("backup-flash")
    assert adapter.reason("restore-flash")


def test_avr_verification_warning_cannot_succeed(board, monkeypatch):
    import subprocess

    from firmware_workbench.devices import Device, Request

    dev = Device(board, Path("copies"))
    dev.prepare(Request("identify"))
    Path("firmware.hex").write_text(":01000000FF00\n:00000001FF\n")
    monkeypatch.setattr(dev.adapter, "identify", lambda: "1e950f")
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *a, **kw: subprocess.CompletedProcess(a, 0, b"", b"Warning: no flash data found"),
    )
    with pytest.raises(ValueError, match="no flash data"):
        dev.prepare(Request("verify", "firmware.hex"))


def test_stale_profile_conflict_preserves_newer_save(board):
    from firmware_workbench.profiles import Profiles

    path = Path("prefs.json")
    first = Profiles.initial().save(path, "Lab", board)
    second = Profiles.read(path)
    first.save(path, "Lab", replace(board, port="COM1"))
    with pytest.raises(ValueError, match="changed"):
        second.save(path, "Lab", replace(board, port="COM2"))
    assert Profiles.read(path).current.port == "COM1"


def test_config_files_do_not_share_history(board):
    from firmware_workbench.app import Workbench

    first = Workbench(Path("first.json"))
    other = Workbench(Path("second.json"))
    assert first.history_path != other.history_path
    assert first.history_path.name == "first.json.history.jsonl"


@pytest.mark.parametrize("original", [b'{"foreign":1}\n', b"not-json\n", b""])
def test_foreign_journal_preserved(board, original):
    from firmware_workbench.history import record

    path = Path("history.jsonl")
    path.write_bytes(original)
    with pytest.raises(ValueError, match="history"):
        record(path, "test", "lab", "build", "OK", 1, False)
    assert path.read_bytes() == original


def test_unreadable_profile_preserved_on_startup(board):
    from firmware_workbench.app import Workbench

    path = Path("profiles.json")
    nested = "[" * 2000 + "]" * 2000
    path.write_text(nested)
    app = Workbench(path)
    assert app.load_error and app.initial.project == board.project
    assert path.read_text() == nested


def test_non_file_profile_rejected_before_reading(board):
    from firmware_workbench.profiles import Profiles

    with pytest.raises(ValueError, match="regular file"):
        Profiles.read(Path.cwd())


def test_unreadable_history_line_keeps_valid_entries(board):
    from firmware_workbench.history import history, record, reports

    path = Path("history.jsonl")
    record(path, "sample", "lab", "build", "OK", 1, False, ["key", "report"])
    original = path.read_text() + "[" * 2000 + "]" * 2000 + "\n"
    path.write_text(original)
    assert reports(path) == {"key": "report"}
    assert "sample" in history(path)
    assert path.read_text() == original


def test_history_does_not_follow_links(board):
    from firmware_workbench.history import history, record, reports

    path = Path("history.jsonl")
    record(Path("other"), "private", "lab", "build", "OK", 1, False, ["key", "report"])
    path.symlink_to("other")
    assert not reports(path)
    assert "private" not in history(path)


@pytest.mark.parametrize("flag", ["--config", "--script", "--project"])
def test_unresolvable_cli_home_reports_argument_error(flag, monkeypatch, capsys):
    from firmware_workbench.cli import main

    monkeypatch.setattr("sys.argv", ["fwbench", flag, "~no-such-firmware-workbench-user/file"])
    with pytest.raises(SystemExit) as error:
        main()
    assert error.value.code == 2
    assert f"argument {flag}" in capsys.readouterr().err


def test_invalid_local_fallback_asks_for_review(board):
    import asyncio

    from firmware_workbench.app import Workbench
    from firmware_workbench.profiles import Profiles

    root = Path("nested")
    root.mkdir()
    (root / "platformio.ini").write_text("[env:lab]\n" + AVR)
    profile = Path("profile.json")
    Profiles.initial().save(profile, "lab", replace(board, project=str(root.absolute())))
    Path("platformio.ini").write_text("[env:bad name]\n")
    app = Workbench(profile)

    async def scenario():
        async with app.run_test() as pilot:
            assert "previous profile" in getattr(app.screen, "heading", "").lower()
            await pilot.press("escape")
            assert not app.form.read().target

    asyncio.run(scenario())


def test_stop_interrupts_child_ignoring_sigint(board):
    import asyncio

    from firmware_workbench.operations import Invocation
    from firmware_workbench.runner import Job

    script = Path.cwd() / "helper.py"
    script.write_text(
        "import subprocess,sys\nsubprocess.Popen([sys.executable,'-c','import signal,time; signal.signal(signal.SIGINT,signal.SIG_IGN); print(123,flush=True); time.sleep(7)'])"
    )

    async def scenario():
        job = Job(Invocation(script, ("status",)))
        data = []
        worker = asyncio.create_task(job.execute(data.append))
        async with asyncio.timeout(4):
            while not data or job.process.returncode is None:
                await asyncio.sleep(0.01)
        await job.stop()
        await asyncio.wait_for(worker, 1)

    asyncio.run(scenario())


def test_unreviewed_linked_upload_image_is_blocked(board):
    import shutil
    import sys

    folder = Path(".pio/build/lab")
    folder.mkdir(parents=True)
    shutil.copyfile(sys.executable, folder / "firmware.elf")
    external = Path.cwd() / "board.hex"
    external.write_text(":01000000FF00\n:00000001FF\n")
    (folder / "firmware.hex").symlink_to(external)
    assert [f.name for f in NativeProject.read(".").files("lab")] == ["firmware.elf"]
    with pytest.raises(ValueError, match="link"):
        Upload.inspect(board, "upload")


def test_avr_custom_upload_checks_known_application_size(board):
    Path("platformio.ini").write_text(
        "[env:lab]\n" + AVR.replace("dryrun", "custom") + "board_upload.maximum_size=32768\n"
    )
    path = Path(".pio/build/lab/firmware.hex")
    path.parent.mkdir(parents=True)
    path.write_text(":018005000179\n:00000001FF\n")
    with pytest.raises(ValueError, match="outside"):
        Upload.inspect(board, "upload")


def test_alternate_default_env_syntax(board):
    Path("platformio.ini").write_text(
        "[platformio]\ndefault_envs = ${common.default}\n[common]\ndefault=lab\n[env:lab]\n"
        + AVR
        + "[env:alt]\n"
        + AVR
    )
    assert NativeProject.read(".").default == "lab"


def test_shape_of_backup_and_image_paths_in_preview(board):
    from firmware_workbench.devices import Device, Request

    dev = Device(replace(board, dry_run=True), Path("copies"))
    with pytest.raises(ValueError, match="existing"):
        dev.prepare(Request("restore-flash", "missing.fwb"))
