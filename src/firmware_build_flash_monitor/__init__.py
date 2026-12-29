"""Interactive front end for firmware projects."""

import tomllib
from importlib.metadata import version
from pathlib import Path

# run.sh may point at newer sources than the installed wheel.
_source = Path(__file__).resolve().parent.parent
if _source.name == "src" and (_source.parent / "pyproject.toml").is_file():
    with (_source.parent / "pyproject.toml").open("rb") as _project:
        __version__ = tomllib.load(_project)["project"]["version"]
else:
    __version__ = version("firmware-build-flash-monitor")
