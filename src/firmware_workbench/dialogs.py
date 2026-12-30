"""Short keyboard-accessible dialogs."""

from pathlib import Path

from rich.text import Text
from textual import on
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Checkbox, DirectoryTree, Input, OptionList, Select, Static

from .profiles import check_name
from .widgets import StateCheckbox


class Confirm(ModalScreen[bool]):
    BINDINGS = [("escape", "dismiss(False)", "Cancel")]

    def __init__(self, title: str, detail: str, label: str, *, details=""):
        super().__init__()
        self.details = details
        self.heading = title
        self.detail = detail
        self.label = label
        self.can_remember = self.remember = False

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog"):
            yield Static(self.heading, classes="warning heading", markup=False)
            with VerticalScroll(classes="body"):
                yield Static(self.detail, markup=False)
            if self.can_remember:
                yield StateCheckbox(
                    "Do not ask again for this project", id="remember", compact=True
                )
            with Horizontal(classes="buttons"):
                yield Button("Cancel", id="cancel")
                if self.details:
                    yield Button("Details", id="details")
                yield Button(self.label, id="confirm", classes="danger")

    def on_mount(self):
        self.query_one("#cancel").focus()

    def on_button_pressed(self, event: Button.Pressed):
        if event.button.id == "details":
            self.app.push_screen(Preview(self.details))
            return
        if self.can_remember:
            self.remember = self.query_one("#remember", Checkbox).value
        self.dismiss(event.button.id == "confirm")


class Preview(ModalScreen):
    BINDINGS = [("escape", "dismiss", "Close"), ("ctrl+p", "dismiss", "Close")]

    def __init__(self, text: str):
        super().__init__()
        self.text = text

    def compose(self):
        with Vertical(classes="dialog wide"):
            yield Static("Command preview", classes="heading")
            with VerticalScroll(classes="body"):
                yield Static(self.text, markup=False)
            yield Button("Close   Esc", classes="primary")

    def on_button_pressed(self):
        self.dismiss()


class ProfileName(ModalScreen[str]):
    BINDINGS = [("escape", "dismiss", "Cancel")]

    def __init__(self, current: str, path: Path, *, presets=False):
        super().__init__()
        self.current = current
        self.path = path
        self.presets = presets

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog"):
            yield Static("Save profile", classes="heading")
            yield Static(
                "Change the name to save a copy." if self.current else "Name this profile."
            )
            yield Input(self.current, id="name", max_length=32, compact=True)
            if self.presets:
                with Horizontal(classes="buttons"):
                    for name in ("Development", "Production", "Diagnostics"):
                        yield Button(name, id="preset-" + name.lower(), classes="preset")
            path = Static(str(self.path), id="save-path", markup=False, classes="muted")
            path.tooltip = Text(str(self.path))
            yield path
            with Horizontal(classes="buttons"):
                yield Button("Cancel", id="cancel")
                yield Button("Save", id="accept", classes="primary")

    @on(Button.Pressed, ".preset")
    def choose_name(self, event):
        field = self.query_one("#name", Input)
        field.value = str(event.button.label)
        field.focus()

    @on(Button.Pressed, "#cancel")
    def cancel(self):
        self.dismiss()

    @on(Input.Submitted)
    @on(Button.Pressed, "#accept")
    def save(self):
        name = self.query_one(Input).value.strip()
        try:
            check_name(name)
        except ValueError as error:
            self.query_one("#save-path", Static).update(str(error))
            return
        self.dismiss(name)


class ConnectionPicker(ModalScreen[str]):
    BINDINGS = [("escape", "dismiss", "Cancel")]

    def __init__(self, choices):
        super().__init__()
        self.choices = choices

    def compose(self):
        labels = {
            "port": "Upload",
            "upload_speed": "Speed",
            "debug_port": "UART",
            "baud": "Baud",
            "duration": "Seconds",
            "output": "Capture",
            "hex_view": "Hex",
            "quiet": "Quiet",
            "follow": "Follow",
        }
        different = [k for k in labels if len({v[k] for v in self.choices.values()}) > 1]

        def describe(name, values):
            text = Text()
            text.append(name, style="bold")
            for key in different:
                value = values[key]
                if isinstance(value, bool):
                    value = "on" if value else "off"
                text.append(f"  ·  {labels[key]} {value or ('auto' if key == 'port' else '–')}")
            return text

        with Vertical(classes="dialog"):
            yield Static("Choose shared connection settings", classes="heading")
            yield Static("F4 saves your choice for all environments.")
            yield OptionList(
                *(describe(name, v) for name, v in self.choices.items()),
                id="connection-choices",
            )
            yield Button("Cancel", id="cancel")

    def on_option_list_option_selected(self, event):
        self.dismiss(list(self.choices)[event.option_index])

    def on_button_pressed(self):
        self.dismiss()


class PortPicker(ModalScreen[str]):
    BINDINGS = [("escape", "dismiss", "Cancel")]

    def __init__(self, label: str, ports: list[str]):
        super().__init__()
        self.label = label
        self.ports = ports

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog"):
            yield Static(f"Select {self.label}", classes="heading")
            yield OptionList(*(Text(port) for port in self.ports), id="ports")
            yield Static(
                "You can also enter a port manually.",
                classes="muted",
            )
            yield Button("Cancel", id="cancel")

    def on_option_list_option_selected(self, event: OptionList.OptionSelected):
        self.dismiss(self.ports[event.option_index])

    def on_button_pressed(self):
        self.dismiss()


GUIDE = """[b]Workspace[/b]
↑ ↓  Select command      Tab / Shift+Tab  Move focus
Enter / Space  Select    Esc  Back or close
F1  Help     F2  Menu     F3  Settings     F4  Save profile
F5  Run or open           F6  Stop         F7  Expand log
F8  Device tools          F9  Build files  F10  History
Ctrl+P  Command preview   Ctrl+B  Build parameters
Ctrl+K or / from menu  Console   Ctrl+Q  Quit

[b]Serial monitor[/b]
Ctrl+T  Send text or hex  Ctrl+L  Clear display
Follow output keeps the latest data in view.
Recover USB in the menu can reopen the active port.

[b]Projects[/b]
F4 shares programmer and UART settings across environments.
F3 → Reset confirmations restores prompts. * marks edits.
Upload only uses the last build. F6 stops retries and bulk uploads.
Type help in the console for read-only commands.
"""


class Guide(ModalScreen):
    BINDINGS = [("escape", "dismiss", "Close"), ("f1", "dismiss", "Close")]

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog"):
            yield Static("Keyboard shortcuts", classes="heading")
            with VerticalScroll(classes="body"):
                yield Static(GUIDE)
            yield Button("Close   Esc", classes="primary")

    def on_button_pressed(self):
        self.dismiss()


class ProjectPicker(ModalScreen[str]):
    """Browse folders and return the project directory containing the selected INI."""

    BINDINGS = [("escape", "dismiss", "Cancel")]

    def __init__(self, folder: str):
        super().__init__()
        try:
            directory = Path(folder).expanduser().resolve() if folder else Path.home()
        except (OSError, RuntimeError):
            directory = Path.home()
        self.root = directory if directory.is_dir() else directory.parent
        if not self.root.is_dir():
            self.root = Path.home()

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog"):
            yield Static("Select platformio.ini", classes="heading")
            yield Static(str(self.root), id="tree-root", markup=False, classes="muted")
            yield DirectoryTree(self.root, id="folders")
            with Horizontal(classes="buttons"):
                yield Button("Parent", id="parent")
                yield Button("Home", id="home")
                yield Button("Cancel", id="cancel")

    def on_button_pressed(self, event: Button.Pressed):
        if event.button.id == "cancel":
            self.dismiss()
            return
        self.root = self.root.parent if event.button.id == "parent" else Path.home()
        self.query_one("#tree-root", Static).update(str(self.root))
        tree = self.query_one(DirectoryTree)
        tree.path = self.root
        tree.focus()

    def on_directory_tree_file_selected(self, event: DirectoryTree.FileSelected):
        if event.path.name == "platformio.ini":
            self.dismiss(str(event.path.parent))
        else:
            self.notify("Choose a platformio.ini file.", severity="warning")


class Transmit(ModalScreen[bytes]):
    BINDINGS = [("escape", "dismiss", "Cancel")]

    def __init__(self, port: str):
        super().__init__()
        self.port = port

    def compose(self):
        with Vertical(classes="dialog"):
            yield Static("Send to serial port", classes="heading")
            yield Static(self.port, markup=False)
            yield Select(
                [("UTF-8 + LF", "line"), ("UTF-8", "text"), ("Hex bytes", "hex")],
                value="line",
                allow_blank=False,
                compact=True,
                id="encoding",
            )
            yield Input(placeholder="Text or hex bytes", id="payload", compact=True)
            yield Static("Enter sends once · Esc cancels", id="tx-status", classes="muted")
            yield Button("Send", id="transmit", classes="primary")

    def on_mount(self):
        self.query_one(Input).focus()

    @on(Input.Submitted)
    @on(Button.Pressed, "#transmit")
    def transmit(self):
        value = self.query_one(Input).value
        mode = self.query_one(Select).value
        try:
            data = (
                bytes.fromhex(value)
                if mode == "hex"
                else (value + ("\n" if mode == "line" else "")).encode()
            )
            if not 1 <= len(data) <= 4096:
                raise ValueError
        except ValueError:
            self.query_one("#tx-status", Static).update(
                "Enter 1–4096 bytes. Use pairs of digits in hex mode."
            )
            return
        self.dismiss(data)
