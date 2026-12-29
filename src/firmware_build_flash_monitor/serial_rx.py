"""Receive serial bytes for projects without the utool monitor."""

import argparse
import sys
import time
from contextlib import ExitStack
from pathlib import Path

import serial


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--debug-port", required=True)
    parser.add_argument("--baud", required=True, type=int)
    parser.add_argument("--duration", required=True, type=float)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args()
    try:
        with ExitStack() as stack:
            output = stack.enter_context(args.output.open("xb")) if args.output else None
            port = serial.Serial(baudrate=args.baud, timeout=0.1, exclusive=True)
            port.port = args.debug_port
            port.dtr = port.rts = False
            port.open()
            stack.callback(port.close)
            print(f"Monitoring {port.port} at {args.baud} 8N1 (receive only)", file=sys.stderr)
            deadline = time.monotonic() + args.duration
            while not args.duration or time.monotonic() < deadline:
                data = port.read(max(1, min(port.in_waiting, 4096)))
                if data and output:
                    output.write(data)
                    output.flush()
                if data and not args.quiet:
                    sys.stdout.buffer.write(data)
                    sys.stdout.buffer.flush()
    except KeyboardInterrupt:
        return 130
    except (OSError, ValueError, OverflowError) as error:
        print(f"Serial error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
