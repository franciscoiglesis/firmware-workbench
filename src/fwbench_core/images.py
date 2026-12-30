"""Parse Intel HEX records and exchange reviewed firmware without running project code."""

import base64
import hashlib
import json
import re
from dataclasses import dataclass
from datetime import datetime

MAX_INPUT = 4 * 1024 * 1024
NAME = re.compile(r"[A-Za-z_][A-Za-z_0-9]{0,95}")
SECRET = re.compile(
    r"PASSWORD|PASSWD|PASSPHRASE|TOKEN|SECRET|CREDENTIAL|BEARER|(?:^|_)(?:PASS|AUTH|PSK|KEY)(?:_|$)|(?:API|PRIVATE|ACCESS|WIFI|AUTH)_?KEY",
    re.I,
)


def allowed(name):
    return (
        isinstance(name, str)
        and NAME.fullmatch(name)
        and not SECRET.search(name)
        and not name.startswith("__")
    )


def parse_hex(data: bytes, capacity: int = 0) -> list[tuple[int, bytes]]:
    """Return non-overlapping data records at their absolute Intel HEX addresses."""
    end = False
    base = 0
    ranges = []
    for line in data.splitlines():
        try:
            row = bytes.fromhex(line[1:].decode("ascii"))
        except ValueError as error:
            raise ValueError("Invalid Intel HEX encoding.") from error
        if (
            end
            or not line.startswith(b":")
            or len(line) != 1 + 2 * len(row)
            or len(row) < 5
            or len(row) != row[0] + 5
            or sum(row) % 256
            or row[3] > 5
        ):
            raise ValueError("Invalid Intel HEX length, type or checksum.")
        kind = row[3]
        if kind == 0:
            start = base + int.from_bytes(row[1:3], "big")
            stop = start + row[0]
            if stop > (capacity or 1 << 32):
                raise ValueError("Intel HEX data outside the selected flash region.")
            if row[0]:
                ranges.append((start, row[4:-1]))
        elif row[1:3] != b"\x00\x00" or row[0] != {1: 0, 2: 2, 3: 4, 4: 2, 5: 4}[kind]:
            raise ValueError("Invalid Intel HEX address record.")
        elif kind in (2, 4):
            base = int.from_bytes(row[4:6], "big") << (4 if kind == 2 else 16)
        end = kind == 1
    if not end or not ranges:
        raise ValueError("Intel HEX is empty or missing its end record.")
    ranges.sort()
    previous = 0
    for start, block in ranges:
        if start < previous:
            raise ValueError("Overlapping Intel HEX addresses.")
        previous = start + len(block)
    return ranges


def validate_hex(data: bytes, capacity: int = 0) -> int:
    return sum(len(block) for _, block in parse_hex(data, capacity))


@dataclass(frozen=True)
class Image:
    raw: bytes
    metadata: dict

    def review(self):
        spans = []
        size = 0
        for start, data in parse_hex(self.raw):
            end = start + len(data)
            size += len(data)
            if spans and spans[-1][1] == start:
                spans[-1] = spans[-1][0], end
            else:
                spans.append((start, end))
        return json.dumps(
            dict(
                sha256=self.sha256,
                size=size,
                metadata=self.metadata,
                ranges=[f"0x{start:04X}–0x{end - 1:04X}" for start, end in spans[:32]],
                range_count=len(spans),
            )
        )

    @property
    def sha256(self):
        return hashlib.sha256(self.raw).hexdigest()


def portable(value):
    return (
        isinstance(value, str)
        and len(value) <= 256
        and value.isprintable()
        and not re.search(r"[/\\]", value)
    )


def check_metadata(info):
    labels = {"project", "environment", "board", "mcu", "protocol", "built"}
    if (
        not isinstance(info, dict)
        or info.keys() != labels | {"parameters"}
        or not all(portable(info[k]) for k in labels)
        or not all(info[k].strip() for k in ("project", "environment", "mcu", "protocol"))
    ):
        raise ValueError("Missing or invalid firmware target or build metadata.")
    if info["built"]:
        datetime.fromisoformat(info["built"])
    params = info["parameters"]
    if (
        not isinstance(params, dict)
        or len(params) > 512
        or any(not allowed(k) or not portable(v) for k, v in params.items())
    ):
        raise ValueError("Invalid or private build parameters.")


def manifest_digest(sha256, metadata):
    manifest = json.dumps([sha256, metadata], sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(manifest.encode("ascii")).hexdigest()


def pack(raw: bytes, metadata: dict) -> bytes:
    validate_hex(raw)
    check_metadata(metadata)
    payload = dict(
        version=1,
        metadata=metadata,
        sha256=hashlib.sha256(raw).hexdigest(),
        data=base64.b64encode(raw).decode("ascii"),
    )
    payload["manifest_sha256"] = manifest_digest(payload["sha256"], metadata)
    content = json.dumps(payload, sort_keys=True).encode()
    if len(content) > MAX_INPUT:
        raise ValueError("Mobile package exceeds 4 MiB.")
    return content


def load_image(name: str, content: bytes) -> Image:
    content = bytes(content)  # Accept a Java byte array through Chaquopy.
    if len(content) > MAX_INPUT:
        raise ValueError("Select a file up to 4 MiB.")
    if name.lower().endswith(".hex"):
        image = Image(content, {})
    elif name.lower().endswith(".fwpack"):
        try:
            package = json.loads(content.decode("utf-8"))
            if (
                not isinstance(package, dict)
                or package.keys() != {"version", "sha256", "data", "metadata", "manifest_sha256"}
                or type(package["version"]) is not int
                or package["version"] != 1
            ):
                raise ValueError
            image = Image(base64.b64decode(package["data"], validate=True), package["metadata"])
            check_metadata(image.metadata)
        except (ValueError, TypeError, RecursionError) as error:
            raise ValueError("Invalid Workbench package. Export a new v1 package.") from error
        if image.sha256 != package["sha256"] or (
            manifest_digest(image.sha256, image.metadata) != package["manifest_sha256"]
        ):
            raise ValueError("Firmware checksum mismatch. Export the package again.")
    else:
        raise ValueError("Choose an Intel HEX file or a .fwpack package.")
    validate_hex(image.raw)
    return image
