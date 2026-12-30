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
from .artifacts import (
    Artifacts,
    application_images,
    build_hashes,
    build_identity,
    build_outputs,
    build_report,
    fingerprint,
    output_versions,
    parameter_stamp,
    usage,
)
from .builds import Build, BuildStore, describe_build
from .commands import Settings
from .confirmations import ROUTINE, Confirmations
from .console import Prompt, UploadProgress, command, display
from .device_ui import DevicePanel
from .devices import Device
from .dialogs import Confirm, ConnectionPicker, Guide, Preview, ProfileName, Transmit
from .form import Options, Target
from .history import History, history, record, reports
from .mobile import ExportPackage
from .native import NativeProject, file_listing
from .operations import Command, Invocation
from .parameter_ui import ParameterPanel
from .ports import listing
from .preflight import Upload, bulk_seconds, program
from .profiles import Profiles, connection, default_path, local_project, project_key
from .recovery import Recovery
from .runner import RETRY_DELAY, Job
from .widgets import StateCheckbox


def menu_commands(settings: Settings):
    for key, spec in settings.catalog.items():
        yield key, spec
        if key == "ports":
            yield (
                "recover",
                Command("Recover USB", "Reconnect a serial adapter or reset it on Linux."),
            )


class OutputLog(Log):
    def on_resize(self):
        if self.app.ready and self.app.following():
            self.app.call_after_refresh(self.app.scroll_to_latest)


class WorkspaceFooter(Footer):
    """Keep complete, relevant shortcuts. The sidebar and action buttons show F3–F6."""

    def compose(self):
        app = self.app
        keys = {"ctrl+q", "f1", "f2"}
        if app.editing:
            keys.update(("f3", "f4"))
        elif app.expanded:
            keys.add("f7")
            if app.job:
                keys.add("f6")
        else:
            if app.has_output:
                keys.add("f7")
            if app.driver == "pio":
                keys.add("f9")
                if not app.job:
                    keys.add("f8")
            keys.add("f10")
        remaining = app.size.width
        for item in super().compose():
            if item.key in keys:
                width = len(item.key_display) + len(item.description) + 2
                if remaining >= width:
                    yield item
                    remaining -= width


class CommandMenu(OptionList):
    BINDINGS = [
        Binding("tab", "edit", show=False),
        Binding("slash", "app.prompt", show=False),
    ]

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
        Binding("f6", "stop", "Stop", priority=True),
        ("f7", "console", "Log"),
        ("f8", "device", "Device"),
        ("f9", "artifacts", "Files"),
        ("f10", "history", "History"),
        Binding("ctrl+l", "clear_log", "Clear", show=False, priority=True),
        Binding("ctrl+k", "prompt", "Console", show=False, priority=True),
        Binding("ctrl+p", "preview", "Preview", show=False),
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
        self.builds = BuildStore(self.path)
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
        self.driver = self.initial.driver
        self.catalog = dict(menu_commands(self.initial))
        self.command = "status"
        self.editing = False
        self.expanded = False
        self.job: Job | None = None
        self.has_output = False
        self.monitor_output = False
        self.board_info = None
        self.build_alert = ""
        self.upload_output = ""
        self.upload_details = ""
        self.output_target = None
        self.output_command = ""
        self.progress = None
        self.ready = False

    def compose(self) -> ComposeResult:
        with Horizontal(id="brand"):
            yield Static("━●━  Firmware Workbench", id="logo")
            yield Static(id="board", markup=False)
            yield Static(id="profile", markup=False)
            yield Static(id="unsaved")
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
                        yield Static(id="project", markup=False, classes="heading")
                        yield Static("Build diagnostics", id="info-title", classes="section")
                        yield Static(id="diagnostics", markup=False)
                        yield Static(id="inherit", classes="muted", markup=False)
                        yield Static("Build files", id="files-title", classes="section")
                        yield Static(id="artifacts", markup=False)
                        yield Static(classes="muted", id="note", markup=False)
                    with Vertical(id="console-pane"):
                        with Horizontal(id="log-header"):
                            yield Static(id="job-title", markup=False)
                            yield Static(id="percent", markup=False)
                            yield Static(id="exit", markup=False)
                            yield Button(
                                "⤢ F7", id="expand", compact=True, tooltip="Toggle full console"
                            )
                        with Horizontal(id="monitor-tools"):
                            yield StateCheckbox(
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
                        yield OutputLog(id="log", max_lines=5000)
                        yield Static(id="pending", markup=False)
                    yield Prompt()
        with Horizontal(id="summary"):
            yield Static(id="preview", markup=False)
            yield Button("Preview  Ctrl+P", compact=True, id="show-preview")
        yield Static(id="status", markup=False)
        yield WorkspaceFooter(compact=True, show_command_palette=False)

    def menu_options(self):
        for key, spec in self.catalog.items():
            if key in ("build", "monitor"):
                yield None
            yield Option(spec.title, id=key)

    def update_catalog(self):
        settings = self.form.read()
        self.form.sync_rates(settings.driver == "pio")
        self.set_class(settings.driver == "pio", "native")
        self.driver = settings.driver
        self.catalog = dict(menu_commands(settings))
        self.command = "status"
        self.menu.set_options(self.menu_options())
        self.menu.highlighted = 0
        topics = [("General", "")] + [(cmd, cmd) for cmd in settings.catalog if cmd != "help"]
        self.query_one("#topic", Select).set_options(topics)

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
        if self.ready:
            self.query_one(Footer).refresh(recompose=True)

    def show_view(self):
        self.set_class(bool(self.job), "running")
        self.set_class(self.editing, "editing")
        self.set_class(self.expanded, "expanded")
        self.query_one("#upload-build").display = bool(
            self.job and self.job.plan.native_command == "upload"
        )
        self.query_one("#overview").display = self.editing or not self.has_output
        self.query_one("#console-pane").display = self.has_output and not self.editing
        self.query_one(Prompt).display = not self.editing and not self.job
        self.query_one("#monitor-tools").display = self.monitor_output
        self.query_one("#send").display = self.live_monitor
        self.query_one("#live-follow").display = bool(self.job)
        self.form.show_fields(self.job.plan.command if self.job else self.command, self.editing)
        self.refresh_inputs()
        self.refresh_bindings()

    @on(OptionList.OptionHighlighted, "#commands")
    def highlight(self, event: OptionList.OptionHighlighted):
        if self.ready and event.option_id in self.catalog and self.command != event.option_id:
            self.command = event.option_id
            self.show_view()

    def action_prompt(self):
        if isinstance(self.screen, ModalScreen) or self.job:
            return
        if self.editing:
            self.editing = False
            self.show_view()
        self.query_one(Prompt).focus()

    @on(Input.Submitted, "#prompt")
    def submit_command(self, event: Input.Submitted):
        line = event.value.strip()
        if not line or self.job or self.editing:
            return
        self.query_one(Prompt).remember(line)
        if line == "clear":
            self.action_clear_log()
            return
        settings = self.form.read()
        try:
            output = command(line, settings)
        except (ValueError, OSError, RuntimeError, TypeError) as error:
            output = f"Error · {error}"
        if self.output_target != self.key(settings):
            self.console_log.clear()
        self.monitor_output = False
        self.has_output = True
        self.label_output("Project console", settings)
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
            if self.last.driver != self.driver:
                self.update_catalog()
                self.show_view()
            else:
                self.refresh_inputs(field=event.control.id)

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
        line.display = bool(message)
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
        self.board_info = None
        self.build_alert = ""
        self.query_one("#context", Static).update("")
        self.query_one("#context").add_class("empty")
        self.query_one("#project").display = not settings.target and not self.editing
        self.query_one("#project", Static).update(
            "No project selected" if not settings.target else ""
        )
        for field in ("info-title", "diagnostics", "inherit", "files-title", "artifacts", "note"):
            self.query_one("#" + field).display = False
        if not settings.target:
            return

        def show(field, value):
            widget = self.query_one("#" + field, Static)
            widget.update(value)
            widget.display = bool(value)

        if settings.driver == "pio":
            project = NativeProject.read(settings.project)
            project.check(settings.environment)
            target = self.board_info = project.target(settings.environment)
            if self.editing:
                return
            if not self.has_output:
                files = project.files(settings.environment)
                if self.command == "upload":
                    primary = application_images(build_outputs(files))
                    other = file_listing(path for path in files if path not in primary)
                    if other:
                        show("files-title", "Other build files")
                        show("artifacts", other)
                else:
                    show("files-title", "Build files")
                    show("artifacts", file_listing(files) or "No build files yet.")
                if any(f.suffix.lower() == ".elf" for f in files):
                    memory = usage(files, target, self.reports)
                    show("note", memory.replace("   RAM ", "\nRAM "))
            if reason := target.blocked(self.command):
                raise ValueError(reason)
        else:
            project = Project.read(settings.script)
            if not self.editing and not self.has_output:
                show("info-title", "Build diagnostics")
                show("diagnostics", project.diagnostics(settings))
                show("inherit", project.error)
                if project.environment:
                    show("files-title", "Build files")
                    show("artifacts", project.artifacts())
            if self.command == "fuses" and not self.editing and project.fuses:
                show("context", project.fuses)
                self.query_one("#context").remove_class("empty")

    def refresh_header(self, settings: Settings):
        name = self.profiles.current_name or "Session"
        profile = self.query_one("#profile", Static)
        profile.update(f"◇ {name}")
        profile.tooltip = Text(name)
        self.query_one("#unsaved", Static).update(" *" if self.dirty() else "")
        self.set_class(bool(settings.target), "has-target")
        native = settings.driver == "pio"
        title = f"PIO · {settings.environment or 'Select target'}" if native else "External script"
        if settings.target:
            try:
                path = settings.target_path()
                if native and (target := self.board_info):
                    parts = (
                        path.name or str(path),
                        settings.environment,
                        target.mcu or target.board,
                        target.frequency,
                        target.protocol,
                        settings.port or target.port,
                    )
                    title = " · ".join(filter(None, parts))
                elif native:
                    title = f"{path.name or path} · {title}"
                else:
                    title = f"{path.parent.name or path.parent} · {path.name}"
            except (OSError, RuntimeError, ValueError):
                title = settings.target
        board = self.query_one("#board", Static)
        board.update(title)
        board.tooltip = Text(title)

    def review_build(self, plan, settings, upload=None):
        if not plan.cwd or plan.command not in ("build", "build-upload", "upload", "report"):
            return ""
        uploading = plan.command == "upload"
        if uploading and upload:
            hashes = {path: upload.images[path] for path in build_outputs(upload.images)}
        else:
            files = NativeProject.read(settings.project).files(
                settings.environment, for_upload=uploading
            )
            hashes = build_hashes(files)
        params = settings.plan("build").parameters if uploading and hashes else plan.parameters
        identity = fingerprint(hashes, params)
        previous = self.reports.get(identity[0]) if identity else None
        if uploading:
            build = None
            if identity:
                try:
                    build = self.builds.find(settings, identity[0])
                except (OSError, ValueError, RuntimeError):
                    pass  # An unavailable private record must not block a reviewed upload.
                if build:
                    previous = parameter_stamp(build.parameters)
                elif previous == identity[1]:
                    # Older versions stored only a fingerprint of the effective parameters.
                    build = Build("", params)
            summary, self.upload_output = describe_build(hashes, build, params)
            panel = self.query_one("#upload-build", Static)
            panel.update(summary)
            panel.display = not self.expanded
            images = upload.images if upload else hashes
            self.upload_details = "\n\n".join(
                [
                    self.upload_output,
                    *(f"{path}\nSHA-256 {value}" for path, value in images.items()),
                ]
            )
        if identity:
            if previous is not None and previous != identity[1]:
                return "Build parameters changed. Rebuild before uploading the existing image."
            if previous is None and params and plan.command == "upload":
                return "Existing image parameters unknown. Rebuild to apply the current settings."
        return ""

    def bulk_interval(self):
        if (
            self.command == "upload"
            and self.driver == "pio"
            and self.query_one("#bulk", Checkbox).value
        ):
            return bulk_seconds(self.query_one("#bulk-interval", Input).value)
        return None

    def refresh_inputs(self, *, field=None):
        settings = self.form.read()
        recover = self.command == "recover"
        spec = self.catalog[self.command]
        dry = settings.dry_run and "dry_run" in spec.options
        locked = settings.dry_run or self.job is not None
        bulk = self.query_one("#bulk", Checkbox)
        self.query_one("#retry").disabled = bulk.disabled = locked
        self.query_one("#bulk-interval").disabled = locked or not bulk.value
        execute = self.query_one("#execute", Button)
        previously_valid = not execute.disabled
        execute.label = "Open   F5" if recover else "Dry run   F5" if dry else "Run   F5"
        execute.disabled = True
        preview = self.query_one("#preview", Static)
        self.query_one("#summary").remove_class("invalid")
        details = self.query_one("#show-preview")
        details.display = False
        self.status("")
        if self.job:
            execute.disabled = not (recover and self.live_monitor)
            self.refresh_header(settings)
            return

        # Reuse only a successful build check. A port edit cannot repair a broken
        # build configuration. Preview and execution always read the project again.
        quick = (
            self.board_info is not None
            and (self.editing or previously_valid)
            and field
            in ("port", "debug_port", "duration", "output", "bulk-interval", "bulk", "retry")
        )
        try:
            if recover and not self.editing:
                execute.disabled = settings.dry_run
                preview.update("Turn off Dry run in F3." if settings.dry_run else spec.description)
                return
            if not quick:
                self.query_one("#upload-build").display = False
                self.show_project(settings)
            if not settings.target:
                preview.update("F3  Choose a project or script")
                return
            if self.editing:
                settings.validate()
                if settings.driver == "script" and not Path(settings.script).expanduser().is_file():
                    raise ValueError("Check the script path.")
                return
            if quick:
                settings.validate(self.command)
                if self.command == "monitor":
                    tuple(settings.flags(spec.options))
                if reason := self.board_info.blocked(self.command):
                    raise ValueError(reason)
            else:
                plan = self.plan()
                self.build_alert = self.review_build(plan, settings)
            summary = spec.description
            if dry:
                summary = (
                    "Dry run · Show command only"
                    if settings.driver == "pio"
                    else "Dry run · Pass --dry-run to the script"
                )
            elif (interval := self.bulk_interval()) is not None:
                summary = f"Bulk · {interval:g} s to start and after success · {RETRY_DELAY:g} s on failure"
            execute.disabled = False
            details.display = True
            if self.command in ("build", "report", "build-upload") and settings.parameters:
                count = len(settings.parameters)
                summary += f" · {count} override" + ("s" if count != 1 else "")
            preview.update(summary)
            if self.build_alert:
                self.status(self.build_alert, True)
        except (OSError, ValueError, RuntimeError) as error:
            preview.update("")
            self.query_one("#summary").add_class("invalid")
            self.status(str(error), True)
        finally:
            self.refresh_header(settings)

    def preview_text(self, plan):
        settings = self.form.read()
        location = plan.cwd or (
            plan.script if settings.driver == "script" else settings.target_path()
        )
        lines = [str(location), f"$ {plan.preview}"]
        if plan.cwd:
            lines.append(f"Executable · {plan.script}")
        if plan.command == "monitor" and settings.output:
            lines.append(f"Capture · {Path(settings.output).expanduser().absolute()}")
        if plan.warning:
            lines.append(plan.warning)
        if plan.cwd and plan.command == "upload":
            lines.append(self.upload_details)
        return "\n\n".join(lines)

    def action_preview(self):
        if self.editing or self.expanded or self.job or self.command == "recover":
            return
        try:
            plan = self.plan()
            if plan.cwd and plan.command == "upload":
                self.review_build(plan, self.form.read())
            self.push_screen(Preview(self.preview_text(plan)))
        except (OSError, RuntimeError, ValueError) as error:
            self.status(str(error), True)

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
                    lambda *args: ExportPackage(settings, self.builds, *args),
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
        self.form.load(self.last, keep_repeat=settings == self.form.read())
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
            case "show-preview":
                self.action_preview()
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
        if self.editing or self.expanded or self.query_one("#execute", Button).disabled:
            return
        if self.command == "recover":
            self.action_recover()
            return
        if self.job:
            return
        try:
            plan = self.plan()
            upload = None
            if plan.cwd and plan.command in ("upload", "build-upload") and not plan.simulate:
                upload = Upload.inspect(
                    self.form.read(),
                    plan.command,
                    retry=self.query_one("#retry", Checkbox).value,
                    bulk_interval=self.bulk_interval(),
                )
                if upload.plan != plan:
                    raise ValueError("Upload command changed. Review the target and try again.")
            alert = self.review_build(plan, self.form.read(), upload)
        except (ValueError, OSError, RuntimeError) as error:
            if self.command == "upload":
                self.refresh_inputs()
            self.status(str(error), True)
            return
        if plan.warning:
            settings = self.form.read()
            if upload:
                target = upload.summary
            elif plan.cwd:
                target = f"{plan.cwd} · {settings.environment}"
            else:
                target = str(plan.script)
                if settings.port and "port" in self.catalog[plan.command].options:
                    target += f" · {settings.port}"
            detail = "\n".join(filter(None, (alert, plan.warning, target)))
            if plan.command == "fuses":
                detail += "\n\n" + Project.read(str(plan.script)).fuses
            bulk = upload and upload.bulk_interval is not None
            self.confirm_action(
                self.form.read(),
                "bulk-upload" if bulk else plan.command,
                Confirm(
                    "Bulk upload" if bulk else self.catalog[plan.command].title,
                    detail,
                    "Start bulk" if bulk else "Proceed",
                    details=self.preview_text(plan),
                ),
                lambda: self.start(plan, upload),
            )
        else:
            self.start(plan)

    def label_output(self, title, settings):
        self.output_target = self.key(settings)
        self.output_command = self.job.plan.command if self.job else ""
        self.query_one("#percent", Static).update("")
        if settings.target:
            name = Path(settings.target).name
            if name == "platformio.ini":
                name = Path(settings.target).parent.name
            origin = " / ".join(filter(None, (name, self.output_target[2])))
            title = f"{title} · {origin}"
        label = self.query_one("#job-title", Static)
        label.update(title)
        label.tooltip = Text(f"{title}\n{settings.target}")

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
        if plan.command in ("upload", "build-upload") and not settings.dry_run:
            self.progress = UploadProgress()
        self.query_one("#execute").disabled = True
        self.query_one("#stop").disabled = False
        title = self.catalog[plan.command].title
        if upload and upload.bulk_interval is not None:
            title = "Bulk upload"
            self.job.countdown = self.show_countdown
        if self.monitor_output:
            title = f"{settings.debug_port} · {settings.baud} 8N1"
        self.label_output(title, settings)
        self.query_one("#exit", Static).update("● Running")
        self.query_one("#exit").remove_class("error")
        self.console_log.clear()
        if plan.native_command == "upload" and self.upload_output:
            self.console_log.write(self.upload_output + "\n\n")
        if not plan.simulate:
            self.console_log.write("$ " + plan.preview + "\n\n")
        self.show_view()
        self.run_job(self.job, settings, upload)

    def show_countdown(self, seconds: float | None):
        pending = self.query_one("#pending", Static)
        if seconds is not None:
            job = self.job
            count = f" · {job.successes}/{job.attempts} OK" if job.attempts else ""
            self.query_one("#exit", Static).update(f" ● Waiting{count}")
            self.query_one("#percent", Static).update("")
            pending.update(f"Next upload in {seconds:g} s · F6 to stop")
        pending.display = seconds is not None

    @work
    async def run_job(self, job: Job, settings: Settings, upload=None):
        started = monotonic()
        code = None
        label = self.query_one("#exit", Static)

        def elapsed():
            if self.job is job and label.is_attached and not (job.waiting and job.countdown):
                phase = "Waiting" if job.waiting else "Running"
                if upload and upload.repeating and job.attempts:
                    phase += f" #{job.attempts}"
                label.update(f"● {phase} · {monotonic() - started:.1f}s")

        timer = self.set_interval(0.25, elapsed)
        before = None
        try:
            if (
                job.plan.cwd
                and not settings.dry_run
                and job.plan.command in ("build", "build-upload", "report")
            ):
                files = NativeProject.read(str(job.plan.cwd)).files(settings.environment)
                before = output_versions(files)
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
            if self.progress:
                if self.progress.line:
                    self.write_output("\n")
                self.progress = None
            self.job = None
            if (self.monitor_output or upload) and self.is_running:
                for field in self.form.query("Input, Select, Button, Checkbox"):
                    field.disabled = False

        if not self.is_running:
            return
        self.show_view()
        self.query_one("#stop").disabled = True
        state = "Stopped" if job.stopping else ("Failed" if code is None else f"Exit {code}")
        if upload and upload.repeating:
            self.query_one("#percent", Static).update("")
            if upload.bulk_interval is not None:
                count = f"{job.successes}/{job.attempts} OK" if job.attempts else "0 attempts"
                label.update(f" {state} · {count}")
                state += f" · Bulk {count}"
            else:
                state += f" · {job.attempts} attempt" + ("s" if job.attempts != 1 else "")
                label.update(f" {state}")
        else:
            label.update(f"{state} · {monotonic() - started:.1f}s")
        label.set_class(code != 0 and not job.stopping, "error")
        if job.plan.command not in ("monitor", "help", "status", "ports"):
            try:
                report = None
                build = None
                if before is not None and code == 0 and not job.stopping:
                    files = NativeProject.read(str(job.plan.cwd)).files(settings.environment)
                    report = build_report(files, self.console_log.lines)
                    # An up-to-date build or size report can leave the upload image untouched.
                    after = output_versions(files)
                    if after and after != before:
                        build = build_identity(files, job.plan.parameters)
                    if report:
                        self.reports[report[0]] = report[1]
                    storage_error = ""
                    if build:
                        self.reports[build[0]] = build[1]
                        try:
                            self.builds.save(settings, build, job.plan.parameters)
                        except (OSError, RuntimeError, ValueError) as error:
                            storage_error = str(error)
                    self.refresh_inputs()
                    if storage_error:
                        self.status(f"Build details not saved · {storage_error}", True)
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
            if not self.job:
                self.has_output = self.monitor_output = self.expanded = False
                self.output_target = None
                self.output_command = ""
                self.show_view()
                if not self.query_one(Prompt).has_focus:
                    self.menu.focus()

    def scroll_to_latest(self):
        if not self.monitor_output or self.query_one("#live-follow", Checkbox).value:
            # The first burst can overflow before Textual shows the scrollbar.
            self.console_log.scroll_end(animate=False, immediate=True, x_axis=False, force=True)

    def following(self):
        if self.monitor_output:
            return self.query_one("#live-follow", Checkbox).value
        return self.output_command in ("build", "upload", "build-upload")

    def write_output(self, text: str):
        if self.progress:
            text = self.progress.feed(text)
            percent = self.progress.percent
            self.query_one("#percent", Static).update(f" {percent} " if percent else "")
            pending = self.query_one("#pending", Static)
            pending.update(self.progress.line)
            pending.display = bool(self.progress.line)
        log = self.console_log
        follow = self.following() or (not self.monitor_output and log.is_vertical_scroll_end)
        log.write(text, scroll_end=False)
        # Log computes its virtual height before pruning the oldest rows.
        removed = log.virtual_size.height - log.line_count
        if removed > 0:
            log.virtual_size = log.virtual_size.with_height(log.line_count)
            if not follow:
                log.scroll_to(y=max(0, log.scroll_y - removed), animate=False, immediate=True)
        if follow:
            self.scroll_to_latest()

    @property
    def live_monitor(self):
        return bool(
            self.job
            and self.job.plan.native_command == "monitor"
            and not self.job.stopping
            and not self.job.plan.simulate
        )

    def action_recover(self):
        job = self.job
        settings = self.form.read()
        if settings.dry_run or isinstance(self.screen, ModalScreen):
            return
        if job:
            if not self.live_monitor:
                return
            args = dict(arg.split("=", 1) for arg in job.plan.args if "=" in arg)
            self.push_screen(Recovery(args["--debug-port"], args["--baud"], job))
        else:
            ports = {settings.port, settings.debug_port} - {""}
            self.push_screen(Recovery(ports.pop() if len(ports) == 1 else "", settings.baud))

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
        if not job or job.stopping or not job.resume.is_set():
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
