"""Console entry point."""

import argparse
import sys
from pathlib import Path

from .profiles import default_path


def main() -> int:
    parser = argparse.ArgumentParser(description="Open the firmware terminal workbench.")
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--project", type=Path, help="PlatformIO folder or platformio.ini")
    source.add_argument("--utool", type=Path, help="Trusted utool.py to use in this session")
    parser.add_argument("--config", type=Path, default=default_path(), help="Profiles JSON file")
    parser.add_argument("-e", "--environment", default="", help="Environment for --project")
    args = parser.parse_args()
    if args.environment and args.project is None:
        parser.error("--environment requires --project")
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        parser.error("An interactive terminal is required.")
    from .app import Workbench

    Workbench(args.config.expanduser(), args.utool, args.project, args.environment).run()
    return 0
