"""Bounded local activity journal. Never record arguments, payloads or console output."""

import json
from datetime import UTC, datetime
from pathlib import Path

from textual.containers import Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Static

from .storage import locked, replace_text


def record(
    path: Path,
    project: str,
    environment: str,
    command: str,
    result: str,
    seconds: float,
    simulated: bool,
    report=None,
    build=None,
):
    entry = dict(
        time=datetime.now(UTC).isoformat(timespec="seconds"),
        project=project,
        environment=environment,
        command=command,
        result=result,
        seconds=round(seconds, 2),
        simulated=simulated,
        report=report,
        build=build,
    )
    with locked(path):
        lines = []
        if path.exists() or path.is_symlink():
            try:
                if path.is_symlink() or not path.is_file():
                    raise ValueError
                lines = path.read_text(encoding="utf-8").splitlines()
                if not lines:
                    raise ValueError
                for line in lines:
                    old = json.loads(line)
                    if (
                        not isinstance(old, dict)
                        or old.keys() | {"build"} != entry.keys()
                        or not isinstance(old["simulated"], bool)
                        or not isinstance(old["seconds"], (int, float))
                        or any(
                            not isinstance(old[k], str)
                            for k in ("project", "environment", "command", "result", "time")
                        )
                    ):
                        raise ValueError
            except (ValueError, RecursionError) as error:
                raise ValueError(f"Unrecognized history file preserved · {path}") from error
        lines.append(json.dumps(entry))
        replace_text(path, "\n".join(lines[-200:]) + "\n")


def reports(path: Path) -> dict[str, str]:
    result = {}
    try:
        if path.is_symlink() or not path.is_file():
            return result
        lines = path.read_text(encoding="utf-8").splitlines()[-200:]
    except (OSError, ValueError):
        return result
    for line in lines:
        try:
            entry = json.loads(line)
            if not isinstance(entry, dict):
                continue
            for name in ("report", "build"):
                pair = entry.get(name)
                if (
                    isinstance(pair, list)
                    and len(pair) == 2
                    and all(isinstance(i, str) for i in pair)
                ):
                    result[pair[0]] = pair[1]
        except (TypeError, KeyError, ValueError, RecursionError):
            continue
    return result


def history(path: Path) -> str:
    if path.is_symlink() or not path.is_file():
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
        except (ValueError, TypeError, KeyError, RecursionError):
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
