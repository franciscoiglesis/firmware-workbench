import asyncio
import os
import sys
from pathlib import Path

import pytest
from textual.widgets import Checkbox, Input, Select, Static

from firmware_workbench.app import Workbench
from firmware_workbench.commands import Settings
from firmware_workbench.dialogs import Confirm, Guide, PortPicker
from firmware_workbench.profiles import Profiles


def screen_text(app):
    return "\n".join(line.text for line in app.screen._compositor.render_strips())


def test_command_flow(tmp_path, monkeypatch):
    script = tmp_path / "tool.py"
    script.write_text("import sys\nprint('called', *sys.argv[1:])\nprint('note',file=sys.stderr)\n")

    async def scenario():
        app = Workbench(tmp_path / "profiles.json", script)
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.press("down", "down", "down", "down", "down", "tab")
            assert app.command == "build-upload"
            assert app.focused.id == "port"
            await pilot.press("f5")
            assert not app.has_output
            monkeypatch.setattr(
                "serial.tools.list_ports.comports",
                lambda: [("COM7", "USB UART", "USB VID:PID=2341:1234")],
            )
            await pilot.click("#pick-port")
            assert isinstance(app.screen, PortPicker)
            await pilot.press("home", "enter")
            assert app.query_one("#port", Input).value == "COM7"
            await pilot.press("f5")
            assert isinstance(app.screen, Confirm)
            assert "COM7" in screen_text(app)
            await pilot.press("enter")
            assert not app.has_output
            await pilot.click("#dry_run")
            app.query_one("#log_level", Select).value = "INFO"
            await pilot.pause()
            assert "Dry run   F5" in screen_text(app)
            await pilot.press("f5")
            await app.workers.wait_for_complete()
            data = "\n".join(app.console_log.lines)
            assert "called build-upload --port=COM7 --log-level=INFO --dry-run" in data
            assert "note" in data
            await pilot.press("f7")
            assert app.expanded and "Exit 0" in screen_text(app)
            await pilot.press("escape", "end", "tab", "enter", "down", "enter", "f5")
            await app.workers.wait_for_complete()
            assert "called help status" in "\n".join(app.console_log.lines)
            await pilot.resize_terminal(124, 36)
            await pilot.press("f1")
            assert isinstance(app.screen, Guide)
            await pilot.press("escape", "f2", "up", "space")
            app.query_one("#dry_run", Checkbox).value = False
            await pilot.press("f5")
            assert isinstance(app.screen, Confirm)
            await pilot.click("#confirm")
            await app.workers.wait_for_complete()
            assert "called clean" in "\n".join(app.console_log.lines)

    asyncio.run(scenario())


def test_settings_save_reload_and_defaults(tmp_path):
    path = tmp_path / "settings.json"

    async def scenario():
        app = Workbench(path, Path(__file__))
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.press("f3")
            assert "Quiet" in screen_text(app) and "Dry run" in screen_text(app)
            app.query_one("#port", Input).value = "COM4"
            app.query_one("#debug_port", Input).value = "COM6"
            app.query_one("#upload_speed", Input).value = "57600"
            app.query_one("#debug_baud", Select).value = "9600"
            app.query_one("#log_level", Select).value = "TRACE"
            app.query_one("#verbose", Checkbox).value = True
            await pilot.press("f4", "d", "e", "s", "k", "enter")
            await pilot.pause()
            saved = Profiles.read(path)
            assert saved.active == "desk"
            assert saved.items["desk"] == app.form.read()
            assert not app.dirty()
            await pilot.click("#defaults")
            assert not app.form.read().port
            await pilot.click("#load")
            assert isinstance(app.screen, Confirm)
            await pilot.click("#confirm")
            assert app.form.read().port == "COM4"
            await pilot.press("f3", "down", "down", "down", "down")
            assert "--log-level=TRACE" in app.plan().preview
            assert "--debug-baud=9600" in app.plan().preview
            assert "--verbose" in app.plan().preview
            assert "COM4" not in app.plan().preview
        other = Workbench(path)
        async with other.run_test(size=(120, 32)) as pilot:
            assert other.form.read() == saved.items["desk"]
            await pilot.press("f3")
            other.query_one("#saved", Select).value = "Default"
            await pilot.click("#load")
            assert Profiles.read(path).active == "Default"
            assert not other.form.read().verbose

    asyncio.run(scenario())


def test_failure_and_config_recovery(tmp_path):
    config = tmp_path / "profiles.json"
    config.write_text("{bad")
    script = tmp_path / "tool.py"
    script.write_text("import sys\nprint('[red]failure',file=sys.stderr)\nsys.exit(17)")

    async def scenario():
        app = Workbench(config, script)
        async with app.run_test() as pilot:
            assert isinstance(app.screen, Confirm)
            await pilot.press("escape", "f4", "f5")
            await app.workers.wait_for_complete()
            assert "Exit 17" in str(app.query_one("#exit", Static).content)
            assert "[red]failure" in app.console_log.lines
            assert config.read_text() == "{bad"

    asyncio.run(scenario())


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Uses a Linux pseudo-terminal")
def test_interrupt_real_uart_monitor(tmp_path):
    import pty
    import termios

    (tmp_path / "platformio.ini").write_text("[env:demo]\nplatform = native\n")

    async def scenario():
        master, slave = pty.openpty()
        original = termios.tcgetattr(slave)
        target = tmp_path / "capture.bin"
        app = Workbench(tmp_path / "profiles.json", project=tmp_path)
        try:
            async with app.run_test(size=(80, 24)) as pilot:
                app.menu.highlighted = list(app.catalog).index("monitor")
                app.query_one("#debug_port", Input).value = os.ttyname(slave)
                app.query_one("#output", Input).value = str(target)
                await pilot.pause()
                assert app.command == "monitor"
                await pilot.press("f5")
                async with asyncio.timeout(5):
                    while "Monitoring" not in "\n".join(app.console_log.lines):
                        await asyncio.sleep(0.02)
                message = b"BOOT [red] \xff\x1b[31mUART\x1b[0m\n"
                os.write(master, message)
                async with asyncio.timeout(5):
                    while "UART" not in "\n".join(app.console_log.lines):
                        await asyncio.sleep(0.02)
                await pilot.press("f5", "ctrl+q")
                assert app.job and "Stop" in str(app.query_one("#status", Static).content)
                await pilot.press("f6")
                await asyncio.wait_for(app.workers.wait_for_complete(), timeout=5)
                assert "Stopped" in str(app.query_one("#exit", Static).content)
                assert app.job is None
                assert target.read_bytes() == message
                assert termios.tcgetattr(slave) == original
                assert "\x1b" not in "\n".join(app.console_log.lines)
                await pilot.press("f5")
                assert app.job is None and "already exists" in screen_text(app)
        finally:
            os.close(master)
            os.close(slave)

    asyncio.run(scenario())


def test_command_completes_during_help(tmp_path):
    script = tmp_path / "tool.py"
    script.write_text("import time\ntime.sleep(.5)\nprint('finished')")

    async def scenario():
        app = Workbench(tmp_path / "profiles.json", script)
        async with app.run_test() as pilot:
            await pilot.press("f5", "f1")
            assert isinstance(app.screen, Guide)
            await app.workers.wait_for_complete()
            assert isinstance(app.screen, Guide)
            await pilot.press("escape")
            assert "Exit 0" in screen_text(app)
            assert "finished" in app.console_log.lines

    asyncio.run(scenario())


def test_neutral_console_title(tmp_path):
    async def scenario():
        app = Workbench(tmp_path / "config.json")
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.pause()
            header = screen_text(app).splitlines()[0]
            context = "External script" if app.initial.driver == "script" else "PIO · Select target"
            assert " ".join(header.split()) == f"━●━ Firmware Workbench {context} ◇ Default"

    asyncio.run(scenario())


def test_header_tracks_project_in_settings_and_console(tmp_path):
    first = tmp_path / "Board [A]"
    first.mkdir()
    ini = first / "platformio.ini"
    ini.write_text("[env:demo]\n")
    second = tmp_path / "Board B"
    second.mkdir()
    (second / "platformio.ini").write_text("[env:other]\n")

    async def scenario():
        app = Workbench(tmp_path / "config.json", project=ini)
        async with app.run_test(size=(120, 32)) as pilot:
            header = screen_text(app).splitlines()[0]
            assert "Board [A]" in header and "demo" in header
            assert not app.dirty()
            await pilot.resize_terminal(80, 24)
            await pilot.press("f3")
            app.query_one("#project_path", Input).value = str(second)
            await pilot.pause()
            header = screen_text(app).splitlines()[0]
            assert "Board B" in header and "other" in header and "Board [A]" not in header
            assert app.dirty()
            app.query_one("#dry_run", Checkbox).value = True
            await pilot.press("f3", "f5")
            await app.workers.wait_for_complete()
            await pilot.press("f7")
            await pilot.resize_terminal(64, 24)
            await pilot.pause()
            assert app.expanded and "Board B" in screen_text(app).splitlines()[0]

    asyncio.run(scenario())


def test_local_session_protects_saved_profile(tmp_path, monkeypatch):
    path = tmp_path / "settings.json"
    tool = tmp_path / "Previous" / "build.py"
    tool.parent.mkdir()
    tool.touch()
    saved = Settings(script=str(tool), port="COM7")
    Profiles.initial().save(path, "Bench", saved)
    before = path.read_bytes()
    current = tmp_path / "Local"
    current.mkdir()
    (current / "platformio.ini").write_text("[env:demo]\n")
    monkeypatch.chdir(current)

    async def scenario():
        app = Workbench(path)
        async with app.run_test(size=(120, 36)) as pilot:
            assert app.plan().cwd == current and not app.dirty()
            header = screen_text(app).splitlines()[0]
            assert "Local" in header and "Bench" not in header
            await pilot.press("f4")
            assert app.screen.query_one("#name", Input).value == ""
            app.screen.query_one("#name", Input).value = "Bench"
            await pilot.press("enter")
            assert isinstance(app.screen, Confirm)
            await pilot.press("escape")
            assert path.read_bytes() == before
            await pilot.press("f4", "n", "e", "w", "enter")
            assert not app.dirty()
            profiles = Profiles.read(path)
            assert profiles.active == "new"
            assert profiles.items["new"] == app.form.read()
            assert profiles.items["Bench"] == saved
            await pilot.press("f3")
            app.query_one("#saved", Select).value = "Bench"
            await pilot.click("#load")
            assert app.form.read() == saved
            header = screen_text(app).splitlines()[0]
            assert "Previous" in header and "Bench" in header and "Local" not in header

    asyncio.run(scenario())
