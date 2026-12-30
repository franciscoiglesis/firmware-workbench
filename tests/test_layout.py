"""Visible controls, keyboard workflows and viewport changes in the workbench."""

import asyncio
from contextlib import asynccontextmanager

import pytest
from textual.widgets import Button

from firmware_workbench.app import Workbench
from firmware_workbench.recovery import Recovery
from firmware_workbench.runner import Job


def rows(app):
    return [line.text.rstrip() for line in app.screen._compositor.render_strips()]


def rendered(app):
    return "\n".join(rows(app))


async def select(app, pilot, name):
    app.menu.highlighted = app.menu.get_option_index(name)
    await pilot.pause()
    assert app.command == name


@pytest.fixture
def app(tmp_path):
    project = tmp_path / "Station"
    project.mkdir()
    (project / "platformio.ini").write_text(
        "[platformio]\ndefault_envs = dev\n[env]\nupload_protocol=custom\n[env:dev]\n[env:prod]\n"
    )
    return Workbench(tmp_path / "config.json", project=project)


@asynccontextmanager
async def running(app, pilot, monkeypatch, name="monitor", long_port=False):
    finish = asyncio.Event()
    ready = asyncio.Event()

    async def stream(job, display):
        display("".join(f"Sample {i:03d}\n" for i in range(100)))
        ready.set()
        await finish.wait()
        return 0

    monkeypatch.setattr(Job, "execute", stream)
    await select(app, pilot, name)
    if name == "monitor":
        app.query_one("#debug_port").value = (
            "/dev/serial/by-id/usb-Silicon_Labs_CP2102_USB_to_UART_Bridge_Controller_"
            "ABCDEF0123456789-if00-port0"
            if long_port
            else "/dev/ttyUSB0"
        )
    await pilot.press("f5")
    try:
        await asyncio.wait_for(ready.wait(), 3)
        await pilot.pause()
        yield
    finally:
        finish.set()
        await app.workers.wait_for_complete()


def test_monitor_breakpoint(app, monkeypatch):
    async def scenario():
        async with app.run_test(size=(109, 30)) as pilot:
            async with running(app, pilot, monkeypatch):
                await pilot.resize_terminal(110, 30)
                await pilot.pause()
                line = next(line for line in rows(app) if "Follow output" in line)
                assert "Clear" in line and "Send" in line

    asyncio.run(scenario())


def test_monitor_keeps_space_for_data(app, monkeypatch):
    async def scenario():
        async with app.run_test(size=(80, 30)) as pilot:
            async with running(app, pilot, monkeypatch, long_port=True):
                for width, height in [
                    (80, 30),
                    (80, 24),
                    (100, 30),
                    (109, 30),
                    (110, 30),
                    (120, 32),
                    (132, 36),
                    (160, 44),
                    (80, 24),
                ]:
                    await pilot.resize_terminal(width, height)
                    await pilot.pause()
                    text = rendered(app)
                    assert "Sample 099" in text and "Sample 093" in text
                    assert "Stop   F6" in text and "List ports" in text
                    assert "Follow output" in text and "Clear" in text and "Send" in text
                    assert "Recover USB" in text and text.count("Recover USB") == 1
                    assert app.query_one("#stop").region.height > 0
                    if width < 110:
                        assert "Capture file" not in text

    asyncio.run(scenario())


def test_follow_restored_after_expansion(app, monkeypatch):
    async def scenario():
        async with app.run_test(size=(80, 30)) as pilot:
            async with running(app, pilot, monkeypatch):
                assert "Sample 099" in rendered(app)
                await pilot.press("f7", "f7")
                assert "Sample 099" in rendered(app)
                await pilot.click("#live-follow")
                app.console_log.scroll_to(y=12, animate=False, immediate=True)
                await pilot.pause()
                top = app.console_log.scroll_y
                await pilot.press("f7", "f7")
                await pilot.resize_terminal(120, 32)
                app.write_output("Another line\n")
                await pilot.pause()
                assert app.console_log.scroll_y == top and "Another line" not in rendered(app)

    asyncio.run(scenario())


def test_monitor_follows_each_burst_before_the_next_frame(app, monkeypatch):
    async def scenario():
        async with app.run_test(size=(80, 24)) as pilot:
            async with running(app, pilot, monkeypatch):
                log = app.console_log
                await pilot.click("#clear")
                for end in ("one", "two"):
                    app.write_output("message\n" * 80 + end + "\n")
                    assert log.is_vertical_scroll_end
                    await pilot.pause()
                    assert end in rendered(app) and log.is_vertical_scroll_end

    asyncio.run(scenario())


def test_recovery_is_an_independent_menu_command(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("firmware_workbench.recovery.adapters", lambda: {})

    async def scenario(script):
        app = Workbench(tmp_path / "prefs.json", script=script)
        async with app.run_test(size=(80, 24)) as pilot:
            assert "Recover USB" in rendered(app)
            assert not app.query("#recover, #recover-live")
            await pilot.press("down", "down")
            assert app.command == "recover" and not isinstance(app.screen, Recovery)
            assert not app.query_one("#execute").disabled
            await pilot.press("f5")
            assert isinstance(app.screen, Recovery)
            assert app.screen.query_one("#reconnect").disabled
            await pilot.press("escape")
            assert app.focused is app.menu and not app.has_output
            await pilot.click("#execute")
            assert isinstance(app.screen, Recovery)
            await pilot.press("escape", "f3")
            assert "Recover USB" not in rendered(app)

    asyncio.run(scenario(None))
    tool = tmp_path / "script.py"
    tool.touch()
    asyncio.run(scenario(tool))


def test_recovery_blocked_during_build(app, monkeypatch):
    async def scenario():
        async with app.run_test(size=(120, 32)) as pilot:
            async with running(app, pilot, monkeypatch, "build"):
                assert "Recover USB" in rendered(app)
                await select(app, pilot, "recover")
                assert app.query_one("#execute", Button).disabled
                await pilot.press("f5")
                assert not isinstance(app.screen, Recovery)
                assert app.job.plan.command == "build"

    asyncio.run(scenario())


def test_running_job_keeps_its_context(app, monkeypatch):
    async def scenario():
        async with app.run_test(size=(120, 32)) as pilot:
            async with running(app, pilot, monkeypatch, "build"):
                preview = app.query_one("#preview").content
                await select(app, pilot, "monitor")
                assert preview == app.query_one("#preview").content
                assert "UART port." not in rendered(app)
                assert "Sample 099" in rendered(app)

    asyncio.run(scenario())


def test_validity_and_single_error(app):
    async def scenario():
        async with app.run_test(size=(80, 24)) as pilot:
            await select(app, pilot, "monitor")
            await pilot.press("f5")
            assert rendered(app).count("UART port.") == 1
            assert app.query_one("#execute").disabled and not app.job
            app.query_one("#debug_port").value = "COM1"
            await pilot.pause()
            assert not app.query_one("#execute").disabled
            app.query_one("#duration").value = "-2"
            await pilot.pause()
            assert app.query_one("#execute").disabled and "Duration" in rendered(app)
            await pilot.press("f3")
            app.query_one("#project_path").value = "/invalid/location"
            await pilot.press("f3")
            assert app.query_one("#execute").disabled
            assert "Cannot read" in rendered(app)

    asyncio.run(scenario())


def test_summary_and_full_preview(app):
    async def scenario():
        async with app.run_test(size=(120, 32)) as pilot:
            await select(app, pilot, "build-upload")
            app.query_one("#port").value = "COM77"
            await pilot.pause()
            text = rendered(app)
            assert "pio run" not in text and "Ctrl+P" in text
            assert text.count("Station") == 1 and "Flash unknown" not in text
            assert "SELECTED ENVIRONMENT" not in text
            assert app.query_one("#preview").region.height == 1
            await pilot.press("ctrl+p")
            preview = rendered(app)
            assert "pio run -e dev" in preview and "--upload-port=COM77" in preview
            assert not app.job and not app.has_output
            await pilot.press("escape")
            assert app.focused is app.menu
            await pilot.press("f5")
            text = rendered(app)
            assert "COM77" in text and "Do not ask again for this project" in text
            assert "pio run" not in text and "Details" in text
            await pilot.click("#details")
            assert "pio run" in rendered(app) and "--upload-port=COM77" in rendered(app)
            await pilot.press("escape", "escape")
            assert not app.job and not app.has_output

    asyncio.run(scenario())


def test_concise_help_and_contextual_keys(app):
    async def scenario():
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.pause()
            footer = rows(app)[-1]
            assert "Help" in footer and "Stop" not in footer
            assert "f9 F" not in footer or "f9 Files" in footer
            await pilot.press("f3")
            assert "Run" not in rows(app)[-1] and "Save" in rows(app)[-1]
            await pilot.press("f3", "f1")
            body = app.screen.query_one(".body")
            assert body.virtual_size.height <= 26
            content = str(body.query_one("Static").content)
            for key in ("F9", "F10", "Ctrl+P", "Ctrl+T", "Ctrl+K", "Ctrl+B", "Ctrl+L"):
                assert key in content

    asyncio.run(scenario())


def test_long_profile_always_indicates_dirty(app):
    async def scenario():
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.press("f4")
            app.screen.query_one("#name").value = "Production-Bench-Warehouse-North"
            await pilot.press("enter")
            app.query_one("#verbose").value = True
            await pilot.pause()
            assert "Production" in rows(app)[0] and "*" in rows(app)[0]
            assert "Station" in rows(app)[0] and "dev" in rows(app)[0]

    asyncio.run(scenario())


def test_old_output_and_clear(app):
    async def scenario():
        async with app.run_test(size=(120, 32)) as pilot:
            await select(app, pilot, "build")
            app.query_one("#dry_run").value = True
            await pilot.press("f5")
            await app.workers.wait_for_complete()
            await pilot.press("f3")
            app.query_one("#environment").value = "prod"
            await pilot.press("f3")
            assert "prod" in rows(app)[0]
            title = str(app.query_one("#job-title").content)
            assert "Station" in title and "dev" in title and "Build" in title
            await pilot.press("ctrl+l")
            assert not app.has_output and app.query_one("#overview").display
            assert "Exit 0" not in rendered(app)
            await pilot.press("ctrl+k")
            app.query_one("#prompt").value = "help"
            await pilot.press("enter")
            app.query_one("#prompt").value = "clear"
            await pilot.press("enter")
            assert not app.has_output and app.query_one("#overview").display

    asyncio.run(scenario())


def test_port_typing_does_not_rehash_firmware(app, monkeypatch):
    from firmware_workbench import artifacts
    from firmware_workbench.native import NativeProject

    project = app.initial.target_path()
    firmware = project / ".pio/build/dev/firmware.bin"
    firmware.parent.mkdir(parents=True)
    firmware.write_bytes(b"demo")
    reads, hashes = [], []
    read, digest = NativeProject.read, artifacts.digest

    def count_read(*args, **kwargs):
        reads.append(1)
        return read(*args, **kwargs)

    def count_digest(path):
        hashes.append(path)
        return digest(path)

    monkeypatch.setattr(NativeProject, "read", count_read)
    monkeypatch.setattr(artifacts, "digest", count_digest)

    async def scenario():
        async with app.run_test() as pilot:
            await select(app, pilot, "upload")
            await pilot.press("tab")
            reads.clear()
            hashes.clear()
            await pilot.press("C", "O", "M", "2")
            assert app.form.read().port == "COM2"
            assert not hashes and not reads
            await pilot.press("f5")
            assert hashes and reads
            assert "COM2" in rendered(app)
            await pilot.press("escape")

    asyncio.run(scenario())


def test_confirmation_retains_target_and_warnings(app):
    async def scenario():
        async with app.run_test(size=(80, 24)) as pilot:
            await select(app, pilot, "build-upload")
            await pilot.press("f5")
            text = app.screen.detail
            assert text.count("Station") == 1 and "dev" in text and "custom" in text
            assert "reset" in text.lower() and "auto" in text.lower()
            assert "destination" in text
            assert app.focused.id == "cancel"
            await pilot.press("escape")
            assert not app.job

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "panel", ["project", "port", "confirm", "usb", "device", "write", "profile", "files"]
)
def test_dialog_actions_fit(app, panel):
    from types import SimpleNamespace

    from firmware_workbench.artifacts import Artifacts
    from firmware_workbench.device_ui import Authorize
    from firmware_workbench.dialogs import Confirm, PortPicker, ProfileName, ProjectPicker
    from firmware_workbench.native import NativeProject

    async def scenario():
        async with app.run_test(size=(80, 24)) as pilot:
            path = app.initial.target_path()
            if panel == "project":
                await app.push_screen(ProjectPicker(str(path)))
            elif panel == "port":
                await app.push_screen(PortPicker("UART port", ["COM" + str(i) for i in range(20)]))
            elif panel == "confirm":
                dialog = Confirm("Review", "Long line\n" * 40, "Proceed")
                dialog.can_remember = True
                await app.push_screen(dialog)
            elif panel == "usb":
                await app.push_screen(Recovery("", "115200"))
            elif panel == "device":
                await pilot.press("f8")
            elif panel == "write":
                device = SimpleNamespace(
                    label="Demo", directory=path, target=SimpleNamespace(mcu="uno")
                )
                change = SimpleNamespace(identity="UNO", detail="Review changes\n" * 20)
                await app.push_screen(Authorize(device, change))
            elif panel == "profile":
                await app.push_screen(ProfileName("Dev", path / ("a" * 220), presets=True))
            else:
                files = []
                for i in range(10):
                    item = path / ("file-long-name" * 6 + str(i) + ".bin")
                    item.write_bytes(b"x" * 48)
                    files.append(item)
                target = NativeProject.read(str(path)).target("dev")
                await app.push_screen(Artifacts(files, target, {}))
            await pilot.pause()
            dialog = app.screen.query_one(".dialog")
            if panel == "files":
                detail = dialog.query_one("#file-detail")
                assert detail.region.bottom <= dialog.content_region.bottom
                assert "SHA-256" in rendered(app)
            else:
                for group in dialog.query(".buttons"):
                    buttons = [b for b in group.query(Button) if b.display]
                    assert len({b.region.y for b in buttons}) == 1
                    for button in buttons:
                        assert button.region in dialog.content_region
                        assert str(button.label) in rendered(app)
                assert dialog.max_scroll_y == 0
            await pilot.press("escape")

    asyncio.run(scenario())


def test_different_connection_values_are_visible(app):
    from firmware_workbench.commands import Settings
    from firmware_workbench.dialogs import ConnectionPicker
    from firmware_workbench.profiles import connection

    async def scenario():
        async with app.run_test() as pilot:
            await app.push_screen(
                ConnectionPicker(
                    {
                        "Dev": connection(Settings(output="dev.log", follow=False)),
                        "Prod": connection(Settings(output="prod.log", follow=True)),
                    }
                )
            )
            await pilot.pause()
            text = rendered(app)
            assert "dev.log" in text and "prod.log" in text and "Follow" in text

    asyncio.run(scenario())


def test_long_progress_replaces_redraws_and_keeps_diagnostics(app, monkeypatch):
    loaded = asyncio.Event()
    done = asyncio.Event()

    async def upload(job, display):
        display("Packages ready\r")
        display("\nOrdinary diagnostic\rSecond diagnostic\n")
        for i in range(15, 70):
            display("\rWriting | " + "#" * 50 + " | " + str(i))
            display("% 1.2s")
        loaded.set()
        await done.wait()
        display("\rWriting | " + "#" * 50 + " | 100%\r")
        display("\nDone\n")
        return 0

    monkeypatch.setattr(Job, "execute", upload)

    async def scenario():
        async with app.run_test(size=(110, 30)) as pilot:
            await select(app, pilot, "build-upload")
            await pilot.press("f5")
            await pilot.click("#confirm")
            try:
                await asyncio.wait_for(loaded.wait(), 3)
                await pilot.pause(0.3)
                assert "69%" in rendered(app)
                assert rendered(app).count("Writing") == 1
                assert len(app.console_log.lines) < 15
                app.console_log.scroll_to(x=18, immediate=True, animate=False)
                await pilot.pause()
                assert "69%" in rendered(app)
                await pilot.resize_terminal(80, 24)
                await pilot.pause()
                assert "69%" in rendered(app)
            finally:
                done.set()
                await app.workers.wait_for_complete()
            await pilot.pause()
            log = "\n".join(app.console_log.lines)
            assert "Packages ready\nOrdinary diagnostic\nSecond diagnostic" in log
            assert "100%" in log and "Done" in log and "69%" not in log
            assert "100%" in rendered(app)

    asyncio.run(scenario())


def test_progress_ignores_memory_reports_and_preserves_percent_errors():
    from firmware_workbench.console import UploadProgress

    progress = UploadProgress()
    report = "Flash: [==        ] 20.0% (used 20 bytes from 100 bytes)\n"
    assert progress.feed(report) == report
    assert not progress.percent
    assert progress.feed("Write failed at 33%\rRetrying\n") == "Write failed at 33%\nRetrying\n"
    assert progress.feed("\rWriting at 0x1234 (39 %)\rWriting at 0x2345 (42 %)") == ""
    assert "42" in progress.percent
    assert "42" in progress.feed("\r\n")


def test_clear_restores_overview_and_current_focus(app, monkeypatch):
    async def scenario():
        async with app.run_test(size=(80, 24)) as pilot:
            async with running(app, pilot, monkeypatch, "build"):
                pass
            await pilot.pause()
            await pilot.press("f7", "f7")
            assert "Sample 099" in rendered(app)
            await pilot.press("f7", "ctrl+l")
            assert app.focused is app.menu
            assert "Build files" in rendered(app)

    asyncio.run(scenario())


def test_device_results_remain_identified(app, monkeypatch):
    monkeypatch.setattr("firmware_workbench.devices.Adapter.reason", lambda self, op: "")

    async def scenario():
        async with app.run_test(size=(110, 30)) as pilot:
            app.query_one("#dry_run").value = True
            await pilot.press("f8")
            assert "Select an operation to begin" not in rendered(app)
            await pilot.click("#device-run")
            await app.workers.wait_for_complete()
            app.screen.query_one("#operation").value = "write-fuse"
            await pilot.pause()
            assert "Last result" in rendered(app) and "Identify device" in rendered(app)

    asyncio.run(scenario())


def test_invalid_project_does_not_block_recovery(app, monkeypatch):
    monkeypatch.setattr("firmware_workbench.recovery.adapters", lambda: {})

    async def scenario():
        async with app.run_test() as pilot:
            await pilot.press("f3")
            app.query_one("#project_path").value = "/invalid/location"
            await pilot.press("f3", "home", "down", "down", "f5")
            assert isinstance(app.screen, Recovery)
            await pilot.press("escape")
            await select(app, pilot, "build")
            assert app.query_one("#execute").disabled

    asyncio.run(scenario())


def test_upload_review_keeps_full_hash_in_details(app):
    import hashlib

    image = app.initial.target_path() / ".pio/build/dev/firmware.bin"
    image.parent.mkdir(parents=True)
    image.write_bytes(b"test image")
    digest = hashlib.sha256(image.read_bytes()).hexdigest()

    async def scenario():
        async with app.run_test(size=(80, 24)) as pilot:
            await select(app, pilot, "upload")
            await pilot.press("f5")
            review = app.screen
            assert image.name in review.detail and digest[:12] in review.detail
            assert str(image) not in review.detail and "reset" in review.detail.lower()
            assert "Do not ask again for this project" in rendered(app)
            await pilot.click("#details")
            assert str(image) in app.screen.text and digest in app.screen.text
            await pilot.press("escape")
            assert app.screen is review and app.focused.id == "details"
            await pilot.press("escape")
            assert not app.job

    asyncio.run(scenario())


def test_short_invalid_form_has_no_empty_preview_bar(app):
    async def scenario():
        async with app.run_test(size=(80, 24)) as pilot:
            await select(app, pilot, "monitor")
            assert app.query_one("#summary").region.height == 0
            app.query_one("#debug_port").value = "COM7"
            await pilot.pause()
            assert "reset" in rendered(app) and "Ctrl+P" in rendered(app)

    asyncio.run(scenario())


def test_dry_run_does_not_predict_a_board_reset(app):
    async def scenario():
        async with app.run_test() as pilot:
            await select(app, pilot, "build-upload")
            app.query_one("#dry_run").value = True
            await pilot.pause()
            assert "reset" not in str(app.query_one("#preview").content).lower()
            assert "Dry run" in rendered(app)
            await pilot.press("ctrl+p")
            assert "[dry-run]" in rendered(app)
            await pilot.press("escape")
            app.query_one("#dry_run").value = False
            await pilot.pause()
            assert "reset" in str(app.query_one("#preview").content).lower()

    asyncio.run(scenario())


def test_simulator_is_labeled_as_such(app, monkeypatch):
    from firmware_workbench.devices import Avr

    (app.initial.target_path() / "platformio.ini").write_text(
        "[env:dev]\nplatform=atmelavr\nboard=uno\nboard_build.mcu=atmega328p\nupload_protocol=dryrun\n"
    )
    monkeypatch.setattr(Avr, "reason", lambda self, action: "")

    async def scenario():
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.press("f8")
            assert "simulator" in rendered(app).lower()
            await pilot.click("#device-run")
            assert (
                "simulator" in app.screen.detail.lower()
                and "reset" not in app.screen.detail.lower()
            )
            await pilot.press("escape", "escape")

    asyncio.run(scenario())


def test_port_edit_cannot_clear_a_build_error(app):
    async def scenario():
        async with app.run_test() as pilot:
            app.form.parameters = {"NO_LONGER_DEFINED": "1"}
            await select(app, pilot, "build-upload")
            assert app.query_one("#execute").disabled
            assert "Unknown parameter" in rendered(app)
            app.query_one("#port").value = "COM6"
            await pilot.pause()
            assert app.query_one("#execute").disabled
            assert "Unknown parameter" in rendered(app)

    asyncio.run(scenario())
