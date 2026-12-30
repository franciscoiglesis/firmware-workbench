"""Short keyboard-accessible dialogs."""

from pathlib import Path

from rich.text import Text
from textual import on
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Checkbox, DirectoryTree, Input, OptionList, Select, Static

from .profiles import check_name


class Confirm(ModalScreen[bool]):
    BINDINGS = [("escape", "dismiss(False)", "Cancel")]

    def __init__(self, title: str, detail: str, label: str):
        super().__init__()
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
                yield Checkbox("Do not ask again for this project", id="remember", compact=True)
            with Horizontal(classes="buttons"):
                yield Button("Cancel", id="cancel")
                yield Button(self.label, id="confirm", classes="danger")

    def on_mount(self):
        self.query_one("#cancel").focus()

    def on_button_pressed(self, event: Button.Pressed):
        if self.can_remember:
            self.remember = self.query_one("#remember", Checkbox).value
        self.dismiss(event.button.id == "confirm")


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
                "Keep the current name to update it or enter a new one to save a copy."
                if self.current
                else "Enter a name to save this session as a profile."
            )
            yield Input(self.current, id="name", max_length=32, compact=True)
            if self.presets:
                with Horizontal(classes="buttons"):
                    for name in ("Development", "Production", "Diagnostics"):
                        yield Button(name, id="preset-" + name.lower(), classes="preset")
            yield Static(str(self.path), id="save-path", markup=False, classes="muted")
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
        with Vertical(classes="dialog"):
            yield Static("Choose project connection settings", classes="heading")
            yield Static("Profiles disagree. F4 saves the selected settings across environments.")
            yield OptionList(
                *(
                    Text(
                        f"{name} · {v['port'] or 'auto'} · UART {v['debug_port'] or '–'} {v['baud']}"
                    )
                    for name, v in self.choices.items()
                ),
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
                "Connected adapters with valid hardware ID and description. You can also enter a path manually.",
                classes="muted",
            )
            yield Button("Cancel", id="cancel")

    def on_option_list_option_selected(self, event: OptionList.OptionSelected):
        self.dismiss(self.ports[event.option_index])

    def on_button_pressed(self):
        self.dismiss()


GUIDE = """[b]Run a command[/b]
Use ↑ / ↓ in Commands, then Tab to edit options. F5 runs the preview. Selecting a command never executes it. Dry run shows the underlying operations without building, writing or opening the adapter. Choose CLI help for the selected tool's reference.

[b]Keyboard[/b]
F2  Focus commands     F3  Open or close settings
F4  Save profile      F5  Run      F6  Stop
F7  Expand the log   F8  Device tools
F9  Build files      F10 Activity history
Ctrl+B  Build parameters for the selected PlatformIO environment
Tab / Shift+Tab  Move between controls
Enter / Space  Activate a button or choice
Esc  Close a dialog or return to commands
Ctrl+K  Project console     Ctrl+L  Clear display
Ctrl+Q  Quit

[b]Project at startup[/b]
Check the project in the header. The console uses --project or --script first, then a valid platformio.ini in the current folder, then the last profile. A matching profile restores its settings. A different project opens a clean session.

[b]Settings and profiles[/b]
Settings apply immediately. An asterisk indicates unsaved changes. Press F4 to update a profile or save a copy under a new name. Load remembers the selected profile. Defaults resets options and keeps the project. Open only trusted projects. F4 shares programmer and UART settings across project environments. Build settings stay separate. F3 Reset confirmations restores routine prompts for the current project.

[b]Project type[/b]
F3 opens the project selector. For PlatformIO, enter a folder or browse for platformio.ini and choose an environment. Upload port may be left blank to use project settings or automatic detection. The size target can build artifacts. Platform support for nobuild and size varies.

External script connects a compatible Python command-line tool. Its controls and diagnostics are supplied by the script.

[b]Device tools and files[/b]
F8 lists operations and explains any missing requirements. Reads may reset the device. For a write, check the device ID and proposed bytes before typing the MCU. A backup is saved before writing. F9 shows image hashes and memory usage. F10 lists the last 200 build and device operations.

[b]Build and programming[/b]
Ctrl+B shows detected defaults, overrides and generated fields. Use Ctrl+Enter for this session or F4 to save a named profile. Reset restores inherited values. Write INI requires confirmation. Rebuild after parameter changes. Upload only uses the previous image.

Inherit leaves build settings to the selected script. Upload speed is the PC-to-programmer link. Upload HEX uses the previous build. Build + upload requires a successful build. A reset may activate board outputs. Review the project's service procedure first. PlatformIO Upload only can retry transient connection failures every second until F6. Build + upload runs once.

[b]Monitor[/b]
Ctrl+T sends a line, text or hex bytes during a PlatformIO monitor session. Hex display keeps the capture byte-exact. PlatformIO mode can reuse the upload port for a later capture. Match the baud of the flashed image. Leave the file blank for console only. Quiet requires a new file. Relative paths start in the launch directory. F6 interrupts capture. Clear keeps the capture running. Follow output toggles scrolling. Recover USB reopens the active serial port. Stop first for an individual Linux USB reset with existing permissions.

[b]Console[/b]
While idle, use Ctrl+K for help, pwd, ls, cat, ports, status or clear. File paths stay inside the project. No shell commands are available. Scroll both axes with the arrow keys. Build and upload follow new output. The console keeps the most recent 5,000 lines. Use the monitor's capture file for raw bytes.
"""


class Guide(ModalScreen):
    BINDINGS = [("escape", "dismiss", "Close"), ("f1", "dismiss", "Close")]

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog"):
            yield Static("Firmware workbench help", classes="heading")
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
