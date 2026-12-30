import asyncio
import os
import sys
from dataclasses import replace
from pathlib import Path

import pytest
from textual.widgets import Input, Select

from firmware_workbench.app import Workbench
from firmware_workbench.commands import Settings
from firmware_workbench.profiles import Profiles
from firmware_workbench.runner import Job


@pytest.fixture
def project(tmp_path):
    path = tmp_path / "firmware project"
    path.mkdir()
    (path / "platformio.ini").write_text(
        "[platformio]\ndefault_envs = debug\nextra_configs = boards/*.ini\n"
        "[env:debug]\nplatform = native\n[env:release]\nplatform = native\n"
    )
    (path / "boards").mkdir()
    (path / "boards" / "extra.ini").write_text("[env:third]\nplatform = native\n")
    return path


def test_native_plan(project, monkeypatch):
    script = project / "pio"
    script.write_text("#!/bin/sh\npwd\nprintf '%s\\n' \"$@\"\n")
    script.chmod(0o755)
    monkeypatch.setenv("PATH", str(project) + os.pathsep + os.environ["PATH"])
    before = (project / "platformio.ini").read_bytes()
    config = Settings(
        driver="pio",
        project=str(project),
        environment="release",
        port="/dev/tty USB0",
        verbose=True,
        log_level="TRACE",
    )
    for command, expected in {
        "status": ["pkg", "list", "-e", "release"],
        "ports": ["device", "list"],
        "report": ["run", "-e", "release", "-v", "-t", "size"],
        "check": ["check", "-e", "release", "-v"],
        "clean": ["run", "-e", "release", "-v", "-t", "clean"],
        "build": ["run", "-e", "release", "-v"],
        "upload": [
            "run",
            "-e",
            "release",
            "-v",
            "-t",
            "nobuild",
            "--disable-auto-clean",
            "-t",
            "upload",
            "--upload-port=/dev/tty USB0",
        ],
        "build-upload": [
            "run",
            "-e",
            "release",
            "-v",
            "-t",
            "upload",
            "--upload-port=/dev/tty USB0",
        ],
        "help": ["--help"],
    }.items():
        plan = config.plan(command)
        assert plan.argv == [str(script), *expected]
        assert plan.cwd == project
        assert bool(plan.warning) == (command in ("upload", "build-upload", "clean"))
    text = []
    assert asyncio.run(Job(config.plan("build")).execute(text.append)) == 0
    assert "".join(text).splitlines() == [str(project), "run", "-e", "release", "-v"]
    script.write_text("#!/bin/sh\nexit 42\n")
    dry = replace(config, dry_run=True).plan("build-upload")
    assert not dry.warning
    text = []
    assert asyncio.run(Job(dry).execute(text.append)) == 0
    assert "[dry-run]" in "".join(text)
    for command in ("diagnose", "fuses"):
        with pytest.raises(ValueError):
            config.plan(command)
    with pytest.raises(ValueError):
        replace(config, environment="missing").plan("build")
    assert (project / "platformio.ini").read_bytes() == before


def test_select_project_and_environment(project, tmp_path):
    async def scenario():
        path = tmp_path / "prefs.json"
        app = Workbench(path)
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.press("f3")
            app.query_one("#driver", Select).value = "pio"
            app.query_one("#project_path", Input).value = str(project)
            await pilot.pause()
            assert app.query_one("#environment", Select).value == "debug"
            app.query_one("#environment", Select).value = "third"
            await pilot.press("f4", "p", "i", "o", "enter", "f3")
            await pilot.pause()
            assert Profiles.read(path).items["pio"].environment == "third"
            assert app.menu.option_count == 11
            assert app.plan().argv[-2:] == ["-e", "third"]
            await pilot.press("f3")
            app.query_one("#driver", Select).value = "script"
            await pilot.press("f3")
            assert app.menu.option_count == 13
        other = Workbench(path)
        async with other.run_test() as pilot:
            await pilot.pause()
            assert other.form.read().environment == "third"
            assert other.plan().cwd == project

    asyncio.run(scenario())


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Uses a Linux pseudo-terminal")
def test_native_monitor(project, tmp_path):
    import pty

    master, slave = pty.openpty()
    path = tmp_path / "capture.bin"
    settings = Settings(
        driver="pio",
        project=str(project),
        environment="release",
        port=os.ttyname(slave),
        debug_port=os.ttyname(slave),
        output=str(path),
        duration="0.4",
        quiet=True,
    )
    data = []

    def receive(text):
        data.append(text)
        if "Monitoring" in text:
            os.write(master, b"data\xff\x00")

    try:
        previous = os.umask(0o022)
        try:
            assert asyncio.run(Job(settings.plan("monitor")).execute(receive)) == 0
        finally:
            os.umask(previous)
        assert path.read_bytes() == b"data\xff\x00"
        assert path.stat().st_mode & 0o077 == 0
        assert "data" not in "".join(data)
    finally:
        os.close(master)
        os.close(slave)


def test_first_launch_in_project(project, monkeypatch, tmp_path):
    monkeypatch.chdir(project)

    initial = Profiles.read(tmp_path / "preferences.json")
    assert initial.items[initial.active] == Settings(
        driver="pio", project=str(project), environment="debug"
    )

    async def open_project():
        app = Workbench(tmp_path / "preferences.json", project=Path.cwd())
        async with app.run_test():
            return app.form.read()

    selected = asyncio.run(open_project())
    assert selected.driver == "pio"
    assert selected.project == str(project)
    assert selected.environment == "debug"


def test_script_artifacts_for_default_environment(tmp_path):
    from firmware_workbench.adapters.script import Project

    root = tmp_path / "firmware"
    root.mkdir()
    (root / "platformio.ini").write_text("[platformio]\ndefault_envs = sample\n[env:sample]\n")
    binary = root / ".pio/build/sample/firmware.hex"
    binary.parent.mkdir(parents=True)
    binary.write_bytes(b"testing")
    project = Project.read(str(tmp_path / "build.py"))
    assert not project.error
    assert "7 bytes" in project.artifacts()


def test_script_manifest_must_be_a_regular_file(tmp_path, monkeypatch):
    from firmware_workbench.adapters.script import Project

    (tmp_path / "platformio.ini").write_text("[env:sample]\n")
    manifest = tmp_path / ".pio/build/sample/firmware.build.json"
    manifest.parent.mkdir(parents=True)
    manifest.write_text('{"log_level": "INFO", "debug_baud": 9600, "source_tag": "v2"}')
    project = Project.read(str(tmp_path / "build.py"))
    assert "INFO / 9600" in project.artifacts()
    manifest.unlink()
    os.mkfifo(manifest)
    original = Path.open

    def guarded_open(file, *args, **kwargs):
        assert file != manifest, "Opening a FIFO would hang the console"
        return original(file, *args, **kwargs)

    monkeypatch.setattr(Path, "open", guarded_open)
    assert "No readable build manifest" in project.artifacts()


def test_native_high_speed_and_cli_help(project):
    settings = Settings(
        driver="pio", project=str(project), environment="debug", debug_port="tty1", baud="230400"
    )
    assert "--baud=230400" in settings.plan("monitor").args
    assert settings.plan("help", "monitor").args == ("--help",)
    with pytest.raises(ValueError):
        replace(settings, driver="script").plan("monitor")


def test_project_picker(project, tmp_path):
    from firmware_workbench.dialogs import ProjectPicker

    async def scenario():
        app = Workbench(tmp_path / "data.json", project=project)
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.press("f3")
            await pilot.click("#browse")
            assert isinstance(app.screen, ProjectPicker)
            await pilot.pause()
            await pilot.press("end", "enter")
            assert not isinstance(app.screen, ProjectPicker)
            assert app.query_one("#environment", Select).value == "debug"
            await pilot.press("f3", "down", "down", "down", "down", "down")
            await pilot.press("f5")
            assert "firmware project" in "\n".join(
                line.text for line in app.screen._compositor.render_strips()
            )
            await pilot.press("escape")
            assert not app.has_output

    asyncio.run(scenario())


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Uses a Linux pseudo-terminal")
def test_two_way_monitor_hex_display_preserves_capture(project, tmp_path):
    import pty

    from textual.widgets import Checkbox

    master, slave = pty.openpty()
    out = tmp_path / "received.raw"

    async def scenario():
        app = Workbench(tmp_path / "profiles.json", project=project)
        async with app.run_test(size=(112, 35)) as pilot:
            app.menu.highlighted = app.menu.get_option_index("monitor")
            await pilot.pause()
            assert app.command == "monitor"
            assert len(app.query("#hex_view")) == 1
            app.query_one("#hex_view", Checkbox).value = True
            app.query_one("#debug_port", Input).value = os.ttyname(slave)
            app.query_one("#output", Input).value = str(out)
            await pilot.press("f5")
            async with asyncio.timeout(5):
                while "Monitoring" not in "".join(app.console_log.lines):
                    await asyncio.sleep(0.02)
            os.write(master, b"\x00\xfftest")
            await pilot.press("ctrl+t")
            app.screen.query_one("#payload", Input).value = "01 ff 00"
            app.screen.query_one("#encoding", Select).value = "hex"
            await pilot.press("enter")
            os.set_blocking(master, False)
            async with asyncio.timeout(4):
                while True:
                    try:
                        assert os.read(master, 32) == b"\x01\xff\x00"
                        break
                    except BlockingIOError:
                        await asyncio.sleep(0.02)
            await pilot.press("ctrl+t")
            app.screen.query_one("#payload", Input).value = "ping"
            await pilot.press("enter")
            await pilot.pause(0.25)
            assert os.read(master, 32) == b"ping\n"
            assert "00 FF 74 65 73 74" in "".join(app.console_log.lines)
            await pilot.press("f6")
            await app.workers.wait_for_complete()
            assert out.read_bytes() == b"\x00\xfftest"

    try:
        asyncio.run(scenario())
    finally:
        os.close(master)
        os.close(slave)
