"""Check an upload before confirmation and again immediately before invoking PlatformIO."""

import asyncio
import re
import shutil
from dataclasses import dataclass
from pathlib import Path

from .artifacts import image_hashes
from .commands import Settings
from .devices import Device
from .operations import Invocation
from .runner import Job
from .targets import options


@dataclass(frozen=True)
class Upload:
    device: Device
    command: str
    images: dict[Path, str]
    probe: bool
    plan: Invocation
    configuration: dict[str, str]
    retry: bool = False

    @classmethod
    def inspect(cls, settings: Settings, command: str, capacity: int = 0, *, retry: bool = False):
        retry = retry and command == "upload" and not settings.dry_run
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
        if not retry and port.startswith("/dev/") and not Path(port).exists():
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
            retry,
        )

    @property
    def summary(self):
        check = (
            "Check device identity before upload."
            if self.probe
            else "Device check delegated to the project uploader."
        )
        lines = [self.device.label, check]
        if self.retry:
            lines.append(
                "Retry indefinitely on connection errors, waiting 1 second between attempts. F6 stops retries."
            )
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
        latest = Upload.inspect(self.device.settings, self.command, capacity, retry=self.retry)
        if (
            latest.device.target != self.device.target
            or latest.images != self.images
            or latest.plan != self.plan
            or latest.device.project != self.device.project
            or latest.configuration != self.configuration
            or latest.probe != self.probe
        ):
            raise ValueError("Target or firmware changed since review. Review the upload again.")

        port = self.device.adapter.port
        if port.startswith("/dev/") and not Path(port).exists():
            raise ConnectionError("Selected port disconnected.")

    def verify(self):
        self.recheck()
        if self.probe:
            adapter = self.device.adapter
            try:
                identity = adapter.identify()
            except (OSError, ValueError) as error:
                message = str(error)
                if TRANSIENT.search(message) and not PERMANENT.search(message):
                    raise ConnectionError(message) from error
                raise
            self.recheck(
                adapter.sizes.get("flash", 0) if self.device.target.architecture == "AVR" else 0
            )
            return "Device ID · " + identity
        return "Using the configured project uploader."


# Unknown errors, including an arbitrary nonzero exit, must never authorize another write.
TRANSIENT = re.compile(
    r"device or resource busy|(?:serial )?port (?:is )?busy|resource temporarily unavailable|"
    r"(?:can't|cannot|could not|failed to) open (?:serial )?(?:port|device).*?(?:busy|no such file|not found)|"
    r"not in sync|programmer is not responding|failed to connect to esp|"
    r"no serial data received|timed out waiting for packet header|"
    r"(?:connection|synchronization|sync) (?:timed out|timeout|failed)",
    re.I,
)
PERMANENT = re.compile(
    r"failed to verify|verif(?:y|ication) (?:error|failed|failure)|mismatch|invalid device signature|"
    r"wrong chip|unexpected .*chip|permission denied|access denied|compilation (?:failed|terminated)|"
    r"fatal error: (?!failed to connect to esp)|changed since review",
    re.I,
)


class TransportFailure:
    """Inspect diagnostics across chunk boundaries without retaining the full output."""

    def __init__(self):
        self.tail = ""
        self.reason = ""
        self.blocked = False

    def inspect(self, text):
        data = self.tail + text
        self.tail = data[-512:]
        if PERMANENT.search(data):
            self.blocked = True
        if match := TRANSIENT.search(data):
            self.reason = match.group()[:120]


async def program(upload: Upload, job: Job, display):
    identity = None
    while not job.stopping:
        job.attempts += 1
        if upload.retry:
            display(f"Attempt {job.attempts} · checking target and firmware\n")
        failure = TransportFailure()

        def receive(data, failure=failure):
            failure.inspect(data)
            display(data)

        try:
            verified = await asyncio.to_thread(upload.verify)
        except ConnectionError as error:
            if not upload.retry:
                raise
            failure.reason = str(error)
            code = None
        else:
            if job.stopping:
                return None
            if not job.resume.is_set():
                await job.resume.wait()
                continue  # Recheck before starting a write after a delayed decision.
            if identity is not None and identity != verified:
                raise ValueError("Device ID changed. Review the target again.")
            identity = verified
            display(verified + "\n")
            code = await job.execute(receive if upload.retry else display)
            if code <= 0:
                return code
        if job.stopping or not upload.retry or failure.blocked or not failure.reason:
            return code
        display(f"\n{failure.reason} · Retrying in 1 second · F6 stops retries\n")
        await job.wait_for_retry()
        # An uploader may fail while the interrupt confirmation is open.
        await job.resume.wait()
    return None
