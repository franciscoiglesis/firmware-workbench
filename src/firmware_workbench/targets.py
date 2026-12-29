"""Read local PlatformIO metadata without executing project code or installing platforms."""

import json
import os
import re
from configparser import ConfigParser
from dataclasses import dataclass
from pathlib import Path


def options(config: ConfigParser, environment: str) -> dict[str, str]:
    seen = set()

    def section(key: str) -> dict[str, str]:
        if key in seen or not config.has_section(key):
            return {}
        seen.add(key)
        values = dict(config[key])
        inherited = {}
        for parent in re.split(r"[,\s]+", values.get("extends", "")):
            inherited.update(section(parent))
        return inherited | values

    result = section("env") | section("env:" + environment)

    def expand(match):
        key = match[1]
        if key == "PIOENV":
            return environment
        group, _, field = key.partition(".")
        if group == "this":
            return result.get(field, match[0])
        if group == "sysenv":
            return match[0]
        return config.get(group, field, fallback=match[0])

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
    local = config.get("platformio", "boards_dir", fallback="boards")
    folders = [root / local, core / "boards"]
    if re.fullmatch(r"[\w-]+", platform):
        folders.append(core / "platforms" / platform / "boards")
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
            number(values.get("custom_fwbench_chip_id")),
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

    def blocked(self, command: str) -> str:
        if command in ("upload", "build-upload"):
            if self.platform == "native":
                return "Host environment · select a hardware environment to upload."
            if not self.board and not self.protocol and not self.custom:
                return "Configure a board or upload protocol before uploading."
        return ""
