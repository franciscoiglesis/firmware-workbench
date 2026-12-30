"""Offline smoke test shared by the installed, portable and extracted applications."""

import tempfile
from pathlib import Path

from .app import Workbench
from .runner import Job


async def check() -> None:
    with tempfile.TemporaryDirectory() as directory:
        project = Path(directory)
        (project / "platformio.ini").write_text("[env:demo]\nplatform = native\n")
        app = Workbench(project / "test.json", project=project)
        async with app.run_test(size=(80, 24)) as pilot:
            steps = app.menu.get_option_index("build")
            await pilot.press(*(["down"] * steps), "tab", "space")
            if app.command != "build" or not app.plan().simulate:
                raise RuntimeError("Could not select a simulated build.")
            await pilot.press("f5")
            await app.workers.wait_for_complete()
            if not any(
                "[dry-run]" in line and "run -e demo" in line for line in app.console_log.lines
            ):
                raise RuntimeError("The build preview did not appear.")
            help_plan = app.form.read().plan("help", "monitor")
        output = []
        code = await Job(help_plan).execute(output.append)
        if code != 0 or "--debug-port" not in "".join(output):
            raise RuntimeError("Serial receiver help failed: " + "".join(output))
    print("Self-test passed (build dry run and serial receiver help).")
