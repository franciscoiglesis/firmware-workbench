"""Firmware Workbench terminal interface."""

from dataclasses import replace
from pathlib import Path
from time import monotonic

from rich.text import Text
from textual import on, work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Checkbox, Footer, Input, Log, OptionList, Select, Static
from textual.widgets.option_list import Option

from .adapters.script import Project
from .artifacts import Artifacts, build_identity, build_report, usage
from .commands import Settings
from .confirmations import ROUTINE, Confirmations
from .console import Prompt, command, display
from .device_ui import DevicePanel
from .devices import Device
from .dialogs import Confirm, ConnectionPicker, Guide, ProfileName, Transmit
from .form import Options, Target
from .history import History, history, record, reports
from .native import NativeProject
from .operations import Invocation
from .parameter_ui import ParameterPanel
from .ports import listing
from .preflight import Upload, program
from .profiles import Profiles, connection, default_path, local_project, project_key
from .recovery import Recovery
from .runner import Job


class CommandMenu(OptionList):
    BINDINGS = [Binding("tab", "edit", show=False)]

    def action_edit(self):
        self.screen.focus_next("#editor Input, #editor Select, #editor Checkbox, #actions Button")


class Workbench(App):
    TITLE = "Firmware Workbench"
    CSS_PATH = "styles.tcss"
    ENABLE_COMMAND_PALETTE = False
    BINDINGS = [
        ("f1", "guide", "Help"),
        ("f2", "commands", "Menu"),
        ("f3", "settings", "Settings"),
        ("f4", "save", "Save"),
        ("f5", "execute", "Run"),
        ("f6", "stop", "Stop"),
        ("f7", "console", "Log"),
        ("f8", "device", "Device"),
        ("f9", "artifacts", "Files"),
        ("f10", "history", "History"),
        Binding("ctrl+l", "clear_log", "Clear", show=False, priority=True),
        Binding("ctrl+k", "prompt", "Console", show=False, priority=True),
        Binding("ctrl+b", "parameters", "Parameters", show=False, priority=True),
        Binding("ctrl+t", "transmit", "Send", show=False),
        Binding("escape", "commands", show=False),
        Binding("ctrl+q", "quit", "Quit", priority=True),
    ]

    def __init__(
        self,
        config: Path | None = None,
        script: Path | None = None,
        project: Path | None = None,
        environment: str = "",
    ):
        super().__init__()
        self.path = config or default_path()
        self.confirmations = Confirmations(self.path)
        journal = (
            "history.jsonl"
            if self.path.name == "profiles.json"
            else self.path.name + ".history.jsonl"
        )
        self.history_path = self.path.parent / journal if self.path.name else self.path
        self.reports = reports(self.history_path)
        self.load_error = ""
        detect_project = script is None and project is None
        try:
            source = self.path
            if config is None and not source.exists():
                source = source.parents[1] / "firmware-build-flash-monitor" / "profiles.json"
            self.profiles = Profiles.read(source, detect_project=detect_project)
        except (OSError, ValueError) as error:
            self.load_error = f"Cannot read {source} · {error}"
            self.profiles = Profiles.initial(detect_project=detect_project)
        if script is not None:
            target = Settings(script=str(script.expanduser().absolute()))
            self.profiles = self.profiles.select(target)
        elif project is not None:
            target = Settings(
                driver="pio", project=str(project.expanduser().absolute()), environment=environment
            )
            self.profiles = self.profiles.select(target, exact=bool(environment))
        self.initial = self.profiles.current
        self.review_fallback = bool(
            detect_project
            and self.initial.target
            and Path("platformio.ini").is_file()
            and local_project() is None
        )
        self.drafts = {}
        self.connection_edits = {}
        self.last = self.initial
        self.catalog = self.initial.catalog
        self.command = "status"
        self.editing = False
        self.expanded = False
        self.job: Job | None = None
        self.has_output = False
        self.scroll_pending = False
        self.monitor_output = False
        self.ready = False

    def compose(self) -> ComposeResult:
        with Horizontal(id="brand"):
            yield Static("━●━  Firmware Workbench", id="logo")
            yield Static(id="board", markup=False)
            yield Static(id="profile", markup=False)
        with Horizontal(id="workspace"):
            with Vertical(id="sidebar"):
                yield Static("COMMANDS", classes="section")
                yield CommandMenu(*self.menu_options(), id="commands")
                yield Button("Settings   F3", id="settings", compact=True)
                yield Button("Save as    F4", id="save", compact=True)
            with Horizontal(id="panes"):
                with Vertical(id="editor"):
                    yield Options(id="form")
                    with Horizontal(classes="buttons", id="actions"):
                        yield Button("Run   F5", id="execute", classes="primary")
                        yield Button("Stop   F6", id="stop", disabled=True)
                        yield Button("Back   F3", id="back")
                        yield Button("Save as   F4", id="save-as", classes="primary")
                with Vertical(id="result"):
                    with VerticalScroll(id="overview"):
                        with Vertical(id="profiles"):
                            yield Target()
                            yield Static("Saved profiles", classes="heading")
                            yield Select(
                                self.profile_options(),
                                value=self.profiles.active,
                                allow_blank=False,
                                compact=True,
                                id="saved",
                            )
                            with Horizontal(classes="buttons"):
                                yield Button("Load", id="load", compact=True)
                                yield Button("Defaults", id="defaults", compact=True)
                            yield Button(
                                "Reset confirmations", id="reset-confirmations", compact=True
                            )
                            yield Static(str(self.path), markup=False, classes="muted")
                        yield Static("BUILD DIAGNOSTICS", id="info-title", classes="section")
                        yield Static(id="diagnostics", markup=False)
                        yield Static(id="inherit", classes="muted", markup=False)
                        yield Static("PROJECT", classes="section")
                        yield Static(id="project", markup=False)
                        yield Static("LOCAL ARTIFACTS", classes="section")
                        yield Static(id="artifacts", markup=False)
                        yield Static(
                            "Run Status to check tools and hashes. Local files may differ from current sources.",
                            classes="muted",
                            id="note",
                        )
                    with Vertical(id="console-pane"):
                        with Horizontal(id="log-header"):
                            yield Static(id="job-title", markup=False)
                            yield Static(id="exit", markup=False)
                            yield Button(
                                "⤢ F7", id="expand", compact=True, tooltip="Toggle full console"
                            )
                        with Horizontal(id="monitor-tools"):
                            yield Checkbox(
                                "Follow output", value=True, id="live-follow", compact=True
                            )
                            yield Button(
                                "Clear", id="clear", compact=True, tooltip="Clear display · Ctrl+L"
                            )
                            yield Button(
                                "Send",
                                id="send",
                                compact=True,
                                tooltip="Send to active port · Ctrl+T",
                            )
                            yield Button("Recover USB", id="recover-live", compact=True)
                        yield Log(id="log", max_lines=5000)
                    yield Prompt()
        yield Static(id="preview", markup=False)
        yield Static(id="status", markup=False)
        yield Footer(compact=True, show_command_palette=False)

    def menu_options(self):
        for key, spec in self.catalog.items():
            if key in ("build", "monitor"):
                yield None
            yield Option(spec.title, id=key)

    def update_catalog(self):
        settings = self.form.read()
        self.form.sync_rates(settings.driver == "pio")
        self.set_class(settings.driver == "pio", "native")
        self.catalog = settings.catalog
        self.command = "status"
        self.menu.set_options(self.menu_options())
        self.menu.highlighted = 0
        topics = [("General", "")] + [(cmd, cmd) for cmd in self.catalog if cmd != "help"]
        self.query_one("#topic", Select).set_options(topics)
        self.query_one("#info-title", Static).update(
            "SELECTED ENVIRONMENT" if settings.driver == "pio" else "BUILD DIAGNOSTICS"
        )

    def profile_options(self):
        return [(Text(name), name) for name in self.profiles.items]

    def on_mount(self):
        self.form = self.query_one(Options)
        self.menu = self.query_one("#commands", OptionList)
        self.console_log = self.query_one(Log)
        self.form.load(self.initial)
        if self.profiles.session:
            # The form may have selected a default environment for --project.
            self.profiles = replace(self.profiles, session=self.form.read())
        self.last = self.form.read()
        self.initial = self.last
        self.update_catalog()
        self.ready = True
        self.show_view()
        self.menu.focus()
        if self.load_error:
            self.push_screen(
                Confirm(
                    "Profiles unavailable",
                    self.load_error
                    + "\n\nUsing session defaults. The unreadable file will be preserved.",
                    "OK",
                )
            )
        elif self.review_fallback:
            self.push_screen(
                Confirm(
                    "Open previous profile?",
                    "The local platformio.ini could not be resolved. Check the saved target before continuing."
                    f"\n\n{self.initial.target}\n{self.initial.environment}\nCancel opens an empty session.",
                    "Open",
                ),
                self.accept_previous,
            )
        else:
            self.choose_connection()

    def choose_connection(self):
        target = self.form.read()
        key = project_key(target)
        choices = self.profiles.connection_choices(target)
        if len(choices) < 2 or key in self.connection_edits or isinstance(self.screen, ModalScreen):
            return

        def choose(name):
            if name:
                self.connection_edits[key] = choices[name]
                self.last = replace(target, **choices[name])
            else:
                self.last = Settings()
                self.profiles = replace(self.profiles, session=self.last)
            self.form.load(self.last)
            self.show_view()

        self.push_screen(ConnectionPicker(choices), choose)

    def accept_previous(self, accepted):
        if not accepted:
            self.initial = self.last = Settings()
            self.profiles = replace(self.profiles, session=self.initial)
            self.form.load(self.initial)
            self.update_catalog()
            self.show_view()

    def on_resize(self, event):
        self.set_class(event.size.width < 110, "stack")
        self.set_class(event.size.height < 30, "short")
        self.set_class(event.size.height < 42, "dense")
        self.set_class(event.size.width < 72, "small")

    def show_view(self):
        self.set_class(self.editing, "editing")
        self.set_class(self.expanded, "expanded")
        self.query_one("#overview").display = self.editing or not self.has_output
        self.query_one("#console-pane").display = self.has_output and not self.editing
        self.query_one(Prompt).display = not self.editing and not self.job
        self.query_one("#monitor-tools").display = self.monitor_output
        self.query_one("#recover-live").display = bool(
            self.job and self.job.plan.native_command == "monitor"
        )
        self.query_one("#send").disabled = not self.job or self.job.plan.native_command != "monitor"
        self.query_one("#live-follow").disabled = not self.job
        self.form.show_fields(self.command, self.editing)
        self.refresh_inputs()

    @on(OptionList.OptionHighlighted, "#commands")
    def highlight(self, event: OptionList.OptionHighlighted):
        if self.ready and event.option_id in self.catalog and self.command != event.option_id:
            self.command = event.option_id
            self.show_view()

    def action_prompt(self):
        if not isinstance(self.screen, ModalScreen) and not self.job and not self.editing:
            self.query_one(Prompt).focus()

    @on(Input.Submitted, "#prompt")
    def submit_command(self, event: Input.Submitted):
        line = event.value.strip()
        if not line or self.job or self.editing:
            return
        self.query_one(Prompt).remember(line)
        if line == "clear":
            self.console_log.clear()
            return
        try:
            output = command(line, self.form.read())
        except (ValueError, OSError, RuntimeError, TypeError) as error:
            output = f"Error · {error}"
        self.monitor_output = False
        self.has_output = True
        self.query_one("#job-title", Static).update("Project console")
        self.query_one("#exit", Static).update("")
        self.show_view()
        self.console_log.write(
            display("› " + line) + "\n" + display(output) + "\n", scroll_end=True
        )

    @on(Input.Changed)
    @on(Select.Changed)
    @on(Checkbox.Changed)
    def changed(self, event):
        if self.ready and event.control.id == "live-follow":
            if self.monitor_output and self.job:
                self.form.query_one("#follow", Checkbox).value = event.value
                if event.value:
                    self.scroll_to_latest()
            return
        if self.ready and event.control.id != "prompt":
            current = self.form.read()
            if self.editing and self.key(current) != self.key(self.last):
                self.switch_target(current)
            elif self.connection_edits and (key := project_key(current)) in self.connection_edits:
                if (
                    connection(current) == connection(self.profiles.current)
                    and len(self.profiles.connection_choices(current)) < 2
                ):
                    self.connection_edits.pop(key)
            self.last = self.form.read()
            if self.last.catalog is not self.catalog:
                self.update_catalog()
                self.show_view()
            else:
                self.refresh_inputs()

    @staticmethod
    def key(settings):
        return (
            settings.driver,
            settings.target,
            settings.environment if settings.driver == "pio" else "",
        )

    def switch_target(self, current):
        original = self.profiles.current
        previous = self.last
        if key := project_key(previous):
            if connection(previous) != connection(original):
                self.connection_edits[key] = connection(previous)
            elif len(self.profiles.connection_choices(previous)) < 2:
                self.connection_edits.pop(key, None)
            previous = replace(previous, **connection(original))
        if previous.target and previous != original:
            self.drafts[self.key(previous)] = previous
        target = Settings(
            driver=current.driver,
            project=current.project,
            environment=current.environment,
            script=current.script,
        )
        self.profiles = self.profiles.select(target, exact=True)
        chosen = self.drafts.pop(self.key(target), self.profiles.current)
        if key := project_key(target):
            changes = self.connection_edits.get(key, connection(self.profiles.current))
            chosen = replace(chosen, **changes)
        self.form.load(chosen)
        self.choose_connection()
        self.query_one("#saved", Select).value = self.profiles.active

    def status(self, message: str, error: bool = False):
        line = self.query_one("#status", Static)
        line.set_class(error, "error")
        line.update(message)

    def plan(self) -> Invocation:
        return self.form.read().plan(self.command, self.query_one("#topic", Select).value)

    def dirty(self) -> bool:
        return bool(
            self.drafts
            or self.connection_edits
            or self.form.read() != self.profiles.current
            or (self.profiles.session and self.key(self.initial) != self.key(self.profiles.current))
        )

    def show_project(self, settings: Settings):
        native = settings.driver == "pio"
        hint = ""
        if native:
            self.query_one("#diagnostics", Static).update(
                settings.environment or "No environment selected"
            )
            self.query_one("#inherit", Static).update("")
            self.query_one("#project", Static).update(settings.project)
            self.query_one("#artifacts", Static).update("")
            self.query_one("#note", Static).update(
                "Targets depend on the selected platform. Only open trusted projects."
            )
            project = NativeProject.read(settings.project)
            project.check(settings.environment)
            location = project.root
            target = project.target(settings.environment)
            details = target.summary(settings.port) or project.environments[settings.environment]
            self.query_one("#board", Static).update(
                " · ".join(
                    filter(
                        None,
                        (
                            location.name,
                            settings.environment,
                            target.mcu or target.board,
                            target.frequency,
                            target.protocol,
                            settings.port or target.port,
                        ),
                    )
                )
            )
            reason = target.blocked(self.command)
            if reason and not self.editing:
                self.query_one("#execute", Button).disabled = True
                raise ValueError(reason)
            self.query_one("#inherit", Static).update(details + "\n" + project.executable())
            self.query_one("#artifacts", Static).update(project.artifacts(settings.environment))
            self.query_one("#note", Static).update(
                usage(project.files(settings.environment), target, self.reports) + " · F9 Files"
            )
            hint = f"{location.name} / {settings.environment}\n{details}"
        else:
            project = Project.read(settings.script)
            location = project.directory
            self.query_one("#diagnostics", Static).update(project.diagnostics(settings))
            self.query_one("#inherit", Static).update(
                project.error
                or "The script resolves inherited options. Profile overrides apply to builds only."
            )
            self.query_one("#artifacts", Static).update(project.artifacts())
            self.query_one("#note", Static).update(
                "Run Status to check tools and hashes. Local files may differ from current sources."
            )
            if "log_level" in self.catalog[self.command].options and self.has_output:
                hint = project.diagnostics(settings)
            elif self.command == "fuses":
                hint = project.fuses
        if location.is_relative_to(Path.home()):
            location = Path("~") / location.relative_to(Path.home())
        self.query_one("#project", Static).update(str(location))
        if self.command == "monitor":
            hint = f"Capture folder for relative paths · {Path.cwd()}"
        self.query_one("#context", Static).update(hint)
        self.query_one("#context").set_class(not hint or self.editing, "empty")

    def refresh_header(self, settings: Settings):
        name = self.profiles.current_name or "Session"
        marker = " *" if self.dirty() else ""
        self.query_one("#profile", Static).update(f"◇ {name}{marker}")
        self.set_class(bool(settings.target), "has-target")
        native = settings.driver == "pio"
        title = f"PIO · {settings.environment or 'Select target'}" if native else "External script"
        if settings.target:
            try:
                path = settings.target_path()
                if native:
                    title = f"{path.name or path} · {title}"
                else:
                    title = f"{path.parent.name or path.parent} · {path.name}"
            except (OSError, RuntimeError, ValueError):
                title = settings.target
        self.query_one("#board", Static).update(title)

    def build_warning(self, plan, settings):
        if not plan.cwd or plan.command not in ("build", "build-upload", "upload", "report"):
            return ""
        files = NativeProject.read(settings.project).files(settings.environment)
        if not files:
            return ""
        params = settings.plan("build").parameters if plan.command == "upload" else plan.parameters
        identity = build_identity(files, params)
        if identity:
            previous = self.reports.get(identity[0])
            if previous is not None and previous != identity[1]:
                return "Build parameters changed. Rebuild before uploading the existing image."
            if previous is None and params and plan.command == "upload":
                return "Existing image parameters unknown. Rebuild to apply the current settings."
        return ""

    def refresh_inputs(self):
        settings = self.form.read()
        self.query_one("#recover").disabled = settings.dry_run or self.job is not None
        self.query_one("#retry").disabled = settings.dry_run or self.job is not None
        self.refresh_header(settings)
        spec = self.catalog[self.command]
        execute = self.query_one("#execute", Button)
        execute.label = (
            "Dry run   F5" if settings.dry_run and "dry_run" in spec.options else "Run   F5"
        )
        native = settings.driver == "pio"
        execute.disabled = self.job is not None or not settings.target
        if not settings.target:
            self.query_one("#project", Static).update("No project selected")
            for field in ("diagnostics", "inherit", "artifacts", "context", "note"):
                self.query_one("#" + field, Static).update("")
            prompt = "Press F3 to select a project folder or a trusted script."
            self.query_one("#preview", Static).update(prompt)
            self.query_one("#preview").remove_class("error")
            if self.editing:
                self.status(
                    "Choose a folder with platformio.ini."
                    if native
                    else "Enter the path to a trusted script."
                )
            else:
                self.status("F3 Settings  ·  F1 Help")
            return
        try:
            self.show_project(settings)
            if self.editing:
                settings.validate()
                if settings.driver == "script" and not Path(settings.script).expanduser().is_file():
                    raise ValueError("Check the script path.")
                self.status(
                    "Live edits · F4 saves a profile · Ctrl+B build parameters"
                    if native
                    else "Live edits · F4 saves a profile"
                )
                return
            if self.job and self.job.plan.command == self.command:
                plan = self.job.plan
            else:
                plan = self.plan()
            self.query_one("#preview", Static).update("$ " + plan.preview)
            self.query_one("#preview").remove_class("error")
            if self.job:
                self.status(f"Running {self.job.plan.command} · F6 stops the current process")
            elif self.expanded:
                self.status("Scroll with arrow keys · F7 returns to the workspace")
            elif alert := self.build_warning(plan, settings):
                self.status(alert, True)
            elif plan.warning:
                self.status(plan.warning, True)
            else:
                self.status(
                    "↑ ↓ Commands  ·  Tab Edit  ·  Ctrl+B Parameters  ·  F8 Device  ·  F9 Files"
                    if native
                    else "↑ ↓ Commands  ·  Tab Edit  ·  F10 History"
                )
        except (OSError, ValueError, RuntimeError) as error:
            self.query_one("#preview", Static).update(str(error))
            self.query_one("#preview").add_class("error")
            self.status(
                str(error) if self.editing else "Tab Edit  ·  F3 Settings  ·  F1 Help", self.editing
            )

    def action_parameters(self):
        if isinstance(self.screen, ModalScreen):
            return
        if self.job:
            self.status("Stop the current job before changing build parameters.", True)
            return
        settings = self.form.read()
        if settings.driver != "pio":
            self.status("Choose PlatformIO in F3 for build parameters.", True)
            return
        try:
            panel = ParameterPanel(settings)
        except (ValueError, OSError, RuntimeError) as exc:
            self.status(str(exc), True)
            return

        def use(result):
            if result is None:
                return
            action, values = result
            self.form.parameters = values
            self.last = self.form.read()
            self.refresh_inputs()
            if action == "save":
                self.action_save(presets=True)
            elif action == "project":
                self.notify("Updated platformio.ini. Rebuild the firmware.")

        self.push_screen(panel, use)

    def action_device(self):
        if self.job:
            self.status("Stop the current job before opening a programmer.", True)
            return
        try:
            device = Device(self.form.read(), self.path.parent / "backups")
            self.push_screen(DevicePanel(device))
        except (ValueError, OSError, RuntimeError) as error:
            self.status(str(error), True)

    def action_artifacts(self):
        settings = self.form.read()
        try:
            if settings.driver != "pio":
                raise ValueError("Choose a PlatformIO environment to browse build files.")
            project = NativeProject.read(settings.project)
            self.push_screen(
                Artifacts(
                    project.files(settings.environment),
                    project.target(settings.environment),
                    self.reports,
                )
            )
        except (OSError, ValueError, RuntimeError) as error:
            self.status(str(error), True)

    def action_history(self):
        try:
            self.push_screen(History(history(self.history_path)))
        except (OSError, ValueError) as error:
            self.status(str(error), True)

    def action_guide(self):
        self.push_screen(Guide())

    def action_commands(self):
        self.editing = self.expanded = False
        self.show_view()
        self.menu.focus()

    def action_settings(self):
        if self.job:
            self.status("Stop the running command before switching targets.", True)
            return
        if self.editing:
            self.action_commands()
        else:
            self.editing = True
            self.expanded = False
            self.show_view()
            self.query_one("#driver").focus()
            self.query_one("#overview").scroll_home(animate=False)

    def action_console(self):
        if self.expanded:
            self.action_commands()
        elif self.has_output:
            self.editing = False
            self.expanded = True
            self.show_view()
            self.console_log.focus()
        else:
            self.status("Run a command first to open its console.")

    def action_save(self, *, presets=False):
        if self.load_error:
            self.status(self.load_error, True)
            return
        try:
            self.form.read().validate()
        except ValueError as error:
            self.status(str(error), True)
            return
        self.push_screen(
            ProfileName(self.profiles.current_name, self.path, presets=presets), self.save_name
        )

    def save_name(self, name: str | None):
        if not name:
            return
        settings = self.form.read()
        if name != self.profiles.current_name and name in self.profiles.items:
            self.push_screen(
                Confirm("Replace profile?", name, "Replace"),
                lambda ok: self.persist(name, settings) if ok else None,
            )
        else:
            self.persist(name, settings)

    def persist(self, name: str, settings: Settings, *, share=True):
        try:
            self.profiles = self.profiles.save(self.path, name, settings, share=share)
        except (OSError, RuntimeError, ValueError) as error:
            self.status(f"Profile not saved · {error}", True)
            return
        selector = self.query_one("#saved", Select)
        selector.set_options(self.profile_options())
        selector.value = name
        self.last = self.profiles.current
        self.drafts.pop(self.key(self.last), None)
        self.connection_edits.pop(project_key(self.last), None)
        self.form.load(self.last)
        self.last = self.form.read()
        self.refresh_inputs()
        self.notify(name, title="Active profile", markup=False)

    def change_profile(self, defaults: bool):
        name = self.query_one("#saved", Select).value

        def apply(ok: bool):
            if not ok:
                return
            self.drafts.clear()
            self.connection_edits.clear()
            if defaults:
                current = self.form.read()
                self.form.load(
                    Settings(
                        driver=current.driver,
                        project=current.project,
                        environment=current.environment,
                        script=current.script,
                    )
                )
            elif not self.load_error:
                self.persist(name, self.profiles.items[name], share=False)
            self.refresh_inputs()

        if self.dirty():
            self.push_screen(
                Confirm("Discard unsaved edits?", "The form will be replaced.", "Discard"), apply
            )
        else:
            apply(True)

    def on_button_pressed(self, event: Button.Pressed):
        match event.button.id:
            case "recover" | "recover-live":
                self.action_recover()
            case "clear":
                self.action_clear_log()
            case "send":
                self.action_transmit()
            case "reset-confirmations":
                try:
                    self.confirmations.update(self.form.read())
                    self.status("Confirmations restored for this project.")
                except (OSError, ValueError, RuntimeError) as error:
                    self.status(str(error), True)
            case "parameters":
                self.action_parameters()
            case "execute":
                self.action_execute()
            case "stop":
                self.action_stop()
            case "settings" | "back":
                self.action_settings()
            case "save" | "save-as":
                self.action_save()
            case "expand":
                self.action_console()
            case "load" | "defaults":
                self.change_profile(event.button.id == "defaults")

    def confirm_action(self, settings, action, dialog, proceed):
        try:
            skip = self.confirmations.skipped(settings, action)
            dialog.can_remember = action in ROUTINE
        except (OSError, ValueError, RuntimeError) as error:
            self.notify(str(error), title="Preferences unavailable", markup=False)
            skip = False
        if skip:
            proceed()
            return

        def accept(ok):
            if not ok:
                return
            if dialog.remember:
                try:
                    self.confirmations.update(settings, action)
                except (OSError, ValueError, RuntimeError) as error:
                    self.notify(str(error), title="Preference not saved", markup=False)
            proceed()

        self.push_screen(dialog, accept)

    def action_execute(self):
        if self.job or self.editing or self.expanded or self.query_one("#execute", Button).disabled:
            return
        try:
            plan = self.plan()
            alert = self.build_warning(plan, self.form.read())
            upload = None
            if plan.cwd and plan.command in ("upload", "build-upload") and not plan.simulate:
                upload = Upload.inspect(
                    self.form.read(), plan.command, retry=self.query_one("#retry", Checkbox).value
                )
                if upload.plan != plan:
                    raise ValueError("Upload command changed. Review the target and try again.")
        except (ValueError, OSError, RuntimeError) as error:
            self.status(str(error), True)
            return
        if plan.warning:
            target = str(plan.script)
            if plan.cwd:
                target = f"Project · {plan.cwd.name}\n{plan.cwd}"
                if upload:
                    target += "\n" + upload.summary
                if upload and not upload.device.adapter.port:
                    target += "\nUpload port · project setting or automatic detection"
            detail = f"{plan.warning}\n\n{target}\n$ {plan.preview}"
            if alert:
                detail = f"{alert}\n\n{detail}"
            if plan.command == "fuses":
                detail += "\n\n" + Project.read(str(plan.script)).fuses
            self.confirm_action(
                self.form.read(),
                plan.command,
                Confirm(self.catalog[plan.command].title, detail, "Proceed"),
                lambda: self.start(plan, upload),
            )
        else:
            self.start(plan)

    def start(self, plan: Invocation, upload=None):
        if self.job:
            return
        self.job = Job(plan)
        settings = self.form.read()
        self.monitor_output = plan.command == "monitor" and not settings.dry_run
        if self.monitor_output:
            self.query_one("#live-follow", Checkbox).value = settings.follow
        if self.monitor_output or upload:
            for field in self.form.query("Input, Select, Button, Checkbox"):
                field.disabled = True
        self.has_output = True
        self.query_one("#execute").disabled = True
        self.query_one("#stop").disabled = False
        title = self.catalog[plan.command].title
        if self.monitor_output:
            title = f"{settings.debug_port} · {settings.baud} 8N1"
        self.query_one("#job-title", Static).update(title)
        self.query_one("#exit", Static).update("● Running")
        self.query_one("#exit").remove_class("error")
        self.console_log.clear()
        if not plan.simulate:
            self.console_log.write("$ " + plan.preview + "\n\n")
        self.show_view()
        self.run_job(self.job, settings, upload)

    @work
    async def run_job(self, job: Job, settings: Settings, upload=None):
        started = monotonic()
        code = None

        def elapsed():
            if self.job is job:
                phase = "Waiting" if job.waiting else "Running"
                if upload and upload.retry:
                    phase += f" #{job.attempts}"
                self.query_one("#exit", Static).update(f"● {phase} · {monotonic() - started:.1f}s")

        timer = self.set_interval(0.25, elapsed)
        try:
            if upload:
                code = await program(upload, job, self.write_output)
            elif not job.stopping:
                if job.plan.command == "ports" and not settings.dry_run:
                    scan = []

                    def collect(data):
                        if len(scan) >= 4096:
                            raise ValueError("Port list too large.")
                        scan.append(data)

                    code = await job.execute(collect)
                    raw = "".join(scan)
                    self.write_output(listing(raw) if code == 0 else raw)
                else:
                    code = await job.execute(self.write_output)
        except (OSError, ValueError) as error:
            self.write_output(f"\nCould not run command · {error}\n")
        finally:
            timer.stop()
            self.job = None
            if (self.monitor_output or upload) and self.is_running:
                for field in self.form.query("Input, Select, Button, Checkbox"):
                    field.disabled = False

        if not self.is_running:
            return
        self.show_view()
        self.query_one("#stop").disabled = True
        state = "Stopped" if job.stopping else ("Failed" if code is None else f"Exit {code}")
        if upload and upload.retry:
            state += f" · {job.attempts} attempt" + ("s" if job.attempts != 1 else "")
        label = self.query_one("#exit", Static)
        label.update(f"{state} · {monotonic() - started:.1f}s")
        label.set_class(code != 0 and not job.stopping, "error")
        if job.plan.command not in ("monitor", "help", "status", "ports"):
            try:
                report = None
                build = None
                if (
                    job.plan.cwd
                    and code == 0
                    and not settings.dry_run
                    and job.plan.command in ("build", "build-upload", "report")
                ):
                    files = NativeProject.read(str(job.plan.cwd)).files(settings.environment)
                    report = build_report(files, self.console_log.lines)
                    build = build_identity(files, job.plan.parameters)
                    if build:
                        self.reports[build[0]] = build[1]
                    if report:
                        self.reports[report[0]] = report[1]
                    self.refresh_inputs()
                record(
                    self.history_path,
                    settings.target,
                    settings.environment,
                    job.plan.command,
                    state,
                    monotonic() - started,
                    settings.dry_run,
                    report,
                    build,
                )
            except (ValueError, OSError) as error:
                self.status(f"History unavailable · {error}", True)
        if job.plan.command in ("help", "status", "ports"):
            self.call_after_refresh(self.console_log.scroll_home, animate=False)
        elif job.plan.command in ("build", "upload", "build-upload", "monitor"):
            self.call_after_refresh(self.scroll_to_latest)

    def action_clear_log(self):
        if (
            not isinstance(self.screen, ModalScreen)
            and not self.editing
            and (not self.job or self.monitor_output)
        ):
            self.console_log.clear()

    def scroll_to_latest(self):
        self.scroll_pending = False
        if not self.monitor_output or self.query_one("#live-follow", Checkbox).value:
            self.console_log.scroll_end(animate=False, immediate=True, x_axis=False)

    def write_output(self, text: str):
        log = self.console_log
        follow = log.is_vertical_scroll_end
        if self.monitor_output:
            follow = self.query_one("#live-follow", Checkbox).value
        elif self.job and self.job.plan.command in ("build", "upload", "build-upload"):
            follow = True
        log.write(text, scroll_end=False)
        # Log computes its virtual height before pruning the oldest rows.
        removed = log.virtual_size.height - log.line_count
        if removed > 0:
            log.virtual_size = log.virtual_size.with_height(log.line_count)
            if not follow:
                log.scroll_to(y=max(0, log.scroll_y - removed), animate=False, immediate=True)
        if follow and not self.scroll_pending:
            self.scroll_pending = True
            self.call_after_refresh(self.scroll_to_latest)

    def action_recover(self):
        job = self.job
        settings = self.form.read()
        if settings.dry_run or isinstance(self.screen, ModalScreen):
            return
        if job:
            if job.plan.native_command != "monitor" or job.stopping:
                return
            args = dict(arg.split("=", 1) for arg in job.plan.args if "=" in arg)
            self.push_screen(Recovery(args["--debug-port"], args["--baud"], job))
        else:
            port = settings.debug_port if self.command == "monitor" else settings.port
            self.push_screen(Recovery(port or settings.debug_port, settings.baud))

    def action_transmit(self):
        job = self.job
        if not job or job.plan.native_command != "monitor" or job.plan.simulate:
            self.status("Start the PlatformIO serial monitor before sending data.", True)
            return

        async def send(data):
            if data and self.job is job:
                try:
                    await job.send(data)
                except (OSError, RuntimeError) as error:
                    self.status(f"Cannot send · {error}", True)

        port = next(
            arg.split("=", 1)[1] for arg in job.plan.args if arg.startswith("--debug-port=")
        )
        self.push_screen(Transmit(port), send)

    def action_stop(self):
        job = self.job
        if not job or job.stopping:
            return
        if (
            not job.waiting
            and job.plan.warning
            and job.plan.command in ("upload", "build-upload", "fuses")
        ):
            job.resume.clear()

            def decide(ok):
                if ok:
                    self.interrupt(job)
                else:
                    job.resume.set()

            self.push_screen(
                Confirm(
                    "Interrupt programming?",
                    "Interrupting a write may leave the device only partially programmed.",
                    "Interrupt",
                ),
                decide,
            )
        else:
            self.interrupt(job)

    def interrupt(self, job: Job):
        if self.job is job:
            self.status("Stopping…")
            self.run_worker(job.stop())

    def action_help_quit(self):
        if self.job:
            self.action_stop()
        else:
            self.status("Press Ctrl+Q to quit.")

    def action_quit(self):
        if isinstance(self.screen, (DevicePanel, Recovery)):
            self.screen.action_close()
        elif isinstance(self.screen, ModalScreen):
            self.screen.dismiss()
        elif self.job:
            self.status("Stop the running command with F6 before quitting.", True)
        elif self.dirty():
            self.push_screen(
                Confirm("Quit without saving?", "F4 saves your edits to a profile.", "Quit"),
                lambda ok: self.exit() if ok else None,
            )
        else:
            self.exit()
