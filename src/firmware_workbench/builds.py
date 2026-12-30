"""Private records of the inputs used to produce firmware."""

import hashlib
import json
import os
import stat
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from rich.text import Text

from .artifacts import application_images, parameter_stamp
from .parameters import allowed
from .storage import locked, replace_text

MAX_BYTES = 8 * 1024 * 1024


@dataclass(frozen=True)
class Build:
    time: str
    parameters: tuple[tuple[str, str], ...]


def describe_build(hashes, build, current):
    """Format the same reviewed firmware for the options pane and the upload log."""
    images = application_images(hashes)
    if not images:
        message = "No firmware · Build first"
        return Text(message), message
    if len({path.stem for path in images}) != 1:
        message = "Multiple images · Check F9"
        return Text(message), message
    summary = Text()
    for image in images:
        info = image.stat()
        name = "".join(c if c.isprintable() else "�" for c in image.name)
        summary.append(name, style="bold")
        summary.append(f"\n{info.st_size:,} B · SHA-256 {hashes[image][:10]}\n")
    if build and build.time:
        date = datetime.fromisoformat(build.time).astimezone().strftime("Built %Y-%m-%d %H:%M")
    else:
        date = datetime.fromtimestamp(info.st_mtime).strftime("Modified %Y-%m-%d %H:%M")
    summary.append(date)
    if not build or not build.parameters:
        heading = "No build parameters" if build else "Build parameters unavailable"
        summary.append("\n" + heading)
        return summary, summary.plain
    selected = dict(current)
    ordered = sorted(build.parameters, key=lambda pair: selected.get(pair[0]) == pair[1])
    values = [f"{key}={value}" for key, value in ordered]
    output = "\n".join([summary.plain, "Build parameters used", *values])
    more = f" · +{len(values) - 3} in Ctrl+P" if len(values) > 3 else ""
    summary.append("\nBuilt with" + more, style="bold")
    for line in values[:3]:
        summary.append("\n" + line)
    return summary, output


def record_key(settings, image_key):
    # Separate projects even if they share a PlatformIO build directory.
    scope = [str(settings.target_path()), settings.environment, image_key]
    return hashlib.sha256(json.dumps(scope).encode()).hexdigest()


def check_private(path, *, directory=False):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    valid = (
        stat.S_ISDIR(info.st_mode)
        if directory
        else (stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size <= MAX_BYTES)
    )
    if not valid or (os.name == "posix" and (info.st_uid != os.getuid() or info.st_mode & 0o077)):
        raise ValueError(f"Expected a private {'directory' if directory else 'file'} at {path}")
    return True


def valid_values(values):
    return isinstance(values, dict) and all(
        allowed(key) and isinstance(value, str) and len(value) <= 256 and value.isprintable()
        for key, value in values.items()
    )


class BuildStore:
    def __init__(self, config: Path):
        state = Path(os.getenv("XDG_STATE_HOME", ""))
        if not state.is_absolute():
            state = Path.home() / ".local/state"
        scope = hashlib.sha256(os.fsencode(config.absolute())).hexdigest()[:16]
        self.path = state / "firmware-workbench" / f"builds-{scope}.json"

    def check_folder(self, settings):
        folder = self.path.parent
        root = settings.target_path()
        if folder.is_relative_to(root) or folder.resolve().is_relative_to(root):
            raise ValueError("Choose an XDG_STATE_HOME outside the project.")
        return check_private(folder, directory=True)

    def read(self):
        if not check_private(self.path):
            return {}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if data.keys() != {"version", "builds"} or data["version"] != 1:
                raise ValueError
            records = data["builds"]
            for key, entry in records.items():
                if len(key) != 64 or entry.keys() != {"time", "parameters", "stamp"}:
                    raise ValueError
                datetime.fromisoformat(entry["time"])
                values = entry["parameters"]
                if not valid_values(values) or entry["stamp"] != parameter_stamp(
                    sorted(values.items())
                ):
                    raise ValueError
            return records
        except (AttributeError, TypeError, ValueError, RecursionError) as error:
            raise ValueError(f"Unrecognized build records preserved at {self.path}") from error

    def find(self, settings, image_key):
        if self.check_folder(settings):
            entry = self.read().get(record_key(settings, image_key))
            if entry:
                return Build(entry["time"], tuple(sorted(entry["parameters"].items())))
        return None

    def save(self, settings, identity, parameters):
        values = dict(parameters)
        if not valid_values(values):
            raise ValueError("Some parameter values cannot be stored safely.")
        if not self.check_folder(settings):
            self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            self.check_folder(settings)
        with locked(self.path):
            records = self.read()
            key = record_key(settings, identity[0])
            records.pop(key, None)
            records[key] = dict(
                time=datetime.now().astimezone().isoformat(timespec="seconds"),
                parameters=values,
                stamp=identity[1],
            )
            while len(records) > 200:
                records.pop(next(iter(records)))
            text = json.dumps(dict(version=1, builds=records)) + "\n"
            if len(text) > MAX_BYTES:
                raise ValueError("Build records exceed the 8 MiB limit.")
            replace_text(self.path, text)
