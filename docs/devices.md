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

Review the target, protocol and port. **Ctrl+P** opens the full command. When confirming an upload, use **Details** for the reviewed command and full image paths and hashes. Esc returns to confirmation. A port explicitly selected in F3 takes priority, followed by [`PLATFORMIO_UPLOAD_PORT`](https://docs.platformio.org/en/latest/projectconf/sections/env/options/upload/upload_port.html) and project settings. The console passes the resolved port explicitly. Use a specific local port for serial identification. Wildcards and unresolved port variables block the upload.

**Upload only** checks the active build directory, including workspace and build directory overrides. It records SHA-256 for each local HEX, BIN and ELF file there, including companion images such as `partitions.bin`. All images must be regular files. Links are rejected. It checks HEX records, ELF structure and known AVR limits. The console compares the configuration, command, target and image set again after confirmation and after any identity probe. Automatic cleaning is disabled to preserve the reviewed files.

**Build + upload** delegates compilation and programming to one PlatformIO target. A supported standalone adapter performs an identity check before live uploads with standard settings. Custom uploaders and unsupported protocols own their device checks. The preview indicates delegation. Project hooks and external upload commands can use other inputs or change where they write. Only use trusted projects. Keep the build directory and configuration unchanged until the command finishes.

A signature usually identifies a part type. Many identical boards share the same signature. An ST-Link serial identifies the probe. In particular, seeing an ID alone does not establish the exact board revision or the wiring. Use a known port and a single intended target. Do not disconnect or change the target during programming.

## Upload retries

In PlatformIO **Upload only**, choose one repeat mode or leave both off for a single upload. F4 keeps the selection for this session. Both modes start off in a new session. Build + upload, dry runs, external scripts and direct memory operations run once.

| Mode | First upload | After a recoverable failure | After success |
| --- | --- | --- | --- |
| **Retry indefinitely** | Start immediately | Retry after 1 second | Stop |
| **Bulk upload** | Wait the selected interval | Retry after 1 second | Wait the selected interval and upload again |

Enter a positive number of seconds beside **Bulk upload**. The default is `7`. Fractions such as `2.5` are allowed. The countdown at the bottom of the log starts when you confirm and restarts after each successful upload. Each device check begins when the countdown ends. Choose enough time to move the programmer between compatible boards. **A board left connected can be written again.** Bulk upload has its own confirmation preference.

Press **F6** during a pause to stop immediately, even with a dialog open. During a device check or active programming, confirm the interruption to stop the tool. F10 records one event with the attempt count. The bulk result counts successful uploads, even if several went to the same board.

Both modes retry failed programmer checks and PlatformIO uploads by default, even when the tool returns an unfamiliar error or no diagnostic. A new upload waits for the previous PlatformIO process to exit. If a helper keeps the output stream open, the workbench drains it for up to half a second after PlatformIO exits.

Every attempt checks the reviewed target, configuration, firmware and available device identity. A missing reply repeats the identification check before writing. Incompatible or ambiguous targets, failed verification, changed inputs, missing tools, permission errors, known configuration errors and interruptions stop the operation.

Bulk mode accepts a different ESP MAC after checking the chip model. A custom uploader owns its device checks. Use a stable port. Neither mode triggers USB recovery.

## Recover USB

Choose **Recover USB** below **List ports** in the main menu and press F5. From an expanded log, press F2 to return to the menu. Selection alone does not touch the adapter. No project is required. Turn off Dry run first. Recovery is blocked while another command is running, except for reconnecting the active native monitor.

Close other software using the adapter first. **Rescan** updates the list. Each recovery action requires confirmation. Opening a port or resetting USB can reset the board and activate its outputs.

- **Reconnect** during native monitoring closes and reopens the same port at the same baud. The original capture stays open. Incoming data can be lost while disconnected. If reopening fails, inspect the log and start a new session with an unused capture filename. While idle, this action checks that the selected adapter can be opened and released.
- **Reset USB** is available while idle for supported dedicated USB serial adapters on Linux. The application checks the USB interfaces, driver, device nodes and current user's write access to the USB node. It checks identity again before issuing a [device reset](https://docs.kernel.org/driver-api/usb/usb.html) and rescans afterward. A successful reset request does not establish firmware communication.
- Serial access alone may be insufficient for USB reset. The application does not request elevated privileges, modify access rules, reset host controllers or rescan PCI. If the device disappears, has unrelated interfaces, or the controller stops responding, reconnect the cable manually and rescan.

### Manual recovery check

Use a spare supported adapter on a safe bench, with no active programming. As a regular user, record its port and serial number, start capture, send known data from a second device, reconnect and send more data. Expect a reconnection message and both received sequences in the original capture. Stop with F6. With existing USB access, select the same adapter, review its identity, confirm the reset and check the rescan and subsequent serial reception. Without access, expect a disabled reset button and a reason. Automated tests simulate the USB device and never issue a hardware reset.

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
