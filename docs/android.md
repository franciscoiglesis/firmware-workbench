# Firmware Workbench for Android

The Android app works offline with a USB host connection. Build the firmware on the desktop. Transfer a trusted Intel HEX file or a Workbench package to the phone. The app does not require a server, a system Python installation or a desktop process.

Use a test bench and a spare board. Opening a port and identifying an MCU can reset it and start its outputs. Keep a known recovery programmer and a verified backup available. See [phone validation](#phone-validation) for tested configurations.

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

Use JDK 17, Android SDK platform 36, build tools 35.0.0 and platform tools. Set ANDROID_HOME to the SDK directory. The first build requires network access to resolve dependencies.

```sh
cd android
./gradlew assembleGithubDebug
./gradlew assembleGithubRelease
./gradlew bundlePlayRelease
./gradlew testGithubDebugUnitTest testPlayDebugUnitTest
./gradlew lintGithubDebug lintPlayDebug
./gradlew assemblePlayDebug
adb install -r build/outputs/apk/github/debug/FirmwareWorkbench-github-debug.apk
./gradlew connectedGithubDebugAndroidTest connectedPlayDebugAndroidTest
```

Community uses io.github.franciscoiglesis.fwbench.community and excludes Google monetization SDKs and Internet permission. Play uses io.github.franciscoiglesis.fwbench. Debug builds append .dev.debug. Storage is private to each ID. Export captures before removing an older build and reselect firmware and settings in the new edition. An older independently signed build using the Play ID cannot be updated by a different signing key.

### Play configuration

Store public values in the developer Gradle user home gradle.properties. Defaults use Google sample IDs and disable billing and ads until a purchase verification key is supplied. Use sample IDs for ad testing. Configure a licensed test account and the release ID through internal distribution for purchase tests.

```properties
admobApp=ca-app-pub-3940256099942544~3347511713
admobBanner=ca-app-pub-3940256099942544/6300978111
billingPublicKey=
```

Use the Base64 RSA public licensing key for this app. Never put a private key here. The Play source set handles Google Billing, UMP and Google Mobile Ads Next-Gen under their respective Google terms. See [third-party notices](../android/src/main/assets/licenses/) and [Play preparation](../distribution/google-play/README.md). App sources remain Apache-2.0.

Only verified, completed remove_ads purchases enable Premium. The client acknowledges ownership, caches it privately and queries again on resume and manual restoration. No server stores receipts. Client verification has limited fraud protection. Refund detection and acknowledgement retries depend on Play connectivity. Unresolved and pending states suppress advertising. Neither entitlement nor consent controls any hardware feature.

### Platform boundaries

The portable Python layer owns image parsing, programming policy, page verification and serial encoding. Android supplies the port transport, permissions, private storage and foreground lifetime. Compose owns navigation. Distribution implementations own commercial UI and SDKs. Desktop tooling remains independent.

For a future iOS feasibility study, compare SwiftUI with Kotlin Multiplatform and Compose Multiplatform. [CPython on iOS](https://docs.python.org/3/using/ios.html) supports embedding, subject to framework packaging and extension constraints. Test physical CH340 access and jtag2updi timing first. Review [External Accessory](https://developer.apple.com/documentation/externalaccessory) and [USBDriverKit](https://developer.apple.com/documentation/usbdriverkit) constraints. iPhone compatibility is unverified.

See [release preparation](releasing.md#android-release) for signing and hardware checks.

## Phone validation

The 1.8.0 development builds installed and updated independently on one Android 15 ARM64 phone. The previous debug package remained installed. Both passed the offline parser, serial encoding, navigation and scroll restoration instrumentation tests. Six [Play screenshots](../website/public/screens/) were captured from the Compose root with no USB device attached. Billing was unconfigured. The following physical results belong to 1.7.1 and must be repeated for the new signed builds.

The 1.7.1 debug build was tested on an ARM64 Xiaomi running Android 15. The following checks passed with the phone connected to the PC for debugging.

- Open an Intel HEX file and a Workbench package from Downloads. Cancel the Android file picker and return to the application. Check the displayed digest against the desktop image.
- Import ATtiny3217 and ATtiny1616 packages. Check the target and recorded parameters. Reject a damaged HEX and a package with modified metadata. Keep the previous image available. Disable programming for an unsupported protocol or a missing programmer.
- Scroll to the last build parameter, visit Settings, return, recreate the activity and send it to the background. The same parameter and scroll position remained visible. Rotate the activity and check that the file and target are preserved.
- Check the dark theme, a 320 dp wide layout, Back and the navigation links. With a simulated serial session, open the phone keyboard, send a line to the test queue and check that navigating away and back preserves an unsent message.

### Physical USB checks

The same debug build ran with the phone acting as USB host. The programmer was an ATmega328 running jtag2updi behind a CH340. Each target had its own Workbench package containing a 154-byte test program at addresses `0x0000` through `0x0099`.

| Target | Signature | Pages verified | Flash compared | Last page tail preserved |
| --- | --- | --- | --- | --- |
| ATtiny3217 | `1E 95 22` | 2 × 128 bytes | 32 KiB | 102 bytes |
| ATtiny1616 | `1E 94 21` | 3 × 64 bytes | 16 KiB | 38 bytes |

On both boards, **Verify only** detected the different starting image. Each then passed a single confirmed upload and a separate verification. Full reads on Android and with AVRDUDE 8.3 on the PC matched the expected contents, including all bytes outside the image. Some read attempts required retries. Both uploads succeeded on the first attempt.

Selecting ATtiny1616 with an ATtiny3217 attached produced a signature mismatch. After the test, the two affected ATtiny3217 pages were restored from a verified backup. An independent AVRDUDE comparison matched all 32,768 original bytes.

### Physical serial checks

The phone used a separate CH340 UART connection at 115200 baud, 8N1. After USB access was denied, the app stayed idle and allowed a retry. The monitor received live data from the restored ATtiny3217 firmware. Both text and hexadecimal views matched the private capture. Reception continued in the background and resuming the app kept one session.

For the two-way test, the PC programmed an ATtiny1616 with echo firmware and verified its full flash. The phone sent a line with LF, text without a terminator and five binary bytes, including `00` and `FF`. The board echoed all 15 bytes and added an eight-byte acknowledgement. The private capture and a test export matched all 23 bytes. History recorded the byte count without the payload.

The export test used a private file on the phone. The Android file picker for saving a capture, independent channels on a multichannel adapter and the signed build still need [release checks](releasing.md#android-release).
