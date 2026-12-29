"""The workbench must never choose an unrelated checkout on the user's behalf."""

import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from textual.widgets import Button, Input, Static

from firmware_build_flash_monitor.app import Workbench
from firmware_build_flash_monitor.commands import Settings
from firmware_build_flash_monitor.profiles import Profiles


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    home = tmp_path / "home"
    board = home / "Arduino" / "OtherBoard"
    (board / "firmware").mkdir(parents=True)
    (board / "firmware/platformio.ini").write_text("[env:other]\n")
    (board / "utool.py").write_text("raise AssertionError('unselected script')\n")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("LC_DEBUG_PORT", "COM27")
    monkeypatch.chdir(tmp_path)
    return tmp_path / "profiles.json"


def test_no_discovery_at_import(workspace):
    source = Path(__file__).resolve().parents[1] / "src"
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            """
import sys
def watch(event, args):
    if event == 'pathlib.Path.glob':
        raise AssertionError(f'Unexpected directory scan: {args}')
sys.addaudithook(watch)
from firmware_build_flash_monitor.profiles import Profiles
assert not Profiles.initial().items["Default"].script
""",
        ],
        env={**os.environ, "PYTHONPATH": str(source)},
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr


def test_empty_start_and_script_selection(workspace):
    async def scenario():
        app = Workbench(workspace)
        async with app.run_test(size=(80, 24)) as pilot:
            assert app.form.read() == Settings(driver="pio", script="")
            assert not app.dirty()
            preview = app.query_one("#preview", Static)
            assert "F3" in str(preview.content) and not preview.has_class("error")
            assert app.query_one("#execute", Button).disabled
            await pilot.press("f5")
            assert not app.has_output
            await pilot.press("f3")
            assert app.query_one("#project_path", Input).value == ""
            assert app.query_one("#debug_port", Input).value == ""
            app.query_one("#driver").value = "utool"
            await pilot.pause()
            assert app.query_one("#script", Input).value == ""
            assert str(app.query_one("#project", Static).content) == "No project selected"
            await pilot.press("f3", "f5")
            assert not app.has_output
        assert not workspace.exists()

    asyncio.run(scenario())


def test_local_script_does_not_select_itself(workspace):
    script = workspace.parent / "utool.py"
    script.touch()
    initial = Workbench(workspace).initial
    assert initial.driver == "pio"
    assert not initial.script and not initial.project and not initial.debug_port
    explicit = Workbench(workspace, script=script)
    assert explicit.initial.driver == "utool" and explicit.initial.script == str(script)
    assert not workspace.exists()


def test_profile_has_no_implicit_script(workspace):
    path = workspace.parent / "firmware"
    path.mkdir()
    (path / "platformio.ini").write_text("[env:chosen]\n")
    profile = Settings(driver="pio", project=str(path), environment="chosen")
    saved = Profiles.initial().save(workspace, "Lab", profile)
    data = json.loads(workspace.read_text())
    assert all(not entry["script"] for entry in data["profiles"].values())
    assert Profiles.read(workspace) == saved
    assert Workbench(workspace).initial == profile


def test_launch_folder_does_not_select_a_project(workspace):
    (workspace.parent / "platformio.ini").write_text("[env:local]\n")
    assert Workbench(workspace).initial == Settings(driver="pio", script="")


def test_broken_profile_does_not_trigger_discovery(workspace):
    workspace.write_text("{invalid")
    app = Workbench(workspace)
    assert app.load_error
    assert app.initial == Settings(driver="pio", script="")
    assert workspace.read_text() == "{invalid"


def test_clearing_a_selected_project_restores_the_empty_state(workspace):
    async def scenario():
        project = workspace.parent / "chosen"
        project.mkdir()
        (project / "platformio.ini").write_text("[env:demo]\n")
        app = Workbench(workspace, project=project)
        async with app.run_test(size=(120, 32)) as pilot:
            assert not app.query_one("#execute", Button).disabled
            assert app.plan().cwd == project
            await pilot.press("f3")
            app.query_one("#project_path", Input).value = ""
            await pilot.pause()
            await pilot.press("f3")
            assert app.query_one("#execute", Button).disabled
            assert str(app.query_one("#project", Static).content) == "No project selected"
            assert "demo" not in str(app.query_one("#context", Static).content)
            assert not app.form.read().environment

    asyncio.run(scenario())
