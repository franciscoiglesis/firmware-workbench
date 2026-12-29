import asyncio
import os
import sys
from dataclasses import replace
from pathlib import Path

import pytest
from textual.widgets import Input, Select

from firmware_build_flash_monitor.app import Workbench
from firmware_build_flash_monitor.commands import Settings
from firmware_build_flash_monitor.profiles import Profiles
from firmware_build_flash_monitor.runner import Job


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
            assert app.menu.option_count == 10
            assert app.plan().argv[-2:] == ["-e", "third"]
            await pilot.press("f3")
            app.query_one("#driver", Select).value = "utool"
            await pilot.press("f3")
            assert app.menu.option_count == 12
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
        assert asyncio.run(Job(settings.plan("monitor")).execute(receive)) == 0
        assert path.read_bytes() == b"data\xff\x00"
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


def test_generic_utool_environment(tmp_path):
    from firmware_build_flash_monitor.project import Project

    root = tmp_path / "firmware"
    root.mkdir()
    (root / "platformio.ini").write_text("[platformio]\ndefault_envs = sample\n[env:sample]\n")
    binary = root / ".pio/build/sample/firmware.hex"
    binary.parent.mkdir(parents=True)
    binary.write_bytes(b"testing")
    project = Project.read(str(tmp_path / "utool.py"))
    assert not project.error
    assert "7 bytes" in project.artifacts()


def test_native_high_speed_and_cli_help(project):
    settings = Settings(
        driver="pio", project=str(project), environment="debug", debug_port="tty1", baud="230400"
    )
    assert "--baud=230400" in settings.plan("monitor").args
    assert settings.plan("help", "monitor").args == ("--help",)
    with pytest.raises(ValueError):
        replace(settings, driver="utool").plan("monitor")


def test_project_picker(project, tmp_path):
    from firmware_build_flash_monitor.dialogs import ProjectPicker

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
            await pilot.press("f3", "down", "down", "down", "down")
            await pilot.press("f5")
            assert "firmware project" in "\n".join(
                line.text for line in app.screen._compositor.render_strips()
            )
            await pilot.press("escape")
            assert not app.has_output

    asyncio.run(scenario())
