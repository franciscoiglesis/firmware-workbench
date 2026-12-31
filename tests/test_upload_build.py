"""What Upload only can establish about the actual firmware on disk."""

import asyncio
import hashlib
import os
import shutil
import sys
from pathlib import Path

import pytest

from firmware_workbench.app import Workbench
from firmware_workbench.artifacts import build_identity
from firmware_workbench.history import record
from firmware_workbench.runner import Job


@pytest.fixture
def project(tmp_path, monkeypatch):
    root = tmp_path / "station"
    root.mkdir()
    (root / "platformio.ini").write_text(
        "[platformio]\ndefault_envs=dev\n[env]\nupload_protocol=custom\n"
        "build_flags = -DLEVEL=1 -DPOWER=4 -DAPI_TOKEN=private_value\n"
        "[env:dev]\n[env:prod]\n"
    )
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    image = root / ".pio/build/dev/firmware.bin"

    async def build(job, display):
        if (
            job.plan.command in ("build", "build-upload")
            and ("LEVEL", "7") not in job.plan.parameters
        ):
            if ("LEVEL", "9") in job.plan.parameters:
                return 1
            image.parent.mkdir(parents=True, exist_ok=True)
            image.write_bytes(b"test image")
        display("done\n")
        return 0

    monkeypatch.setattr(Job, "execute", build)
    return image


def open_app(image):
    project = image.parents[3]
    return Workbench(project / "prefs.json", project=project)


async def select(app, pilot, command):
    app.menu.highlighted = app.menu.get_option_index(command)
    await pilot.pause()


def screen(app):
    return "\n".join(row.text for row in app.screen._compositor.render_strips())


def panel_text(app, selector):
    region = app.query_one(selector).region
    rows = app.screen._compositor.render_strips()
    return "\n".join(
        row.crop(region.x, region.right).text for row in rows[region.y : region.bottom]
    )


def test_recorded_parameters_stay_with_upload_controls_when_resizing(project):
    async def scenario():
        app = open_app(project)
        async with app.run_test(size=(120, 32)) as pilot:
            app.form.parameters = {"LEVEL": "3"}
            await select(app, pilot, "build")
            await pilot.press("f5")
            await app.workers.wait_for_complete()
            app.form.parameters = {}
            await select(app, pilot, "upload")
            await pilot.press("f5")
            await pilot.click("#confirm")
            await app.workers.wait_for_complete()
            for width, height in ((120, 32), (80, 24), (110, 24)):
                await pilot.resize_terminal(width, height)
                await pilot.pause()
                options = panel_text(app, "#form")
                result = panel_text(app, "#result")
                assert "Bulk upload" in options and "Retry indefinitely" in options
                assert "LEVEL=3" in options and "POWER=4" in options
                assert "firmware.bin" in options and "10 B" in options and "Built " in options
                assert "Exit 0" in result
                log = "\n".join(app.console_log.lines)
                assert "LEVEL=3" in log and "POWER=4" in log and "LEVEL=1" not in log
                assert "firmware.bin" in log and "Built " in log and "10 B" in log
                if width >= 110:
                    assert "LEVEL=3" in result and "POWER=4" in result
                    assert "firmware.bin" in result and "Built " in result
            await pilot.press("ctrl+l")
            assert "LEVEL=3" in panel_text(app, "#form")
            assert "LEVEL=" not in panel_text(app, "#result")
            await select(app, pilot, "build-upload")
            assert "LEVEL=3" not in screen(app)

    asyncio.run(scenario())


def test_reviewed_build_starts_scrollable_output_once_across_retries(project, monkeypatch):
    async def scenario():
        app = open_app(project)
        async with app.run_test(size=(120, 32)) as pilot:
            app.form.parameters = {"LEVEL": "3"}
            await select(app, pilot, "build")
            await pilot.press("f5")
            await app.workers.wait_for_complete()
            app.form.parameters = {"LEVEL": "6"}
            await select(app, pilot, "upload")
            await pilot.click("#retry")
            checked = panel_text(app, "#form")
            digest = hashlib.sha256(project.read_bytes()).hexdigest()[:8]
            assert "Built " in checked and "10 B" in checked and digest in checked
            stamp = next(line.strip() for line in checked.splitlines() if "Built " in line)

            async def upload(job, display):
                if job.attempts == 1:
                    display("Unrecognized upload error\n")
                    return 1
                display("".join(f"row {i}\n" for i in range(80)))
                return 0

            monkeypatch.setattr(Job, "execute", upload)
            await pilot.press("f5")
            await pilot.click("#confirm")
            await asyncio.wait_for(app.workers.wait_for_complete(), 5)
            await pilot.pause()
            log = "\n".join(app.console_log.lines)
            intro, output = log.split("$ pio", 1)
            for value in ("firmware.bin", "10 B", digest, stamp, "LEVEL=3", "POWER=4"):
                assert intro.count(value) == 1 and value not in output
            assert "LEVEL=6" not in log and "private_value" not in log
            assert "Attempt 2" in output
            assert "row 79" in panel_text(app, "#result")
            assert "firmware.bin" not in panel_text(app, "#result")
            assert "LEVEL=3" in panel_text(app, "#form")
            await pilot.press("f7", "home")
            await pilot.pause(0.3)
            assert "firmware.bin" in screen(app) and "LEVEL=3" in screen(app)
            await pilot.press("end")
            await pilot.pause(0.3)
            assert "row 79" in screen(app) and "LEVEL=3" not in screen(app)

    asyncio.run(scenario())


@pytest.mark.parametrize("action", ["build", "build-upload"])
def test_upload_shows_the_build_even_after_settings_change_and_restart(project, action):
    async def scenario():
        app = open_app(project)
        async with app.run_test(size=(80, 24)) as pilot:
            app.form.parameters = {"LEVEL": "3"}
            await select(app, pilot, action)
            await pilot.press("f5")
            if action == "build-upload":
                await pilot.click("#confirm")
            await app.workers.wait_for_complete()
            assert project.read_bytes() == b"test image"
            app.form.parameters = {"LEVEL": "9"}
            await select(app, pilot, "build")
            await pilot.press("f5")
            await app.workers.wait_for_complete()
            await select(app, pilot, "upload")
            text = screen(app)
            assert "Exit 1" in text and "Rebuild" in text
            assert "firmware.bin" in text and "10 B" in text
            assert "LEVEL=3" in text and "POWER=4" in text
            assert "Run   F5" in text and "Ctrl+K" in text
            await pilot.press("f7")
            assert "LEVEL=3" not in screen(app)
            await pilot.press("f7")
            assert "LEVEL=3" in screen(app)
        assert "LEVEL" not in app.history_path.read_text()
        assert not (project.parents[3] / "prefs.json").exists()
        second = open_app(project)
        async with second.run_test(size=(110, 30)) as pilot:
            await select(second, pilot, "upload")
            text = screen(second)
            assert text.count("firmware.bin") == 1 and "Built " in text
            assert hashlib.sha256(project.read_bytes()).hexdigest()[:8] in text
            assert "LEVEL=3" in text and "POWER=4" in text and "LEVEL=1" not in text
            assert "private_value" not in text and "Rebuild" in text
            await pilot.press("ctrl+p")
            assert "LEVEL=3" in second.screen.text and "LEVEL=1" not in second.screen.text
            await pilot.press("escape", "f5")
            await pilot.click("#details")
            assert "LEVEL=3" in second.screen.text and str(project) in second.screen.text
            await pilot.press("escape", "escape")
            project.write_bytes(b"different!")
            await select(second, pilot, "build")
            await select(second, pilot, "upload")
            text = screen(second)
            assert "parameters unavailable" in text and "LEVEL=" not in text
            await pilot.press("f3")
            second.query_one("#environment").value = "prod"
            await pilot.pause()
            await pilot.press("f3")
            assert "Build first" in screen(second) and "firmware.bin" not in screen(second)

    asyncio.run(scenario())
    files = list(Path(os.environ["XDG_STATE_HOME"]).rglob("*.json"))
    assert len(files) == 1 and "private_value" not in files[0].read_text()
    if os.name == "posix":
        assert files[0].stat().st_mode & 0o077 == 0


def test_long_image_name_cannot_hide_size_timestamp_or_digest(project):
    image = project.with_name("long_custom_application_name_for_the_manufacturing_line.bin")
    image.parent.mkdir(parents=True)
    with image.open("wb") as handle:
        handle.truncate(2_448_100)
    digest = hashlib.sha256(image.read_bytes()).hexdigest()[:10]

    async def scenario():
        app = open_app(image)
        async with app.run_test(size=(110, 30)) as pilot:
            await select(app, pilot, "upload")
            panel = panel_text(app, "#form")
            assert "2,448,100 B" in panel and "Modified " in panel and digest in panel
            await pilot.press("f5")
            await pilot.click("#confirm")
            await app.workers.wait_for_complete()
            output = "\n".join(app.console_log.lines)
            assert image.name in output and digest in output and "2,448,100 B" in output

    asyncio.run(scenario())


def test_upload_identifies_external_image_without_guessing_parameters(project):
    project.parent.mkdir(parents=True)
    project.write_bytes(b"external")
    (project.parent / "bootloader.bin").write_bytes(b"loader")

    async def scenario():
        app = open_app(project)
        async with app.run_test(size=(80, 24)) as pilot:
            await select(app, pilot, "upload")
            text = screen(app)
            assert "firmware.bin" in text and "8 B" in text and "Modified " in text
            assert "parameters unavailable" in text and "POWER=4" not in text
            await pilot.press("ctrl+p")
            assert hashlib.sha256(project.read_bytes()).hexdigest() in app.screen.text
            assert "POWER=4" not in app.screen.text
            await pilot.press("escape")
            await select(app, pilot, "build-upload")
            assert "parameters unavailable" not in screen(app)

    asyncio.run(scenario())
    assert not Path(os.environ["XDG_STATE_HOME"]).exists()


@pytest.mark.parametrize("no_change", ["report", "build", "build-upload"])
def test_success_without_writing_cannot_relabel_existing_firmware(project, no_change):
    async def scenario():
        app = open_app(project)
        async with app.run_test() as pilot:
            for command, level in (("build", "3"), (no_change, "7")):
                app.form.parameters = {"LEVEL": level}
                await select(app, pilot, command)
                await pilot.press("f5")
                if command == "build-upload":
                    await pilot.click("#confirm")
                await app.workers.wait_for_complete()
            await select(app, pilot, "upload")
            await pilot.press("ctrl+p")
            assert "LEVEL=3" in app.screen.text and "LEVEL=7" not in app.screen.text

    asyncio.run(scenario())


def test_upload_refreshes_when_an_image_disappears_before_confirmation(project):
    project.parent.mkdir(parents=True)
    project.write_bytes(b"present")

    async def scenario():
        app = open_app(project)
        async with app.run_test() as pilot:
            await select(app, pilot, "upload")
            assert "firmware.bin" in screen(app)
            project.unlink()
            await pilot.press("f5")
            assert "firmware.bin" not in screen(app) and "Build first" in screen(app)
            assert not app.job

    asyncio.run(scenario())


def test_elf_build_with_a_bootloader_tracks_the_application(project):
    project.parent.mkdir(parents=True)
    elf = project.with_suffix(".elf")
    shutil.copyfile(sys.executable, elf)
    loader = project.with_name("bootloader.bin")
    loader.write_bytes(b"loader")

    async def scenario():
        app = open_app(project)
        async with app.run_test() as pilot:
            await select(app, pilot, "upload")
            assert "firmware.elf" in screen(app)
            assert hashlib.sha256(elf.read_bytes()).hexdigest()[:8] in screen(app)
            previous = build_identity([elf, loader], ())
            with elf.open("ab") as stream:
                stream.write(b"edit")
            assert build_identity([elf, loader], ()) != previous

    asyncio.run(scenario())


def test_history_fingerprint_cannot_supply_missing_build_parameters(project):
    project.parent.mkdir(parents=True)
    project.write_bytes(b"legacy")
    app = open_app(project)
    params = (("LEVEL", "1"), ("POWER", "4"))
    identity = build_identity([project], params)
    record(
        app.history_path,
        str(project.parents[3]),
        "dev",
        "build",
        "Exit 0",
        1,
        False,
        build=identity,
    )

    async def scenario():
        reopened = open_app(project)
        async with reopened.run_test() as pilot:
            await select(reopened, pilot, "upload")
            assert "parameters unavailable" in screen(reopened)
            assert "LEVEL=1" not in screen(reopened)
            assert "parameters unknown" in reopened.build_alert
            await pilot.press("ctrl+p")
            assert "parameters unavailable" in reopened.screen.text
            assert "POWER=4" not in reopened.screen.text
            await pilot.press("escape", "f5")
            await pilot.click("#confirm")
            await reopened.workers.wait_for_complete()
            log = "\n".join(reopened.console_log.lines)
            assert "parameters unavailable" in log and "LEVEL=1" not in log
            reopened.form.parameters = {"LEVEL": "6"}
            reopened.refresh_inputs()
            await pilot.pause()
            assert "parameters unavailable" in screen(reopened)
            assert "LEVEL=6" not in screen(reopened)
            assert "Rebuild" in reopened.build_alert

            reopened.builds.save(reopened.form.read(), identity, params)
            reopened.refresh_inputs()
            await pilot.pause()
            assert "LEVEL=1" in screen(reopened)
            assert "LEVEL=6" not in screen(reopened)

    asyncio.run(scenario())


def test_upload_prioritizes_changed_parameters_and_keeps_complete_preview(project):
    root = project.parents[3]
    ini = root / "platformio.ini"
    ini.write_text(
        ini.read_text().replace("-DPOWER=4", "-DPOWER=4 -DFLAGS=2 -DVERSION=42 -DZONE=5")
    )

    async def scenario():
        app = open_app(project)
        async with app.run_test(size=(80, 24)) as pilot:
            app.form.parameters = {"ZONE": "8"}
            await select(app, pilot, "build")
            await pilot.press("f5")
            await app.workers.wait_for_complete()
            app.form.parameters = {}
            project.with_suffix(".map").write_text("map")
            await select(app, pilot, "upload")
            await pilot.press("ctrl+l")
            visible = screen(app)
            assert "ZONE=8" in visible and "ZONE=5" not in visible
            assert "+2 in Ctrl+P" in visible
            options = panel_text(app, "#form")
            assert all(value in options for value in ("ZONE=8", "FLAGS=2", "LEVEL=1"))
            assert "firmware.bin" in options and "10 B" in options and "Built " in options
            assert "firmware.map" in visible and "Ctrl+K" in visible
            await pilot.press("ctrl+p")
            for item in ("FLAGS=2", "LEVEL=1", "POWER=4", "VERSION=42", "ZONE=8"):
                assert item in app.screen.text
            await pilot.press("escape")
            await pilot.resize_terminal(80, 30)
            await pilot.pause()
            assert "firmware.map" in screen(app) and "ZONE=8" in panel_text(app, "#form")
            await pilot.press("f5")
            await pilot.click("#confirm")
            await app.workers.wait_for_complete()
            log = "\n".join(app.console_log.lines)
            for item in ("FLAGS=2", "LEVEL=1", "POWER=4", "VERSION=42", "ZONE=8"):
                assert log.count(item) == 1
            assert "ZONE=5" not in log

    asyncio.run(scenario())


def test_upload_preserves_other_build_files_and_no_parameters_is_distinct(project):
    root = project.parents[3]
    (root / "platformio.ini").write_text("[env:dev]\nupload_protocol=custom\n")

    async def scenario():
        app = open_app(project)
        async with app.run_test(size=(120, 32)) as pilot:
            await select(app, pilot, "build")
            await pilot.press("f5")
            await app.workers.wait_for_complete()
            project.with_suffix(".map").write_text("map")
            await select(app, pilot, "upload")
            await pilot.press("ctrl+l")
            text = screen(app)
            assert "No build parameters" in text and "parameters unavailable" not in text
            assert "firmware.map" in text and text.count("firmware.bin") == 1

    asyncio.run(scenario())


@pytest.mark.parametrize("unsafe", ["in-project", "linked", "unrecognized", "shared"])
def test_unsafe_build_storage_is_preserved_and_history_still_works(project, monkeypatch, unsafe):
    root = project.parents[3]
    if unsafe == "in-project":
        monkeypatch.setenv("XDG_STATE_HOME", str(root / "state"))

    async def scenario():
        app = open_app(project)
        path = app.builds.path
        original = b"not a workbench file"
        if unsafe != "in-project":
            path.parent.mkdir(mode=0o700, parents=True)
            if unsafe == "linked":
                target = root / "other"
                target.write_bytes(original)
                path.symlink_to(target)
            else:
                path.write_bytes(original)
                path.chmod(0o644 if unsafe == "shared" else 0o600)
        async with app.run_test() as pilot:
            await select(app, pilot, "build")
            await pilot.press("f5")
            await app.workers.wait_for_complete()
            assert "Exit 0" in app.history_path.read_text()
            assert "Build details" in str(app.query_one("#status").content)
        if unsafe == "in-project":
            assert not (root / "state").exists()
        else:
            assert path.read_bytes() == original
            assert path.is_symlink() == (unsafe == "linked")

    asyncio.run(scenario())
