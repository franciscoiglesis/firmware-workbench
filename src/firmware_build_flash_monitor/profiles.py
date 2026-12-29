"""Per-user profiles. Only explicit saves and switches change the file."""

import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile

from .commands import Settings, default_script
from .native import NativeProject


def default_path() -> Path:
    base = os.getenv("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(base) / "firmware-build-flash-monitor" / "profiles.json"


def check_name(name: str) -> None:
    if not name.strip() or not name.isprintable() or len(name) > 32:
        raise ValueError("Use a profile name of 1 to 32 printable characters.")


@dataclass(frozen=True)
class Profiles:
    active: str
    items: dict[str, Settings]

    @classmethod
    def initial(cls) -> "Profiles":
        script = default_script()
        profile = Settings(script=script, debug_port=os.getenv("LC_DEBUG_PORT", ""))
        folder = Path.cwd()
        if (folder / "platformio.ini").is_file() or not Path(script).expanduser().is_file():
            try:
                environment = NativeProject.read(str(folder)).default
            except (OSError, ValueError, RuntimeError):
                environment = ""
            profile = Settings(driver="pio", project=str(folder), environment=environment)
        return cls("Default", {"Default": profile})

    @classmethod
    def read(cls, path: Path) -> "Profiles":
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return cls.initial()
        try:
            if raw["version"] != 1:
                raise ValueError("Unknown profiles version.")
            active = raw["active"]
            items = {}
            for name, values in raw["profiles"].items():
                check_name(name)
                profile = Settings(**values)
                profile.validate()
                items[name] = profile
            if active not in items:
                raise ValueError("Missing active profile.")
            return cls(active, items)
        except (AttributeError, KeyError, TypeError) as error:
            raise ValueError("Invalid profiles file.") from error

    def save(self, path: Path, name: str, settings: Settings) -> "Profiles":
        check_name(name)
        settings.validate()
        result = Profiles(name, {**self.items, name: settings})
        data = {
            "version": 1,
            "active": name,
            "profiles": {key: asdict(value) for key, value in result.items.items()},
        }
        path.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=path.parent, delete=False, mode="w", encoding="utf-8") as tmp:
            temporary = Path(tmp.name)
            try:
                json.dump(data, tmp, indent=2, ensure_ascii=False)
                tmp.write("\n")
                tmp.close()
                temporary.replace(path)
            finally:
                temporary.unlink(missing_ok=True)
        return result
