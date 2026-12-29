"""The workbench must never choose an unrelated checkout on the user's behalf."""

import asyncio
import json
import os
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest
from textual.widgets import Button, Input, Static

from firmware_workbench.app import Workbench
from firmware_workbench.commands import Settings
from firmware_workbench.profiles import Profiles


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
from firmware_workbench.profiles import Profiles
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
            app.query_one("#driver").value = "script"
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
    assert explicit.initial.driver == "script" and explicit.initial.script == str(script)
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


@pytest.mark.parametrize(
    "contents", ["", "malformed", "[platformio]\n", "[env:]\n", "[env:bad]\ninvalid"]
)
def test_invalid_local_project_leaves_target_empty(workspace, contents):
    (workspace.parent / "platformio.ini").write_text(contents)
    assert Workbench(workspace).initial == Settings(driver="pio", script="")
    assert not workspace.exists()


@pytest.mark.parametrize(
    ("contents", "expected"),
    [
        ("[env:local]\nplatform = native\n", "local"),
        ("[env:one]\n[env:two]\n", ""),
        ("[platformio]\ndefault_envs = two\n[env:one]\n[env:two]\n", "two"),
    ],
)
def test_only_the_local_platformio_project_is_detected(workspace, contents, expected, monkeypatch):
    monkeypatch.delenv("PLATFORMIO_DEFAULT_ENVS", raising=False)
    (workspace.parent / "platformio.ini").write_text(contents)
    (workspace.parent / "utool.py").touch()
    assert Workbench(workspace).initial == Settings(
        driver="pio", project=str(workspace.parent), environment=expected, script=""
    )
    assert not workspace.exists()


def test_explicit_selection_takes_precedence(workspace):
    (workspace.parent / "platformio.ini").write_text("[env:local]\n")
    script = workspace.parent / "custom.py"
    script.touch()
    assert Workbench(workspace, script=script).initial == Settings(script=str(script))
    project = workspace.parent / "explicit"
    assert Workbench(workspace, project=project).initial == Settings(
        driver="pio", project=str(project)
    )
    saved = Settings(driver="pio", project=str(project), environment="chosen", port="COM7")
    Profiles.initial().save(workspace, "Bench", saved)
    assert Workbench(workspace, project=project).initial == saved
    assert Workbench(workspace, project=project, environment="release").initial == replace(
        Settings(driver="pio", project=str(project)), environment="release"
    )
    assert Workbench(workspace, script=script).initial == Settings(script=str(script))
    assert Profiles.read(workspace).items["Bench"] == saved


@pytest.mark.parametrize("ini", [None, "broken", "[platformio]\n"])
def test_saved_profile_is_the_fallback(workspace, ini):
    saved = Settings(script=str(workspace.parent / "tool.py"), port="COM8")
    Profiles.initial().save(workspace, "Bench", saved)
    if ini is not None:
        (workspace.parent / "platformio.ini").write_text(ini)
    assert Workbench(workspace).initial == saved


@pytest.mark.parametrize("driver", ["pio", "script"])
def test_launch_in_another_project_is_clean(workspace, driver):
    saved = Settings(
        driver=driver,
        project=str(workspace.parent / "previous"),
        environment="previous",
        script=str(workspace.parent / "previous" / "utool.py"),
        port="COM7",
        debug_port="COM9",
        upload_speed="57600",
        baud="9600",
        log_level="DEBUG",
        output="old.log",
        verbose=True,
        dry_run=True,
    )
    Profiles.initial().save(workspace, "Bench", saved)
    before = workspace.read_bytes()
    (workspace.parent / "platformio.ini").write_text("[env:local]\n")
    assert Workbench(workspace).initial == Settings(
        driver="pio", project=str(workspace.parent), environment="local"
    )
    other = workspace.parent / "other"
    assert Workbench(workspace, project=other, environment="test").initial == Settings(
        driver="pio", project=str(other), environment="test"
    )
    script = other / "utool.py"
    assert Workbench(workspace, script=script).initial == Settings(script=str(script))
    assert workspace.read_bytes() == before


def test_same_project_restores_its_profile_by_resolved_path(workspace, monkeypatch):
    monkeypatch.delenv("PLATFORMIO_DEFAULT_ENVS", raising=False)
    ini = workspace.parent / "platformio.ini"
    ini.write_text("[platformio]\ndefault_envs = one\n[env:one]\n[env:two]\n")
    saved = Settings(driver="pio", project=str(ini), environment="two", port="COM7", baud="9600")
    Profiles.initial().save(workspace, "Bench", saved)
    assert Workbench(workspace).initial == saved
    assert Workbench(workspace, project=Path(".")).initial == saved
    assert Workbench(workspace, project=ini, environment="one").initial == replace(
        Settings(driver="pio", project=str(ini.parent)), environment="one"
    )


def test_explicit_script_reuses_only_the_same_script(workspace):
    script = workspace.parent / "utool.py"
    saved = Settings(script=str(script), port="COM7", debug_port="COM9")
    Profiles.initial().save(workspace, "Bench", saved)
    (workspace.parent / "platformio.ini").write_text("[env:local]\n")
    assert Workbench(workspace, script=Path("utool.py")).initial == saved
    other = script.with_name("other.py")
    assert Workbench(workspace, script=other).initial == Settings(script=str(other))


def test_saved_relative_path_does_not_follow_the_launch_directory(workspace, monkeypatch):
    (workspace.parent / "platformio.ini").write_text("[env:demo]\n")
    saved = Settings(driver="pio", project=".", environment="demo", port="COM7")
    Profiles.initial().save(workspace, "Bench", saved)
    other = workspace.parent / "other"
    other.mkdir()
    (other / "platformio.ini").write_text("[env:demo]\n")
    monkeypatch.chdir(other)
    assert Workbench(workspace).initial == Settings(
        driver="pio", project=str(other), environment="demo"
    )
    (other / "platformio.ini").unlink()
    assert Workbench(workspace).initial == replace(saved, project=str(workspace.parent))


def test_old_config_is_read_but_never_modified_by_migration(workspace, monkeypatch):
    base = workspace.parent / "config"
    monkeypatch.setenv("XDG_CONFIG_HOME", str(base))
    old = base / "firmware-build-flash-monitor/profiles.json"
    profile = Settings(driver="pio", project=str(workspace.parent / "board"), port="COM7")
    Profiles.initial().save(old, "Desk", profile)
    before = old.read_bytes()
    app = Workbench()
    assert app.initial == profile
    assert app.path == base / "firmware-workbench/profiles.json"
    assert not app.path.exists()
    app.profiles.save(app.path, "Two", replace(profile, port="COM8"))
    assert Workbench().initial.port == "COM8"
    assert old.read_bytes() == before


def test_script_compatibility_is_an_optional_adapter(workspace):
    script = workspace.parent / "my-build.py"
    script.touch()
    workspace.write_text(
        json.dumps(
            {
                "version": 1,
                "active": "RC4",
                "profiles": {"RC4": {"driver": "utool", "script": str(script), "port": "COM7"}},
            }
        )
    )
    app = Workbench(workspace)
    assert Settings().driver == "pio"
    assert app.initial.driver == "script"
    assert app.initial.plan("build-upload").args == ("build-upload", "--port=COM7")
    assert app.initial.catalog["help"].title == "CLI help"
    assert "utool" not in app.initial.catalog["help"].description
    assert json.loads(workspace.read_text())["profiles"]["RC4"]["driver"] == "utool"
