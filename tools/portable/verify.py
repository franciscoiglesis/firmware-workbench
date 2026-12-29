"""Exercise the exact portable download outside the checkout, without Python on PATH."""

import os
import plistlib
import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path


def unpack(asset: Path, folder: Path, version: str) -> Path:
    if sys.platform == "darwin":
        subprocess.run(["ditto", "-x", "-k", asset, folder], check=True)
        app = folder / "Firmware Build Flash Monitor.app"
        subprocess.run(["codesign", "--verify", "--deep", "--strict", app], check=True)
        contents = app / "Contents"
        info = plistlib.loads((contents / "Info.plist").read_bytes())
        assert info["CFBundleShortVersionString"] == version.split("rc")[0]
        assert (contents / "Resources" / info["CFBundleIconFile"]).is_file()
        assert os.access(contents / "MacOS" / info["CFBundleExecutable"], os.X_OK)
        return contents / "MacOS/firmware-build-flash-monitor"

    binary = folder / asset.name
    shutil.copyfile(asset, binary)
    binary.chmod(0o755)
    return binary


def verify(asset: Path, folder: Path) -> None:
    with Path("pyproject.toml").open("rb") as project:
        version = tomllib.load(project)["project"]["version"]
    binary = unpack(asset, folder, version)
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(("PYTHON", "VIRTUAL_ENV", "CONDA"))
    }
    # Windows environment lookups are case insensitive until copied into a plain dict.
    env["PATH"] = str(Path(os.environ["SYSTEMROOT"]) / "System32" if os.name == "nt" else folder)

    def run(*args: str, status: int = 0) -> str:
        result = subprocess.run(
            [binary, *args],
            cwd=folder,
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
        )
        if result.returncode != status or "Traceback" in result.stderr:
            raise RuntimeError(f"{args} exited {result.returncode}\n{result.stderr}")
        return result.stdout

    assert run("--version").strip() == f"firmware-build-flash-monitor {version}"
    help_text = run("--help")
    assert all(flag in help_text for flag in ("--project", "--utool", "--licenses", "--self-test"))
    run(status=2)  # Redirected input and output must never start a terminal.
    notices = run("--licenses")
    assert all(name in notices for name in ("Apache License", "Python 3.13", "textual", "pyserial"))
    assert "Self-test passed" in run("--self-test")
    print(f"Portable checks passed for {asset.name}")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="Firmware Ω ") as directory:
        verify(Path(sys.argv[1]).resolve(), Path(directory))
