"""Keyboard and mouse editor for the selected PlatformIO environment."""

from rich.text import Text
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Checkbox, Input, Label, Select, Static

from .build_options import compile_options
from .dialogs import Confirm
from .native import NativeProject
from .widgets import StateCheckbox

BOOLEANS = {"1": True, "true": True, "0": False, "false": False}


class ParameterPanel(ModalScreen):
    BINDINGS = [
        ("escape", "dismiss", "Cancel"),
        Binding("ctrl+enter", "use", "Use", priority=True),
        Binding("f4", "save", "Save profile", priority=True),
    ]

    def __init__(self, settings):
        super().__init__()
        self.settings = settings
        self.project = NativeProject.read(settings.project)
        self.fields = self.project.parameters(settings.environment)
        self.edits = dict(settings.parameters)
        self.missing = set(self.edits) - self.fields.keys()

    def compose(self):
        with Vertical(id="parameter-panel", classes="dialog wide"):
            yield Static(
                f"Build parameters  ·  {self.project.root.name} / {self.settings.environment}",
                markup=False,
                classes="heading",
            )
            yield Static(
                "Ctrl+Enter  Use in session    F4  Save profile    Esc  Cancel",
                classes="muted",
            )
            with VerticalScroll(classes="body", id="parameter-list"):
                if not self.fields:
                    yield Static(
                        "No inputs detected. Define parameters in fwbench.toml or add guarded defaults in src or include.",
                        classes="muted",
                    )
                for key, item in sorted(
                    self.fields.items(),
                    key=lambda pair: (
                        pair[1].binding == "generated",
                        pair[1].binding == "programmer",
                    ),
                ):
                    value = self.edits.get(key, item.value)
                    control = "param-" + key
                    with Horizontal(classes="parameter-line"):
                        yield Label(Text(item.label or key))
                        if item.binding == "generated":
                            yield Static("Automatic", classes="muted")
                        else:
                            choices = list(item.choices)
                            if (
                                item.kind == "boolean"
                                and not choices
                                and (
                                    item.value.lower() not in BOOLEANS
                                    or value.lower() not in BOOLEANS
                                )
                            ):
                                choices = ["0", "1"]
                            if choices:
                                for inherited in (item.value, value):
                                    if inherited not in choices:
                                        choices.insert(0, inherited)
                                yield Select(
                                    [(Text(x or "Unset"), x) for x in choices],
                                    value=value,
                                    id=control,
                                    compact=True,
                                    allow_blank=False,
                                )
                            elif item.kind == "boolean":
                                yield StateCheckbox(
                                    "Enabled",
                                    value=BOOLEANS[value.lower()],
                                    id=control,
                                    compact=True,
                                )
                            else:
                                yield Input(
                                    value,
                                    id=control,
                                    compact=True,
                                    max_length=256,
                                    type="integer" if item.kind == "integer" else "text",
                                )
                            yield Button("Reset", id="reset-" + key, compact=True)
                    yield Static(
                        self.description(key, value),
                        id="origin-" + key,
                        markup=False,
                        classes="muted",
                    )
            yield Static(
                "Reset all to clear unavailable overrides." if self.missing else "",
                id="parameter-error",
                markup=False,
                classes="warning",
            )
            with Horizontal(classes="buttons"):
                yield Button("Cancel", id="cancel-parameters")
                yield Button("Reset all", id="reset-parameters")
                yield Button("Write INI…", id="apply-project")
                yield Button("Save F4", id="save-parameters")
                yield Button("Use", id="use-parameters", classes="primary")

    def description(self, key, value):
        item = self.fields[key]
        source = "Profile" if key in self.edits else item.source
        if value != self.edits.get(key, item.value):
            source = "Session"
        text = f"{source} · {item.location}"
        if item.binding != "generated":
            bounds = ""
            if item.minimum is not None or item.maximum is not None:
                bounds = f" · {item.minimum if item.minimum is not None else '…'} to {item.maximum if item.maximum is not None else '…'}"
            binding = "env" if item.binding == "environment" else item.binding
            text += f" · Default {item.default or 'unset'}{bounds}"
            if item.binding != "programmer":
                text += f" · {binding}"
            if item.label and item.label != key:
                text += f" · {key}"
        return text

    def value(self, key):
        widget = self.query_one("#param-" + key)
        if isinstance(widget, Checkbox):
            inherited = self.fields[key].value
            if key not in self.edits and widget.value == BOOLEANS.get(inherited.lower()):
                return inherited
            return str(int(widget.value))
        return str(widget.value)

    def on_select_changed(self, event):
        self.update_origin(event.select.id)

    def on_input_changed(self, event):
        self.update_origin(event.input.id)

    def on_checkbox_changed(self, event):
        self.update_origin(event.checkbox.id)

    def update_origin(self, control):
        if control and control.startswith("param-"):
            key = control[6:]
            self.query_one("#origin-" + key, Static).update(self.description(key, self.value(key)))

    def reset(self, key):
        self.edits.pop(key, None)
        item = self.fields.get(key)
        if not item or item.binding == "generated":
            return
        widget = self.query_one("#param-" + key)
        widget.value = BOOLEANS[item.value.lower()] if isinstance(widget, Checkbox) else item.value
        self.update_origin(widget.id)

    def on_button_pressed(self, event):
        event.stop()
        button = event.button.id
        match button:
            case "cancel-parameters":
                self.dismiss()
            case "reset-parameters":
                for key in self.fields:
                    self.reset(key)
                self.missing.clear()
                self.edits.clear()
                self.query_one("#parameter-error", Static).update("")
            case "apply-project":
                self.finish("project")
            case "save-parameters":
                self.action_save()
            case "use-parameters":
                self.action_use()
            case _:
                if button and button.startswith("reset-"):
                    self.reset(button[6:])

    def action_save(self):
        self.finish("save")

    def action_use(self):
        self.finish("use")

    def finish(self, action):
        message = self.query_one("#parameter-error", Static)
        try:
            if self.missing:
                raise ValueError("Unavailable profile parameters. Reset all before continuing.")
            values = {}
            for key, item in self.fields.items():
                if item.binding == "generated":
                    continue
                value = self.value(key)
                if value != item.value or key in self.edits:
                    item.validate(value)
                    values[key] = value
            project = NativeProject.read(self.settings.project)
            environment = self.settings.environment
            if project != self.project or project.parameters(environment) != self.fields:
                raise ValueError("Inputs changed. Reopen Build parameters.")
            if action != "project":
                compile_options(project, environment, values)
                self.dismiss((action, values))
                return
            edit = project.review_parameters(environment, values)
        except (ValueError, OSError, RuntimeError) as exc:
            message.update(str(exc))
            return

        def confirm(ok):
            if ok:
                try:
                    current = NativeProject.read(self.settings.project)
                    if current != project or current.parameters(environment) != self.fields:
                        raise ValueError("Project changed. Review the changes again.")
                    edit.apply()
                except (ValueError, OSError, RuntimeError) as exc:
                    message.update(str(exc))
                    return
                self.dismiss(("project", {}))

        self.app.push_screen(
            Confirm(
                "Apply to platformio.ini?",
                f"{edit.path}\nReview inherited settings in derived environments.\n\n{edit.diff}",
                "Apply",
            ),
            confirm,
        )
