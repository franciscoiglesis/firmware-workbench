"""Small read-only project console with no external command execution."""

import os
import re
import shlex
import stat
from contextlib import ExitStack
from itertools import islice
from pathlib import Path

from textual.binding import Binding
from textual.widgets import Input

from .commands import Settings
from .native import NativeProject
from .ports import listing

LIMIT = 16384
HELP = "help · pwd · ls [folder] · cat <file> · ports · status · clear\nUse quotes for spaces. Paths are relative to the project."


class UploadProgress:
    """Keep partial lines visible and replace percentage redraws until a newline."""

    percentage = re.compile(r"(?<![\d.])(?:100|\d{1,2})(?:\.\d+)?[ ]?%")
    progress = re.compile(
        r"^[ \t]*(?:\d|[|#\[]|writing|reading|verifying|erasing|uploading|flashing|programming|progress)",
        re.I,
    )

    def __init__(self):
        self.line = ""
        self.percent = ""
        self.carriage = False
        self.redraw = False

    def feed(self, text: str) -> str:
        complete = []
        for part in re.split(r"([\r\n])", text):
            if not part:
                continue
            if part == "\n":
                complete.append(self.line + "\n")
                self.line = ""
                self.carriage = self.redraw = False
            elif part == "\r":
                self.carriage = True
            else:
                if self.carriage:
                    if self.line and not self.redraw:
                        complete.append(self.line + "\n")
                    self.line = ""
                    self.carriage = self.redraw = False
                self.line += part
                if self.line.startswith("Attempt "):
                    self.percent = ""
                if self.progress.match(self.line) and (match := self.percentage.search(self.line)):
                    self.percent = match.group()
                    self.redraw = True
        return "".join(complete)


class Prompt(Input):
    BINDINGS = [
        Binding("up", "recall(-1)", show=False),
        Binding("down", "recall(1)", show=False),
    ]

    def __init__(self):
        super().__init__(
            id="prompt", compact=True, max_length=512, placeholder="› Ctrl+K · help for commands"
        )
        self.history = []
        self.position = 0

    def remember(self, line: str):
        self.history = [*self.history[-49:], line]
        self.position = len(self.history)
        self.value = ""

    def action_recall(self, step: int):
        self.position = min(len(self.history), max(0, self.position + step))
        self.value = self.history[self.position] if self.position < len(self.history) else ""
        self.cursor_position = len(self.value)


def display(text: str) -> str:
    safe = "".join(c if c.isprintable() or c in "\n\t" else "�" for c in text[:LIMIT])
    return safe + ("\n[truncated]" if len(text) > LIMIT else "")


def inspect_path(root: Path, name: str, directory: bool) -> str:
    path = Path(name)
    if path.anchor or ".." in path.parts or ":" in name or (not directory and not path.parts):
        raise ValueError("Use a project-relative path.")
    with ExitStack() as files:
        if os.name == "posix":
            # Pin each directory so a concurrent link swap cannot escape the project.
            flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
            parent = os.open(root, flags | os.O_DIRECTORY)
            files.callback(os.close, parent)
            for part in path.parts if directory else path.parts[:-1]:
                parent = os.open(part, flags | os.O_DIRECTORY, dir_fd=parent)
                files.callback(os.close, parent)
            if directory:
                location = parent
            else:
                info = os.stat(path.name, dir_fd=parent, follow_symlinks=False)
                if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                    raise ValueError("Choose a regular, unlinked project file.")
                fd = os.open(path.name, flags | os.O_NOCTTY, dir_fd=parent)
                files.callback(os.close, fd)
                if not os.path.samestat(info, os.fstat(fd)):
                    raise ValueError("File changed. Try again.")
                return os.read(fd, LIMIT + 1).decode(errors="replace")
        else:
            location = root
            for part in path.parts:
                location /= part
                if (
                    location.is_reserved()
                    or location.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT
                ):
                    raise ValueError("Links and reserved names are unavailable.")
            if not location.resolve(strict=True).is_relative_to(root):
                raise ValueError("Choose a file in this project.")
            if not directory:
                if not location.is_file() or location.stat().st_nlink != 1:
                    raise ValueError("Choose a regular, unlinked project file.")
                with location.open("rb") as stream:
                    return stream.read(LIMIT + 1).decode(errors="replace")
        with os.scandir(location) as entries:
            names = [entry.name for entry in islice(entries, 501)]
            return "\n".join(sorted(names[:500])) + ("\n[truncated]" if len(names) > 500 else "")


def command(line: str, settings: Settings) -> str:
    if not line.isprintable() or any(c in line for c in "|&;$<>\\`"):
        raise ValueError("Shell syntax is unavailable. Enter help for commands.")
    args = shlex.split(line)
    if args == ["help"]:
        return HELP
    if args == ["ports"]:
        return listing()
    if not settings.target:
        raise ValueError("Choose a project in F3.")
    root = settings.target_path()
    if settings.driver == "script":
        if not root.is_file():
            raise ValueError("Choose a valid project script in F3.")
        root = root.parent
    elif not (root / "platformio.ini").is_file():
        raise ValueError("Choose a valid PlatformIO project in F3.")
    else:
        NativeProject.read(settings.project)
    match args:
        case ["pwd"]:
            return str(root)
        case ["status"]:
            return (
                f"{settings.target_path()} · {settings.environment or settings.driver}\n"
                f"Programmer {settings.port or 'project / auto'} · UART {settings.debug_port or '–'} at {settings.baud}"
            )
        case ["ls"]:
            return inspect_path(root, ".", True)
        case ["ls" | "cat", name]:
            return inspect_path(root, name, args[0] == "ls")
        case _:
            raise ValueError("Unknown command or arguments. Enter help.")
