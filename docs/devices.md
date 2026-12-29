# Device tools

F8 is available with a selected PlatformIO environment. Tools must be on PATH. A missing executable or unsupported operation leaves the action disabled. **Dry run** previews intent without contacting hardware. The separate AVRDUDE programmer named `dryrun` is a software simulator that actually runs AVRDUDE.

| Connection | Required command | Available operations |
| --- | --- | --- |
| AVR via a supported external ISP or UPDI programmer | `avrdude` 8.3 | Signature, independent Flash verification, firmware and EEPROM backups and restores, EEPROM byte changes, fuse inspection and one-byte fuse changes when present |
| AVR via Arduino, Wiring or AVR109 | `avrdude` 8.3 | Identification and independent application verification |
| Serial UPDI with `upload_protocol = pymcuprog` | `pymcuprog` | Read device ID with the UART tool |
| ESP32 with `esptool` | `esptool` 5 | Read MAC and check chip family. Verify, back up and restore an explicit application region |
| STM32 with `stlink` | `st-info` and `st-flash` | Read chip and probe ID. Verify, back up and restore an explicit application region |
| Other protocols | PlatformIO | Project commands and serial monitoring. Direct memory access requires a matching adapter |

## Before an upload

Review the target, protocol and port. The application checks the environment, PlatformIO executable and selected port. Upload only checks the selected build directory for firmware, validates Intel HEX records or ELF structure and records the image hashes for comparison after confirmation. Build + upload delegates compilation and programming to one PlatformIO target. A supported standalone adapter performs an identity check before live uploads with standard settings. Custom uploaders and unsupported protocols own their device checks. The preview indicates delegation. The project can run its own hooks.

A signature usually identifies a part type. Many identical boards share the same signature. An ST-Link serial identifies the probe. In particular, seeing an ID alone does not establish the exact board revision or the wiring. Use a known port and a single intended target. Do not disconnect or change the target during programming.

## AVR

Use an exact `board_build.mcu` or a board definition with an MCU. Common programmer names include `usbasp`, `usbtiny`, `atmelice_isp`, `atmelice_updi`, `jtag2updi` and `serialupdi`. See [the adapter](../src/firmware_workbench/adapters/avr.py) for the full list. Set a serial programmer port in F3. Custom upload commands and flags may prevent a direct AVRDUDE connection. AVRDUDE supplies the part signature, memory sizes and fuse masks. A failed signature check stops the operation.

1. Start with **Identify device**. Use **Verify flash** with an Intel HEX or raw binary for a read-only comparison.
2. **Read EEPROM** displays offsets and hexadecimal bytes. **Edit EEPROM** takes a decimal or `0x` offset and 1–64 hex bytes. The operation prepares a complete read-modify-write image.
3. **Inspect fuses** lists names, values and masks for the actual part definition. **Write one fuse** accepts one of those exact names and one hex byte. The workbench checks names, size and reserved bits. It cannot infer electrical constraints, valid clock sources or every unsafe combination. Check the specific MCU datasheet before changing any fuse. Programming, reset and clock settings can prevent later access.
4. For a local exercise, create an empty folder with the following `platformio.ini` and open F8. The software programmer starts a new simulated device on each invocation. It has no persistent state.

```ini
[env:simulation]
platform = atmelavr
board = uno
board_build.mcu = atmega328p
upload_protocol = dryrun
```

## ESP32 and STM32 regions

Use an explicitly reviewed application range in the selected environment. Set `custom_fwbench_address` to its starting address and `custom_fwbench_length` to its byte count, both as decimal or `0x` numbers. Both must align to 4096 bytes. Check the actual erase-sector boundaries, partition table and application linker map. Exclude protected areas, boot code and unrelated data. The range must also respect the target's physical flash geometry. The adapter does not infer partition boundaries or encryption settings.

ESP32 uses a local serial port. STM32 requires exactly one ST-Link. Set `custom_fwbench_chip_id` to the expected STM32 product ID before memory operations. Use a raw BIN built for that exact address when verifying. Restoring writes the whole selected range and compares a readback. A region that cannot be verified should be left untouched.

## Backups and write review

Choose a new `.fwb` path for a backup. Backups contain the bytes, identity, board, MCU, memory, size and base address with a SHA-256 checksum. The data is readable and may include private firmware and credentials. Protect these files and only restore trusted backups. The checksum detects corruption and does not authenticate the author.

Review the old and new bytes or image digest before authorizing a change. F8 checks the environment, device identity and current memory again and saves previous contents under `backups/` beside the profiles. AVR Flash restore covers the entire device Flash and can trigger a chip erase. The workbench also backs up available EEPROM before a Flash restore. Contents such as lock bits may change. Restore EEPROM separately if appropriate. The backup cannot guarantee recovery if access is lost.

The standalone adapters run without a shell, never request signature overrides and verify writes. No batch operation or dedicated bootloader programming command is provided. Consult [AVRDUDE options](https://avrdudes.github.io/avrdude/8.3/avrdude_4.html), [pymcuprog](https://github.com/microchip-pic-avr-tools/pymcuprog), [esptool](https://docs.espressif.com/projects/esptool/en/latest/esp32/esptool/basic-commands.html) and [ST-Link](https://github.com/stlink-org/stlink) for tool-specific requirements.
