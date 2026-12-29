"""Bounded local activity journal. Never record arguments, payloads or console output."""

import json
from datetime import UTC, datetime
from pathlib import Path
from tempfile import NamedTemporaryFile

from textual.containers import Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Static


def record(
    path: Path,
    project: str,
    environment: str,
    command: str,
    result: str,
    seconds: float,
    simulated: bool,
    report=None,
):
    path.parent.mkdir(parents=True, exist_ok=True)
    entry = dict(
        time=datetime.now(UTC).isoformat(timespec="seconds"),
        project=project,
        environment=environment,
        command=command,
        result=result,
        seconds=round(seconds, 2),
        simulated=simulated,
        report=report,
    )
    lines = path.read_text(encoding="utf-8").splitlines()[-199:] if path.is_file() else []
    lines.append(json.dumps(entry))
    with NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8", delete=False) as file:
        tmp = Path(file.name)
        try:
            file.write("\n".join(lines) + "\n")
            file.close()
            tmp.replace(path)
        finally:
            tmp.unlink(missing_ok=True)


def reports(path: Path) -> dict[str, str]:
    result = {}
    try:
        lines = path.read_text(encoding="utf-8").splitlines()[-200:]
    except (OSError, ValueError):
        return result
    for line in lines:
        try:
            key, report = json.loads(line)["report"]
            if isinstance(key, str) and isinstance(report, str):
                result[key] = report
        except (TypeError, KeyError, ValueError):
            continue
    return result


def history(path: Path) -> str:
    if not path.is_file():
        return "Build or run a device operation to record an entry."
    rows = []
    for line in reversed(path.read_text(encoding="utf-8").splitlines()[-200:]):
        try:
            row = json.loads(line)
            mode = " · dry run" if row["simulated"] else ""
            rows.append(
                f"{row['time'][:19]}  {row['command']} · {row['result']} · {row['seconds']}s{mode}\n"
                f"{row['environment']} · {row['project']}"
            )
        except (ValueError, TypeError, KeyError):
            continue
    return "\n\n".join(rows)


class History(ModalScreen):
    BINDINGS = [("escape", "dismiss", "Close")]

    def __init__(self, text):
        super().__init__()
        self.text = text

    def compose(self):
        with Vertical(classes="dialog wide"):
            yield Static("History · UTC · Esc to close", classes="heading")
            with VerticalScroll(classes="body"):
                yield Static(self.text, markup=False)
