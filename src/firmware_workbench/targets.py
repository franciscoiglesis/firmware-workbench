"""Read local PlatformIO metadata without executing project code or installing platforms."""

import json
import os
import re
from configparser import ConfigParser
from dataclasses import dataclass
from pathlib import Path

ENV_ALIASES = {
    "board_mcu": "board_build.mcu",
    "board_f_cpu": "board_build.f_cpu",
    "extra_script": "extra_scripts",
}


def multi_values(value: str) -> list[str]:
    parts = value.split("\n" if "\n" in value else ", ")
    return [item.strip() for item in parts if item.strip()]


def section_options(config: ConfigParser, name: str) -> dict[str, str]:
    """Later parents override earlier parents. Local values take precedence."""
    resolved = {}
    visiting = set()

    def section(key: str) -> dict[str, str]:
        if key in visiting:
            raise ValueError(f"PlatformIO inheritance cycle at [{key}].")
        if key in resolved:
            return resolved[key]
        if not config.has_section(key):
            return {}
        visiting.add(key)
        values = dict(config[key])
        if name.startswith("env:") or name == "env":
            # Core takes the first local spelling before considering any parent.
            canonical = {}
            for option, value in values.items():
                canonical.setdefault(ENV_ALIASES.get(option, option), value)
            values.update(canonical)
        inherited = {}
        for parent in multi_values(values.get("extends", "")):
            inherited.update(section(parent))
        visiting.remove(key)
        resolved[key] = inherited | values
        return resolved[key]

    if name.startswith("env:"):
        return section("env") | section(name)
    return section(name)


def expand_value(root: Path, config: ConfigParser, value: str) -> str:
    """Expand project settings without evaluating project code."""

    def expand(match):
        key = match[1]
        if key == "PROJECT_DIR":
            return str(root)
        group, _, field = key.partition(".")
        if group == "sysenv":
            return os.environ.get(field, match[0])
        if group == "platformio":
            override = os.getenv("PLATFORMIO_" + field.upper())
            if override:
                return override
            if field == "core_dir":
                return section_options(config, group).get(field, str(Path.home() / ".platformio"))
            if field == "workspace_dir":
                return section_options(config, group).get(field, ".pio")
        return section_options(config, group).get(field, match[0])

    for _ in range(12):
        if "$" not in value:
            return value
        if len(value) > 8192:
            break
        value = re.sub(r"\$\{([^{}]+)\}", expand, value)
    raise ValueError("Cannot resolve a PlatformIO setting. Check variables and cycles.")


def project_path(root: Path, config: ConfigParser, value: str) -> Path:
    value = expand_value(root, config, value)
    if not value.strip():
        raise ValueError("Empty PlatformIO directory.")
    return root / Path(value).expanduser()


def options(
    config: ConfigParser, environment: str, *, expand_environment: bool = True
) -> dict[str, str]:
    result = section_options(config, "env:" + environment)
    if port := os.getenv("PLATFORMIO_UPLOAD_PORT"):
        result["upload_port"] = port
    if flags := os.getenv("PLATFORMIO_UPLOAD_FLAGS"):
        result["upload_flags"] = result.get("upload_flags", "") + "\n" + flags
    if hooks := os.getenv("PLATFORMIO_EXTRA_SCRIPTS") or os.getenv("PLATFORMIO_EXTRA_SCRIPT"):
        existing = result.get("extra_scripts")
        result["extra_scripts"] = f"{existing}\n{hooks}" if existing else hooks

    def expand(match):
        key = match[1]
        if key in ("PIOENV", "this.__env__"):
            return environment
        group, _, field = key.partition(".")
        if group == "this":
            return result.get(field, match[0])
        if group == "sysenv":
            return os.getenv(field, match[0]) if expand_environment else match[0]
        return section_options(config, group).get(field, match[0])

    for key, value in result.items():
        for _ in range(8):
            if "${" not in value or len(value) > 4096:
                break
            value = re.sub(r"\$\{([^{}]+)\}", expand, value)
        result[key] = value
    return result


def number(value) -> int:
    try:
        return max(0, int(str(value).strip().rstrip("uUlL"), 0))
    except ValueError:
        return 0


def manifest(root: Path, config: ConfigParser, platform: str, board: str) -> dict:
    if not re.fullmatch(r"[\w.+-]+", board):
        return {}
    settings = section_options(config, "platformio")

    def directory(key, default):
        value = os.getenv(f"PLATFORMIO_{key.upper()}") or settings.get(key, default)
        return project_path(root, config, value)

    core = directory("core_dir", "~/.platformio")
    folders = [directory("boards_dir", "boards"), core / "boards"]
    if re.fullmatch(r"[\w-]+", platform):
        platforms = directory("platforms_dir", str(core / "platforms"))
        folders.append(platforms / platform / "boards")
    for folder in folders:
        path = folder / (board + ".json")
        try:
            path.lstat()
        except FileNotFoundError:
            continue
        except OSError as error:
            raise ValueError(f"Cannot inspect board manifest · {path}") from error
        if not path.is_file():
            raise ValueError(f"Expected a regular board manifest · {path}")
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, RecursionError) as error:
            raise ValueError(f"Cannot read board manifest · {path}") from error
        if not isinstance(data, dict):
            raise ValueError(f"Invalid board manifest · {path}")
        return data
    return {}


@dataclass(frozen=True)
class TargetInfo:
    platform: str
    board: str
    mcu: str
    architecture: str
    frequency: str
    protocol: str
    port: str
    flash: int
    ram: int
    speed: int
    custom: bool
    address: int
    length: int
    chip_id: int

    @classmethod
    def read(cls, root: Path, config: ConfigParser, environment: str):
        values = options(config, environment)
        platform = values.get("platform", "").split("/")[-1].split("@")[0].removesuffix(".git")
        board = values.get("board", "")
        data = manifest(root, config, platform, board)

        def field(section, key):
            block = data.get(section, {})
            default = block.get(key, "") if isinstance(block, dict) else ""
            return str(values.get(f"board_{section}.{key}", default))

        mcu = field("build", "mcu")
        family = {
            "atmelavr": "AVR",
            "atmelmegaavr": "AVR",
            "ststm32": "ARM",
            "atmelsam": "ARM",
            "raspberrypi": "ARM",
            "native": "Host",
        }.get(platform, "")
        if platform == "espressif32":
            family = (
                "RISC-V"
                if mcu.lower().startswith(("esp32c", "esp32h", "esp32p"))
                else "Xtensa"
                if mcu
                else ""
            )
        if not mcu and family == "AVR" and re.fullmatch(r"(?i)(attiny|atmega|avr)\d+\w*", board):
            mcu = board.lower()
        freq = number(field("build", "f_cpu"))
        if freq.bit_length() > 64:
            raise ValueError("board_build.f_cpu is out of range. Check the board frequency.")
        protocol = values.get("upload_protocol", field("upload", "protocol"))
        if not protocol and platform == "espressif32":
            protocol = "esptool"
        return cls(
            platform,
            board,
            mcu,
            family,
            f"{freq / 1e6:g} MHz" if freq else "",
            protocol,
            values.get("upload_port", field("upload", "port")),
            number(field("upload", "maximum_size")),
            number(field("upload", "maximum_ram_size")),
            number(values.get("upload_speed", field("upload", "speed"))),
            bool(
                values.get("upload_command") or values.get("upload_flags") or protocol == "custom"
            ),
            number(values.get("custom_fwbench_address")),
            number(values.get("custom_fwbench_length")),
            (number(values["custom_fwbench_chip_id"]) or -1)
            if "custom_fwbench_chip_id" in values
            else 0,
        )

    def summary(self, port: str = "") -> str:
        fields = (
            self.board if self.board.lower() != self.mcu.lower() else "",
            self.mcu,
            self.architecture,
            self.frequency,
            self.protocol,
            port or self.port,
        )
        return " · ".join(filter(None, fields))

    @property
    def chip_problem(self) -> str:
        if self.platform == "ststm32" and self.chip_id < 0:
            return "Invalid custom_fwbench_chip_id. Enter a positive STM32 product ID."
        return ""

    def blocked(self, command: str) -> str:
        if command in ("upload", "build-upload"):
            if self.chip_problem:
                return self.chip_problem
            if self.platform == "native":
                return "Host environment · select a hardware environment to upload."
            if not self.board and not self.protocol and not self.custom:
                return "Configure a board or upload protocol before uploading."
        return ""
