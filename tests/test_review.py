"""Regression coverage for firmware operations. Run on Linux with pytest, PlatformIO and AVRDUDE 8.3.
The real PIO execution backend is replaced. AVRDUDE only runs with its dryrun programmer.
Use temporary folders and never point this suite at live hardware.
"""

import asyncio
import json
import os
import select
import shutil
import sys
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import pytest
from click.testing import CliRunner
from platformio.project.config import ProjectConfig
from platformio.run.cli import cli as run_cli
from platformio.run.processor import EnvironmentProcessor
from textual.widgets import Checkbox, Input, Static

from firmware_workbench.app import Workbench
from firmware_workbench.commands import Settings
from firmware_workbench.devices import Device, Request, restore
from firmware_workbench.native import NativeProject
from firmware_workbench.operations import Invocation
from firmware_workbench.preflight import Upload
from firmware_workbench.profiles import Profiles
from firmware_workbench.runner import Job

AVR = "platform=atmelavr\nboard=uno\nboard_build.mcu=atmega328p\nupload_protocol=dryrun\n"
SERIAL = AVR.replace("dryrun", "arduino") + "upload_port=COM4\n"
ESP = "platform=espressif32\nboard=esp32dev\nboard_build.mcu=esp32\nupload_protocol=esptool\nupload_port=COM4\n"
STM = "platform=ststm32\nboard=stm32f407\nboard_build.mcu=stm32f407vgt6\nupload_protocol=stlink\ncustom_fwbench_chip_id=0x413\n"


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    for k in list(os.environ):
        if k.startswith("PLATFORMIO_"):
            monkeypatch.delenv(k)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("PLATFORMIO_CORE_DIR", str(tmp_path / "core"))
    monkeypatch.setenv("PLATFORMIO_SETTING_ENABLE_TELEMETRY", "no")
    monkeypatch.setenv("PLATFORMIO_SETTING_CHECK_PLATFORMIO_INTERVAL", "0")


def project(options=AVR, common=""):
    Path("platformio.ini").write_text(common + "[env:lab]\n" + options)
    return Settings(project=str(Path.cwd()), environment="lab")


def schedule(plan):
    observed = {}

    def inspect(processor):
        observed.update(
            targets=processor.targets,
            port=processor.upload_port or processor.options.get("upload_port"),
            build=Path(processor.config.get("platformio", "build_dir")),
        )
        return True

    assert plan.args[0] == "run"
    with patch.object(EnvironmentProcessor, "process", inspect):
        result = CliRunner().invoke(run_cli, [*plan.args[1:], "--silent"])
    assert result.exit_code == 0, (result.output, result.exception)
    assert "targets" in observed
    return observed


def write(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def test_build_without_upload():
    plan = project(SERIAL + "targets = upload\n").plan("build")
    actual = schedule(plan)
    assert "upload" not in actual["targets"], (plan.preview, plan.warning, actual)


def test_build_normal_control():
    plan = project(SERIAL).plan("build")
    assert schedule(plan)["targets"] == []


def test_port_env(monkeypatch):
    settings = project(SERIAL)
    monkeypatch.setenv("PLATFORMIO_UPLOAD_PORT", "COM9")
    inspected = Upload.inspect(settings, "build-upload")
    actual = schedule(settings.plan("build-upload"))
    assert inspected.device.adapter.port == actual["port"]


def test_port_explicit_control(monkeypatch):
    settings = replace(project(SERIAL), port="COM5")
    monkeypatch.setenv("PLATFORMIO_UPLOAD_PORT", "COM9")
    checked = Upload.inspect(settings, "build-upload")
    assert checked.device.adapter.port == schedule(settings.plan("build-upload"))["port"] == "COM5"


def test_port_extends_diamond():
    cfg = project(
        "extends=env:other, common\n" + AVR.replace("dryrun", "arduino"),
        "[common]\nupload_port=COM9\n[env:other]\nextends=common\nupload_port=COM4\n",
    )
    checked = Upload.inspect(cfg, "build-upload")
    assert checked.device.adapter.port == schedule(cfg.plan("build-upload"))["port"]


def test_legacy_board_options_override_inherited_defaults():
    settings = project(
        "board_mcu=atmega168\nboard_f_cpu=8000000L\n",
        "[env]\n" + AVR + "board_build.f_cpu=16000000L\n",
    )
    core = ProjectConfig()
    target = Upload.inspect(settings, "build-upload").device.target
    assert target.mcu == core.get("env:lab", "board_build.mcu") == "atmega168"
    assert core.get("env:lab", "board_build.f_cpu") == "8000000L"
    assert target.frequency == "8 MHz"


@pytest.mark.parametrize(
    "source", ["extra_script", "PLATFORMIO_EXTRA_SCRIPT", "PLATFORMIO_EXTRA_SCRIPTS"]
)
def test_external_hooks_are_included_in_review(source, monkeypatch):
    options = AVR
    if source == "extra_script":
        options += "extra_script=pre:flags.py\n"
    else:
        monkeypatch.setenv(source, "pre:flags.py")
    settings = project(options)
    write("flags.py", b'level = os.getenv("LAB_LEVEL", "10")\nraise RuntimeError()\n')
    assert ProjectConfig().get("env:lab", "extra_scripts") == ["pre:flags.py"]
    checked = Upload.inspect(settings, "build-upload")
    assert "Project hooks" in checked.summary
    assert "LAB_LEVEL" in checked.device.project.parameters("lab")


def test_invalid_board_frequency_has_an_actionable_error():
    project(AVR + "board_build.f_cpu=" + "9" * 400 + "\n")
    with pytest.raises(ValueError, match="f_cpu"):
        NativeProject.read(".").target("lab")


def test_port_bracket_wildcard():
    with pytest.raises(ValueError):
        Upload.inspect(project(SERIAL.replace("COM4", "COM[49]")), "build-upload")


def test_inline_comments():
    cfg = project(AVR.replace("dryrun", "usbasp # programmer"))
    assert ProjectConfig().get("env:lab", "upload_protocol") == "usbasp"
    assert Upload.inspect(cfg, "build-upload").probe


@pytest.mark.parametrize("variant", ["workspace", "override", "interpolation"])
def test_check_actual_image(variant, monkeypatch):
    common = {
        "workspace": "workspace_dir=out",
        "override": "",
        "interpolation": "build_dir=${PROJECT_DIR}/out/build",
    }[variant]
    if variant == "override":
        monkeypatch.setenv("PLATFORMIO_BUILD_DIR", str(Path.cwd() / "out/build"))
    cfg = project(AVR, "[platformio]\n" + common + "\n")
    actual = schedule(cfg.plan("build"))["build"] / "lab" / "firmware.hex"
    assert actual == Path.cwd() / "out/build/lab/firmware.hex"
    for f in (actual, Path(".pio/build/lab/firmware.hex")):
        write(f, b":01000000FF00\n:00000001FF\n")
    try:
        check = Upload.inspect(cfg, "upload")
    except ValueError as error:
        pytest.fail("Valid existing image was not found: " + str(error))
    write(actual, b":01000000FE01\n:00000001FF\n")
    with pytest.raises(ValueError, match="changed"):
        check.verify()


def test_reviewed_image_auto_clean():
    cfg = project(AVR)
    img = write(".pio/build/lab/firmware.hex", b":01000000FF00\n:00000001FF\n")
    checked = Upload.inspect(cfg, "upload")
    checked.verify()
    observed = schedule(cfg.plan("upload"))
    assert img.exists(), observed


def test_custom_command_mutation():
    cfg = project(AVR.replace("dryrun", "custom") + "upload_command=first_tool\n")
    check = Upload.inspect(cfg, "build-upload")
    project(AVR.replace("dryrun", "custom") + "upload_command=second_tool\n")
    with pytest.raises(ValueError, match="changed"):
        check.verify()


def test_change_during_probe(monkeypatch):
    cfg = project()
    img = write(".pio/build/lab/firmware.hex", b":01000000FF00\n:00000001FF\n")
    check = Upload.inspect(cfg, "upload")

    def concurrent_rebuild():
        img.write_text(":01000000FE01\n:00000001FF\n")
        return "1e950f"

    monkeypatch.setattr(check.device.adapter, "identify", concurrent_rebuild)
    with pytest.raises(ValueError, match="changed"):
        check.verify()


def test_esp_partition_changed(monkeypatch):
    cfg = project(ESP)
    monkeypatch.setattr(shutil, "which", lambda tool: tool)
    monkeypatch.setattr(
        "firmware_workbench.adapters.flash.Esp.identify", lambda self: "de:ad:be:ef:1d:ea"
    )
    write(".pio/build/lab/firmware.bin", b"application")
    aux = write(".pio/build/lab/partitions.bin", b"layout1")
    check = Upload.inspect(cfg, "upload")
    aux.write_bytes(b"layout2")
    with pytest.raises(ValueError, match="changed"):
        check.verify()


@pytest.mark.parametrize(
    "records",
    [
        ":018005000179\n",
        ":020000040001F9\n:0100000001FE\n",
        ":0100000001FE\n:01000000FF00\n",
        ":01000000FF00\n:018005000179\n",
    ],
    ids=["outside", "extended", "overlap", "partial"],
)
def test_avr_verify_false_success(records):
    dev = Device(project(), Path("backups"))
    f = write("report.hex", (records + ":00000001FF\n").encode())
    with pytest.raises(ValueError):
        dev.prepare(Request("verify", str(f)))


def test_avr_control():
    dev = Device(project(), Path("backups"))
    f = write("report.hex", b":01000000FF00\n:00000001FF\n")
    assert "verified" in dev.prepare(Request("verify", str(f)))
    f.write_text(":0100000001FE\n:00000001FF\n")
    with pytest.raises(ValueError, match="mismatch"):
        dev.prepare(Request("verify", str(f)))


def test_simulated_backup_live():
    sim = Device(project(), Path("backups"))
    sim.prepare(Request("backup-flash", "simulated.fwb"))
    assert json.loads(Path("simulated.fwb").read_text())["origin"] == "simulator"
    live = Device(project(AVR.replace("dryrun", "usbasp")), Path("backups"))
    # Compare the backup with a physical device's labels without invoking a programmer.
    live.adapter.sizes["flash"] = 32768
    with pytest.raises(ValueError):
        restore(Path("simulated.fwb"), live.labels("flash", "1e950f"))


def test_esp_name(monkeypatch):
    dev = Device(project(ESP), Path("backups"))
    dev.adapter.tool = "esptool"
    monkeypatch.setattr(
        "firmware_workbench.adapters.flash.invoke",
        lambda args: b"Chip type:          ESP32-D0WD (revision 1)\nMAC: de:ad:be:ef:1d:ea\n",
    )
    assert "de:ad:be:ef:1d:ea" in dev.prepare(Request("identify"))


def test_stm_incomplete_sector(monkeypatch):
    dev = Device(
        project(STM + "custom_fwbench_address=0x08000000\ncustom_fwbench_length=0x1000\n"),
        Path("backups"),
    )
    dev.adapter.tool = "st-info"
    monkeypatch.setattr(shutil, "which", lambda tool: tool)
    assert dev.adapter.reason("restore-flash"), (
        "A 4096-byte backup covers only part of sector 0 on STM32F407"
    )


def test_invalid_stm_chip_id(monkeypatch):
    cfg = project(STM.replace("0x413", "0x41X"))
    dev = Device(cfg, Path("backups"))
    dev.adapter.tool = "st-info"
    monkeypatch.setattr(
        "firmware_workbench.adapters.flash.invoke",
        lambda args: b"Found 1 stlink programmers\n serial: 11223344\n chipid: 0x0410\n",
    )
    with pytest.raises(ValueError):
        dev.prepare(Request("identify"))


def test_missing_eeprom_after_identification():
    dev = Device(project(AVR.replace("atmega328p", "attiny10")), Path("backups"))
    dev.prepare(Request("identify"))
    assert "eeprom" not in dev.adapter.sizes
    assert dev.adapter.reason("edit-eeprom")


def test_bad_fuse_dry_run():
    cfg = replace(project(), dry_run=True)
    dev = Device(cfg, Path("backups"))
    with pytest.raises(ValueError):
        dev.prepare(Request("write-fuse", address="", value="not a byte"))


@pytest.mark.skipif(os.name != "posix", reason="Uses POSIX pseudo-terminals")
def test_session_capture_matches_display():
    import pty

    async def scenario():
        a, b = pty.openpty()
        c, d = pty.openpty()
        config = Path("prefs.json")
        Profiles.initial().save(config, "Demo", replace(project(), debug_port=os.ttyname(b)))
        app = Workbench(config)
        try:
            async with app.run_test(size=(120, 36)) as p:
                app.menu.highlighted = app.menu.get_option_index("monitor")
                await p.pause()
                assert app.command == "monitor"
                await p.press("f5")
                async with asyncio.timeout(5):
                    while "Monitoring" not in "\n".join(app.console_log.lines):
                        await p.pause(0.05)
                debug = app.query_one("#debug_port", Input)
                assert debug.disabled
                debug.value = os.ttyname(d)
                await p.pause()
                preview = str(app.query_one("#preview", Static).content)
                await p.press("ctrl+t")
                dialog = [str(widget.content) for widget in app.screen.query(Static)]
                assert any(os.ttyname(b) in s for s in dialog)
                await p.press("a", "b", "c", "enter")
                await p.pause(0.15)
                received = select.select([a, c], [], [], 0.5)[0]
                await p.press("f6")
                await asyncio.wait_for(app.workers.wait_for_complete(), 4)
                assert received == [a] and os.read(a, 4) == b"abc\n"
                assert os.ttyname(b) in preview or any(os.ttyname(b) in s for s in dialog), (
                    os.ttyname(b),
                    preview,
                    dialog,
                )
        finally:
            for fd in (a, b, c, d):
                os.close(fd)

    asyncio.run(scenario())


def test_missing_port_does_not_consume_filename():
    cfg = replace(project(), debug_port=str(Path.cwd() / "missing-uart"), output="rx.raw")
    log = []
    code = asyncio.run(Job(cfg.plan("monitor")).execute(log.append))
    assert code != 0 and "Serial error" in "".join(log)
    assert not Path("rx.raw").exists()


def test_parent_exited_keeps_pipes():
    async def scenario():
        proc = write(
            "helper.py",
            b'import subprocess,sys\nsubprocess.Popen([sys.executable,"-c","import time; time.sleep(2)"])\n',
        )
        job = Job(Invocation(proc.absolute(), ("status",)))
        worker = asyncio.create_task(job.execute(lambda x: None))
        async with asyncio.timeout(3):
            while job.process is None or job.process.returncode is None:
                await asyncio.sleep(0.01)
        await job.stop()
        await asyncio.sleep(0.2)
        finished = worker.done()
        await asyncio.wait_for(worker, 4)
        assert finished, "F6 ignored the still running child after the direct process exited"

    asyncio.run(scenario())


def test_config_same_folder_data_loss():
    project()
    name = Path("history.jsonl")
    original = "".join(json.dumps({"event": i}) + "\n" for i in range(201))
    name.write_text(original)
    app = Workbench(Path("trial.json"), project=Path.cwd())

    async def scenario():
        async with app.run_test(size=(110, 30)) as p:
            await p.press("down", "down", "down", "down")
            assert app.command == "build"
            app.query_one("#dry_run", Checkbox).value = True
            await p.pause()
            await p.press("f5")
            await app.workers.wait_for_complete()
            assert "Exit 0" in str(app.query_one("#exit").content)

    asyncio.run(scenario())
    assert name.read_text() == original


def test_profiles_concurrent_sessions():
    cfg = project()
    path = Path("prefs.json")
    Profiles.initial().save(path, "base", cfg)
    a, b = Profiles.read(path), Profiles.read(path)
    a.save(path, "from_a", replace(cfg, verbose=True))
    b.save(path, "from_b", replace(cfg, dry_run=True))
    assert {"from_a", "from_b"} <= Profiles.read(path).items.keys()


def test_symlinked_ini():
    shared = write("shared/platformio.ini", ("[env:lab]\n" + AVR).encode())
    local = Path("app")
    local.mkdir()
    (local / "platformio.ini").symlink_to(shared.absolute())
    folder = NativeProject.read(str(local)).root
    explicit = NativeProject.read(str(local / "platformio.ini")).root
    assert explicit == folder


def test_local_nested_extra_configs():
    Path("shared.ini").write_text("[platformio]\nextra_configs = board.ini\n")
    Path("board.ini").write_text("[env:lab]\n" + AVR)
    Path("platformio.ini").write_text("[platformio]\nextra_configs = shared.ini\n")
    assert ProjectConfig().envs() == ["lab"]
    assert Workbench(Path("profiles.json")).initial.project == str(Path.cwd())


def test_local_nested_extra_config_falls_back_to_previous():
    other = Path.cwd() / "old"
    other.mkdir()
    (other / "platformio.ini").write_text("[env:old]\n" + AVR)
    path = Path("profiles.json")
    Profiles.initial().save(
        path, "old", Settings(project=str(other), environment="old", port="COM7")
    )
    Path("shared.ini").write_text("[platformio]\nextra_configs = board.ini\n")
    Path("board.ini").write_text("[env:lab]\n" + AVR)
    Path("platformio.ini").write_text("[platformio]\nextra_configs = shared.ini\n")
    assert ProjectConfig().envs() == ["lab"]
    initial = Workbench(path).initial
    assert (initial.project, initial.environment, initial.port) == (str(Path.cwd()), "lab", "")


def test_env_with_brackets_in_folder(monkeypatch):
    other = Path.cwd() / "project [a]"
    other.mkdir()
    monkeypatch.chdir(other)
    Path("shared.ini").write_text("[env:lab]\n" + AVR)
    Path("platformio.ini").write_text("[platformio]\nextra_configs = shared.ini\n")
    assert ProjectConfig().envs() == ["lab"]
    assert Workbench(Path("profiles.json")).initial.project == str(Path.cwd())


def test_invalid_name_for_local_project():
    Path("platformio.ini").write_text("[env:the board]\n" + AVR)
    from platformio.project.exception import InvalidEnvNameError

    with pytest.raises(InvalidEnvNameError):
        ProjectConfig().validate()
    assert not Workbench(Path("profiles.json")).initial.project


def test_duplicate_key_for_local_project():
    project(AVR + "upload_protocol=usbasp\n")
    from platformio.project.exception import InvalidProjectConfError

    with pytest.raises(InvalidProjectConfError):
        ProjectConfig()
    assert not Workbench(Path("profiles.json")).initial.project


def test_default_env_saved_without_environment():
    cfg = project(AVR + "[env:two]\n" + AVR)
    path = Path("prefs.json")
    Profiles.initial().save(path, "blank", replace(cfg, environment="", port="COM7"))
    project(AVR + "[env:two]\n" + AVR, "[platformio]\ndefault_envs=two\n")
    app = Workbench(path)

    async def scenario():
        async with app.run_test() as p:
            await p.pause()
            assert (app.form.read().environment, app.form.read().port) != ("two", "COM7")

    asyncio.run(scenario())


def test_monitor_race_no_dangling_output_control():
    cfg = replace(project(), debug_port=str(Path.cwd() / "missing-uart"), output="rx.raw")
    plan = cfg.plan("monitor")
    Path("rx.raw").write_bytes(b"keep")
    assert asyncio.run(Job(plan).execute(lambda x: None)) != 0
    assert Path("rx.raw").read_bytes() == b"keep"


def test_avr_eeprom_leading_zero_decimal():
    dev = Device(project(), Path("copies"))
    plan = dev.prepare(Request("edit-eeprom", address="0010", value="A5"))
    assert plan.payload[10] == 0xA5


@pytest.mark.skipif(os.name != "posix", reason="Uses POSIX terminal settings")
def test_pty_restores_control_modes():
    import pty
    import termios

    master, slave = pty.openpty()
    try:
        before = termios.tcgetattr(slave)
        cfg = replace(project(), debug_port=os.ttyname(slave), duration="0.2")
        assert asyncio.run(Job(cfg.plan("monitor")).execute(lambda x: None)) == 0
        assert termios.tcgetattr(slave) == before
    finally:
        os.close(master)
        os.close(slave)


def test_file_disappears_during_open():
    project()
    image = write(".pio/build/lab/firmware.bin", b"APP")
    app = Workbench(Path("prefs.json"), project=Path.cwd())

    async def scenario():
        async with app.run_test(size=(120, 32)) as p:
            await p.pause()
            app.action_artifacts()
            image.unlink()
            await p.pause()
            await p.press("escape")
            assert app.is_running

    asyncio.run(scenario())


def test_file_browser_handles_uppercase_binary_extensions():
    project()
    write(".pio/build/lab/firmware.BIN", b"\xff\x00DATA")
    app = Workbench(Path("prefs.json"), project=Path.cwd())

    async def scenario():
        async with app.run_test(size=(120, 32)) as pilot:
            await pilot.press("f9")
            assert "ff 00 44 41 54 41" in str(app.screen.query_one("#file-detail", Static).content)

    asyncio.run(scenario())


def test_file_browser_rechecks_after_selection():
    project()
    write(".pio/build/lab/a.bin", b"AAA")
    image = write(".pio/build/lab/b.bin", b"BBB")
    app = Workbench(Path("prefs.json"), project=Path.cwd())

    async def scenario():
        async with app.run_test(size=(120, 32)) as pilot:
            await pilot.press("f9")
            image.unlink()
            image.symlink_to("a.bin")
            await pilot.press("down")
            detail = str(app.screen.query_one("#file-detail", Static).content)
            assert "Reopen F9" in detail
            assert "41 41 41" not in detail

    asyncio.run(scenario())


def test_upload_requires_regular_companion_images():
    settings = project()
    image = write(".pio/build/lab/firmware.bin", b"APP")
    assert image.resolve() in Upload.inspect(settings, "upload").images
    os.mkfifo(image.with_name("partitions.bin"))
    with pytest.raises(ValueError, match="partitions.bin"):
        Upload.inspect(settings, "upload")


def test_elf_report_same_timestamp():
    from firmware_workbench.artifacts import build_report, usage

    project()
    elf = write(".pio/build/lab/firmware.elf", Path(sys.executable).read_bytes())
    target = NativeProject.read(".").target("lab")
    key, report = build_report(
        [elf], ["RAM: (used 100 bytes from 200 bytes)", "Flash: (used 700 bytes from 900 bytes)"]
    )
    assert usage([elf], target, {key: report}) == report
    stat = elf.stat()
    elf.write_bytes(b"\x00" * stat.st_size)
    os.utime(elf, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    assert usage([elf], target, {key: report}) != report


def test_bin_truncated_during_identification(monkeypatch):
    dev = Device(
        project(ESP + "custom_fwbench_address=0x10000\ncustom_fwbench_length=4096\n"),
        Path("backups"),
    )
    dev.adapter.tool = "esptool"
    img = write("firmware.bin", b"ABCD")

    def identify():
        img.write_bytes(b"")
        return "aa:bb:cc:dd:ee:ff"

    monkeypatch.setattr(dev.adapter, "identify", identify)
    monkeypatch.setattr(dev.adapter, "read", lambda m: b"x" * 4096)
    with pytest.raises(ValueError):
        dev.prepare(Request("verify", str(img)))


def test_cli_config_dot():
    app = Workbench(Path("."))
    assert app.load_error


def test_multi_role_history_collides():
    cfg = project()
    path = Path("history.jsonl")
    Profiles.initial().save(path, "bench", cfg)
    original = path.read_bytes()
    app = Workbench(Path("try.json"), project=Path.cwd())

    async def scenario():
        async with app.run_test() as p:
            await p.press("down", "down", "down", "down")
            assert app.command == "build"
            app.query_one("#dry_run", Checkbox).value = True
            await p.pause()
            await p.press("f5")
            await app.workers.wait_for_complete()

    asyncio.run(scenario())
    assert path.read_bytes() == original


def test_identify_mismatch_prevents_commit(monkeypatch):
    dev = Device(project(), Path("backups"))
    change = dev.prepare(Request("edit-eeprom", address="0", value="00"))
    monkeypatch.setattr(dev.adapter, "identify", lambda: "123456")
    with pytest.raises(ValueError, match="identity changed"):
        dev.commit(change)
    assert not dev.directory.exists()


def test_data_changed_prevents_commit(monkeypatch):
    dev = Device(project(), Path("backups"))
    change = dev.prepare(Request("edit-eeprom", address="0", value="00"))
    monkeypatch.setattr(dev.adapter, "read", lambda memory: b"changed")
    with pytest.raises(ValueError, match="Memory changed"):
        dev.commit(change)
    assert not dev.directory.exists()


def test_snapshot_error_prevents_commit(monkeypatch):
    dev = Device(project(), Path("backups"))
    change = dev.prepare(Request("edit-eeprom", address="0", value="00"))
    dev.directory.write_bytes(b"keep")
    monkeypatch.setattr(dev.adapter, "write", lambda *a: pytest.fail("write requested"))
    with pytest.raises(OSError):
        dev.commit(change)
    assert dev.directory.read_bytes() == b"keep"


def test_backup_truncation_control():
    dev = Device(project(), Path("backups"))
    dev.prepare(Request("backup-eeprom", "copy.fwb"))
    p = Path("copy.fwb")
    data = p.read_bytes()
    for cut in (0, 1, 10, len(data) // 2, len(data) - 3):
        p.write_bytes(data[:cut])
        with pytest.raises(ValueError):
            restore(p, dev.labels("eeprom", "1e950f"))


def test_region_readback_control(monkeypatch):
    dev = Device(
        project(STM + "custom_fwbench_address=0x08000000\ncustom_fwbench_length=0x4000\n"),
        Path("backups"),
    )
    monkeypatch.setattr(dev.adapter, "transfer", lambda write: ["stub"])
    monkeypatch.setattr("firmware_workbench.adapters.flash.image_command", lambda *a: None)
    monkeypatch.setattr(dev.adapter, "read", lambda m: bytes(0x4000))
    with pytest.raises(ValueError, match="readback differs"):
        dev.adapter.write("flash", b"x" * 0x4000)


def test_snapshot_corrupt_backup_control():
    dev = Device(project(), Path("backups"))
    dev.prepare(Request("backup-flash", "image.fwb"))
    old = Path("image.fwb").read_bytes()
    for index in [2, 40, 100, 150, 200, len(old) // 2, len(old) - 15]:
        changed = old[:index] + bytes([old[index] ^ 15]) + old[index + 1 :]
        Path("in.fwb").write_bytes(changed)
        with pytest.raises(ValueError):
            restore(Path("in.fwb"), dev.labels("flash", "1e950f"))


@pytest.mark.parametrize(
    "mcu",
    [
        "attiny85",
        "atmega2560",
        "atmega328p",
        "attiny3217",
        "avr128da48",
        "avr64dd32",
        "atmega4809",
        "atmega328pb",
        "atmega32u4",
        "attiny13a",
        "atmega1284p",
        "attiny10",
        "atxmega256a3u",
        "atmega8",
        "attiny1616",
    ],
)
def test_avr_matrix_control(mcu):
    dev = Device(
        project(AVR.replace("atmega328p", mcu).replace("board=uno\n", "")), Path("backups")
    )
    assert dev.target.protocol == "dryrun"
    assert "Device ID" in dev.prepare(Request("identify"))
    assert "mask" in dev.prepare(Request("read-fuses"))
    assert dev.adapter.sizes["flash"] > 0


def test_f5_inherited_upload(monkeypatch):
    """Never launch a real uploader. Stop after observing the effective target list."""
    project(SERIAL, "[env]\ntargets=upload\n")
    observed = []

    async def inspect(job, display):
        observed.append(schedule(job.plan)["targets"])
        return 0

    monkeypatch.setattr(Job, "execute", inspect)
    app = Workbench(Path("profile.json"), project=Path.cwd())

    async def scenario():
        async with app.run_test(size=(120, 36)) as p:
            await p.press("down", "down", "down", "down")
            assert app.command == "build"
            await p.press("f5")
            await app.workers.wait_for_complete()
            assert ["upload"] not in observed, "Build dispatched an upload before any confirmation"

    asyncio.run(scenario())


def test_stm_restore_model(monkeypatch):
    """Model a 16 KiB sector at an aligned address. Writes operate on a RAM buffer."""
    cfg = project(STM + "custom_fwbench_address=0x08000000\ncustom_fwbench_length=0x1000\n")
    dev = Device(cfg, Path("backups"))
    dev.adapter.tool = "st-info"
    monkeypatch.setattr(shutil, "which", lambda tool: tool)
    mem = bytearray(b"A" * 4096 + b"K" * 12288)
    calls = []

    def fake(args, folder=None):
        calls.append(args)
        if "--probe" in args:
            return b"Found 1 stlink programmers\n serial: 11223344\n chipid: 0x0413\n"
        path = Path(folder) / "image.bin"
        if "read" in args:
            path.write_bytes(bytes(mem[: int(args[-1], 0)]))
        else:
            assert "write" in args
            data = path.read_bytes()
            mem[:] = b"\xff" * 16384
            mem[: len(data)] = data
        return b""

    monkeypatch.setattr("firmware_workbench.adapters.flash.invoke", fake)
    monkeypatch.setattr("firmware_workbench.adapters.base.invoke", fake)
    dev.prepare(Request("backup-flash", "app.fwb"))
    mem[:4096] = b"B" * 4096
    if dev.adapter.reason("restore-flash"):
        return
    change = dev.prepare(Request("restore-flash", "app.fwb"))
    result = dev.commit(change)
    assert mem[:4096] == b"A" * 4096
    assert mem[4096:] == b"K" * 12288, (result, len(change.original), len(mem) - 4096)


def test_esp_near_family_control(monkeypatch):
    dev = Device(project(ESP), Path("backups"))
    dev.adapter.tool = "esptool"
    monkeypatch.setattr(
        "firmware_workbench.adapters.flash.invoke",
        lambda args: b"Chip type: ESP32-S3\nMAC: de:ad:be:ef:1d:ea\n",
    )
    with pytest.raises(ValueError, match="Unexpected ESP"):
        dev.prepare(Request("identify"))


def test_f8_backup_wont_replace_existing_control():
    dev = Device(project(), Path("backups"))
    original = write("data.fwb", b"original backup")
    with pytest.raises(FileExistsError):
        dev.prepare(Request("backup-eeprom", str(original)))
    assert original.read_bytes() == b"original backup"


def test_avr_eeprom_end_control():
    dev = Device(project(), Path("backups"))
    change = dev.prepare(Request("edit-eeprom", address="0x3ff", value="5A"))
    assert len(change.payload) == 1024 and change.payload[-1] == 0x5A
    for offset, values in [("0x400", "5A"), ("0x3ff", "5A 00"), ("-1", "AB"), ("0", "01" * 65)]:
        with pytest.raises(ValueError):
            dev.prepare(Request("edit-eeprom", address=offset, value=values))


def test_history_capacity_control():
    from firmware_workbench.history import record

    path = Path("history.jsonl")
    for n in range(231):
        record(path, "demo", "lab", "build", str(n), 0.5, True)
    entries = [json.loads(line) for line in path.read_text().splitlines()]
    assert [r["result"] for r in entries] == list(map(str, range(31, 231)))


def test_explicit_current_profile_precedence_control():
    cfg = project()
    other = Path.cwd() / "old"
    other.mkdir()
    (other / "platformio.ini").write_text("[env:other]\n" + AVR)
    path = Path("prefs.json")
    saved = replace(cfg, project=str(other), environment="other", port="COM9")
    Profiles.initial().save(path, "Saved", saved)
    assert Workbench(path).initial == cfg
    assert Workbench(path, project=other).initial == saved
    Path("platformio.ini").unlink()
    assert Workbench(path).initial == saved


def test_interpolated_parent_cannot_upload_during_build():
    cfg = project(
        SERIAL + "custom_parent=shared\nextends=%(custom_parent)s\n", "[shared]\ntargets=upload\n"
    )
    assert "upload" not in schedule(cfg.plan("build"))["targets"]


def test_invalid_chip_id_also_blocks_custom_stm_upload():
    cfg = project(STM.replace("0x413", "0x41X") + "upload_command=custom_tool\n")
    with pytest.raises(ValueError, match="chip_id"):
        Upload.inspect(cfg, "build-upload")


def test_default_environments_from_ini_and_shell(monkeypatch):
    project(AVR, "[platformio]\ndefault_envs=lab\n[env:other]\n")
    monkeypatch.setenv("PLATFORMIO_DEFAULT_ENVS", "other")
    assert ProjectConfig().default_envs() == ["lab", "other"]
    assert not Profiles.initial().current.environment


def test_inherited_platformio_settings_match_build_and_upload():
    cfg = project(
        SERIAL,
        "[platformio]\nextends=layout\n[layout]\nextra_configs=defaults.ini\nworkspace_dir=out\n",
    )
    Path("defaults.ini").write_text("[env]\ntargets=upload\n")
    actual = schedule(cfg.plan("build"))
    assert "upload" not in actual["targets"]
    image = write(actual["build"] / "lab/firmware.hex", b":01000000FF00\n:00000001FF\n")
    assert image in Upload.inspect(cfg, "upload").images


def test_invalid_stm_id_keeps_offline_build_available():
    cfg = project(STM.replace("0x413", "0x41X"))
    target = Device(cfg, Path("backups")).target
    assert not target.blocked("build")
    assert target.blocked("upload")


def test_interpolated_extra_configs_cannot_hide_upload_target():
    cfg = project(
        SERIAL,
        "[platformio]\nextra_configs=${shared.includes}\n[shared]\nincludes=one.ini, two.ini\n",
    )
    Path("one.ini").write_text("[env]\ntargets=upload\n")
    Path("two.ini").write_text("[env:other]\n")
    assert "upload" not in schedule(cfg.plan("build"))["targets"]
    assert "other" in Device(cfg, Path("backups")).project.environments
