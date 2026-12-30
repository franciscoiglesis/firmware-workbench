"""Explicit device access and confirmation of reviewed changes."""

import asyncio
from time import monotonic

from textual import on, work
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Select, Static

from .devices import OPERATIONS, Change, Device, Request
from .dialogs import Confirm
from .history import record


class Authorize(ModalScreen[bool]):
    BINDINGS = [("escape", "dismiss(False)", "Cancel")]

    def __init__(self, device: Device, change: Change):
        super().__init__()
        self.device = device
        self.change = change

    def compose(self):
        with Vertical(classes="dialog wide"):
            yield Static("Review device write", classes="heading warning")
            with VerticalScroll(classes="body"):
                yield Static(
                    f"{self.device.label}\nID {self.change.identity}\n{self.change.detail}\n"
                    f"Backup folder · {self.device.directory}",
                    markup=False,
                )
            yield Input(
                placeholder=f"Type {self.device.target.mcu} to authorize",
                id="authorize",
                compact=True,
            )
            with Horizontal(classes="buttons"):
                yield Button("Cancel", id="cancel")
                yield Button("Write and verify", id="confirm", classes="danger", disabled=True)

    @on(Input.Changed)
    def changed(self, event):
        self.query_one("#confirm", Button).disabled = event.value != self.device.target.mcu

    def on_button_pressed(self, event):
        self.dismiss(
            event.button.id == "confirm" and self.query_one(Input).value == self.device.target.mcu
        )


class DevicePanel(ModalScreen):
    BINDINGS = [("escape", "close", "Close"), ("ctrl+q", "close", "Close")]

    def __init__(self, device):
        super().__init__()
        self.device = device
        self.busy = False

    def compose(self):
        with Vertical(classes="dialog wide", id="device-panel"):
            yield Static("Device tools · " + self.device.label, classes="heading", markup=False)
            yield Select(
                [(v, k) for k, v in OPERATIONS.items()],
                value="identify",
                id="operation",
                allow_blank=False,
                compact=True,
            )
            yield Static(id="capability", classes="muted", markup=False)
            yield Input(id="dev-file", compact=True)
            yield Input(id="dev-address", compact=True)
            yield Input(id="dev-value", compact=True)
            with Horizontal(classes="buttons"):
                yield Button("Close", id="device-close")
                yield Button("Review", id="device-run", classes="primary")
            with VerticalScroll(id="device-log"):
                yield Static(id="last-operation", classes="muted", markup=False)
                yield Static(id="device-result", markup=False)

    def on_mount(self):
        self.configure()

    @on(Select.Changed, "#operation")
    def configure(self):
        operation = self.query_one("#operation", Select).value
        if operation not in OPERATIONS:
            return
        problem = self.device.adapter.reason(operation)
        note = f"{self.device.adapter.executable} · Device access can reset the board."
        if self.device.settings.dry_run:
            note = "Dry run · No hardware access"
        elif self.device.simulated:
            note = "AVRDUDE simulator · No hardware access"
        self.query_one("#capability", Static).update(problem or note)
        run = self.query_one("#device-run", Button)
        run.disabled = bool(problem) or self.busy
        run.label = "Dry run" if self.device.settings.dry_run else "Review"
        path = self.query_one("#dev-file", Input)
        path.display = operation.startswith(("restore-", "backup-")) or operation == "verify"
        path.placeholder = (
            "New .fwb file" if operation.startswith("backup-") else "Existing .fwb file"
        )
        path.value = ""
        if operation == "verify":
            path.placeholder = "Path to firmware image"
            try:
                files = self.device.project.files(self.device.settings.environment)
                path.value = next(
                    (str(f) for f in files if f.name in ("firmware.hex", "firmware.bin")), ""
                )
            except (OSError, ValueError):
                pass
        address = self.query_one("#dev-address", Input)
        data = self.query_one("#dev-value", Input)
        address.display = data.display = operation in ("edit-eeprom", "write-fuse")
        address.placeholder = (
            "Fuse name from Inspect fuses"
            if operation == "write-fuse"
            else "EEPROM offset · decimal or 0x..."
        )
        data.placeholder = (
            "One hex byte" if operation == "write-fuse" else "New hex bytes · up to 64"
        )
        address.value = data.value = ""

    def action_close(self):
        if not self.busy:
            self.dismiss()

    def on_button_pressed(self, event):
        event.stop()
        if event.button.id == "device-close":
            self.action_close()
        if event.button.id != "device-run" or self.busy:
            return
        request = Request(
            self.query_one("#operation", Select).value,
            *(
                self.query_one("#dev-" + field, Input).value.strip()
                for field in ("file", "address", "value")
            ),
        )
        if self.device.settings.dry_run:
            self.perform(request)
        else:
            review = (
                "Read the AVRDUDE simulator? Writes require separate approval."
                if self.device.simulated
                else "Read the device? It may reset. Writes require separate approval."
            )
            self.app.confirm_action(
                self.device.settings,
                request.operation,
                Confirm(
                    OPERATIONS[request.operation],
                    "\n".join(filter(None, (self.device.label, request.path, review))),
                    "Continue",
                ),
                lambda: self.perform(request),
            )

    @work(exclusive=True)
    async def perform(self, request: Request):
        self.busy = True
        operation = self.query_one("#last-operation", Static)
        operation.update("")
        result = self.query_one("#device-result", Static)
        panel = self.query_one("#device-panel")
        panel.disabled = True
        start = monotonic()
        state = "Failed"
        result.update("Checking device…")
        try:
            outcome = await asyncio.to_thread(self.device.prepare, request)
            if isinstance(outcome, Change):
                if not await self.app.push_screen_wait(Authorize(self.device, outcome)):
                    result.update("Cancelled before writing.")
                    state = "Cancelled"
                    return
                result.update("Backing up, writing and verifying. Keep the device connected.")
                outcome = await asyncio.to_thread(self.device.commit, outcome)
            state = "OK"
            result.update(outcome)
        except (OSError, ValueError, RuntimeError) as error:
            result.update(f"Operation failed · {error}")
        finally:
            operation.update(f"Last result · {OPERATIONS[request.operation]}")
            self.busy = False
            panel.disabled = False
            self.query_one("#device-log").scroll_home(animate=False)
            settings = self.device.settings
            try:
                record(
                    self.app.history_path,
                    settings.project,
                    settings.environment,
                    request.operation,
                    state,
                    monotonic() - start,
                    self.device.simulated,
                )
            except (OSError, ValueError) as error:
                self.notify(str(error), title="History unavailable", markup=False)
