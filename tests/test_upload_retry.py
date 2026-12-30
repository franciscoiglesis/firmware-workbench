import asyncio
import json

import pytest

from firmware_workbench.app import Workbench
from firmware_workbench.dialogs import Confirm


@pytest.fixture
def upload(tmp_path):
    (tmp_path / "platformio.ini").write_text("[env:demo]\nupload_protocol=custom\n")
    image = tmp_path / ".pio/build/demo/firmware.bin"
    image.parent.mkdir(parents=True)
    image.write_bytes(b"test")
    tool = tmp_path / ".venv/bin/pio"
    tool.parent.mkdir(parents=True)
    tool.write_text("""#!/usr/bin/env python
import sys,time
from pathlib import Path
count=Path("count")
with count.open("a") as f:
    print(time.monotonic(),file=f)
if len(count.read_text().splitlines()) == 1:
    print("Serial port busy")
    sys.exit(1)
""")
    tool.chmod(0o755)
    return Workbench(tmp_path / "prefs.json", project=tmp_path)


async def start(app, pilot):
    app.menu.highlighted = list(app.catalog).index("upload")
    await pilot.pause()
    assert app.query("#retry") and not app.query_one("#retry").value
    await pilot.click("#retry")
    await pilot.press("f5")
    assert "1 second" in app.screen.detail
    await pilot.click("#confirm")
    async with asyncio.timeout(3):
        while "Retrying" not in "\n".join(app.console_log.lines):
            await asyncio.sleep(0.02)


@pytest.mark.parametrize("outcome", ["success", "stop", "change"])
def test_upload_retry(upload, outcome):
    root = upload.path.parent

    async def scenario():
        async with upload.run_test(size=(80, 24)) as pilot:
            await start(upload, pilot)
            if outcome == "stop":
                await pilot.press("f6")
                assert not isinstance(upload.screen, Confirm)
            elif outcome == "change":
                (root / ".pio/build/demo/firmware.bin").write_bytes(b"other")
            await asyncio.wait_for(
                upload.workers.wait_for_complete(), 0.6 if outcome == "stop" else 4
            )
            times = list(map(float, (root / "count").read_text().splitlines()))
            events = upload.history_path.read_text().splitlines()
            assert len(events) == 1
            state = json.loads(events[0])["result"]
            if outcome == "success":
                assert len(times) == 2 and times[1] - times[0] >= 1 and "2 attempts" in state
                app = upload
                app.menu.highlighted = list(app.catalog).index("build-upload")
                await pilot.pause()
                assert not app.query_one("#retry").display
                (root / "count").unlink()
                await pilot.press("f5")
                await pilot.click("#confirm")
                await asyncio.wait_for(app.workers.wait_for_complete(), 2)
                assert len((root / "count").read_text().splitlines()) == 1
            else:
                assert len(times) == 1
                if outcome == "change":
                    assert "changed" in "\n".join(upload.console_log.lines)
                else:
                    assert "Stopped" in state

    asyncio.run(scenario())


def test_remembered_upload_still_checks_images(upload):
    root = upload.path.parent

    async def scenario():
        async with upload.run_test() as pilot:
            upload.menu.highlighted = list(upload.catalog).index("upload")
            await pilot.press("f5")
            await pilot.click("#remember")
            await pilot.click("#confirm")
            await upload.workers.wait_for_complete()
            await pilot.press("f5")
            await upload.workers.wait_for_complete()
            assert len((root / "count").read_text().splitlines()) == 2
            (root / ".pio/build/demo/firmware.bin").write_bytes(b"")
            await pilot.press("f5")
            assert "Empty firmware" in str(upload.query_one("#status").content)
            assert len((root / "count").read_text().splitlines()) == 2
            upload.menu.highlighted = list(upload.catalog).index("build-upload")
            await pilot.press("f5")
            assert isinstance(upload.screen, Confirm)

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "error",
    [
        "verification failed",
        "signature mismatch",
        "permission denied",
        "compilation terminated",
        "verification error",
        "failed to verify flash",
    ],
)
def test_permanent_failure_overrides_transient(error):
    from firmware_workbench.preflight import TransportFailure

    result = TransportFailure()
    result.inspect("serial port ")
    result.inspect("busy\n")
    result.inspect(error)
    assert result.reason and result.blocked


def test_no_retry_while_interrupt_confirmation_is_open(upload):
    root = upload.path.parent
    tool = root / ".venv/bin/pio"
    tool.write_text(
        tool.read_text().replace(
            'print("Serial port busy")',
            'while not Path("done").exists(): time.sleep(.02)\n    print("Serial port busy")',
        )
    )

    async def scenario():
        async with upload.run_test() as pilot:
            upload.menu.highlighted = list(upload.catalog).index("upload")
            await pilot.pause()
            await pilot.click("#retry")
            await pilot.press("f5")
            await pilot.click("#confirm")
            async with asyncio.timeout(3):
                while not (root / "count").exists():
                    await asyncio.sleep(0.02)
            await pilot.press("f6")
            assert isinstance(upload.screen, Confirm) and not upload.screen.query("#remember")
            (root / "done").touch()
            await pilot.pause(1.3)
            assert len((root / "count").read_text().splitlines()) == 1
            await pilot.click("#confirm")
            await asyncio.wait_for(upload.workers.wait_for_complete(), 2)
            assert "Stopped" in upload.history_path.read_text()

    asyncio.run(scenario())


def test_probe_retries_then_rejects_different_device(upload, monkeypatch):
    from firmware_workbench.preflight import Upload, program
    from firmware_workbench.runner import Job

    root = upload.path.parent
    (root / "platformio.ini").write_text(
        "[env:demo]\nplatform=atmelavr\nboard_build.mcu=atmega328p\nupload_protocol=dryrun\n"
    )
    from dataclasses import replace

    check = Upload.inspect(replace(upload.initial, environment="demo"), "upload", retry=True)
    attempts = iter([ValueError("serial port busy"), "A", "B"])

    def probe():
        result = next(attempts)
        if isinstance(result, ValueError):
            raise result
        return result

    monkeypatch.setattr(check.device.adapter, "identify", probe)
    job = Job(check.plan)

    async def wait():
        pass

    monkeypatch.setattr(job, "wait_for_retry", wait)
    with pytest.raises(ValueError, match="ID changed"):
        asyncio.run(program(check, job, lambda text: None))
    assert job.attempts == 3 and len((root / "count").read_text().splitlines()) == 1


def test_programmer_locked_during_wait(upload):
    async def scenario():
        async with upload.run_test() as pilot:
            await start(upload, pilot)
            try:
                assert upload.query_one("#port").disabled
                assert upload.query_one("#pick-port").disabled
            finally:
                await pilot.press("f6")
                await upload.workers.wait_for_complete()
            assert not upload.query_one("#port").disabled

    asyncio.run(scenario())
