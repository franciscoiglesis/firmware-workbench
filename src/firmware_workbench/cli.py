"""Console entry point."""

import argparse
import sys
from pathlib import Path

from . import __version__


def argument_path(value: str) -> Path:
    try:
        return Path(value).expanduser()
    except RuntimeError as error:
        raise argparse.ArgumentTypeError(f"Cannot expand home directory in {value!r}") from error


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="firmware-workbench", description="Open the firmware terminal workbench."
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument(
        "--self-test", action="store_true", help="Check the console offline and exit"
    )
    if getattr(sys, "frozen", False):
        parser.epilog = "Use --licenses to print the bundled license notices."
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--project", type=argument_path, help="PlatformIO folder or platformio.ini")
    source.add_argument("--script", type=argument_path, help="Compatible external Python script")
    source.add_argument("--utool", dest="script", type=argument_path, help=argparse.SUPPRESS)
    parser.add_argument("--config", type=argument_path, help="Profiles JSON file")
    parser.add_argument("-e", "--environment", default="", help="Environment for --project")
    args = parser.parse_args()
    if args.self_test:
        import asyncio

        from .self_test import check

        asyncio.run(check())
        return 0
    if args.environment and args.project is None:
        parser.error("--environment requires --project")
    if args.config is not None and args.config.is_dir():
        parser.error("--config requires a JSON file path, not a directory.")
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        parser.error("An interactive terminal is required.")
    from .app import Workbench

    Workbench(args.config, args.script, args.project, args.environment).run()
    return 0
