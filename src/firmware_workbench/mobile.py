"""Review and export a self-contained firmware package from F9."""

import hashlib
import os
from pathlib import Path

from textual import on
from textual.containers import Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Static

from fwbench_core.images import MAX_INPUT, load_image, pack, portable, validate_hex

from .artifacts import application_images, build_hashes, fingerprint
from .native import NativeProject


def prepare_export(settings, builds, path):
    project = NativeProject.read(settings.project)
    env = settings.environment
    target = project.target(env)
    files = project.files(env, for_upload=True)
    if path not in files or path.suffix.lower() != ".hex" or path.stat().st_size > MAX_INPUT:
        raise ValueError("Choose a regular HEX file up to 4 MiB. Reopen F9 if files changed.")
    if path not in application_images(files):
        raise ValueError("Select the application HEX file instead of a companion image.")
    raw = path.read_bytes()
    validate_hex(raw, target.flash)
    hashes = build_hashes(files)
    if hashes.get(path) != hashlib.sha256(raw).hexdigest():
        raise ValueError("Build files changed. Reopen F9.")
    record = builds.find(settings, fingerprint(hashes, ())[0])
    values = record.parameters if record else ()
    return pack(
        raw,
        dict(
            project=project.root.name,
            environment=env,
            board=target.board,
            mcu=target.mcu.lower(),
            protocol=target.protocol.lower(),
            built=record.time if record else "",
            parameters={k: v for k, v in values if portable(v)},
        ),
    )


def save_export(destination, reviewed, settings, builds, path):
    if destination.suffix.lower() != ".fwpack":
        raise ValueError("Choose a new filename ending in .fwpack.")
    if prepare_export(settings, builds, path) != reviewed:
        raise ValueError("Firmware or settings changed. Reopen F9 to review.")
    with open(destination, "xb", opener=lambda p, flags: os.open(p, flags, 0o600)) as output:
        output.write(reviewed)


class ExportPackage(ModalScreen):
    BINDINGS = [("escape", "dismiss", "Cancel")]

    def __init__(self, settings, builds, path, checksum, target):
        super().__init__()
        self.source = settings, builds, path
        self.reviewed = prepare_export(*self.source)
        image = load_image("review.fwpack", self.reviewed)
        info = image.metadata
        if (
            image.sha256 != checksum
            or info["mcu"] != target.mcu.lower()
            or info["protocol"] != target.protocol.lower()
            or info["board"] != target.board
        ):
            raise ValueError("Firmware or target changed. Reopen F9.")
        details = [f"{k} · {v}" for k, v in info.items() if k != "parameters" and v]
        details += [f"{k}={v}" for k, v in info["parameters"].items()]
        if not info["built"]:
            details.append("No matching build record. Parameters unavailable.")
        self.summary = "\n".join([path.name, image.sha256, *details])

    def compose(self):
        with Vertical(classes="dialog wide"):
            yield Static("Export for mobile · Esc to cancel", classes="heading")
            with VerticalScroll(classes="body"):
                yield Static(self.summary, markup=False)
            yield Static(
                "Review the firmware and values before sharing.",
                classes="warning",
                id="package-status",
                markup=False,
            )
            yield Input(
                str(Path.home() / self.source[2].with_suffix(".fwpack").name),
                id="package-path",
                compact=True,
            )
            yield Button("Save package", id="save-package", classes="primary")

    @on(Input.Submitted)
    @on(Button.Pressed, "#save-package")
    def save(self):
        try:
            destination = Path(self.query_one(Input).value).expanduser()
            save_export(destination, self.reviewed, *self.source)
        except (OSError, RuntimeError, ValueError) as error:
            self.query_one("#package-status", Static).update(str(error))
            return
        self.dismiss()
        self.notify("Mobile package saved.")
