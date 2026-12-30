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

Review the target, protocol and port. A port explicitly selected in F3 takes priority, followed by [`PLATFORMIO_UPLOAD_PORT`](https://docs.platformio.org/en/latest/projectconf/sections/env/options/upload/upload_port.html) and project settings. The console passes the resolved port explicitly. Use a specific local port for serial identification. Wildcards and unresolved port variables block the upload.

**Upload only** checks the active build directory, including workspace and build directory overrides. It records SHA-256 for each local HEX, BIN and ELF file there, including companion images such as `partitions.bin`. Linked images are rejected. It checks HEX records, ELF structure and known AVR limits. The console compares the configuration, command, target and image set again after confirmation and after any identity probe. Automatic cleaning is disabled to preserve the reviewed files.

**Build + upload** delegates compilation and programming to one PlatformIO target. A supported standalone adapter performs an identity check before live uploads with standard settings. Custom uploaders and unsupported protocols own their device checks. The preview indicates delegation. Project hooks and external upload commands can use other inputs or change where they write. Only use trusted projects. Keep the build directory and configuration unchanged until the command finishes.

A signature usually identifies a part type. Many identical boards share the same signature. An ST-Link serial identifies the probe. In particular, seeing an ID alone does not establish the exact board revision or the wiring. Use a known port and a single intended target. Do not disconnect or change the target during programming.

## AVR

Use an exact `board_build.mcu` or a board definition with an MCU. Common programmer names include `usbasp`, `usbtiny`, `atmelice_isp`, `atmelice_updi`, `jtag2updi` and `serialupdi`. See [the adapter](../src/firmware_workbench/adapters/avr.py) for the full list. Set a serial programmer port in F3. Custom upload commands and flags may prevent a direct AVRDUDE connection. AVRDUDE supplies the part signature, memory sizes and fuse masks. A failed signature check stops the operation.

1. Start with **Identify device**. The panel disables EEPROM and fuse operations missing from the part definition. **Verify flash** compares a nonempty Intel HEX or raw binary and reports the byte count. HEX checks cover checksums, extended addresses, overlapping records and device bounds. An AVRDUDE verification warning stops the operation even if the tool exits successfully.
2. **Read EEPROM** displays `0x` offsets and hexadecimal bytes. **Edit EEPROM** takes a decimal or `0x` offset and 1–64 hex bytes. For example, `0010` selects byte ten and `0x10` selects byte sixteen. The operation prepares a complete read-modify-write image.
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

For STM32, [st-flash can erase an entire sector](https://github.com/stlink-org/stlink/blob/v1.9.0/src/stlink-lib/common_flash.c#L1761). The workbench enables **Restore firmware** only for complete erase units within the following recognized combinations. The 4096-byte alignment requirement also applies. Other layouts remain eligible for identification, verification and backup when their prerequisites are met.

| STM32 family | Product ID | Flash capacity | Erase units |
| --- | --- | --- | --- |
| [F103x8 and F103xB](https://www.st.com/en/microcontrollers-microprocessors/stm32f103c8.html) | `0x410` | 64 or 128 KiB | 1 KiB pages |
| [F407xE and F407xG](https://www.st.com/resource/en/reference_manual/rm0090-stm32f4xx-reference-manual-stmicroelectronics.pdf#page=75) | `0x413` | 512 KiB or 1 MiB | Four 16 KiB sectors, one 64 KiB sector, then 128 KiB sectors |

For example, on an F407 a 4 KiB range starting at `0x08000000` covers only part of sector zero. Restore is blocked even though the starting address is aligned. Confirm the exact MCU and capacity independently. The adapter uses the configured MCU and the reported product ID.

## Backups and write review

Choose a new `.fwb` path for a backup. Backups contain the bytes, identity, board, MCU, memory, size and base address with a SHA-256 checksum. The data is readable and may include private firmware and credentials. Protect these files and only restore trusted backups. The checksum detects corruption and does not authenticate the author.

AVR backups use format version 2. The `origin` field identifies `device` or `simulator`. Restore requires a matching origin. F10 marks AVRDUDE simulator operations as simulated. ESP32 and STM32 backups use format version 1.

Review the old and new bytes or image digest before authorizing a change. F8 checks the target configuration before contacting the device. After confirmation it rechecks the target, device identity and current memory, then saves the previous contents under `backups/` beside the profiles. A final target check after the backup cancels the write if the configuration changed. Reopen the device panel to review the new target. AVR Flash restore covers the entire device Flash and can trigger a chip erase. The workbench also backs up available EEPROM before a Flash restore. Contents such as lock bits may change. Restore EEPROM separately if appropriate. The backup cannot guarantee recovery if access is lost.

The standalone adapters run without a shell, never request signature overrides and verify writes. No batch operation or dedicated bootloader programming command is provided. Consult [AVRDUDE options](https://avrdudes.github.io/avrdude/8.3/avrdude_4.html), [pymcuprog](https://github.com/microchip-pic-avr-tools/pymcuprog), [esptool](https://docs.espressif.com/projects/esptool/en/latest/esp32/esptool/basic-commands.html) and [ST-Link](https://github.com/stlink-org/stlink) for tool-specific requirements.
