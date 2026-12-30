"""Shared UART speeds and explicit serial transmission encoding."""

RATES = ("9600", "19200", "38400", "57600", "115200")
SERIAL_RATES = ("1200", "2400", "4800", *RATES, "230400", "460800", "921600", "1000000", "2000000")


def encode(mode: str, value: str) -> bytes:
    if mode not in ("hex", "line", "text"):
        raise ValueError("Choose a supported encoding.")
    try:
        data = (
            bytes.fromhex(value)
            if mode == "hex"
            else (value + ("\n" if mode == "line" else "")).encode()
        )
        if not 1 <= len(data) <= 4096:
            raise ValueError
    except ValueError as error:
        raise ValueError("Enter 1–4096 bytes. Use pairs of digits in hex mode.") from error
    return data
