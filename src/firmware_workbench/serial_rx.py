"""Interactive serial monitor with byte-exact receive capture."""

import argparse
import os
import sys
import time
from contextlib import ExitStack
from pathlib import Path
from queue import Empty, Queue
from threading import Thread

import serial


class MonitorPort(serial.Serial):
    """Save POSIX settings on the very descriptor pySerial opens, without a second reset."""

    previous = None

    def _reconfigure_port(self, *args, **kwargs):
        if os.name == "posix" and self.previous is None:
            import termios

            try:
                self.previous = termios.tcgetattr(self.fd)
            except termios.error as error:
                raise serial.SerialException(str(error)) from error
        super()._reconfigure_port(*args, **kwargs)

    def close(self):
        try:
            if os.name == "posix" and self.is_open and self.previous is not None:
                import termios

                try:
                    termios.tcsetattr(self.fd, termios.TCSANOW, self.previous)
                except termios.error as error:
                    print(f"Could not restore UART settings: {error}", file=sys.stderr)
                self.previous = None
        finally:
            super().close()


def open_port(path: str, baud: int) -> MonitorPort:
    port = MonitorPort(baudrate=baud, timeout=0.05, write_timeout=2, exclusive=True)
    port.port = path
    port.dtr = port.rts = False
    port.open()
    return port


def read_input(pending: Queue, framed: bool) -> None:
    try:
        buffer = bytearray()
        while data := os.read(sys.stdin.fileno(), 4096):
            if not framed:
                pending.put(data)
                continue
            buffer.extend(data)
            while len(buffer) >= 2:
                size = int.from_bytes(buffer[:2], "big")
                if size > 4096:
                    return
                if len(buffer) < size + 2:
                    break
                pending.put(bytes(buffer[2 : size + 2]))
                del buffer[: size + 2]
    except OSError:
        return


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--debug-port", required=True)
    parser.add_argument("--baud", required=True, type=int)
    parser.add_argument("--duration", required=True, type=float)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--hex-view", action="store_true")
    parser.add_argument("--quiet", action="store_true")
    parser.add_argument("--framed-input", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    try:
        with ExitStack() as stack:
            if args.output and os.path.lexists(args.output):
                raise FileExistsError("Capture already exists. Choose a new output file.")
            port = open_port(args.debug_port, args.baud)
            stack.callback(port.close)
            output = None
            if args.output:
                output = stack.enter_context(
                    open(args.output, "xb", opener=lambda p, flags: os.open(p, flags, 0o600))
                )
            pending = Queue(16)
            if sys.stdin is not None and not sys.stdin.isatty():
                Thread(target=read_input, args=(pending, args.framed_input), daemon=True).start()
            print(f"Monitoring {port.port} at {args.baud} 8N1 · Ctrl+T to send", file=sys.stderr)
            column = 0
            deadline = time.monotonic() + args.duration
            while not args.duration or time.monotonic() < deadline:
                try:
                    packet = pending.get_nowait()
                    if packet:
                        port.write(packet)
                    else:
                        # The workbench reserves an empty frame for reconnect, never UART bytes.
                        if os.name == "posix" and not os.path.samestat(
                            os.fstat(port.fd), os.stat(port.port)
                        ):
                            raise ValueError("Port changed. Stop and review the selected adapter.")
                        port.close()
                        port.open()
                        print(f"\nReconnected {port.port} at {args.baud}", file=sys.stderr)
                except Empty:
                    pass
                data = port.read(max(1, min(port.in_waiting, 4096)))
                if data and output:
                    output.write(data)
                    output.flush()
                if data and not args.quiet:
                    if args.hex_view:
                        for byte in data:
                            sys.stdout.write(f"{byte:02X}" + ("\n" if column == 15 else " "))
                            column = (column + 1) % 16
                        sys.stdout.flush()
                    else:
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
