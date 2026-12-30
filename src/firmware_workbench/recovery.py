"""Manual recovery for a selected serial connection."""

import asyncio
import os

from rich.text import Text
from textual import on, work
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, Select, Static

from .dialogs import Confirm
from .ports import adapters
from .serial_rx import open_port
from .usb import inspect_usb, reset_usb

ERRORS = (ValueError, OSError, RuntimeError, TypeError, OverflowError)


def find_port(port, records):
    for path in records:
        if os.path.realpath(path) == os.path.realpath(port):
            return path
    return ""


class Recovery(ModalScreen):
    BINDINGS = [("escape", "close", "Close")]

    def __init__(self, port, baud, job=None):
        super().__init__()
        self.port = port
        self.baud = int(baud)
        self.job = job
        self.busy = False
        self.records = {}
        self.usb = None

    def compose(self):
        with Vertical(classes="dialog wide"):
            yield Static("Recover USB", classes="heading")
            yield Select([], prompt="Choose a connected adapter", id="adapter", compact=True)
            yield Static(id="recovery-status", markup=False)
            yield Static(
                "Opening a serial port can reset the board. Stop other tools using this adapter.",
                classes="muted",
            )
            with Horizontal(classes="buttons"):
                yield Button("Close", id="close-recovery")
                yield Button("Rescan", id="rescan")
                yield Button("Reconnect serial", id="reconnect", classes="primary", disabled=True)
                yield Button("Reset USB device", id="usb-reset", classes="danger", disabled=True)

    def on_mount(self):
        self.scan()

    def action_close(self):
        if not self.busy:
            self.dismiss()

    def scan(self):
        selector = self.query_one("#adapter", Select)
        try:
            self.records = adapters()
            if self.job:
                selector.set_options([(Text(self.port), self.port)])
                selector.disabled = True
                selector.value = self.port
            else:
                with selector.prevent(Select.Changed):
                    selector.set_options(
                        [
                            (Text(f"{path} · {desc}"), path)
                            for path, (desc, _) in self.records.items()
                        ]
                    )
                    selector.value = find_port(self.port, self.records) or Select.NULL
            self.configure()
        except ERRORS as error:
            self.records = {}
            self.usb = None
            self.query_one("#recovery-status", Static).update(f"Scan failed · {error}")
            self.query_one("#usb-reset").disabled = self.query_one("#reconnect").disabled = True

    @on(Select.Changed, "#adapter")
    def configure(self):
        value = self.query_one("#adapter", Select).value
        self.usb = None
        self.query_one("#reconnect").disabled = value is Select.NULL or (
            not self.job and value not in self.records
        )
        message = "Choose the adapter. If it is missing, reconnect the cable and rescan."
        if self.job:
            message = (
                "Reconnect keeps the capture open. Stop monitoring with F6 before a USB reset."
            )
        elif value in self.records:
            self.port = value
            try:
                self.usb = inspect_usb(value)
                message = f"{self.usb.vid_pid} · {self.usb.location.name} · USB reset available."
            except ERRORS as error:
                message = f"USB reset unavailable · {error}"
        self.query_one("#usb-reset").disabled = self.usb is None
        self.query_one("#recovery-status", Static).update(message)

    def on_button_pressed(self, event):
        event.stop()
        if self.busy:
            return
        if event.button.id == "close-recovery":
            self.action_close()
        elif event.button.id == "rescan":
            self.scan()
        elif event.button.id in ("usb-reset", "reconnect"):
            reset = event.button.id == "usb-reset"
            if reset and not self.usb:
                return
            message = (
                f"{self.usb.vid_pid} · {self.usb.location.name}\nReset disconnects every interface on this adapter."
                if reset
                else f"Reopen the serial connection at {self.baud} baud. Incoming data during reconnection may be lost."
            )
            self.app.push_screen(
                Confirm(
                    "Reset USB device?" if reset else "Reconnect serial?",
                    f"{self.port}\n{message}\nThe board may reset and activate its outputs.",
                    "Reset" if reset else "Reconnect",
                ),
                lambda ok: self.recover(reset) if ok else None,
            )

    def probe(self):
        if adapters().get(self.port) != self.records[self.port]:
            raise ValueError("Adapter changed. Scan again.")
        with open_port(self.port, self.baud):
            pass

    @work
    async def recover(self, reset):
        self.busy = True
        self.query_one(".dialog").disabled = True
        status = self.query_one("#recovery-status", Static)
        status.update("Checking connection…")
        try:
            if self.job:
                if self.app.job is not self.job or reset:
                    raise ValueError("Monitor stopped. Review the selected adapter.")
                await self.job.reconnect()
                self.dismiss()
                return
            if self.app.job:
                raise ValueError("Stop the current job first.")
            if reset:
                await asyncio.to_thread(reset_usb, self.port, self.usb)
                await asyncio.sleep(1)
            else:
                await asyncio.to_thread(self.probe)
            self.scan()
            result = "USB reset requested" if reset else "Serial port opened and released"
            if self.port not in self.records:
                result += ". Adapter missing. Rescan or reconnect the cable."
            status.update(result)
        except ERRORS as error:
            status.update(f"Recovery failed · {error}. Rescan or reconnect the cable.")
        finally:
            self.busy = False
            self.query_one(".dialog").disabled = False
