"""Read local PlatformIO metadata without executing project code or installing platforms."""

import json
import os
import re
from configparser import ConfigParser
from dataclasses import dataclass
from pathlib import Path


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
        inherited = {}
        for parent in multi_values(values.get("extends", "")):
            inherited.update(section(parent))
        visiting.remove(key)
        resolved[key] = inherited | values
        return resolved[key]

    if name.startswith("env:"):
        return section("env") | section(name)
    return section(name)


def options(config: ConfigParser, environment: str) -> dict[str, str]:
    result = section_options(config, "env:" + environment)
    if port := os.getenv("PLATFORMIO_UPLOAD_PORT"):
        result["upload_port"] = port
    if flags := os.getenv("PLATFORMIO_UPLOAD_FLAGS"):
        result["upload_flags"] = result.get("upload_flags", "") + "\n" + flags

    def expand(match):
        key = match[1]
        if key in ("PIOENV", "this.__env__"):
            return environment
        group, _, field = key.partition(".")
        if group == "this":
            return result.get(field, match[0])
        if group == "sysenv":
            return os.getenv(field, match[0])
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
    core = Path(os.getenv("PLATFORMIO_CORE_DIR") or Path.home() / ".platformio")
    local = os.getenv("PLATFORMIO_BOARDS_DIR") or section_options(config, "platformio").get(
        "boards_dir", "boards"
    )
    folders = [root / local, core / "boards"]
    if re.fullmatch(r"[\w-]+", platform):
        platforms = Path(os.getenv("PLATFORMIO_PLATFORMS_DIR") or core / "platforms")
        folders.append(platforms / platform / "boards")
    for folder in folders:
        try:
            data = json.loads((folder / (board + ".json")).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict):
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
