"""Explicit user preferences for routine prompts. A damaged store always prompts."""

import json
import os
import stat
from pathlib import Path

from .commands import Settings
from .storage import locked, replace_text

ROUTINE = frozenset(
    {
        "clean",
        "upload",
        "bulk-upload",
        "build-upload",
        "diagnose",
        "identify",
        "verify",
        "read-eeprom",
        "read-fuses",
        "backup-flash",
        "backup-eeprom",
    }
)


class Confirmations:
    def __init__(self, config: Path):
        self.path = config.parent / (config.name + ".confirmations.json")

    def read(self) -> dict[str, list[str]]:
        try:
            info = self.path.lstat()
        except FileNotFoundError:
            return {}
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_size > 1024 * 1024
            or (os.name == "posix" and (info.st_uid != os.getuid() or info.st_mode & 0o022))
        ):
            raise ValueError("Unsafe confirmation preferences file.")
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except RecursionError as error:
            raise ValueError("Invalid confirmation preferences.") from error
        if not isinstance(data, dict) or not all(
            isinstance(actions, list) and all(isinstance(a, str) and a in ROUTINE for a in actions)
            for actions in data.values()
        ):
            raise ValueError("Invalid confirmation preferences.")
        return data

    @staticmethod
    def key(settings: Settings):
        if not settings.target:
            raise ValueError("Choose a project first.")
        return f"{settings.driver}/{settings.target_path()}"

    def skipped(self, settings: Settings, action: str):
        return action in ROUTINE and action in self.read().get(self.key(settings), ())

    def update(self, settings: Settings, action: str | None = None):
        key = self.key(settings)
        with locked(self.path):
            data = self.read()
            if action is None:
                data.pop(key, None)
            elif action in ROUTINE:
                data[key] = sorted(set(data.get(key, ())) | {action})
            else:
                raise ValueError("This action always requires confirmation.")
            replace_text(self.path, json.dumps(data, indent=2) + "\n")
