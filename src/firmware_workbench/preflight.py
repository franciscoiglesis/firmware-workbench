"""Check an upload before confirmation and again immediately before invoking PlatformIO."""

import shutil
from dataclasses import dataclass
from pathlib import Path

from .artifacts import image_hashes
from .commands import Settings
from .devices import Device


@dataclass(frozen=True)
class Upload:
    device: Device
    command: str
    images: dict[Path, str]
    probe: bool

    @classmethod
    def inspect(cls, settings: Settings, command: str):
        device = Device(settings, Path())
        project = device.project
        target = device.target
        if problem := target.blocked(command):
            raise ValueError(problem)
        images = image_hashes(project.files(settings.environment)) if command == "upload" else {}
        if not shutil.which(project.executable()):
            raise ValueError("Install PlatformIO Core or add pio to PATH.")
        port = settings.port or target.port
        if port.startswith("/dev/") and not Path(port).exists():
            raise ValueError("The selected port is missing. Check the connection in F3.")
        if any(ch in port for ch in "*?") or port.startswith("-"):
            raise ValueError("Select a specific upload port.")
        adapter = device.adapter
        probe = bool(adapter.executable and not target.custom)
        if probe and (problem := adapter.reason("identify")):
            raise ValueError(problem)
        return cls(device, command, images, probe)

    @property
    def summary(self):
        check = (
            "Check device identity before upload."
            if self.probe
            else "Device check delegated to the project uploader."
        )
        lines = [self.device.label, check]
        if self.images:
            lines.extend(f"{p.name} · SHA-256 {value}" for p, value in self.images.items())
        else:
            lines.append("PlatformIO will build before writing.")
        return "\n".join(lines)

    def verify(self):
        latest = Upload.inspect(self.device.settings, self.command)
        if latest.device.target != self.device.target or latest.images != self.images:
            raise ValueError("Target or firmware changed since review. Review the upload again.")
        if self.probe:
            return "Device ID · " + self.device.adapter.identify()
        return "Using the configured project uploader."
