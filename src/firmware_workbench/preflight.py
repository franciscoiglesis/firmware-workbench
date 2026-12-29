"""Check an upload before confirmation and again immediately before invoking PlatformIO."""

import shutil
from dataclasses import dataclass
from pathlib import Path

from .artifacts import image_hashes
from .commands import Settings
from .devices import Device
from .operations import Invocation
from .targets import options


@dataclass(frozen=True)
class Upload:
    device: Device
    command: str
    images: dict[Path, str]
    probe: bool
    plan: Invocation
    configuration: dict[str, str]

    @classmethod
    def inspect(cls, settings: Settings, command: str, capacity: int = 0):
        device = Device(settings, Path())
        project = device.project
        target = device.target
        if problem := target.blocked(command):
            raise ValueError(problem)
        images = {}
        if command == "upload":
            if target.architecture == "AVR" and target.flash:
                capacity = min(capacity, target.flash) if capacity else target.flash
            images = image_hashes(project.files(settings.environment, for_upload=True), capacity)
        if not shutil.which(project.executable()):
            raise ValueError("Install PlatformIO Core or add pio to PATH.")
        port = settings.port or target.port
        if port.startswith("/dev/") and not Path(port).exists():
            raise ValueError("The selected port is missing. Check the connection in F3.")
        if any(ch in port for ch in "*?[]$") or port.startswith("-"):
            raise ValueError("Select a specific upload port.")
        adapter = device.adapter
        probe = bool(adapter.executable and not target.custom)
        if probe and (problem := adapter.reason("identify")):
            raise ValueError(problem)
        return cls(
            device,
            command,
            images,
            probe,
            settings.plan(command),
            options(project.config, settings.environment),
        )

    @property
    def summary(self):
        check = (
            "Check device identity before upload."
            if self.probe
            else "Device check delegated to the project uploader."
        )
        lines = [self.device.label, check]
        if self.images:
            lines.extend(f"{p} · SHA-256 {value}" for p, value in self.images.items())
        else:
            lines.append("PlatformIO will build before writing.")
        if self.device.target.custom or self.configuration.get("extra_scripts"):
            lines.append(
                "Custom uploader or hooks may use additional files and change the destination."
            )
        return "\n".join(lines)

    def recheck(self, capacity: int = 0):
        latest = Upload.inspect(self.device.settings, self.command, capacity)
        if (
            latest.device.target != self.device.target
            or latest.images != self.images
            or latest.plan != self.plan
            or latest.device.project != self.device.project
            or latest.configuration != self.configuration
            or latest.probe != self.probe
        ):
            raise ValueError("Target or firmware changed since review. Review the upload again.")

    def verify(self):
        self.recheck()
        if self.probe:
            adapter = self.device.adapter
            identity = adapter.identify()
            self.recheck(
                adapter.sizes.get("flash", 0) if self.device.target.architecture == "AVR" else 0
            )
            return "Device ID · " + identity
        return "Using the configured project uploader."
