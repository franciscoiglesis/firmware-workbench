"""Small read-only project console with no external command execution."""

import os
import re
import shlex
import stat
from contextlib import ExitStack, contextmanager
from itertools import islice
from pathlib import Path

from textual.binding import Binding
from textual.widgets import Input

from . import __version__
from .commands import Settings
from .native import NativeProject
from .ports import listing

LIMIT = 16384
HELP = """help · clear · version · ports
pwd · status · envs · ls [folder]
cat <file> · stat <file>
head [-n count] <file>
tail [-n count] <file>
grep [-i] <text> <file>
Quote paths containing spaces."""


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
    HINT = "› Ctrl+K or / · help for commands"
    BINDINGS = [
        Binding("up", "recall(-1)", show=False),
        Binding("down", "recall(1)", show=False),
    ]

    def __init__(self):
        super().__init__(id="prompt", compact=True, max_length=512, placeholder=self.HINT)
        self.history = []
        self.position = 0

    def on_focus(self):
        self.placeholder = "Console › help · pwd · ls   Esc back"

    def on_blur(self):
        self.placeholder = self.HINT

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


@contextmanager
def open_path(root: Path, name: str, *, directory=False):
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
                yield parent
                return
            info = os.stat(path.name, dir_fd=parent, follow_symlinks=False)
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
            if directory:
                yield location
                return
            info = location.stat()
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError("Choose a regular, unlinked project file.")
        if os.name == "posix":
            fd = os.open(path.name, flags | os.O_NOCTTY, dir_fd=parent)
            files.callback(os.close, fd)
        else:
            fd = files.enter_context(location.open("rb")).fileno()
        opened = os.fstat(fd)
        if not os.path.samestat(info, opened) or opened.st_nlink != 1:
            raise ValueError("File changed. Try again.")
        yield fd


def file_query(root, name, action, *, count=10, needle="", ignore_case=False):
    with open_path(root, name) as fd:
        size = os.fstat(fd).st_size
        if action == "stat":
            return f"{size} bytes"
        if action == "tail" and size > LIMIT:
            os.lseek(fd, size - LIMIT, os.SEEK_SET)
        text = os.read(fd, LIMIT).decode(errors="replace")
    truncated = size > LIMIT
    if action in ("head", "tail"):
        lines = text.splitlines()
        truncated = truncated and len(lines) <= count
        text = "\n".join(lines[:count] if action == "head" else lines[-count:])
    elif action == "grep":
        if ignore_case:
            needle = needle.casefold()
        text = (
            "\n".join(
                line
                for line in text.splitlines()
                if needle in (line.casefold() if ignore_case else line)
            )
            or "No matches."
        )
    if truncated:
        return "[truncated]\n" + text if action == "tail" else text + "\n[truncated]"
    return text


def command(line: str, settings: Settings) -> str:
    if not line.isprintable() or any(c in line for c in "|&;$<>\\`"):
        raise ValueError("Shell syntax is unavailable. Enter help for commands.")
    args = shlex.split(line)
    if args == ["help"]:
        return HELP
    if args == ["version"]:
        return f"Firmware Workbench {__version__}"
    if args == ["ports"]:
        return listing()
    if not settings.target:
        raise ValueError("Choose a project in F3.")
    root = settings.target_path()
    project = None
    if settings.driver == "script":
        if not root.is_file():
            raise ValueError("Choose a valid project script in F3.")
        root = root.parent
    elif not (root / "platformio.ini").is_file():
        raise ValueError("Choose a valid PlatformIO project in F3.")
    else:
        project = NativeProject.read(settings.project)
    match args:
        case ["pwd"]:
            return str(root)
        case ["status"]:
            return (
                f"{settings.target_path()} · {settings.environment or settings.driver}\n"
                f"Programmer {settings.port or 'project / auto'} · UART {settings.debug_port or '–'} at {settings.baud}"
            )
        case ["envs"]:
            if project is None:
                raise ValueError("Choose a PlatformIO project in F3.")
            return "\n".join(
                ("* " if name == settings.environment else "  ") + name
                for name in project.environments
            )
        case ["ls"] | ["ls", _]:
            with open_path(root, args[1] if len(args) == 2 else ".", directory=True) as folder:
                with os.scandir(folder) as entries:
                    names = [entry.name for entry in islice(entries, 501)]
            return "\n".join(sorted(names[:500])) + ("\n[truncated]" if len(names) > 500 else "")
        case ["cat" | "stat" | "head" | "tail", name]:
            return file_query(root, name, args[0])
        case ["head" | "tail", "-n", count, name]:
            if not count.isdecimal() or not 1 <= int(count) <= LIMIT:
                raise ValueError(f"Choose a line count from 1 to {LIMIT}.")
            return file_query(root, name, args[0], count=int(count))
        case ["grep", needle, name] | ["grep", "-i", needle, name] if needle:
            return file_query(root, name, "grep", needle=needle, ignore_case=len(args) == 4)
        case _:
            raise ValueError("Unknown command or arguments. Enter help.")
