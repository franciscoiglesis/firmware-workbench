import asyncio

from firmware_workbench.app import Workbench
from firmware_workbench.ports import serial_ports


def rendered(app):
    return "\n".join(line.text for line in app.screen._compositor.render_strips())


def test_valid_ports_only(monkeypatch):
    ports = [("COM1", "Good", "USB VID:PID=0424:0199"), ("COM1", "Good", "abc")]
    for i, invalid in enumerate(
        [None, "  ", "N/A", "n/a", "Unknown", "-", "none", "NULL", "invalid", "n.a.", "\x1b[31m"]
    ):
        ports.extend([(f"COM{i + 2}", invalid, "hw"), (f"COM{i + 22}", "reader", invalid)])
    monkeypatch.setattr("serial.tools.list_ports.comports", lambda: ports)
    assert serial_ports() == ["COM1"]
    ports.clear()
    assert not serial_ports()


def test_filtered_script_listing(tmp_path):
    tool = tmp_path / "script.py"
    tool.write_text(
        "print('COM6\\n----\\nHardware ID: n/a\\nDescription: bad\\nCOM5\\n----\\nHardware ID: abc\\nDescription: Probe')"
    )

    async def scenario():
        app = Workbench(tmp_path / "prefs.json", script=tool)
        async with app.run_test() as pilot:
            await pilot.press("down", "f5")
            await app.workers.wait_for_complete()
            data = "\n".join(app.console_log.lines)
            assert "COM6" not in data and "COM5" in data and "Probe" in data

    asyncio.run(scenario())


def test_confirm_per_action_and_project(tmp_path):
    from firmware_workbench.dialogs import Confirm

    tool = tmp_path / "tool.py"
    tool.write_text("print('cleaned')")
    other = tmp_path / "other.py"
    other.touch()
    path = tmp_path / "profiles.json"

    async def scenario():
        for script, config, skip in [
            (tool, path, False),
            (other, path, False),
            (tool, tmp_path / "alt.json", False),
            (tool, path, True),
        ]:
            app = Workbench(config, script=script)
            async with app.run_test(size=(80, 24)) as pilot:
                await pilot.press("end", "up", "f5")
                if not skip:
                    assert isinstance(app.screen, Confirm)
                    assert "Do not ask again for this project" in rendered(app)
                    await pilot.click("#remember")
                    await pilot.press("escape", "f5")
                    assert isinstance(app.screen, Confirm)
                    assert not app.screen.query_one("#remember").value
                    await pilot.click("#remember")
                    await pilot.click("#confirm")
                await app.workers.wait_for_complete()
                assert "cleaned" in app.console_log.lines or script == other
                app.menu.highlighted = list(app.catalog).index("fuses")
                app.query_one("#port").value = "COM7"
                await pilot.press("f5")
                assert isinstance(app.screen, Confirm) and not app.screen.query("#remember")
                await pilot.press("escape")
                if skip:
                    await pilot.press("f3")
                    await pilot.click("#reset-confirmations")
                    await pilot.press("f3", "end", "up", "f5")
                    assert isinstance(app.screen, Confirm)
        assert not path.exists()

    asyncio.run(scenario())


def test_console_shortcut_shows_commands_and_accepts_real_keys(tmp_path):
    (tmp_path / "platformio.ini").write_text("[env:demo]\n")

    async def scenario():
        app = Workbench(tmp_path / "prefs.json", project=tmp_path)
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.press("ctrl+k")
            assert app.focused.id == "prompt"
            assert "pwd" in rendered(app) and "Esc" in rendered(app)
            assert not app.has_output
            await pilot.press("h", "e", "l", "p", "enter")
            assert "› help" in rendered(app) and "clear" in rendered(app)
            await pilot.press("escape")
            assert app.focused.id == "commands"
            previous = list(app.console_log.lines)
            await pilot.press("f3")
            app.query_one("#port").value = "COM33"
            await pilot.press("ctrl+k")
            assert app.focused.id == "prompt" and app.form.read().port == "COM33"
            assert app.console_log.lines == previous
            await pilot.press("p", "w", "d", "enter")
            assert str(tmp_path) in app.console_log.lines
            await pilot.press("escape")
            await pilot.click("#prompt")
            assert app.focused.id == "prompt" and "Esc" in rendered(app)

    asyncio.run(scenario())


def test_menu_slash_is_a_console_shortcut_and_paths_still_work(tmp_path):
    (tmp_path / "platformio.ini").write_text("[env:demo]\n")
    (tmp_path / "src").mkdir()
    (tmp_path / "src/a").write_text("source file")

    async def scenario():
        app = Workbench(tmp_path / "prefs.json", project=tmp_path)
        async with app.run_test(size=(110, 30)) as pilot:
            await pilot.press("slash")
            assert app.focused.id == "prompt" and not app.focused.value
            await pilot.press("c", "a", "t", "space", "s", "r", "c", "slash", "a", "enter")
            assert "source file" in rendered(app)
            await pilot.press("escape", "f1", "ctrl+k")
            assert app.screen.query(".dialog")

    asyncio.run(scenario())


def test_internal_prompt(tmp_path, monkeypatch):
    root = tmp_path / "workspace"
    root.mkdir()
    (root / "platformio.ini").write_text("[env:prod]\n")
    (root / "a b.txt").write_text("Safe\x1b[31m output\x00\n")
    (root / "large").write_bytes(b"0" * 100000 + b"over-limit")
    (tmp_path / "secret").write_text("PRIVATE")
    (root / "link").symlink_to(tmp_path, target_is_directory=True)
    (root / "inside").symlink_to(root / "a b.txt")
    monkeypatch.setattr(
        "serial.tools.list_ports.comports", lambda: [("COM7", "UART", "hw"), ("COM9", "n/a", "n/a")]
    )

    async def scenario():
        app = Workbench(tmp_path / "cfg.json", project=root)
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.press("ctrl+k")
            assert app.focused.id == "prompt"
            prompt = app.focused

            async def run(line):
                prompt.value = line
                await pilot.press("enter")
                return "\n".join(app.console_log.lines)

            assert "a b.txt" in await run("ls")
            assert str(root) in await run("pwd")
            assert "prod" in await run("status")
            data = await run("ports")
            assert "COM7" in data and "COM9" not in data
            data = await run('cat "a b.txt"')
            assert "Safe" in data and "output" in data and "\x1b" not in data and "\x00" not in data
            await pilot.press("up")
            assert prompt.value == 'cat "a b.txt"'
            for line in [
                "sudo id",
                "sh",
                "cat ../secret",
                "cat /etc/passwd",
                "cat link/secret",
                "cat inside",
                "ls | sh",
                "pwd; touch bad",
                "cat $(id)",
                "ls > out",
            ]:
                await run("clear")
                data = await run(line)
                assert "Error" in data and "PRIVATE" not in data and "Safe" not in data
            assert "over-limit" not in await run("cat large")
            assert not await run("clear")
            assert not app.dirty() and not app.history_path.exists()
            await pilot.press("escape")
            assert app.focused.id == "commands"

    asyncio.run(scenario())


async def until(condition, timeout=4):
    async with asyncio.timeout(timeout):
        while not condition():
            await asyncio.sleep(0.01)


def test_streamed_progress_and_scroll(tmp_path):
    (tmp_path / "platformio.ini").write_text("[env:demo]\nupload_protocol=custom\n")
    tool = tmp_path / ".venv/bin/pio"
    tool.parent.mkdir(parents=True)
    tool.write_text("""#!/usr/bin/env python
import os, time
from pathlib import Path
print("start", flush=True)
print("x\\n"*100, flush=True)
if os.getenv("PLATFORMIO_FORCE_ANSI")=="true":
    print("\\x1b[",end="",flush=True)
    time.sleep(.08)
    print("32mWriting | #### 20%\\x1b[0m",end="", flush=True)
else:
    print("buffered",flush=True)
for i in range(200):
    if Path("go").exists(): break
    time.sleep(.025)
print("\\rWriting | ######## 80%",end="", flush=True)
time.sleep(.6)
print("\\rWriting | ########## 100%")
""")
    tool.chmod(0o755)

    async def scenario():
        app = Workbench(tmp_path / "config.json", project=tmp_path)
        async with app.run_test(size=(120, 32)) as pilot:
            app.menu.highlighted = list(app.catalog).index("build-upload")
            await pilot.press("f5")
            await pilot.click("#confirm")
            await until(lambda: "start" in app.console_log.lines)
            try:
                await pilot.pause(0.35)
                assert app.job and "20%" in rendered(app)
                assert "32mWriting" not in rendered(app)
                app.console_log.scroll_home(animate=False)
                await pilot.pause()
                assert app.console_log.scroll_y == 0
            finally:
                (tmp_path / "go").touch()
            await pilot.pause(0.35)
            assert "80%" in rendered(app) and app.job
            await app.workers.wait_for_complete()
            await pilot.pause()
            assert "100%" in rendered(app) and app.console_log.is_vertical_scroll_end

    asyncio.run(scenario())


def test_follow_and_clear_active_monitor(tmp_path):
    import os
    import pty

    (tmp_path / "platformio.ini").write_text("[env:demo]\n")
    capture = tmp_path / "capture"

    async def scenario():
        master, slave = pty.openpty()
        app = Workbench(tmp_path / "config.json", project=tmp_path)
        try:
            async with app.run_test(size=(80, 24)) as pilot:
                app.menu.highlighted = list(app.catalog).index("monitor")
                app.query_one("#debug_port").value = os.ttyname(slave)
                app.query_one("#output").value = str(capture)
                await pilot.press("f5")
                await until(lambda: "Monitoring" in "\n".join(app.console_log.lines))
                assert app.query("#live-follow") and app.query_one("#live-follow").value
                os.write(master, b"msg\n" * 80)
                await until(lambda: app.console_log.lines.count("msg") == 80)
                await pilot.pause()
                assert app.console_log.is_vertical_scroll_end
                await pilot.click("#live-follow")
                assert "already exists" not in rendered(app)
                old = app.console_log.scroll_y
                os.write(master, b"next\n" * 60)
                await until(lambda: app.console_log.lines.count("next") == 60)
                await pilot.pause()
                assert old == app.console_log.scroll_y
                await pilot.press("f7")
                await pilot.click("#live-follow")
                assert app.console_log.is_vertical_scroll_end
                await pilot.click("#clear")
                assert not app.console_log.lines and app.job
                os.write(master, b"after\n")
                await until(lambda: "after" in app.console_log.lines)
                await pilot.press("ctrl+l")
                assert not app.console_log.lines
                assert capture.read_bytes() == b"msg\n" * 80 + b"next\n" * 60 + b"after\n"
                await pilot.click("#send")
                assert os.ttyname(slave) in rendered(app)
                await pilot.press("escape")
        finally:
            if app.job:
                await app.job.stop()
            os.close(master)
            os.close(slave)

    asyncio.run(scenario())


def test_live_reconnect_preserves_binary_capture(tmp_path):
    import os
    import pty

    (tmp_path / "platformio.ini").write_text("[env:demo]\n")
    capture = tmp_path / "rx"

    async def scenario():
        master, slave = pty.openpty()
        app = Workbench(tmp_path / "config.json", project=tmp_path)
        try:
            async with app.run_test() as pilot:
                app.menu.highlighted = list(app.catalog).index("monitor")
                app.query_one("#debug_port").value = os.ttyname(slave)
                app.query_one("#output").value = str(capture)
                await pilot.press("f5")
                await until(lambda: "Monitoring" in "\n".join(app.console_log.lines))
                os.write(master, b"one\xff")
                await until(lambda: capture.read_bytes() == b"one\xff")
                assert not app.query("#recover-live")
                await pilot.press("f2", "home", "down", "down", "f5")
                assert app.command == "recover"
                assert app.screen.query_one("#usb-reset").disabled
                await pilot.click("#reconnect")
                assert not app.screen.query("#remember")
                await pilot.click("#confirm")
                await until(lambda: "Reconnected" in "\n".join(app.console_log.lines))
                await app.job.send(b"\0\0test")
                assert (
                    await asyncio.wait_for(asyncio.to_thread(os.read, master, 6), 2) == b"\0\0test"
                )
                os.write(master, b"two\0")
                await until(lambda: capture.read_bytes() == b"one\xfftwo\0")
                await pilot.press("f6")
                await app.workers.wait_for_complete()
        finally:
            if app.job:
                await app.job.stop()
            os.close(master)
            os.close(slave)

    asyncio.run(scenario())


def test_recovery_unrecognized_port_and_dry_run(tmp_path):
    (tmp_path / "platformio.ini").write_text("[env:demo]\n")

    async def scenario():
        app = Workbench(tmp_path / "prefs.json", project=tmp_path)
        async with app.run_test() as pilot:
            app.menu.highlighted = list(app.catalog).index("upload")
            app.query_one("#port").value = "/dev/does-not-exist"
            await pilot.pause()
            assert not app.query("#recover")
            await pilot.press("home", "down", "down", "f5")
            assert app.command == "recover"
            assert app.screen.query_one("#usb-reset").disabled
            assert app.screen.query_one("#reconnect").disabled
            await pilot.press("escape")
            app.query_one("#dry_run").value = True
            await pilot.pause()
            assert app.query_one("#execute").disabled
            await pilot.press("f5")
            assert not app.screen.query("#usb-reset")

    asyncio.run(scenario())


def test_project_console_requires_valid_project(tmp_path):
    import pytest

    from firmware_workbench.commands import Settings
    from firmware_workbench.console import command

    (tmp_path / "secret").write_text("private")
    with pytest.raises(ValueError, match="project"):
        command("cat secret", Settings(project=str(tmp_path)))


def test_console_project_queries_and_bounded_text_tools(tmp_path):
    import pytest

    from firmware_workbench import __version__
    from firmware_workbench.commands import Settings
    from firmware_workbench.console import LIMIT, command

    (tmp_path / "platformio.ini").write_text("[env:dev]\nextra_scripts=pre:hook.py\n[env:prod]\n")
    (tmp_path / "hook.py").write_text("raise RuntimeError('must not run')")
    path = tmp_path / "log file"
    path.write_text("\n".join(f"Item {i}" for i in range(15)) + "\nA.B\nA!B\n")
    settings = Settings(project=str(tmp_path), environment="dev")
    assert __version__ in command("version", Settings())
    assert command("envs", settings).splitlines() == ["* dev", "  prod"]
    assert command('head "log file"', settings).splitlines() == [f"Item {i}" for i in range(10)]
    assert command('tail -n 2 "log file"', settings) == "A.B\nA!B"
    assert command('head -n 1 "log file"', settings) == "Item 0"
    assert command('grep -i "item 13" "log file"', settings) == "Item 13"
    assert command('grep A.B "log file"', settings) == "A.B"
    assert command('grep absent "log file"', settings) == "No matches."
    assert command('stat "log file"', settings) == f"{path.stat().st_size} bytes"
    for name in ("version", "envs", "head", "tail", "grep", "stat"):
        assert name in command("help", Settings())
    (tmp_path / "large").write_text("start\n" + "x\n" * LIMIT + "final\n")
    assert command("tail -n 1 large", settings) == "final"
    assert "final" not in command("grep final large", settings)
    assert "truncated" in command("grep final large", settings)
    assert len(command("head -n 100 large", settings).splitlines()) == 100
    for line in ("head -n -1 large", "tail -n 0 large", "tail -f large", "grep -r x ."):
        with pytest.raises(ValueError):
            command(line, settings)


def test_all_console_file_queries_reject_unsafe_paths(tmp_path):
    import os

    import pytest

    from firmware_workbench.commands import Settings
    from firmware_workbench.console import command

    root = tmp_path / "station"
    root.mkdir()
    (root / "platformio.ini").write_text("[env:demo]\n")
    outside = tmp_path / "secret"
    outside.write_text("private")
    (root / "link").symlink_to(outside)
    (root / "dir").symlink_to(tmp_path, target_is_directory=True)
    (root / "hardlink").hardlink_to(outside)
    os.mkfifo(root / "pipe")
    settings = Settings(project=str(root))
    for query in ("cat", "head", "tail -n 1", "grep private", "stat"):
        for name in (
            "link",
            "dir/secret",
            "hardlink",
            "pipe",
            "../secret",
            str(outside),
            "/etc/passwd",
        ):
            with pytest.raises((OSError, ValueError)):
                command(f"{query} {name}", settings)
    for line in ("grep hi data | sh", "tail $(pwd)", "head data > copy", "stat data; id"):
        with pytest.raises(ValueError):
            command(line, settings)


def test_persistent_port_alias_preserves_metadata(tmp_path, monkeypatch):
    from pathlib import Path

    from firmware_workbench.ports import adapters

    node = tmp_path / "ttyUSB4"
    node.touch()
    link = tmp_path / "board"
    link.symlink_to(node)
    monkeypatch.setattr(Path, "glob", lambda path, pattern: [link])
    monkeypatch.setattr(
        "serial.tools.list_ports.comports",
        lambda: [(str(node), "UART", "hw"), (str(link), "UART", "hw")],
    )
    assert adapters() == {str(link): ("UART", "hw")}


def test_build_scroll_after_pruning_and_final_resize(tmp_path):
    tool = tmp_path / "build.py"
    tool.write_text("print('x\\n'*6000+'last line')")

    async def scenario():
        app = Workbench(tmp_path / "config.json", script=tool)
        async with app.run_test(size=(80, 24)) as pilot:
            app.menu.highlighted = list(app.catalog).index("build")
            await pilot.press("f5")
            await app.workers.wait_for_complete()
            await pilot.pause()
            assert len(app.console_log.lines) == 5000
            assert "last line" in rendered(app)

    asyncio.run(scenario())


def test_small_monitor_controls_and_follow_preference(tmp_path):
    import os
    import pty

    (tmp_path / "platformio.ini").write_text("[env:demo]\n")
    path = tmp_path / "config.json"

    async def scenario():
        master, slave = pty.openpty()
        app = Workbench(path, project=tmp_path)
        try:
            async with app.run_test(size=(110, 24)) as pilot:
                app.menu.highlighted = list(app.catalog).index("monitor")
                app.query_one("#debug_port").value = os.ttyname(slave)
                await pilot.pause()
                await pilot.click("#follow")
                await pilot.press("f4", "t", "e", "s", "t", "enter", "f5")
                await until(lambda: "Monitoring" in "\n".join(app.console_log.lines))
                assert not app.query_one("#live-follow").value
                assert "Recover USB" in rendered(app) and "Follow output" in rendered(app)
                await pilot.press("f6")
                await app.workers.wait_for_complete()
            assert not Workbench(path).initial.follow
        finally:
            if app.job:
                await app.job.stop()
            os.close(master)
            os.close(slave)

    asyncio.run(scenario())
