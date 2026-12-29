"""Standalone launcher. The Python installation keeps its original entry point."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

from firmware_build_flash_monitor.cli import main
from firmware_build_flash_monitor.runner import external_environment


def launch_terminal() -> bool:
    """Handle Linux desktop launches with both input and output attached to /dev/null."""
    if not (os.getenv("DISPLAY") or os.getenv("WAYLAND_DISPLAY")):
        return False
    if os.getenv("FIRMWARE_BUILD_FLASH_MONITOR_TERMINAL") or os.getenv("CI"):
        return False
    null = os.stat(os.devnull)
    if any(not os.path.samestat(os.fstat(fd), null) for fd in (0, 1)):
        return False

    env = external_environment()
    env["FIRMWARE_BUILD_FLASH_MONITOR_TERMINAL"] = "1"
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    for name, flag in (
        ("xdg-terminal-exec", "--"),
        ("x-terminal-emulator", "-e"),
        ("gnome-terminal", "--"),
        ("konsole", "-e"),
        ("xterm", "-e"),
    ):
        terminal = shutil.which(name)
        if terminal:
            try:
                subprocess.Popen([terminal, flag, sys.executable], env=env, start_new_session=True)
                return True
            except OSError:
                continue
    return False


def run() -> int:
    args = sys.argv[1:]
    if args == ["--licenses"]:
        sys.stdout.buffer.write(Path(__file__).with_name("LICENSES.txt").read_bytes())
        return 0
    if args[:1] == ["--serial-rx"]:
        from firmware_build_flash_monitor import serial_rx

        del sys.argv[1]
        return serial_rx.main()
    if sys.platform == "linux" and not args and launch_terminal():
        return 0
    if sys.platform == "win32":
        # Do not pass the bootloader's private DLL search directory to firmware tools.
        import ctypes

        ctypes.windll.kernel32.SetDllDirectoryW(None)
    return main()


if __name__ == "__main__":
    raise SystemExit(run())
