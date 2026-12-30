"""Check an upload before confirmation and again immediately before invoking PlatformIO."""

import asyncio
import math
import re
import shutil
from dataclasses import dataclass
from pathlib import Path

from .adapters.flash import Esp
from .artifacts import image_hashes
from .commands import Settings
from .devices import Device
from .operations import Invocation
from .runner import Job
from .targets import options


def bulk_seconds(value: str | float) -> float:
    try:
        seconds = float(value)
    except ValueError:
        seconds = 0
    if not math.isfinite(seconds) or seconds <= 0:
        raise ValueError("Bulk upload · Enter a delay in seconds greater than zero.")
    return seconds


@dataclass(frozen=True)
class Upload:
    device: Device
    command: str
    images: dict[Path, str]
    probe: bool
    plan: Invocation
    configuration: dict[str, str]
    retry: bool = False
    bulk_interval: float | None = None

    @property
    def repeating(self):
        return self.retry or self.bulk_interval is not None

    @classmethod
    def inspect(
        cls,
        settings: Settings,
        command: str,
        capacity: int = 0,
        *,
        retry: bool = False,
        bulk_interval: float | None = None,
    ):
        if command != "upload" or settings.dry_run:
            retry, bulk_interval = False, None
        if bulk_interval is not None:
            if retry:
                raise ValueError("Choose Retry indefinitely or Bulk upload.")
            bulk_interval = bulk_seconds(bulk_interval)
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
        if (
            not retry
            and bulk_interval is None
            and port.startswith("/dev/")
            and not Path(port).exists()
        ):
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
            bulk_interval,
        )

    @property
    def summary(self):
        lines = [self.device.label]
        if not self.device.adapter.port:
            lines.append("Upload port · project / auto")
        lines.append("Device check · " + ("before upload" if self.probe else "project uploader"))
        if self.retry:
            lines.append("Upload retries · unlimited · 1 second apart · F6 stops")
        if self.bulk_interval is not None:
            lines.append(
                f"Repeats after success or failure · {self.bulk_interval:g} s pause · F6 stops.\n"
                "A connected board can be written again."
            )
        if self.device.target.custom or self.configuration.get("extra_scripts"):
            lines.append("Project hooks or tools may change files or destination.")
        lines.extend(f"{p.name} · SHA-256 {value[:12]}…" for p, value in self.images.items())
        return "\n".join(lines)

    def recheck(self, capacity: int = 0):
        latest = Upload.inspect(
            self.device.settings,
            self.command,
            capacity,
            retry=self.retry,
            bulk_interval=self.bulk_interval,
        )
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


# A failed identity check must be a communication failure before we can try it again.
TRANSIENT = re.compile(
    r"device or resource busy|(?:serial )?port (?:is )?busy|resource temporarily unavailable|"
    r"(?:can't|cannot|could not|failed to|unable to) open (?:serial )?"
    r"(?:port\b|device\b.*?(?:busy|no such file|not found|doesn't exist|input/output error))|"
    r"not in sync|programmer is not responding|failed to connect to esp|"
    r"timeout/error communicating with programmer|sign-on command: status -1|"
    r"initialization failed, rc=-1|programmer timeout|"
    r"no serial data received|timed out waiting for packet header|"
    r"(?:connection|synchronization|sync) (?:timed out|timeout|failed)",
    re.I,
)
PERMANENT = re.compile(
    r"failed to verify|verif(?:y|ication) (?:error|failed|failure)|mismatch|"
    r"(?:invalid|expected) (?:device )?signature|wrong (?:chip|device)|unexpected .*chip|"
    r"permission denied|permissionerror|access (?:is )?denied|operation not permitted|"
    r"read-only file system|write.protected|compilation (?:failed|terminated)|"
    r"(?:unknown|invalid|unsupported) *(?:board|environment|option|upload protocol|programmer|mcu)|"
    r"invalidprojectconf|unknownenv|command not found|modulenotfounderror|"
    r"(?:missing|invalid) firmware|\.(?:bin|hex|elf|ini)\b.*(?:no such file|not found)|"
    r"(?:no such file|not found).*\.(?:bin|hex|elf|ini)\b|"
    r"keyboardinterrupt|operation cancel+ed|user abort|"
    r"fatal error: (?!failed to connect to esp)|changed since review",
    re.I,
)


class TransportFailure:
    """Inspect diagnostics across chunk boundaries without retaining the full output."""

    def __init__(self):
        self.tail = ""
        self.reason = ""
        self._blocked = False

    @property
    def blocked(self):
        return self._blocked or bool(PERMANENT.search(self.tail))

    def inspect(self, text):
        data = self.tail + text.replace("\r", "\n")
        # Wait for the rest of a diagnostic before classifying a fatal error.
        # Job.stream bounds each line, even for an uploader without newlines.
        lines, _, self.tail = data.rpartition("\n")
        if PERMANENT.search(lines):
            self._blocked = True
        if match := TRANSIENT.search(data):
            self.reason = match.group()[:120]


async def program(upload: Upload, job: Job, display):
    identity = None
    bulk = upload.bulk_interval is not None
    while not job.stopping:
        job.attempts += 1
        if upload.repeating:
            display(f"Attempt {job.attempts} · checking target\n")
        failure = TransportFailure()

        def receive(data, failure=failure):
            failure.inspect(data)
            display(data)

        try:
            verified = await asyncio.to_thread(upload.verify)
        except ConnectionError as error:
            if not upload.repeating or PERMANENT.search(str(error)):
                raise
            failure.reason = str(error)
            code = None
        else:
            if job.stopping:
                return None
            if not job.resume.is_set():
                await job.resume.wait()
                continue  # Recheck before starting a write after a delayed decision.
            # ESP probes validate the model and return a different MAC for each board.
            if (
                identity is not None
                and identity != verified
                and not (bulk and isinstance(upload.device.adapter, Esp))
            ):
                raise ValueError("Device ID changed. Review the target again.")
            identity = verified
            display(verified + "\n")
            code = await job.execute(receive if upload.repeating else display)
            if code < 0 or code >= 126:
                return code
            if code == 0:
                job.successes += 1
                if not bulk:
                    return code
        if job.stopping or not upload.repeating:
            return code
        if failure.blocked:
            display("\nStopped. Review the upload error.\n")
            return code
        # PlatformIO can return just a failure status without a transport diagnostic.
        result = "Success" if code == 0 else failure.reason or f"Upload failed (exit {code})"
        if bulk:
            display(f"\n{result}\nNext upload in {upload.bulk_interval:g} s · F6 to stop\n")
            await job.wait_for_retry(upload.bulk_interval)
        else:
            display(f"\n{result}\nRetrying · F6 to stop\n")
            await job.wait_for_retry()
        # An uploader may fail while the interrupt confirmation is open.
        await job.resume.wait()
    return None
