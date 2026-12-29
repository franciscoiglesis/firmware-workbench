"""Check the extracted distribution with no site packages or network installations."""

import argparse
import subprocess
import sys
import tempfile
import tomllib
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dist", type=Path, default=ROOT / "dist")
    dist = parser.parse_args().dist
    meta = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    name = f"{meta['name']}-{meta['version']}-offline"
    archive = dist / f"{name}.zip"
    assert archive.is_file(), f"Missing offline distribution {archive}"
    base = f"{meta['name'].replace('-', '_')}-{meta['version']}"
    manifest = (dist / "SHA256SUMS").read_text(encoding="ascii").splitlines()
    assert {archive.name, f"{base}-py3-none-any.whl", f"{base}.tar.gz"} <= {
        line.split("  ", 1)[1] for line in manifest
    }, "Missing package checksums"
    with tempfile.TemporaryDirectory() as tmp:
        with zipfile.ZipFile(archive) as bundle:
            bundle.extractall(tmp)
        home = Path(tmp) / name
        assert (home / "docs/tools.md").is_file()
        assert (home / "LICENSE").read_bytes() == (ROOT / "LICENSE").read_bytes()
        assert (home / "docs/licenses/pyserial-3.5.txt").is_file()
        assert not list(home.rglob("direct_url.json"))
        subprocess.run(
            [
                sys.executable,
                "-I",
                "-S",
                "-c",
                "import sys; sys.path.insert(0, 'packages'); import serial",
            ],
            cwd=home,
            check=True,
        )
        command = [sys.executable, "-I", "-S", str(home / "start.py")]
        version = subprocess.check_output([*command, "--version"], cwd=tmp, text=True)
        assert version.strip() == f"{meta['name']} {meta['version']}"
        help_text = subprocess.check_output([*command, "--help"], cwd=tmp, text=True)
        assert "--project" in help_text and "--script" in help_text
        subprocess.run([*command, "--self-test"], cwd=tmp, check=True, timeout=60)
    print("Offline imports, command help and terminal dry run passed.")


if __name__ == "__main__":
    main()
