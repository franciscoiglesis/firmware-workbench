#!/bin/sh
# Run the local sources without changing the working directory of UART captures.
set -eu
base=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
python="$base/.venv/bin/python"
if [ ! -x "$python" ]; then
    python=python3
fi
if ! "$python" -c 'import textual, serial' 2>/dev/null; then
    echo "Install the TUI in $base with python3 -m venv .venv and .venv/bin/python -m pip install ." >&2
    exit 1
fi
PYTHONPATH="$base/src${PYTHONPATH:+:$PYTHONPATH}" exec "$python" -m firmware_build_flash_monitor "$@"
