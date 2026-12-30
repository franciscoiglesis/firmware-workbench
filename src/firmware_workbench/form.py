"""A shared form for the selected command and the complete profile editor."""

from dataclasses import fields

from rich.text import Text
from textual import on
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.widgets import Button, Checkbox, Input, Label, Select, Static

from .adapters.platformio import COMMANDS
from .commands import Settings
from .dialogs import PortPicker, ProjectPicker
from .native import NativeProject
from .operations import LEVELS, RATES, SERIAL_RATES
from .ports import serial_ports
from .widgets import StateCheckbox

DEFAULT_BULK_INTERVAL = "7"


def choices(key: str, values: tuple[str, ...], default: str = "") -> Select:
    options = [(value, value) for value in values]
    if not default:
        options.insert(0, ("Inherit", ""))
    return Select(options, id=key, value=default, allow_blank=False, compact=True)


class Target(Vertical):
    def compose(self) -> ComposeResult:
        yield Static("Project type", classes="heading")
        yield Select(
            [("PlatformIO", "pio"), ("External script", "script")],
            id="driver",
            allow_blank=False,
            value="pio",
            compact=True,
        )
        with Vertical(id="native-target"):
            yield Static("Project folder", classes="section")
            with Horizontal(classes="field"):
                yield Input(id="project_path", placeholder="Folder or platformio.ini", compact=True)
                yield Button("…", id="browse", tooltip="Browse for platformio.ini", compact=True)
            yield Static("Environment", classes="section")
            yield Select(
                [("Select environment", "")],
                id="environment",
                allow_blank=False,
                value="",
                compact=True,
            )

    def load(self, settings: Settings):
        self.query_one("#driver", Select).value = settings.driver
        self.query_one("#project_path", Input).value = settings.project
        self.update_environments(
            settings.environment, auto=not (settings.port or settings.debug_port)
        )

    @on(Input.Changed, "#project_path")
    def folder_changed(self, event: Input.Changed):
        if event.value == self.folder:
            return
        self.update_environments()

    def update_environments(self, selected: str = "", *, auto: bool = True):
        self.folder = self.query_one("#project_path", Input).value
        selector = self.query_one("#environment", Select)
        choices = [("Select environment", "")]
        try:
            project = NativeProject.read(self.folder.strip())
            choices.extend((Text(env), env) for env in project.environments)
            if auto:
                selected = selected or project.default
        except (OSError, ValueError, RuntimeError):
            pass
        if selected and selected not in {value for _, value in choices}:
            choices.append((Text(f"Missing · {selected}"), selected))
        selector.set_options(choices)
        selector.value = selected

    @on(Button.Pressed, "#browse")
    def browse(self, event: Button.Pressed):
        event.stop()

        def choose(folder):
            if folder:
                self.query_one("#project_path", Input).value = folder
                self.update_environments()
                self.query_one("#environment").focus()

        self.app.push_screen(ProjectPicker(self.folder), choose)


class Options(VerticalScroll):
    rates = RATES

    def compose(self) -> ComposeResult:
        yield Static(id="heading", classes="heading")
        yield Button("Build parameters  Ctrl+B", id="parameters", compact=True)
        yield Static("Trusted Python script", classes="section settings-only legacy")
        yield Input(
            id="script",
            compact=True,
            classes="settings-only legacy",
            placeholder="Path to script",
        )
        yield Static("Programmer", classes="section settings-only")
        with Horizontal(id="row-port", classes="field"):
            yield Label("Port", id="port-label")
            yield Input(id="port", placeholder="Programmer port", compact=True)
            yield Button("…", id="pick-port", compact=True, tooltip="Choose programmer port")
        with Horizontal(id="row-upload_speed", classes="field"):
            yield Label("Upload speed")
            yield Input(id="upload_speed", placeholder="Default", compact=True)
        yield Static("Build diagnostics", classes="section settings-only legacy")
        with Horizontal(id="row-log_level", classes="field"):
            yield Label("Log level")
            yield choices("log_level", LEVELS)
        with Horizontal(id="row-debug_baud", classes="field"):
            yield Label("Debug baud")
            yield choices("debug_baud", RATES)
        yield Static("Monitor  /  UART", classes="section settings-only")
        with Horizontal(id="row-debug_port", classes="field"):
            yield Label("UART port")
            yield Input(id="debug_port", placeholder="Serial port", compact=True)
            yield Button("…", id="pick-uart", compact=True, tooltip="Choose UART port")
        with Horizontal(id="row-baud", classes="field"):
            yield Label("Monitor baud")
            yield choices("baud", RATES, "115200")
        with Horizontal(id="row-duration", classes="field"):
            yield Label("Seconds")
            yield Input(id="duration", placeholder="0 = continuous", compact=True)
        with Horizontal(id="row-output", classes="field"):
            yield Label("Capture file")
            yield Input(id="output", placeholder="New file only", compact=True)
        yield StateCheckbox("Retry indefinitely", id="retry", compact=True)
        with Horizontal(id="bulk-options"):
            yield StateCheckbox("Bulk upload", id="bulk", compact=True)
            yield Input(
                DEFAULT_BULK_INTERVAL,
                id="bulk-interval",
                type="number",
                compact=True,
                max_length=8,
                tooltip="Seconds before the first upload and after each success",
                disabled=True,
            )
            yield Label("s")
        yield StateCheckbox("Follow output", value=True, id="follow", compact=True)
        yield StateCheckbox("Hex display", id="hex_view", compact=True)
        yield StateCheckbox("Quiet · file only", id="quiet", compact=True)
        yield Static("Command options", id="options-title", classes="section settings-only")
        with Horizontal(id="flags", classes="field"):
            yield StateCheckbox("Dry run", id="dry_run", compact=True)
            yield StateCheckbox("Verbose", id="verbose", compact=True)
        yield Static(id="upload-build", markup=False)
        with Horizontal(id="row-topic", classes="field"):
            yield Label("Help topic")
            topics = [("General", "")] + [(cmd, cmd) for cmd in COMMANDS if cmd != "help"]
            yield Select(topics, allow_blank=False, value="", id="topic", compact=True)
        yield Static(id="context", classes="muted", markup=False)

    def show_fields(self, command: str, editing: bool):
        settings = self.read()
        native = settings.driver == "pio"
        spec = self.app.catalog[command]
        self.query_one("#port-label", Label).update("Upload port" if native else "Port")
        self.query_one("#port", Input).placeholder = (
            "Project / auto" if native else "Programmer port"
        )
        keys = spec.options
        self.query_one("#parameters").display = native and (
            editing or command in ("build", "build-upload", "upload", "report")
        )
        self.query_one("#heading", Static).update("Settings" if editing else spec.title)
        for row in self.query(".field"):
            if row.id == "flags":
                row.display = editing or "dry_run" in keys
            else:
                key = row.id.removeprefix("row-")
                if editing:
                    row.display = key != "topic" and not (
                        native and key in ("upload_speed", "log_level", "debug_baud")
                    )
                else:
                    row.display = key in keys
        upload = native and not editing and command == "upload"
        self.set_class(upload, "upload-only")
        self.query_one("#retry").display = self.query_one("#bulk-options").display = upload
        self.query_one("#follow").display = editing or (command == "monitor" and not self.app.job)
        self.query_one("#hex_view").display = native and (editing or command == "monitor")
        for flag in ("quiet", "verbose"):
            self.query_one("#" + flag).display = editing or flag in keys
        self.scroll_home(animate=False)

    def sync_rates(self, native: bool):
        rates = SERIAL_RATES if native else RATES
        if rates != self.rates:
            self.rates = rates
            baud = self.query_one("#baud", Select)
            previous = baud.value
            baud.set_options([(rate, rate) for rate in rates])
            baud.value = previous if previous in rates else "115200"

    @on(Checkbox.Changed, "#bulk, #retry")
    def choose_repeat(self, event: Checkbox.Changed):
        if event.value:
            other = "#retry" if event.checkbox.id == "bulk" else "#bulk"
            self.query_one(other, Checkbox).value = False

    def load(self, settings: Settings, *, keep_repeat=False):
        if not keep_repeat:
            self.query_one("#retry", Checkbox).value = False
            self.query_one("#bulk", Checkbox).value = False
            self.query_one("#bulk-interval", Input).value = DEFAULT_BULK_INTERVAL
        self.sync_rates(settings.driver == "pio")
        self.parameters = dict(settings.parameters)
        self.target = self.app.query_one(Target)
        self.target.load(settings)
        for field in fields(settings):
            if field.name in ("driver", "project", "environment", "parameters"):
                continue
            self.query_one("#" + field.name).value = getattr(settings, field.name)

    def read(self) -> Settings:
        data = dict(
            parameters=dict(self.parameters),
            driver=self.target.query_one("#driver", Select).value,
            project=self.target.query_one("#project_path", Input).value.strip(),
            environment=self.target.query_one("#environment", Select).value,
        )
        for field in fields(Settings):
            if field.name in data:
                continue
            value = self.query_one("#" + field.name).value
            data[field.name] = value.strip() if isinstance(value, str) else value
        return Settings(**data)

    @on(Button.Pressed, "#pick-port")
    @on(Button.Pressed, "#pick-uart")
    def pick(self, event: Button.Pressed):
        event.stop()
        programmer = event.button.id == "pick-port"
        field = self.query_one("#port" if programmer else "#debug_port", Input)
        try:
            ports = serial_ports()
        except (OSError, ValueError, TypeError) as error:
            self.notify(str(error), title="Cannot list ports", markup=False)
            return
        if not ports:
            self.notify("Enter a path or run List ports to refresh.", title="No adapters found")
            field.focus()
            return

        def select(port: str | None):
            if port:
                field.value = port
                field.focus()

        self.app.push_screen(
            PortPicker("programmer port" if programmer else "UART port", ports), select
        )
