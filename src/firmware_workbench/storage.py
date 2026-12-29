"""Serialize small local read-modify-write transactions across workbench processes."""

import os
from contextlib import contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile


@contextmanager
def locked(path: Path):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    # Keep a stable inode even when the data file is atomically replaced.
    with path.with_name(f".{path.name}.lock").open("a+b") as guard:
        if os.name == "nt":
            import msvcrt

            guard.seek(0)
            msvcrt.locking(guard.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def replace_text(path: Path, text: str):
    with NamedTemporaryFile(dir=path.parent, delete=False, mode="w", encoding="utf-8") as file:
        tmp = Path(file.name)
        try:
            file.write(text)
            file.close()
            tmp.replace(path)
        finally:
            tmp.unlink(missing_ok=True)
