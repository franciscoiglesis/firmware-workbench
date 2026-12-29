import os
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

from firmware_workbench.commands import Settings


def test_version_without_terminal():
    root = Path(__file__).resolve().parents[1]
    project = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    result = subprocess.run(
        [sys.executable, "-m", "firmware_workbench", "--version"],
        env={**os.environ, "PYTHONPATH": str(root / "src")},
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == f"{project['name']} {project['version']}"


def test_portable_monitor_uses_bundled_receiver(tmp_path, monkeypatch):
    (tmp_path / "platformio.ini").write_text("[env:demo]\n")
    settings = Settings(driver="pio", project=str(tmp_path), environment="demo", debug_port="COM7")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setenv("PATH", "")
    assert settings.plan("help", "monitor").argv == [sys.executable, "--serial-rx", "--help"]
    assert settings.plan("monitor").argv == [
        sys.executable,
        "--serial-rx",
        "--debug-port=COM7",
        "--baud=115200",
        "--duration=0",
    ]
    assert settings.plan("build").argv == ["pio", "run", "-e", "demo"]


def test_portable_utool_uses_external_python(tmp_path, monkeypatch):
    import asyncio

    from firmware_workbench.runner import Job

    script = tmp_path / "example tool.py"
    script.write_text("import os,sys\nprint(sys.argv[1], os.getenv('LD_LIBRARY_PATH'))")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setenv("PATH", str(Path(sys.executable).parent))
    monkeypatch.setattr(sys, "executable", str(tmp_path / "portable"))
    monkeypatch.setenv("LD_LIBRARY_PATH", "/frozen:/system")
    monkeypatch.setenv("LD_LIBRARY_PATH_ORIG", "/system")
    plan = Settings(script=str(script)).plan("status")
    output = []
    assert asyncio.run(Job(plan).execute(output.append)) == 0
    assert "".join(output).strip() == "status /system"
    assert os.environ["LD_LIBRARY_PATH"] == "/frozen:/system"
    monkeypatch.setenv("PATH", "")
    with pytest.raises(ValueError, match="Python"):
        asyncio.run(Job(plan).execute(output.append))


def test_self_test_is_isolated(tmp_path):
    root = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        [sys.executable, "-m", "firmware_workbench", "--self-test"],
        cwd=tmp_path,
        env={**os.environ, "PYTHONPATH": str(root / "src"), "XDG_CONFIG_HOME": str(tmp_path)},
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    assert "Self-test passed" in result.stdout
    assert not list(tmp_path.iterdir())


def test_workbench_product_and_launch_options():
    root = Path(__file__).resolve().parents[1]
    meta = tomllib.loads((root / "pyproject.toml").read_text())["project"]
    assert meta["name"] == "firmware-workbench"
    assert meta["scripts"]["fwbench"] == meta["scripts"]["firmware-workbench"]
    help_text = subprocess.check_output(
        [sys.executable, "-m", "firmware_workbench", "--help"],
        env={**os.environ, "PYTHONPATH": str(root / "src")},
        text=True,
    )
    assert "--project" in help_text and "--script" in help_text
    assert "Firmware" in help_text or "firmware-workbench" in help_text


def test_legacy_flag_is_accepted_without_advertising_it():
    root = Path(__file__).resolve().parents[1]
    args = [sys.executable, "-m", "firmware_workbench"]
    env = {**os.environ, "PYTHONPATH": str(root / "src")}
    help_text = subprocess.check_output([*args, "--help"], env=env, text=True)
    assert "--script" in help_text and "utool" not in help_text
    legacy = subprocess.run(
        [*args, "--utool", "tool.py"],
        stdin=subprocess.DEVNULL,
        env=env,
        capture_output=True,
        text=True,
    )
    assert legacy.returncode == 2 and "interactive terminal" in legacy.stderr
