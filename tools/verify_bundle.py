"""Check the extracted distribution with no site packages or network installations."""

import subprocess
import sys
import tempfile
import tomllib
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    meta = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    name = f"{meta['name']}-{meta['version']}-offline"
    archive = ROOT / "dist" / f"{name}.zip"
    assert archive.is_file(), f"Missing offline distribution {archive}"
    with tempfile.TemporaryDirectory() as tmp:
        with zipfile.ZipFile(archive) as bundle:
            bundle.extractall(tmp)
        home = Path(tmp) / name
        assert (home / "docs/tools.md").is_file()
        help_text = subprocess.check_output(
            [sys.executable, "-S", str(home / "start.py"), "--help"], cwd=tmp, text=True
        )
        assert "--project" in help_text and "--utool" in help_text
        subprocess.run(
            [
                sys.executable,
                "-S",
                "-c",
                """
import asyncio
import sys
from pathlib import Path
sys.path.insert(0, "packages")
import serial
from firmware_build_flash_monitor.app import Workbench

async def smoke():
    project = Path.cwd()
    (project / 'platformio.ini').write_text('[env:demo]\\nplatform = native\\n')
    app = Workbench(Path('test.json'), project=project)
    async with app.run_test(size=(80,24)) as pilot:
        await pilot.press('down','down','down','tab','space','f5')
        await app.workers.wait_for_complete()
        assert any('[dry-run]' in line and 'run -e demo' in line for line in app.console_log.lines)
asyncio.run(smoke())
""",
            ],
            cwd=home,
            check=True,
        )
    print("Offline imports, command help and terminal dry run passed.")


if __name__ == "__main__":
    main()
