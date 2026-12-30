"""PlatformIO Core and serial monitor command adapter."""

from pathlib import Path

from ..build_options import compile_options
from ..native import NativeProject
from ..operations import FLAGS, UART, Command, Invocation
from ..targets import options

COMMANDS = {
    "status": Command(
        "Packages", "List platform, framework and tools for the selected environment.", ("dry_run",)
    ),
    "ports": Command("List ports", "List serial adapters with PlatformIO.", ("dry_run",)),
    "report": Command("Size report", "Run the size target. This may trigger a build.", FLAGS),
    "build": Command("Build", "Compile the selected project environment.", FLAGS),
    "build-upload": Command(
        "Build + upload",
        "Build and upload the selected environment.",
        ("port",) + FLAGS,
        "Write firmware to the selected target. A reset may start the device.",
    ),
    "upload": Command(
        "Upload only",
        "Upload existing artifacts using the nobuild target.",
        ("port",) + FLAGS,
        "Write the existing image. Check the environment and image first.",
    ),
    "monitor": Command(
        "Serial monitor",
        "8N1 · Ctrl+T sends text or hex. Opening the port may reset the board.",
        UART + ("hex_view", "dry_run"),
    ),
    "check": Command("Static checks", "Run project static analysis with pio check.", FLAGS),
    "clean": Command(
        "Clean",
        "Remove build artifacts for the environment.",
        FLAGS,
        "Clean the selected build directory?",
    ),
    "help": Command("CLI help", "Display PlatformIO command help.", ("topic",)),
}

NATIVE_TOOLS = {
    "status": ("pkg", "list"),
    "ports": ("device", "list"),
    "check": ("check",),
}


def plan(settings, command: str, topic: str) -> "Invocation":
    project = NativeProject.read(settings.project)
    project.check(settings.environment)
    simulate = settings.dry_run and command != "help"
    if command == "monitor":
        return Invocation(
            Path(__file__).parents[1] / "serial_rx.py",
            tuple(settings.flags(UART + ("hex_view",))),
            command,
            simulate=simulate,
        )
    if command == "help":
        if topic == "monitor":
            return Invocation(Path(__file__).parents[1] / "serial_rx.py", ("--help",), "help")
        args = list(NATIVE_TOOLS.get(topic, ("run",))) if topic else []
        args.append("--help")
    else:
        args = list(NATIVE_TOOLS.get(command, ("run",)))
        if command != "ports":
            args += ["-e", settings.environment]
        if settings.verbose and "verbose" in settings.catalog[command].options:
            args.append("-v")
        if command in ("upload", "build-upload"):
            if command == "upload":
                args += ["-t", "nobuild", "--disable-auto-clean"]
            args += ["-t", "upload"]
            port = settings.port or project.target(settings.environment).port
            if port:
                args.append(f"--upload-port={port}")
        elif command == "build" and options(project.config, settings.environment).get("targets"):
            # Bare pio run executes inherited targets, including upload or erase.
            args += ["-t", "buildprog"]
        elif command in ("clean", "report"):
            args += ["-t", "size" if command == "report" else "clean"]
    parameters = updates = ()
    edit = None
    if command in ("build", "build-upload", "report", "upload"):
        parameters, updates, edit = compile_options(
            project, settings.environment, settings.parameters, command=command
        )
    return Invocation(
        Path(project.executable()),
        tuple(args),
        command,
        project.root,
        simulate,
        "" if simulate else COMMANDS[command].warning,
        parameters=parameters,
        updates=updates,
        project_config=edit.after if edit else "",
    )
