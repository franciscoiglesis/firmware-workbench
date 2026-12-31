import asyncio
import json
import os
from dataclasses import replace
from itertools import pairwise
from time import monotonic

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


def test_retry_state_is_visible_without_color(upload, monkeypatch):
    monkeypatch.setenv("NO_COLOR", "1")

    def rendered():
        return "\n".join(line.text for line in upload.screen._compositor.render_strips())

    async def scenario():
        async with upload.run_test(size=(80, 24)) as pilot:
            upload.menu.highlighted = upload.menu.get_option_index("upload")
            await pilot.pause()
            assert "▐ ▌ Retry indefinitely" in rendered()
            assert "▐ ▌ Dry run" in rendered()
            assert "1 s" not in rendered()
            await pilot.click("#retry")
            assert "▐X▌ Retry indefinitely" in rendered()
            assert upload.query_one("#retry").value
            await pilot.press("f5")
            assert "▐ ▌ Do not ask again" in rendered()
            await pilot.press("escape")

    asyncio.run(scenario())


def test_saving_does_not_disarm_retry_or_enable_it_on_next_launch(upload):
    async def scenario():
        async with upload.run_test() as pilot:
            upload.menu.highlighted = upload.menu.get_option_index("upload")
            await pilot.pause()
            await pilot.click("#retry")
            await pilot.press("f4")
            upload.screen.query_one("#name").value = "Trial"
            await pilot.press("enter")
            assert upload.query_one("#retry").value
            await pilot.press("f5")
            assert "unlimited" in upload.screen.detail
            await pilot.press("escape")
        reopened = Workbench(upload.path)
        async with reopened.run_test():
            assert not reopened.query_one("#retry").value

    asyncio.run(scenario())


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
            dialog = upload.screen
            await pilot.press("f6")
            assert upload.screen is dialog and not upload.job.stopping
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


def test_upload_retries_an_unexplained_failure_then_stops_on_success(upload):
    root = upload.path.parent
    tool = root / ".venv/bin/pio"
    tool.write_text(
        tool.read_text().split("if len(count")[0]
        + """attempt=len(count.read_text().splitlines())
if attempt == 1:
    sys.exit(1)
if attempt == 2:
    print("*** [upload] Error 1")
    print("================= [FAILED] Took 2 seconds =================")
    sys.exit(1)
print("[SUCCESS]")
"""
    )

    async def scenario():
        async with upload.run_test(size=(80, 24)) as pilot:
            upload.menu.highlighted = upload.menu.get_option_index("upload")
            await pilot.pause()
            await pilot.click("#retry")
            await pilot.press("f5")
            await pilot.click("#confirm")
            await asyncio.wait_for(upload.workers.wait_for_complete(), 7)
            lines = "\n".join(upload.console_log.lines)
            assert "Attempt 2" in lines and "Attempt 3" in lines and "[SUCCESS]" in lines
            times = list(map(float, (root / "count").read_text().splitlines()))
            assert len(times) == 3 and min(b - a for a, b in pairwise(times)) >= 1
            assert json.loads(upload.history_path.read_text())["result"] == "Exit 0 · 3 attempts"

    asyncio.run(scenario())


@pytest.mark.skipif(os.name != "posix", reason="POSIX process groups")
def test_stopping_upload_waits_for_an_unresponsive_programmer(upload):
    from firmware_workbench.runner import Job

    root = upload.path.parent
    (root / ".venv/bin/pio").write_text(
        """#!/usr/bin/env python
import subprocess, sys, time
subprocess.Popen([sys.executable, "programmer.py"])
time.sleep(8)
"""
    )
    (root / "programmer.py").write_text(
        """import signal, time
from pathlib import Path
signal.signal(signal.SIGINT, signal.SIG_IGN)
print("programming", flush=True)
end = time.monotonic() + 8
while time.monotonic() < end:
    if Path("stopped").exists():
        Path("still-active").touch()
        break
    time.sleep(.01)
"""
    )

    async def scenario():
        job = Job(replace(upload.initial, environment="demo").plan("upload"))
        output = []
        worker = asyncio.create_task(job.execute(output.append))
        async with asyncio.timeout(4):
            while "programming" not in "".join(output):
                await asyncio.sleep(0.01)
        await job.stop()
        await asyncio.wait_for(worker, 1)
        (root / "stopped").touch()
        await asyncio.sleep(0.2)
        assert not (root / "still-active").exists()

    asyncio.run(scenario())


@pytest.mark.parametrize("bulk", [False, True])
def test_repeat_uses_pio_exit_even_when_a_helper_inherits_output(upload, bulk):
    from firmware_workbench.preflight import Upload, program
    from firmware_workbench.runner import Job

    root = upload.path.parent
    tool = root / ".venv/bin/pio"
    tool.write_text(
        tool.read_text().split("if len(count")[0]
        + f"""import subprocess
if len(count.read_text().splitlines()) == 1:
    subprocess.Popen([sys.executable, "helper.py"])
    if {not bulk}:
        print("[FAILED] Took 1 second", file=sys.stderr)
        sys.exit(1)
print("[SUCCESS] Took 1 second")
"""
    )
    (root / "helper.py").write_text(
        """import time
from pathlib import Path
end = time.monotonic() + 10
while not Path('release').exists() and time.monotonic() < end:
    time.sleep(.02)
"""
    )
    check = Upload.inspect(
        replace(upload.initial, environment="demo"),
        "upload",
        retry=not bulk,
        bulk_interval=0.5 if bulk else None,
    )

    async def scenario():
        job = Job(check.plan)
        output = []
        worker = asyncio.create_task(program(check, job, output.append))
        try:
            async with asyncio.timeout(4):
                while job.process is None or job.process.returncode is None:
                    await asyncio.sleep(0.01)
            assert job.process.returncode == (0 if bulk else 1)
            async with asyncio.timeout(3):
                while not worker.done() and not (job.attempts == 2 and job.waiting):
                    await asyncio.sleep(0.01)
            assert job.attempts == 2 and job.successes == (2 if bulk else 1)
            assert "Attempt 2" in "".join(output)
            assert ("[SUCCESS]" if bulk else "[FAILED]") in "".join(output)
            times = list(map(float, (root / "count").read_text().splitlines()))
            assert len(times) == 2 and times[1] - times[0] >= (0.5 if bulk else 1)
        finally:
            (root / "release").touch()
            await job.stop()
            await asyncio.wait_for(worker, 4)

    asyncio.run(scenario())


def test_stop_interrupts_a_stalled_programmer_check(upload, monkeypatch):
    root = upload.path.parent
    (root / "platformio.ini").write_text(
        "[env:demo]\nplatform=atmelavr\nboard_build.mcu=atmega328p\nupload_protocol=dryrun\n"
    )
    tool = root / ".venv/bin/avrdude"
    tool.write_text(
        """#!/usr/bin/env python
import os, time
from pathlib import Path
here = Path(__file__).resolve().parents[2]
(here / 'probing').write_text(str(os.getpid()))
end = time.monotonic() + 6
while time.monotonic() < end and not (here / 'release').exists():
    time.sleep(.02)
"""
    )
    tool.chmod(0o700)
    monkeypatch.setenv("PATH", str(tool.parent) + os.pathsep + os.environ["PATH"])

    async def scenario():
        async with upload.run_test() as pilot:
            upload.menu.highlighted = upload.menu.get_option_index("upload")
            await pilot.pause()
            await pilot.click("#retry")
            await pilot.press("f5")
            await pilot.click("#confirm")
            try:
                async with asyncio.timeout(3):
                    while not (root / "probing").is_file():
                        await asyncio.sleep(0.02)
                await pilot.press("f6")
                assert isinstance(upload.screen, Confirm)
                await pilot.click("#confirm")
                async with asyncio.timeout(1.5):
                    while upload.job:
                        await asyncio.sleep(0.02)
                assert "Stopped" in str(upload.query_one("#exit").content)
                if os.name == "posix":
                    with pytest.raises(ProcessLookupError):
                        os.kill(int((root / "probing").read_text()), 0)
                assert not (root / "count").exists()
            finally:
                (root / "release").touch()
                await upload.workers.wait_for_complete()

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "message",
    [
        "Error: unable to open port /dev/ttyUSB0 for programmer jtag2updi",
        "OS error: cannot open port /dev/ttyUSB0: Input/output error",
        "Error: timeout/error communicating with programmer (status -1)\n"
        "Error: unable to open port /dev/ttyUSB0 for programmer jtag2updi",
        "avrdude: jtagmkII_getsync(): sign-on command: status -1",
        "avrdude: initialization failed, rc=-1",
        "A fatal error occurred: Could not open COM3, the port is busy or doesn't exist.",
        "Programmer timeout. Inspect the device before retrying.",
    ],
)
def test_identification_retries_communication_errors(upload, monkeypatch, message):
    from firmware_workbench.preflight import Upload, program
    from firmware_workbench.runner import Job

    root = upload.path.parent
    (root / "platformio.ini").write_text(
        "[env:demo]\nplatform=atmelavr\nboard_build.mcu=atmega328p\nupload_protocol=dryrun\n"
    )
    check = Upload.inspect(replace(upload.initial, environment="demo"), "upload", retry=True)
    attempts = iter([message, None])

    def identify():
        if error := next(attempts):
            raise ValueError(error)
        return "expected"

    async def execute(display):
        return 0

    async def wait():
        pass

    monkeypatch.setattr(check.device.adapter, "identify", identify)
    job = Job(check.plan)
    monkeypatch.setattr(job, "wait_for_retry", wait)
    monkeypatch.setattr(job, "execute", execute)
    assert asyncio.run(program(check, job, lambda text: None)) == 0
    assert job.attempts == 2


@pytest.mark.parametrize("bulk", [False, True])
@pytest.mark.parametrize("stage", ["probe", "uploader", "exit", "launch"])
def test_unrecognized_failures_default_to_retry_after_rechecking(upload, monkeypatch, bulk, stage):
    from firmware_workbench.preflight import Upload, program
    from firmware_workbench.runner import Job

    (upload.path.parent / "platformio.ini").write_text(
        "[env:demo]\nplatform=atmelavr\nboard_build.mcu=atmega328p\nupload_protocol=dryrun\n"
    )
    check = Upload.inspect(
        replace(upload.initial, environment="demo"),
        "upload",
        retry=not bulk,
        bulk_interval=2.5 if bulk else None,
    )
    job = Job(check.plan)
    probes, writes, waits = [], [], []

    def identify():
        probes.append(job.attempts)
        if stage == "probe" and job.attempts == 1:
            raise ValueError("vendor tool: handshake dropped (E724)")
        return "1e950f"

    async def execute(display):
        assert probes[-1] == job.attempts
        writes.append(job.attempts)
        if job.attempts == 1:
            if stage == "launch":
                raise OSError("unfamiliar temporary failure")
            if stage == "uploader":
                display("Fatal error: new vendor status 372\n")
                return 1
            return 255
        display("Warning: library version mismatch\n[SUCCESS]\n")
        return 0

    async def wait(seconds=1.0):
        waits.append((job.attempts, seconds))
        if job.attempts >= 2:
            await job.stop()

    monkeypatch.setattr(check.device.adapter, "identify", identify)
    job.execute = execute
    job.wait_for_retry = wait
    output = []
    asyncio.run(program(check, job, output.append))
    assert probes == [1, 2] and job.successes == 1
    assert writes == ([2] if stage == "probe" else [1, 2])
    assert waits == ([(0, 2.5), (1, 1.0), (2, 2.5)] if bulk else [(1, 1.0)])
    assert "Attempt 2" in "".join(output)


@pytest.mark.parametrize(
    "error",
    [
        PermissionError("restricted"),
        FileNotFoundError("tool gone"),
        ValueError("Signature mismatch"),
        ValueError("Expected signature for ATmega328P"),
        ValueError("Unexpected ESP chip"),
        ValueError("An exact part definition from AVRDUDE 8 or later is required."),
        ValueError("Connect exactly one ST-Link with a readable target."),
    ],
)
def test_probe_safety_errors_never_start_or_repeat_a_write(upload, monkeypatch, error):
    from firmware_workbench.preflight import Upload, program
    from firmware_workbench.runner import Job

    (upload.path.parent / "platformio.ini").write_text(
        "[env:demo]\nplatform=atmelavr\nboard_build.mcu=atmega328p\nupload_protocol=dryrun\n"
    )
    check = Upload.inspect(replace(upload.initial, environment="demo"), "upload", retry=True)
    job = Job(check.plan)

    def identify():
        raise error

    monkeypatch.setattr(check.device.adapter, "identify", identify)
    job.wait_for_retry = lambda: pytest.fail("unsafe retry")
    job.execute = lambda display: pytest.fail("unverified upload")
    with pytest.raises(type(error)):
        asyncio.run(program(check, job, lambda text: None))
    assert job.attempts == 1


@pytest.mark.parametrize("code", [-2, 126, 127, 130, 143])
def test_interrupted_or_unavailable_probe_stops(upload, monkeypatch, code):
    from subprocess import CompletedProcess

    from firmware_workbench.preflight import Upload, program
    from firmware_workbench.runner import Job

    (upload.path.parent / "platformio.ini").write_text(
        "[env:demo]\nplatform=atmelavr\nboard_build.mcu=atmega328p\nupload_protocol=dryrun\n"
    )
    check = Upload.inspect(replace(upload.initial, environment="demo"), "upload", bulk_interval=1)
    job = Job(check.plan)
    monkeypatch.setattr(
        "firmware_workbench.adapters.base.run_programmer",
        lambda args, **kw: CompletedProcess(args, code, b"", b"Serial port busy"),
    )
    delays = []

    async def wait(seconds):
        assert job.attempts == 0, "cancelled probe retried"
        delays.append(seconds)

    job.wait_for_retry = wait
    with pytest.raises(ValueError, match=f"exited {code}"):
        asyncio.run(program(check, job, lambda text: None))
    assert delays == [1]
    assert job.attempts == 1


@pytest.mark.parametrize(
    "config,reply",
    [
        (
            "espressif32\nboard_build.mcu=esp32\nupload_protocol=esptool\nupload_port=COM7",
            b"Chip is ESP32\nMAC: 00:11:22:33:44:55\n",
        ),
        (
            "ststm32\nboard_build.mcu=stm32f407vgt6\nupload_protocol=stlink",
            b"chipid: 0x413\nserial: 12345678\n",
        ),
        ("atmelavr\nboard_build.mcu=atmega328p\nupload_protocol=dryrun", b"\x1e\x95\x0f"),
    ],
    ids=["esp32", "stlink", "avr"],
)
def test_missing_probe_reply_retries_identification_before_writing(
    upload, monkeypatch, config, reply
):
    from firmware_workbench.preflight import Upload, program
    from firmware_workbench.runner import Job

    (upload.path.parent / "platformio.ini").write_text(f"[env:demo]\nplatform={config}\n")
    monkeypatch.setattr("shutil.which", lambda name: name)
    answers = iter([b"", reply])
    monkeypatch.setattr("firmware_workbench.adapters.flash.invoke", lambda args: next(answers))
    monkeypatch.setattr("firmware_workbench.adapters.avr.invoke", lambda args: next(answers))
    check = Upload.inspect(replace(upload.initial, environment="demo"), "upload", retry=True)
    if check.device.target.architecture == "AVR":
        check.device.adapter.signature = reply
    job = Job(check.plan)

    async def execute(display):
        assert job.attempts == 2
        return 0

    async def wait():
        assert job.attempts == 1

    job.execute = execute
    job.wait_for_retry = wait
    assert asyncio.run(program(check, job, lambda text: None)) == 0
    assert job.successes == 1


@pytest.mark.parametrize(
    "stdout,stderr",
    [
        (b"", b"Permission denied\n" + b"tool diagnostics\n" * 80),
        (b"Permission denied\n", b"Checking programmer\n"),
    ],
)
def test_probe_checks_permission_errors_before_shortening_the_message(
    upload, monkeypatch, stdout, stderr
):
    from subprocess import CompletedProcess

    from firmware_workbench.preflight import Upload, program
    from firmware_workbench.runner import Job

    (upload.path.parent / "platformio.ini").write_text(
        "[env:demo]\nplatform=atmelavr\nboard_build.mcu=atmega328p\nupload_protocol=dryrun\n"
    )
    check = Upload.inspect(replace(upload.initial, environment="demo"), "upload", retry=True)
    monkeypatch.setattr(
        "firmware_workbench.adapters.base.run_programmer",
        lambda args, **kw: CompletedProcess(args, 1, stdout, stderr),
    )
    job = Job(check.plan)
    job.wait_for_retry = lambda: pytest.fail("permission failure retried")
    with pytest.raises(ValueError, match="Permission denied") as error:
        asyncio.run(program(check, job, lambda text: None))
    assert len(str(error.value)) < 900


@pytest.mark.parametrize("stderr", [b"Read failed", b""])
def test_failed_memory_read_keeps_device_contents_out_of_diagnostics(monkeypatch, stderr):
    from subprocess import CompletedProcess
    from types import SimpleNamespace

    from firmware_workbench.adapters.avr import Avr

    adapter = Avr(SimpleNamespace(mcu="atmega328p", protocol="dryrun", port=""), "")
    adapter.tool = "avrdude"
    adapter.sizes["eeprom"] = 8
    monkeypatch.setattr(
        "firmware_workbench.adapters.base.subprocess.run",
        lambda args, **kw: CompletedProcess(args, 1, b"raw-data", stderr),
    )
    with pytest.raises(ValueError, match="avrdude exited 1") as error:
        adapter.read("eeprom")
    assert "raw-data" not in str(error.value)
    assert stderr.decode() in str(error.value)


@pytest.mark.parametrize("mode", ["retry", "bulk"])
def test_unavailable_programmer_port_retries_before_pio_and_checks_permissions(
    upload, monkeypatch, mode
):
    from firmware_workbench.adapters.avr import Avr

    root = upload.path.parent
    (root / "platformio.ini").write_text(
        "[env:demo]\nplatform=atmelmegaavr\nboard_build.mcu=atmega4809\n"
        "upload_protocol=jtag2updi\nupload_port=COM7\n"
    )
    port_error = "Error: unable to open port COM7 for programmer jtag2updi"
    answers = iter([port_error, "Permission denied\n" + port_error])

    def identify(self):
        raise ValueError(next(answers))

    monkeypatch.setattr(Avr, "identify", identify)

    async def scenario():
        async with upload.run_test() as pilot:
            upload.menu.highlighted = upload.menu.get_option_index("upload")
            await pilot.pause()
            await pilot.click("#" + mode)
            if mode == "bulk":
                upload.query_one("#bulk-interval").value = "0.2"
                await pilot.pause()
            await pilot.press("f5")
            await pilot.click("#confirm")
            await asyncio.wait_for(upload.workers.wait_for_complete(), 4)
            log = "\n".join(upload.console_log.lines)
            assert "Attempt 2" in log and "Permission denied" in log
            assert "Attempt 3" not in log and not (root / "count").exists()

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "message,code",
    [
        ("Error: signature mismatch", 1),
        ("Firmware version mismatch", 1),
        ("Device version mismatch", 1),
        ("Expected signature for ATmega328P is 1E 95 0F", 1),
        ("Error: verification error, first mismatch at byte 0", 1),
        ("Flash verification failed", 1),
        ("PermissionError: Access is denied", 1),
        ("UnknownBoard: Unknown board ID", 1),
        ("sh: uploader: command not found", 1),
        ("Missing firmware.bin: No such file or directory", 1),
        ("compilation terminated.", 1),
        ("", -2),
        ("", 130),
    ],
)
def test_non_recoverable_upload_stops_even_after_transient_output(upload, message, code):
    from firmware_workbench.preflight import Upload, program
    from firmware_workbench.runner import Job

    check = Upload.inspect(replace(upload.initial, environment="demo"), "upload", retry=True)
    job = Job(check.plan)

    async def execute(display):
        display("Serial port busy\n")
        display(message[:5])
        display(message[5:] + "\n*** [upload] Error 1\n")
        return code

    async def wait():
        pytest.fail("unsafe second attempt")

    job.execute = execute
    job.wait_for_retry = wait
    assert asyncio.run(program(check, job, lambda text: None)) == code
    assert job.attempts == 1


async def select_bulk(app, pilot):
    app.menu.highlighted = app.menu.get_option_index("upload")
    await pilot.pause()
    assert "Bulk upload" in "\n".join(s.text for s in app.screen._compositor.render_strips())
    await pilot.click("#bulk")
    return app.query_one("#bulk-interval")


def test_bulk_options_and_interval_validation(upload):
    async def scenario():
        async with upload.run_test(size=(80, 24)) as pilot:
            field = await select_bulk(upload, pilot)
            bulk = upload.query_one("#bulk")
            retry = upload.query_one("#retry")
            assert bulk.value and not retry.value and field.value == "7"
            assert field.region.y == bulk.region.y and not field.disabled
            assert field.region.right <= upload.query_one("#form").region.right
            await pilot.press("f5")
            assert "7 s pause" in upload.screen.detail
            assert "before the first upload and after success" in upload.screen.detail
            assert "1 s after failure" in upload.screen.detail
            await pilot.press("escape")
            for value in ("", "0", "-2", "nan", "inf"):
                field.value = value
                await pilot.pause()
                assert upload.query_one("#execute").disabled
                assert "seconds" in str(upload.query_one("#status").content)
            await pilot.press("f5")
            assert not upload.job and not isinstance(upload.screen, Confirm)
            field.value = "2.5"
            await pilot.pause()
            assert not upload.query_one("#execute").disabled
            await pilot.click("#retry")
            assert retry.value and not bulk.value and field.disabled
            await pilot.click("#bulk")
            assert bulk.value and not retry.value and not field.disabled
            await pilot.click("#dry_run")
            assert bulk.disabled and field.disabled and retry.disabled
            await pilot.press("f5")
            await upload.workers.wait_for_complete()
            assert not (upload.path.parent / "count").exists()
            await pilot.click("#dry_run")
            upload.menu.highlighted = upload.menu.get_option_index("build-upload")
            await pilot.pause()
            assert not upload.query_one("#bulk-options").display
            await pilot.press("f5")
            assert "Bulk" not in upload.screen.detail
            await pilot.click("#confirm")
            await asyncio.wait_for(upload.workers.wait_for_complete(), 4)
            assert len((upload.path.parent / "count").read_text().splitlines()) == 1
            upload.form.load(upload.initial)
            assert not bulk.value and field.value == "7"

    asyncio.run(scenario())


def test_long_bulk_delay_waits_for_stop_without_spinning(upload):
    from firmware_workbench.runner import Job

    async def scenario():
        job = Job(replace(upload.initial, environment="demo").plan("upload"))
        ticks = []
        job.countdown = ticks.append
        task = asyncio.create_task(job.wait_for_retry(1e20))
        await asyncio.sleep(0.03)
        await job.stop()
        await asyncio.wait_for(task, 1)
        assert ticks == [1e20, None]

    asyncio.run(scenario())


def test_bulk_initial_countdown_stops_without_touching_the_board(upload, monkeypatch):
    from firmware_workbench.preflight import Upload

    def unexpected_probe(self):
        pytest.fail("Programmer accessed before the countdown finished")

    monkeypatch.setattr(Upload, "verify", unexpected_probe)

    def screen():
        return "\n".join(line.text for line in upload.screen._compositor.render_strips())

    async def scenario():
        async with upload.run_test(size=(80, 24)) as pilot:
            await select_bulk(upload, pilot)
            await pilot.press("f5")
            await pilot.click("#confirm")
            try:
                await pilot.pause()
                assert "Next upload in 7 s · F6 to stop" in screen()
                assert upload.job.waiting and upload.job.attempts == 0
                await pilot.press("f7")
                await pilot.pause(1.05)
                assert screen().count("Next upload in") == 1
                assert "Next upload in 6 s · F6 to stop" in screen()
                assert "Waiting #0" not in screen()
                assert "Attempt 1" not in screen()
            finally:
                await pilot.press("f6")
                assert not isinstance(upload.screen, Confirm)
                await asyncio.wait_for(upload.workers.wait_for_complete(), 1)
            await pilot.pause()
            assert "Next upload in" not in screen()
            assert "Next upload in" not in "\n".join(upload.console_log.lines)
            assert "Stopped · 0 attempts" in screen()
            assert (
                json.loads(upload.history_path.read_text())["result"] == "Stopped · Bulk 0 attempts"
            )
            assert not (upload.path.parent / "count").exists()

    asyncio.run(scenario())


@pytest.mark.parametrize("shortcut", ["f1", "f4", "f9", "f10"])
def test_f6_stops_bulk_countdown_from_dialogs(upload, shortcut):
    async def scenario():
        async with upload.run_test(size=(80, 24)) as pilot:
            await select_bulk(upload, pilot)
            await pilot.press("f5")
            await pilot.click("#confirm")
            job = upload.job
            try:
                assert job.waiting
                await pilot.press(shortcut, "f6")
                assert job.stopping
                await asyncio.wait_for(upload.workers.wait_for_complete(), 1)
                assert job.attempts == 0
            finally:
                await job.stop()
                await upload.workers.wait_for_complete()

    asyncio.run(scenario())


def test_bulk_waits_after_failure_and_success_until_f6(upload):
    root = upload.path.parent
    tool = root / ".venv/bin/pio"
    tool.write_text(tool.read_text() + 'print("Writing flash 100%")\n')

    async def scenario():
        upload.confirmations.update(upload.initial, "upload")
        async with upload.run_test(size=(110, 30)) as pilot:
            field = await select_bulk(upload, pilot)
            field.value = "0.6"
            await pilot.press("f5")
            assert isinstance(upload.screen, Confirm)
            assert "Bulk upload" in upload.screen.heading
            assert "0.6 s" in upload.screen.detail and "success" in upload.screen.detail
            started = monotonic()
            await pilot.click("#confirm")
            try:
                async with asyncio.timeout(7):
                    while upload.job and not (upload.job.attempts == 1 and upload.job.waiting):
                        await asyncio.sleep(0.01)
                    await pilot.pause()
                    assert any(
                        "Next upload in 1 s · F6 to stop" in line.text
                        for line in upload.screen._compositor.render_strips()
                    )
                    assert "Waiting · 0/1 OK" in str(upload.query_one("#exit").content)
                    while upload.job and not (upload.job.attempts == 3 and upload.job.waiting):
                        await asyncio.sleep(0.01)
                assert upload.job and field.disabled and upload.query_one("#bulk").disabled
                assert "Attempt 3" in "\n".join(upload.console_log.lines)
                # Flush the screen before the first 100 ms tick, without waiting for CPU idle.
                await pilot.pause(0)
                assert any(
                    "Next" in line.text and "0.6 s" in line.text and "F6 to stop" in line.text
                    for line in upload.screen._compositor.render_strips()
                )
            finally:
                await pilot.press("f6")
                await asyncio.wait_for(upload.workers.wait_for_complete(), 1)
            times = list(map(float, (root / "count").read_text().splitlines()))
            assert len(times) == 3 and min(b - a for a, b in pairwise(times)) >= 0.6
            assert times[0] - started >= 0.6
            assert times[1] - times[0] >= 1
            assert max(b - a for a, b in pairwise(times)) < 1.6
            result = json.loads(upload.history_path.read_text())["result"]
            assert "Bulk" in result and "Stopped" in result and "2/3" in result
            assert not field.disabled and not upload.query_one("#bulk").disabled
            await pilot.pause()
            header = upload.query_one("#log-header")
            row = upload.screen._compositor.render_strips()[header.region.y].text
            assert "Stopped" in row and "2/3" in row and "F7" in row and "100%" not in row
            assert "Bulk upload" in row and " Stopped" in row and row.count("Bulk") == 1
            assert "Writing flash 100%" in upload.console_log.lines
            assert "Next" in "\n".join(upload.console_log.lines)
            assert "Next upload in" not in "\n".join(upload.console_log.lines)

    asyncio.run(scenario())


def test_bulk_refuses_a_changed_image_after_success(upload):
    root = upload.path.parent
    tool = root / ".venv/bin/pio"
    tool.write_text(
        tool.read_text().split("if len(count")[0]
        + 'Path(".pio/build/demo/firmware.bin").write_bytes(b"changed")\n'
    )

    async def scenario():
        async with upload.run_test() as pilot:
            field = await select_bulk(upload, pilot)
            field.value = "0.2"
            await pilot.press("f5")
            await pilot.click("#confirm")
            await asyncio.wait_for(upload.workers.wait_for_complete(), 4)
            assert "changed since review" in "\n".join(upload.console_log.lines)
            assert len((root / "count").read_text().splitlines()) == 1

    asyncio.run(scenario())


@pytest.mark.parametrize("bulk", [False, True])
def test_only_bulk_accepts_another_esp_of_the_same_model(upload, monkeypatch, bulk):
    from firmware_workbench.preflight import Upload, program
    from firmware_workbench.runner import Job

    root = upload.path.parent
    (root / "platformio.ini").write_text(
        "[env:demo]\nplatform=espressif32\nboard_build.mcu=esp32\n"
        "upload_protocol=esptool\nupload_port=COM7\n"
    )
    tool = root / ".venv/bin/esptool"
    tool.touch(mode=0o755)
    monkeypatch.setenv("PATH", str(tool.parent), prepend=os.pathsep)
    answers = iter(
        [
            b"Chip is ESP32\nMAC: 00:11:22:33:44:55\n",
            b"Chip is ESP32\nMAC: 00:11:22:33:44:56\n",
            b"Chip is ESP32-S3\nMAC: 00:11:22:33:44:57\n",
        ]
    )
    monkeypatch.setattr("firmware_workbench.adapters.flash.invoke", lambda args: next(answers))
    check = Upload.inspect(
        replace(upload.initial, environment="demo"),
        "upload",
        retry=not bulk,
        bulk_interval=0.2 if bulk else None,
    )
    job = Job(check.plan)
    delays = []

    async def execute(display):
        return 1 if job.attempts == 1 else 0

    async def wait(seconds=1.0):
        delays.append(seconds)

    job.execute = execute
    job.wait_for_retry = wait
    with pytest.raises(ValueError, match="Unexpected ESP chip" if bulk else "Device ID changed"):
        asyncio.run(program(check, job, lambda text: None))
    assert delays == ([0.2, 1.0, 0.2] if bulk else [1.0])
    assert job.successes == int(bulk)


def test_split_connection_error_and_successful_exit(upload):
    from firmware_workbench.preflight import Upload, program
    from firmware_workbench.runner import Job

    check = Upload.inspect(replace(upload.initial, environment="demo"), "upload", retry=True)
    job = Job(check.plan)

    async def execute(display):
        if job.attempts == 1:
            display("Fatal error: Fai")
            display("led to connect to ESP32\n")
            return 1
        display("Warning: version mismatch in a library\n[SUCCESS]\n")
        return 0

    async def wait():
        assert job.attempts == 1

    job.execute = execute
    job.wait_for_retry = wait
    assert asyncio.run(program(check, job, lambda text: None)) == 0
    assert job.attempts == 2 and job.successes == 1
