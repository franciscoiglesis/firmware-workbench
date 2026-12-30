"""Per-user profiles. Only explicit saves and switches change the file."""

import json
import os
import stat
from dataclasses import asdict, dataclass, replace
from pathlib import Path

from .commands import Settings
from .native import NativeProject
from .storage import locked, replace_text


def default_path() -> Path:
    base = os.getenv("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(base) / "firmware-workbench" / "profiles.json"


def check_name(name: str) -> None:
    if not name.strip() or not name.isprintable() or len(name) > 32:
        raise ValueError("Use a profile name of 1 to 32 printable characters.")


def local_project() -> Settings | None:
    try:
        if not Path("platformio.ini").is_file():
            return None
        project = NativeProject.read(".")
    except (OSError, RuntimeError, ValueError):
        return None
    return Settings(driver="pio", project=str(project.root), environment=project.default)


def same_target(saved: Settings, target: Settings) -> bool:
    if saved.driver != target.driver or not saved.target:
        return False
    try:
        # Legacy relative paths cannot identify the original launch directory.
        if not Path(saved.target).expanduser().is_absolute():
            return False
        return saved.target_path() == target.target_path()
    except (OSError, RuntimeError, ValueError):
        return False


def connection(settings: Settings) -> dict:
    keys = (
        "port",
        "upload_speed",
        "debug_port",
        "baud",
        "duration",
        "output",
        "hex_view",
        "quiet",
        "follow",
    )
    return {key: getattr(settings, key) for key in keys}


def project_key(settings: Settings) -> Path | None:
    if settings.driver == "pio" and settings.project:
        try:
            return settings.target_path()
        except (OSError, RuntimeError, ValueError):
            pass
    return None


@dataclass(frozen=True)
class Profiles:
    active: str
    items: dict[str, Settings]
    session: Settings | None = None

    # Keep the saved preference when selecting an environment's build profile.
    saved_active: str = ""

    def connection_choices(self, target: Settings) -> dict[str, dict]:
        if not project_key(target):
            return {}
        preferred = self.saved_active or self.active
        if same_target(self.items[preferred], target):
            return {preferred: connection(self.items[preferred])}
        choices = {}
        for name, saved in self.items.items():
            if same_target(saved, target) and connection(saved) not in choices.values():
                choices[name] = connection(saved)
        return choices

    @property
    def current(self) -> Settings:
        target = self.session or self.items[self.active]
        choices = self.connection_choices(target)
        if len(choices) == 1:
            return replace(target, **next(iter(choices.values())))
        if choices:
            return replace(target, **connection(Settings()))
        return target

    @property
    def current_name(self) -> str:
        return "" if self.session else self.active

    def select(self, target: Settings, *, exact: bool = False) -> "Profiles":
        """Prefer the active profile. Ambiguous inactive profiles require a manual choice."""
        current = self.items[self.active]
        if same_target(current, target) and (
            not exact or current.environment == target.environment
        ):
            return replace(self, session=None)
        if exact and target.environment:
            matches = [
                name
                for name, saved in self.items.items()
                if saved.environment == target.environment and same_target(saved, target)
            ]
            if len(matches) == 1:
                return replace(
                    self,
                    active=matches[0],
                    session=None,
                    saved_active=self.saved_active or self.active,
                )
        return replace(self, session=target)

    @classmethod
    def initial(cls, *, detect_project: bool = True) -> "Profiles":
        target = local_project() if detect_project else None
        return cls("Default", {"Default": target or Settings(driver="pio")})

    @classmethod
    def read(cls, path: Path, *, detect_project: bool = True) -> "Profiles":
        try:
            if not stat.S_ISREG(path.stat().st_mode):
                raise ValueError("Profiles must be stored in a regular file.")
            raw = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return cls.initial(detect_project=detect_project)
        except RecursionError as error:
            raise ValueError("Profiles JSON is nested too deeply.") from error
        try:
            if raw["version"] != 1:
                raise ValueError("Unknown profiles version.")
            active = raw["active"]
            items = {}
            for name, values in raw["profiles"].items():
                check_name(name)
                if values.get("driver") == "utool":
                    values["driver"] = "script"
                profile = Settings(**values)
                profile.validate()
                items[name] = profile
            if active not in items:
                raise ValueError("Missing active profile.")
            profiles = cls(active, items)
            target = local_project() if detect_project else None
            return profiles.select(target) if target else profiles
        except (AttributeError, KeyError, TypeError) as error:
            raise ValueError("Invalid profiles file.") from error

    def save(self, path: Path, name: str, settings: Settings, *, share: bool = True) -> "Profiles":
        check_name(name)
        settings.validate()
        if settings.target and not Path(settings.target).expanduser().is_absolute():
            absolute = str(Path(settings.target).absolute())
            if settings.driver == "pio":
                settings = replace(settings, project=absolute)
            else:
                settings = replace(settings, script=absolute)
        with locked(path):
            items = self.items
            if path.exists():
                items = Profiles.read(path, detect_project=False).items
                if items.get(name) != self.items.get(name) and items.get(name) != settings:
                    raise ValueError(
                        "Profile changed in another session. Reopen or save under a new name."
                    )
            items = {**items, name: settings}
            if share and project_key(settings):
                # Keep the existing profile shape and update only shared fields.
                for key, saved in items.items():
                    if key == name or not same_target(saved, settings):
                        continue
                    if connection(saved) != connection(settings):
                        if key not in self.items or connection(self.items[key]) != connection(
                            saved
                        ):
                            raise ValueError(
                                "Project connection changed in another session. Reopen before saving."
                            )
                        items[key] = replace(saved, **connection(settings))
            result = Profiles(name, items)
            data = {
                "version": 1,
                "active": name,
                "profiles": {key: asdict(value) for key, value in result.items.items()},
            }
            replace_text(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")
        return result
