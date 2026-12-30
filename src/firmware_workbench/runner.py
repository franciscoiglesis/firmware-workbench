"""Run one external command, streaming both output channels to the terminal."""

import asyncio
import codecs
import os
import re
import signal
import sys
import threading
from collections.abc import Callable
from contextlib import suppress
from math import ceil
from pathlib import Path
from tempfile import TemporaryDirectory

from .operations import Invocation

RETRY_DELAY = 1.0

# UART captures stay byte-for-byte intact. Filter controls only for display.
ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
PARTIAL_ANSI = re.compile(r"\x1b(?:\[[0-?]*[ -/]*)?\Z")
CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")


def external_environment() -> dict[str, str]:
    """Keep PyInstaller's private libraries out of external tools."""
    env = os.environ.copy()
    env.pop("LD_LIBRARY_PATH", None)
    if "LD_LIBRARY_PATH_ORIG" in env:
        env["LD_LIBRARY_PATH"] = env.pop("LD_LIBRARY_PATH_ORIG")
    return env


class UploadProtocol(asyncio.subprocess.SubprocessStreamProtocol):
    """Drain PlatformIO's final output without waiting forever for inherited writers."""

    def __init__(self, loop, stop_requested):
        super().__init__(limit=65536, loop=loop)
        self.stop_requested = stop_requested

    def connection_made(self, transport):
        super().connection_made(transport)
        self.output = transport.get_pipe_transport(1)

    def process_exited(self):
        super().process_exited()
        # A project helper may still own stdout. Only the actual process exit
        # starts the drain period, never a log message or a quiet programmer.
        if self.output and not self.output.is_closing():
            asyncio.get_running_loop().call_later(0.5, self.finish_output)

    def finish_output(self):
        # F6 needs the open pipe to detect children that ignored SIGINT.
        if not self.stop_requested.is_set():
            self.output.close()


class Job:
    def __init__(self, plan: Invocation):
        self.plan = plan
        self.process: asyncio.subprocess.Process | None = None
        self.stop_requested = asyncio.Event()
        self.stop_probe = threading.Event()
        self.attempts = 0
        self.successes = 0
        self.waiting = False
        self.countdown: Callable[[float | None], None] | None = None
        self.resume = asyncio.Event()
        self.resume.set()
        self.reader: asyncio.Task | None = None

    @property
    def stopping(self):
        return self.stop_requested.is_set()

    async def start_upload(self, *argv, **options):
        loop = asyncio.get_running_loop()
        transport, protocol = await loop.subprocess_exec(
            lambda: UploadProtocol(loop, self.stop_requested), *argv, **options
        )
        return asyncio.subprocess.Process(transport, protocol, loop)

    async def execute(self, display: Callable[[str], None]) -> int:
        if self.plan.simulate:
            display(self.plan.preview + "\n")
            return 0
        argv = self.plan.argv
        if self.plan.native_command == "monitor":
            argv.append("--framed-input")
        if self.plan.project_config:
            with TemporaryDirectory(prefix="fwbench-") as folder:
                config = Path(folder) / "platformio.ini"
                config.write_bytes(self.plan.project_config.encode("utf-8"))
                return await self.run([*argv, "--project-conf", str(config)], display)
        return await self.run(argv, display)

    async def run(self, argv, display):
        external = getattr(sys, "frozen", False) and argv[0] != sys.executable
        environment = external_environment() if external else os.environ.copy()
        if self.plan.command in ("upload", "build-upload"):
            # PlatformIO 6.2 buffers the uploader by line on non-interactive pipes.
            environment.update(
                PLATFORMIO_FORCE_ANSI="true",
                PLATFORMIO_NO_ANSI="false",
                PLATFORMIO_DISABLE_PROGRESSBAR="false",
                PYTHONUNBUFFERED="1",
            )
        environment.update(self.plan.updates)
        launch = (
            self.start_upload
            if self.plan.native_command == "upload"
            else asyncio.create_subprocess_exec
        )
        self.process = process = await launch(
            *argv,
            env=environment,
            cwd=self.plan.cwd,
            stdin=asyncio.subprocess.PIPE
            if self.plan.native_command == "monitor"
            else asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            start_new_session=os.name == "posix",
        )
        assert process.stdout is not None
        self.reader = asyncio.create_task(self.stream(process.stdout, display))
        try:
            if self.stopping:
                await self.stop()
            await self.reader
            return await process.wait()
        except asyncio.CancelledError:
            if self.stopping and self.reader.cancelled():
                return process.returncode if process.returncode is not None else 130
            raise
        finally:
            if process.returncode is None and not self.stopping:
                await self.stop()

    async def stream(self, output: asyncio.StreamReader, display: Callable[[str], None]):
        decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        column = 0
        pending = ""
        while data := await output.read(8192):
            text = pending + decoder.decode(data)
            pending = ""
            if partial := PARTIAL_ANSI.search(text):
                pending = partial.group()[:128]
                text = text[: partial.start()]
            text = CONTROL.sub("�", ANSI.sub("", text))
            # A raw adapter may never send a newline. Bound the size of each log row.
            lines = []
            for part in text.splitlines(keepends=True):
                while len(part) + column > 8192:
                    cut = 8192 - column
                    lines.append(part[:cut] + "\n")
                    part = part[cut:]
                    column = 0
                lines.append(part)
                column = 0 if part.endswith(("\n", "\r")) else column + len(part)
            display("".join(lines))
            await asyncio.sleep(0)
        if tail := decoder.decode(b"", final=True):
            display(tail)

    async def send(self, data: bytes) -> None:
        if not 1 <= len(data) <= 4096:
            raise ValueError("Send 1–4096 bytes.")
        await self._frame(data)

    async def reconnect(self):
        await self._frame(b"")

    async def _frame(self, data: bytes):
        if not self.process or self.stopping or not self.process.stdin:
            raise RuntimeError("Serial monitor is not running.")
        self.process.stdin.write(len(data).to_bytes(2, "big") + data)
        await self.process.stdin.drain()

    async def wait_for_retry(self, seconds: float = RETRY_DELAY):
        loop = asyncio.get_running_loop()
        deadline = loop.time() + seconds
        step = 0.1 if seconds < 1 else 1
        self.waiting = True
        try:
            while not self.stopping and (now := loop.time()) < deadline:
                wake = deadline
                if self.countdown:
                    # Align each update to the same deadline, even after a slow redraw.
                    remaining = deadline - now
                    ticks = ceil(remaining / step)
                    self.countdown(min(seconds, ticks * step))
                    wake = min(deadline, now + (remaining % step or step))
                with suppress(TimeoutError):
                    async with asyncio.timeout_at(wake):
                        await self.stop_requested.wait()
        finally:
            self.waiting = False
            if self.countdown:
                self.countdown(None)

    async def stop(self) -> None:
        self.stop_probe.set()
        self.stop_requested.set()
        self.resume.set()
        process = self.process
        if process is None or self.reader is None:
            return
        if process.returncode is not None and self.reader.done():
            return

        # A child may own the output pipe after the group leader has exited.
        def interrupt(force):
            with suppress(ProcessLookupError):
                if os.name == "posix":
                    os.killpg(process.pid, signal.SIGKILL if force else signal.SIGINT)
                elif process.returncode is None:
                    process.kill() if force else process.terminate()

        interrupt(False)
        waiter = asyncio.create_task(process.wait())
        try:
            _, pending = await asyncio.wait((waiter, self.reader), timeout=3)
            if pending:
                interrupt(True)
                # Detached processes can keep the pipe open beyond the group's lifetime.
                await asyncio.wait(pending, timeout=0.5)
                if not self.reader.done():
                    self.reader.cancel()
        finally:
            if not waiter.done():
                waiter.cancel()
