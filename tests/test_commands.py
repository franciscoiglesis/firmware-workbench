import asyncio
import os
from dataclasses import replace
from pathlib import Path

import pytest

from firmware_workbench.adapters.script import COMMANDS, Project
from firmware_workbench.commands import Settings
from firmware_workbench.ports import serial_ports
from firmware_workbench.profiles import Profiles
from firmware_workbench.runner import Job

SCRIPT = Path(os.environ.get("UTOOL_TEST_SCRIPT", "")).expanduser()


def complete(script=__file__):
    return Settings(
        script=str(script),
        port="/dev/serial/by-id/board A; $(echo x)",
        debug_port="/dev/ttyUSB1",
        upload_speed="57600",
        log_level="TRACE",
        debug_baud="19200",
        baud="9600",
        duration="1.25",
        output="file name.raw",
        quiet=True,
        verbose=True,
        dry_run=True,
    )


def test_argument_matrix():
    settings = complete()
    commands = {cmd: settings.plan(cmd).args for cmd in COMMANDS}
    build = ("--log-level=TRACE", "--debug-baud=19200")
    updi = ("--port=" + settings.port, "--upload-speed=57600")
    flags = ("--verbose", "--dry-run")
    assert commands == {
        "status": ("status",),
        "help": ("help",),
        "build": ("build", *build, *flags),
        "build-upload": ("build-upload", *updi, *build, *flags),
        "upload": ("upload", *updi, *flags),
        "fuses": ("fuses", updi[0], *flags),
        "diagnose": ("diagnose", *updi, "--dry-run"),
        "clean": ("clean", *flags),
        "check": ("check", "--dry-run"),
        "ports": ("ports", "--dry-run"),
        "report": ("report", "--dry-run"),
        "monitor": (
            "monitor",
            "--debug-port=/dev/ttyUSB1",
            "--baud=9600",
            "--duration=1.25",
            "--output=file name.raw",
            "--quiet",
            "--dry-run",
        ),
    }
    assert all(not settings.plan(cmd).warning for cmd in COMMANDS)
    live = replace(settings, dry_run=False, output="", quiet=False)
    assert {cmd for cmd in COMMANDS if live.plan(cmd).warning} == {
        "upload",
        "build-upload",
        "fuses",
        "diagnose",
        "clean",
    }
    assert Settings(script=__file__).plan("build").args == ("build",)


@pytest.mark.parametrize(
    ("command", "changes"),
    [
        ("upload", {"port": " "}),
        ("fuses", {"port": ""}),
        ("build-upload", {"upload_speed": "0"}),
        ("diagnose", {"upload_speed": "-1"}),
        ("upload", {"upload_speed": "2.5"}),
        ("build", {"log_level": "LOUD"}),
        ("build", {"debug_baud": "300"}),
        ("monitor", {"baud": "300"}),
        ("monitor", {"debug_port": ""}),
        ("monitor", {"duration": "-1"}),
        ("monitor", {"duration": "nan"}),
        ("monitor", {"duration": "inf"}),
        ("monitor", {"duration": "30s"}),
        ("monitor", {"output": ""}),
        ("monitor", {"port": "/dev/ttyUSB1"}),
        ("status", {"script": "/missing/utool.py"}),
    ],
)
def test_invalid_options(command, changes):
    with pytest.raises(ValueError):
        replace(complete(), **changes).plan(command)


def test_capture_safeguards(tmp_path):
    port = tmp_path / "uart"
    port.touch()
    alias = tmp_path / "other"
    alias.symlink_to(port)
    with pytest.raises(ValueError, match="separate"):
        replace(complete(), debug_port=str(alias), port=str(port)).plan("monitor")
    with pytest.raises(ValueError, match="already exists"):
        replace(complete(), dry_run=False, output=str(port)).plan("monitor")
    assert not port.read_bytes()


def test_profiles_and_invalid_files(tmp_path):
    path = tmp_path / "config" / "profiles.json"
    profiles = Profiles.read(path)
    assert not path.exists()
    profiles = profiles.save(path, "Desk", complete())
    assert Profiles.read(path) == profiles
    assert profiles.active == "Desk"
    before = path.read_bytes()
    with pytest.raises(ValueError):
        profiles.save(path, "bad", replace(complete(), upload_speed="-4"))
    assert path.read_bytes() == before
    path.write_text('{"version": 1, "active": "bad", "profiles": {"bad": {"quiet": "false"}}}')
    with pytest.raises(ValueError):
        Profiles.read(path)


def test_project_and_profile_precedence(tmp_path, monkeypatch):
    root = tmp_path / "firmware"
    (root / "src/config").mkdir(parents=True)
    (root / "src/config/build_options.hpp").write_text(
        "#define LC_LOG_LEVEL 0\n#define LC_DEBUG_BAUD 9600\n"
    )
    ini = root / "platformio.ini"
    ini.write_text(
        "[env:board]\ncustom_log_level = INFO\ncustom_debug_baud = 115200\nboard_fuses.wdtcfg = 0x00\n"
    )
    original = ini.read_bytes()
    script = tmp_path / "utool.py"
    script.touch()
    project = Project.read(str(script))
    assert (project.level, project.baud) == ("INFO", "115200")
    assert "WDTCFG=0x00" in project.fuses
    monkeypatch.setenv("LC_LOG_LEVEL", "debug")
    monkeypatch.setenv("LC_DEBUG_BAUD", "38400")
    current = Project.read(str(script))
    assert (current.level, current.baud) == ("INFO", "115200")
    assert current.level_source == current.baud_source == "platformio.ini"
    profile = Settings(script=str(script), log_level="DEBUG", debug_baud="38400")
    assert "DEBUG" in current.diagnostics(profile) and "38400" in current.diagnostics(profile)
    assert "TRACE" in current.diagnostics(complete())
    assert "19200" in current.diagnostics(complete())
    assert ini.read_bytes() == original
    assert {"COM7", "/dev/ttyUSB12"} <= set(serial_ports("COM7\n---\n/dev/ttyUSB12\n---\n"))


@pytest.mark.skipif(not SCRIPT.is_file(), reason="Set UTOOL_TEST_SCRIPT for CLI integration")
def test_utool_all_dry_runs_and_help(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    settings = complete(SCRIPT)

    async def scenario():
        for cmd in COMMANDS:
            if cmd != "help":
                text = []
                assert await Job(settings.plan("help", cmd)).execute(text.append) == 0
                assert cmd in "".join(text)
            text = []
            plan = settings.plan(cmd)
            if cmd not in ("status", "help"):
                assert "--dry-run" in plan.args
            assert await Job(plan).execute(text.append) == 0, text
            if cmd not in ("status", "help"):
                assert "[dry-run]" in "".join(text)
        assert not (tmp_path / settings.output).exists()

    asyncio.run(scenario())


def test_bounded_display_for_continuous_uart_data(tmp_path):
    script = tmp_path / "tool.py"
    script.write_text("import sys\nsys.stdout.write('a'*100000)")
    data = []
    assert asyncio.run(Job(Settings(script=str(script)).plan("status")).execute(data.append)) == 0
    text = "".join(data)
    assert text.replace("\n", "") == "a" * 100000
    assert max(map(len, text.splitlines())) <= 8192


def test_script_metadata_does_not_require_a_specific_board(tmp_path, monkeypatch):
    root = tmp_path / "firmware"
    root.mkdir()
    script = tmp_path / "board.py"
    script.touch()
    (root / "platformio.ini").write_text("[env:demo]\nboard_fuses.boot = 0x01\n")
    monkeypatch.setenv("LC_DEBUG_BAUD", "38400")
    monkeypatch.setenv("LC_LOG_LEVEL", "debug")
    project = Project.read(str(script))
    assert not project.error
    assert project.environment == "demo" and project.fuses == "BOOT=0x01"
    assert not project.level and not project.baud
    assert "script" in project.diagnostics(Settings(script=str(script)))
    assert "optical" not in replace(complete(script), dry_run=False).plan("upload").warning
