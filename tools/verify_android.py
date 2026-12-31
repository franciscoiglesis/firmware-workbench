"""Check the actual packaged Python, native libraries and distribution boundary."""

import argparse
import io
import struct
import subprocess
import tomllib
import zipfile
from pathlib import Path
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = "io.github.franciscoiglesis.fwbench"
ANDROID = "{http://schemas.android.com/apk/res/android}"
PERMISSIONS = {
    "android.permission.INTERNET",
    "com.android.vending.BILLING",
    "com.google.android.gms.permission.AD_ID",
}


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def elf(data, name):
    require(data[:6] == b"\x7fELF\x02\x01", name)
    offset = struct.unpack_from("<Q", data, 32)[0]
    stride, count = struct.unpack_from("<HH", data, 54)
    loads = 0
    for i in range(count):
        kind, _, pos, address, _, _, _, alignment = struct.unpack_from(
            "<IIQQQQQQ", data, offset + stride * i
        )
        if kind == 1:
            loads += 1
            require(alignment >= 16384 and (pos - address) % 16384 == 0, name)
    require(loads, name)


def check_zip(archive, play):
    libraries = set()
    sdk = [
        b"Lcom/android/billingclient/",
        b"Lcom/google/android/libraries/ads/mobile/sdk/",
        b"Lcom/google/android/ump/",
    ]
    found = set()
    for name in archive.namelist():
        if name.endswith(".so"):
            elf(archive.read(name), name)
            if name.startswith(("lib/", "base/lib/")):
                libraries.add(name.split("/")[-2])
        elif name.endswith(".imy"):
            with zipfile.ZipFile(io.BytesIO(archive.read(name))) as nested:
                for entry in nested.namelist():
                    if entry.endswith(".so"):
                        elf(nested.read(entry), entry)
        elif name.endswith(".dex"):
            data = archive.read(name)
            found.update(marker for marker in sdk if marker in data)
        elif name.endswith("assets/chaquopy/cacert.pem"):
            require(b"PRIVATE KEY" not in archive.read(name), name)
        elif name.endswith((".raw", ".fwb", ".fwpack", ".jks", ".keystore", ".hex", ".pem")):
            raise ValueError(name)
    require(found == (set(sdk) if play else set()), f"Unexpected SDKs: {found}")
    require(libraries == {"arm64-v8a", "x86_64"}, str(libraries))
    prefix = "base/" if play else ""
    with zipfile.ZipFile(io.BytesIO(archive.read(prefix + "assets/chaquopy/app.imy"))) as app:
        expected = {
            str(p.relative_to(ROOT / "src")): p.read_bytes()
            for p in (ROOT / "src/fwbench_core").rglob("*.py")
        }
        require(
            {n: app.read(n) for n in app.namelist() if not n.endswith("/")} == expected,
            "Shared core differs from checkout",
        )


def run(*args):
    return subprocess.check_output(args, text=True)


def verify(apk, bundle, jar):
    tool = ["java", "-jar", jar]
    run(*tool, "validate", f"--bundle={bundle}")
    run("zipalign", "-c", "-P", "16", "4", apk)
    version = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
    manifest = ElementTree.fromstring(run(*tool, "dump", "manifest", f"--bundle={bundle}"))
    require(manifest.get("package") == PACKAGE, "Play ID")
    require(manifest.get(ANDROID + "versionName") == version, "Play version")
    require(manifest.find("uses-sdk").get(ANDROID + "targetSdkVersion") == "36", "Play API")
    require(
        PERMISSIONS <= {p.get(ANDROID + "name") for p in manifest.findall("uses-permission")},
        "Missing Play permissions",
    )
    info = run("aapt", "dump", "badging", apk)
    for field in (
        f"name='{PACKAGE}.community'",
        f"versionName='{version}'",
        f"versionCode='{manifest.get(ANDROID + 'versionCode')}'",
        "targetSdkVersion:'36'",
    ):
        require(field in info, field)
    require(not any(p in info for p in PERMISSIONS), "Unexpected Community permission")
    for file, play in [(apk, False), (bundle, True)]:
        with zipfile.ZipFile(file) as archive:
            check_zip(archive, play)
        print(file, "OK")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("apk")
    parser.add_argument("bundle")
    parser.add_argument("bundletool")
    args = parser.parse_args()
    verify(args.apk, args.bundle, args.bundletool)
