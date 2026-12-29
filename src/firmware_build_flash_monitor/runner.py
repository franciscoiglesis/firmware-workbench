"""Run exactly one utool subprocess, streaming both output channels to the terminal."""

import asyncio
import codecs
import os
import re
import signal
import sys
from collections.abc import Callable

from .commands import Invocation

# UART captures stay byte-for-byte intact in utool. Filter controls only for display.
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

    async def execute(self, display: Callable[[str], None]) -> int:
        if self.plan.simulate:
            display(self.plan.preview + "\n")
            return 0
        argv = self.plan.argv
        external = getattr(sys, "frozen", False) and argv[0] != sys.executable
        self.process = process = await asyncio.create_subprocess_exec(
            *argv,
            env=external_environment() if external else None,
            cwd=self.plan.cwd,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            start_new_session=os.name == "posix",
        )
        assert process.stdout is not None
        decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        column = 0
        try:
            if self.stopping:
                await self.stop()
            while data := await process.stdout.read(8192):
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
            return await process.wait()
        finally:
            if process.returncode is None:
                await self.stop()

    async def stop(self) -> None:
        self.stopping = True
        process = self.process
        if process is None or process.returncode is not None:
            return
        try:
            if os.name == "posix":
                # Ctrl-C semantics let utool unwind the UART context and restore termios.
                os.killpg(process.pid, signal.SIGINT)
            else:
                process.terminate()
            try:
                await asyncio.wait_for(process.wait(), timeout=3)
            except TimeoutError:
                if os.name == "posix":
                    os.killpg(process.pid, signal.SIGKILL)
                else:
                    process.kill()
                await process.wait()
        except ProcessLookupError:
            pass
