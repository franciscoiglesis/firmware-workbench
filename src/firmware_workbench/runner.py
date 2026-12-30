"""Run one external command, streaming both output channels to the terminal."""

import asyncio
import codecs
import os
import re
import signal
import sys
from collections.abc import Callable
from contextlib import suppress
from pathlib import Path
from tempfile import TemporaryDirectory

from .operations import Invocation

# UART captures stay byte-for-byte intact. Filter controls only for display.
ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")


def external_environment() -> dict[str, str]:
    """Keep PyInstaller's private libraries out of external tools."""
    env = os.environ.copy()
    env.pop("LD_LIBRARY_PATH", None)
    if "LD_LIBRARY_PATH_ORIG" in env:
        env["LD_LIBRARY_PATH"] = env.pop("LD_LIBRARY_PATH_ORIG")
    return env


class Job:
    def __init__(self, plan: Invocation):
        self.plan = plan
        self.process: asyncio.subprocess.Process | None = None
        self.stopping = False
        self.reader: asyncio.Task | None = None

    async def execute(self, display: Callable[[str], None]) -> int:
        if self.plan.simulate:
            display(self.plan.preview + "\n")
            return 0
        argv = self.plan.argv
        if self.plan.project_config:
            with TemporaryDirectory(prefix="fwbench-") as folder:
                config = Path(folder) / "platformio.ini"
                config.write_bytes(self.plan.project_config.encode("utf-8"))
                return await self.run([*argv, "--project-conf", str(config)], display)
        return await self.run(argv, display)

    async def run(self, argv, display):
        external = getattr(sys, "frozen", False) and argv[0] != sys.executable
        environment = external_environment() if external else os.environ.copy()
        environment.update(self.plan.updates)
        self.process = process = await asyncio.create_subprocess_exec(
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
        while data := await output.read(8192):
            text = CONTROL.sub("�", ANSI.sub("", decoder.decode(data)))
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
        if not self.process or self.stopping or not self.process.stdin:
            raise RuntimeError("Serial monitor is not running.")
        self.process.stdin.write(data)
        await self.process.stdin.drain()

    async def stop(self) -> None:
        self.stopping = True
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
