"""Textual application for inspecting, configuring and running utool."""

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

from .commands import Invocation, Settings
from .dialogs import Confirm, Guide, ProfileName
from .form import Options, Target
from .native import NativeProject
from .profiles import Profiles, default_path
from .project import Project
from .runner import Job


class CommandMenu(OptionList):
    BINDINGS = [Binding("tab", "edit", show=False)]

    def action_edit(self):
        self.screen.focus_next("#editor Input, #editor Select, #editor Checkbox, #actions Button")


class Workbench(App):
    TITLE = "Firmware Build · Flash · Monitor"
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
        self.load_error = ""
        detect_project = script is None and project is None
        try:
            self.profiles = Profiles.read(self.path, detect_project=detect_project)
        except (OSError, ValueError) as error:
            self.load_error = f"Cannot read {self.path} · {error}"
            self.profiles = Profiles.initial(detect_project=detect_project)
        if script is not None:
            target = Settings(script=str(script.expanduser().absolute()))
            self.profiles = self.profiles.select(target)
        elif project is not None:
            target = Settings(driver="pio", project=str(project.expanduser().absolute()))
            self.profiles = self.profiles.select(target)
        self.initial = self.profiles.current
        if project is not None and environment:
            self.initial = replace(self.initial, environment=environment)
        self.catalog = self.initial.catalog
        self.command = "status"
        self.editing = False
        self.expanded = False
        self.job: Job | None = None
        self.has_output = False
        self.ready = False

    def compose(self) -> ComposeResult:
        with Horizontal(id="brand"):
            yield Static("━●━  Firmware Build · Flash · Monitor", id="logo")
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
                        yield Log(id="log", max_lines=5000)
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
        self.form.show_fields(self.command, self.editing)
        self.refresh_inputs()

    @on(OptionList.OptionHighlighted, "#commands")
    def highlight(self, event: OptionList.OptionHighlighted):
        if self.ready and event.option_id in self.catalog and self.command != event.option_id:
            self.command = event.option_id
            self.show_view()

    @on(Input.Changed)
    @on(Select.Changed)
    @on(Checkbox.Changed)
    def changed(self):
        if self.ready:
            if self.form.read().catalog is not self.catalog:
                self.update_catalog()
                self.show_view()
            else:
                self.refresh_inputs()

    def status(self, message: str, error: bool = False):
        line = self.query_one("#status", Static)
        line.set_class(error, "error")
        line.update(message)

    def plan(self) -> Invocation:
        return self.form.read().plan(self.command, self.query_one("#topic", Select).value)

    def dirty(self) -> bool:
        return self.form.read() != self.profiles.current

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
            details = project.environments[settings.environment]
            self.query_one("#inherit", Static).update(details + "\n" + project.executable())
            self.query_one("#artifacts", Static).update(project.artifacts(settings.environment))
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
        marker = " *" if settings != self.profiles.current else ""
        self.query_one("#profile", Static).update(f"◇ {name}{marker}")
        self.set_class(bool(settings.target), "has-target")
        native = settings.driver == "pio"
        title = f"PIO · {settings.environment or 'Select target'}" if native else "utool.py"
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

    def refresh_inputs(self):
        settings = self.form.read()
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
                if settings.driver == "utool" and not Path(settings.script).expanduser().is_file():
                    raise ValueError("Check the path to utool.py.")
                self.status("Live edits · F4 saves a profile · Project INI stays unchanged")
                return
            plan = self.plan()
            self.query_one("#preview", Static).update("$ " + plan.preview)
            self.query_one("#preview").remove_class("error")
            if self.job:
                self.status(f"Running {self.job.plan.command} · F6 stops the current process")
            elif self.expanded:
                self.status("Scroll with arrow keys · F7 returns to the workspace")
            elif plan.warning:
                self.status(plan.warning, True)
            else:
                self.status("↑ ↓ Choose command  ·  Tab Edit  ·  F5 Run  ·  F1 Help")
        except (OSError, ValueError, RuntimeError) as error:
            self.query_one("#preview", Static).update(str(error))
            self.query_one("#preview").add_class("error")
            self.status(
                str(error) if self.editing else "Tab Edit  ·  F3 Settings  ·  F1 Help", self.editing
            )

    def action_guide(self):
        self.push_screen(Guide())

    def action_commands(self):
        self.editing = self.expanded = False
        self.show_view()
        self.menu.focus()

    def action_settings(self):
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

    def action_save(self):
        if self.load_error:
            self.status(self.load_error, True)
            return
        try:
            self.form.read().validate()
        except ValueError as error:
            self.status(str(error), True)
            return
        self.push_screen(ProfileName(self.profiles.current_name, self.path), self.save_name)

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

    def persist(self, name: str, settings: Settings):
        try:
            self.profiles = self.profiles.save(self.path, name, settings)
        except (OSError, RuntimeError, ValueError) as error:
            self.status(f"Profile not saved · {error}", True)
            return
        selector = self.query_one("#saved", Select)
        selector.set_options(self.profile_options())
        selector.value = name
        self.form.load(self.profiles.current)
        self.refresh_inputs()
        self.notify(name, title="Active profile", markup=False)

    def change_profile(self, defaults: bool):
        name = self.query_one("#saved", Select).value

        def apply(ok: bool):
            if not ok:
                return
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
                self.persist(name, self.profiles.items[name])
            self.refresh_inputs()

        if self.dirty():
            self.push_screen(
                Confirm("Discard unsaved edits?", "The form will be replaced.", "Discard"), apply
            )
        else:
            apply(True)

    def on_button_pressed(self, event: Button.Pressed):
        match event.button.id:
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

    def action_execute(self):
        if self.job or self.editing or self.expanded:
            return
        try:
            plan = self.plan()
        except (ValueError, OSError, RuntimeError) as error:
            self.status(str(error), True)
            return
        if plan.warning:
            target = str(plan.script)
            if plan.cwd:
                target = f"Project · {plan.cwd.name}\n{plan.cwd}"
                if plan.command in ("upload", "build-upload") and not self.form.read().port:
                    target += "\nUpload port · project setting or automatic detection"
            detail = f"{plan.warning}\n\n{target}\n$ {plan.preview}"
            if plan.command == "fuses":
                detail += "\n\n" + Project.read(str(plan.script)).fuses
            self.push_screen(
                Confirm(self.catalog[plan.command].title, detail, "Proceed"),
                lambda ok: self.start(plan) if ok else None,
            )
        else:
            self.start(plan)

    def start(self, plan: Invocation):
        if self.job:
            return
        self.job = Job(plan)
        self.has_output = True
        self.query_one("#execute").disabled = True
        self.query_one("#stop").disabled = False
        self.query_one("#job-title", Static).update(self.catalog[plan.command].title)
        self.query_one("#exit", Static).update("● Running")
        self.query_one("#exit").remove_class("error")
        self.console_log.clear()
        if not plan.simulate:
            self.console_log.write("$ " + plan.preview + "\n\n")
        self.show_view()
        self.run_job(self.job)

    @work
    async def run_job(self, job: Job):
        started = monotonic()
        code = None
        try:
            code = await job.execute(self.write_output)
        except (OSError, ValueError) as error:
            self.write_output(f"\nCould not run command · {error}\n")
        finally:
            self.job = None

        if not self.is_running:
            return
        if (
            job.plan.command == "ports"
            and code == 0
            and not job.plan.simulate
            and "--dry-run" not in job.plan.args
        ):
            self.form.last_ports = "\n".join(self.console_log.lines)
        self.query_one("#stop").disabled = True
        state = "Stopped" if job.stopping else ("Failed" if code is None else f"Exit {code}")
        label = self.query_one("#exit", Static)
        label.update(f"{state} · {monotonic() - started:.1f}s")
        label.set_class(code != 0 and not job.stopping, "error")
        self.refresh_inputs()
        if job.plan.command in ("help", "status", "ports"):
            self.console_log.scroll_home(animate=False)

    def write_output(self, text: str):
        self.console_log.write(text, scroll_end=self.console_log.is_vertical_scroll_end)

    def action_stop(self):
        job = self.job
        if not job or job.stopping:
            return
        if job.plan.warning and job.plan.command in ("upload", "build-upload", "fuses"):
            self.push_screen(
                Confirm(
                    "Interrupt programming?",
                    "Interrupting a write may leave the device only partially programmed.",
                    "Interrupt",
                ),
                lambda ok: self.interrupt(job) if ok else None,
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
        if isinstance(self.screen, ModalScreen):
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
