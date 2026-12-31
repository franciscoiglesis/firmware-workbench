# Firmware Workbench for Android

The Android app works offline with a USB host connection. Build the firmware on the desktop. Transfer a trusted Intel HEX file or a Workbench package to the phone. The app does not require a server, a system Python installation or a desktop process.

**Physical programming and UART validation are pending.** Use a test bench and a spare board. Opening a port and identifying an MCU can reset it and start its outputs. Keep a known recovery programmer and a verified backup available.

## Prepare firmware on the desktop

1. In a PlatformIO project, choose an environment and build the firmware.
2. Open **F9**, highlight the application HEX file and choose **Export for mobile**.
3. Review the image digest, current environment, board, MCU, upload protocol and recorded build values. Check the destination against the project that produced the image. The current project settings can change after compilation. Rebuild if uncertain.
4. Choose a new filename ending in `.fwpack` and select **Save package**. Existing files are preserved. Transfer the package through your preferred private channel.

Parameters and the build time come from the matching private build record. Standalone images can lack a record. Recognized credential fields and path-like parameter values are excluded. Inspect the preview before sharing. Firmware itself can contain credentials.

A version 1 package is UTF-8 JSON with numeric `version`, Base64 `data` (original Intel HEX bytes), lowercase hexadecimal `sha256` of those bytes, `metadata` and `manifest_sha256`. Compute the manifest digest over `json.dumps([sha256, metadata], sort_keys=True, separators=(",", ":")).encode("ascii")` using SHA-256. Metadata contains `project`, `environment`, `board`, `mcu`, `protocol`, `built` (ISO timestamp or empty string) and `parameters` (a string map). The checksums detect corruption of the image and its associated metadata. They cannot establish who created the package. Device backups use the separate `.fwb` format.

## Connect and program

Use Android 7.0 or newer on ARM64, or x86-64 for testing. Select **Choose file → Open file**. Review the byte count, address ranges and SHA-256. The mobile input limit is 4 MiB. Import takes an in-memory snapshot. Reimport to pick up subsequent changes.

- Under **Programmer**, select the specific USB device and port, then grant Android USB access. Port numbers start at 1. A multichannel adapter can provide separate ports. Rescan after reconnecting.
- For a standalone HEX, select the MCU explicitly. A package fixes both MCU and protocol. Unsupported combinations cannot start a write.
- For a comparison without writing, select **Verify only**. To program, use **Home → Review upload → Identify target**. Check the programmer, target and digest. Select **Program and verify** and confirm **Write and verify**. An MCU signature identifies a part type. Identical MCUs may have different board wiring or firmware requirements.
- Keep USB and power connected. The app rechecks the signature, reads each affected page and preserves bytes outside the image. It skips unchanged pages. It erases and writes one changed page at a time, checks it immediately and verifies the affected pages again. An explicit stop waits for the current page. Interruption can leave an incomplete application. Inspect the device before retrying.
- The app never requests a chip erase, unlock, fuse change or EEPROM write. Use application HEX files intended for the selected memory layout. The adapter cannot infer reserved flash or bootloader boundaries.

| Layer | Initial implementation |
| --- | --- |
| Transport | Android USB Host and [usb-serial-for-android](https://github.com/mik3y/usb-serial-for-android), including CH340 and driver-supported multichannel ports |
| Programmer | ATmega328 running [jtag2updi](https://github.com/ElTangas/jtag2updi), serial sign-on at 19200 baud followed by 115200 baud. Configure the bridge to avoid automatic reset on port open. |
| Targets | ATtiny3217 (32 KiB, 128-byte pages) and ATtiny1616 (16 KiB, 64-byte pages) |

The protocol follows [AVR067](https://www.microchip.com/en-us/application-notes/an2587-1) with the bridge's UPDI memory mapping. A direct SerialUPDI cable requires another adapter.

## Serial and activity

Choose **Serial**, select the UART port and baud rate, then **Start monitor**. UART must be wired to the board's serial pins. The jtag2updi link serves a different function. Only one operation runs at a time. Use **Stop** before switching roles. Open **Settings** to change the default baud rate, hex display, follow mode or notification permission.

Send a line with LF, plain UTF-8 or hexadecimal pairs such as `01 FF`. Transmission is explicit. The screen retains the latest 16 KiB. **Clear** affects only the display. Select **Capture received bytes** before starting to save the raw incoming stream privately. After stopping, tap a capture to export it. Monitor available storage during long captures.

Active USB work uses a connected-device foreground service. Returning to a screen or resuming the app never starts another operation. After process loss, check **History** and select the file and connections again. History retains up to 200 activity summaries, excluding serial payloads and flash contents.

## Development

The desktop wheel includes `firmware_workbench` and `fwbench_core`. The Android Gradle project packages only the portable Python sources via [Chaquopy](https://chaquo.com/chaquopy/doc/current/android.html). Kotlin owns USB permissions, the foreground service, private storage and Compose screens. The shared parser and serial encoder have no Android or Textual dependency. Add device geometry in the part catalog. Add protocol adapters separately from the transport. The desktop continues to use its external tools.

Use JDK 17, the Android SDK platform 35, build tools 35.0.0 and platform tools. Set `ANDROID_HOME` to the SDK directory. The first build requires network access to resolve dependencies.

```sh
cd android
./gradlew testDebugUnitTest lintDebug assembleDebug
adb install -r build/outputs/apk/debug/FirmwareWorkbench-debug.apk
./gradlew connectedDebugAndroidTest
```

The debug APK uses a local development signature and a separate application ID. See [release preparation](releasing.md) for signing and hardware checks.

## Phone validation

The 1.7.1 debug build was tested on an ARM64 Xiaomi running Android 15. The following checks passed with the phone connected to the PC for debugging.

- Open an Intel HEX file and a Workbench package from Downloads. Cancel the Android file picker and return to the application. Check the displayed digest against the desktop image.
- Import ATtiny3217 and ATtiny1616 packages. Check the target and recorded parameters. Reject a damaged HEX and a package with modified metadata. Keep the previous image available. Disable programming for an unsupported protocol or a missing programmer.
- Scroll to the last build parameter, visit Settings, return, recreate the activity and send it to the background. The same parameter and scroll position remained visible. Rotate the activity and check that the file and target are preserved.
- Check the dark theme, a 320 dp wide layout, Back and the navigation links. With a simulated serial session, open the phone keyboard, send a line to the test queue and check that navigating away and back preserves an unsent message.

The serial test used an in-memory queue. The [USB bench checks](releasing.md#android-release) still require a programmer, a separate UART connection and test boards.
