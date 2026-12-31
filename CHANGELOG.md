# Changelog

## 1.8.1 — Unreleased

- Use the `.debug` suffix for both Android editions. Release IDs are unchanged.
- Read only the selected profile file. Use `--script` and the `script` driver for external tools. The former `--utool` option and `utool` driver are no longer accepted.
- Show firmware build parameters only from a matching private build record, even when current settings match a history fingerprint.

## 1.8.0 — Unreleased

- Split Android into offline Community and Google Play builds targeting API 36. Add English and Spanish controls, optional Play ad removal, consent controls and an idle Home banner.
- Add distribution checks, a bilingual website and a review-only example package.

## 1.7.1 — 2026-12-30

- Preserve the position of scrolled Android pages when the activity is recreated and keep the header legible after returning from Settings.

## 1.7.0 — 2026-12-30

- Export a reviewed Intel HEX file and matching build details from F9 as a portable `.fwpack`.
- Share firmware validation and serial encoding between the desktop TUI and a standalone Android application.
- Add an offline Android workflow for jtag2updi identification, page programming and readback verification, plus serial monitoring and private capture. Physical hardware validation is pending.

## 1.6.1 — 2026-12-30

- Keep F6 available in dialogs and stop a stalled programmer check after confirmation.
- Keep inherited and unset boolean parameters intact when using or resetting Ctrl+B.
- Match PlatformIO's legacy MCU, clock and script options. Include hooks from the environment in upload review and report out-of-range board frequencies.
- Reject special firmware files before upload. Skip unreadable script manifests and changed links in F9. Show binary previews for uppercase extensions.
- Create serial captures with owner-only permissions on POSIX.

## 1.6.0 — 2026-12-30

- Show a live **Bulk upload** countdown before the first upload and after each success. Adjust the pause beside the checkbox. The default is seven seconds.
- Retry recoverable failures after one second. Press F6 during any countdown to stop before the next device check.

## 1.5.2 — 2026-12-30

- Group the firmware name, size, timestamp, short SHA-256 and recorded parameters in the **Upload only** options pane.
- Start the scrollable upload log with the reviewed firmware and all recorded parameters, once per run.
- Retry unfamiliar programmer and uploader failures by default. Keep the target, firmware, verification, permission and cancellation checks.
- Check both programmer output streams for errors and keep partial AVR memory reads out of diagnostics.

## 1.5.1 — 2026-12-30

- Show recorded build parameters under the **Upload only** controls in the middle pane.
- Retry when the programmer cannot open its port during identification. Explicit permission errors still stop the operation.
- Let the next upload proceed when PlatformIO has exited but a helper still holds the output stream open.

## 1.5.0 — 2026-12-30

- Show the firmware, size, timestamp, short SHA-256 and recorded build parameters in **Upload only**. See all parameters with Ctrl+P.
- Keep private build records outside the project so the values survive profile changes and restarts.
- Start **Bulk upload** with a seven-second pause. **Retry indefinitely** keeps its one-second pause.

## 1.4.0 — 2026-12-30

- Select **Bulk upload** in PlatformIO **Upload only** to repeat after both success and recoverable failure. Set the pause beside the checkbox and stop with F6.
- Retry ordinary upload failures even when PlatformIO gives no reason. **Retry indefinitely** stops on success. Keep the current repeat mode when saving with F4.
- Show checked and unchecked states in monochrome terminals. Show when the console has focus and open it with Ctrl+K or `/` from the command menu.
- Inspect a project with `version`, `envs`, `stat`, `head`, `tail` and literal `grep` searches.

## 1.3.0 — 2026-12-30

- Use **Recover USB** in the main menu, including without a project or during native serial capture.
- Read a one-line action summary and open the full command with Ctrl+P. Review firmware paths and SHA-256 hashes through Details before upload.
- Keep the active log and Stop visible on narrow terminals. Restore follow mode after resizing or toggling F7. Keep upload percentages in view and collapse progress redraws.
- Keep dialog actions in view, preserve the unsaved indicator on long profile names and show differences when choosing shared settings.
- Label previous output with its origin, restore the overview after clearing and avoid rescanning firmware on each port edit.

## 1.2.0 — 2026-12-30

- Open the read-only project console with Ctrl+K. List files, read text, inspect the project and discover serial adapters without starting a shell.
- Share programmer and UART preferences across PlatformIO environments. Choose a connection when inactive legacy profiles disagree. Save the shared values with F4.
- Remember routine confirmations by project and action. Restore them in F3. Device write authorization and upload validation remain mandatory.
- Show incremental upload output and elapsed time, follow build and upload logs, and optionally retry transient connection failures every second in Upload only.
- Filter incomplete port records. Control serial follow mode, clear the display and reconnect during capture. On supported Linux systems, reset a dedicated USB serial adapter with existing user permissions.

## 1.1.0 — 2026-12-29

- Press Ctrl+B in a PlatformIO project to inspect compile-time inputs, their origins and generated fields. Discovery reads local C/C++ defaults, INI settings and Python hook syntax without running the hooks.
- Edit choices, integers, switches and strings. Describe project-specific inputs with an optional `fwbench.toml`. Use values for one session, keep named profiles per environment or review a diff before updating `platformio.ini`.
- Preview effective inputs before running. Apply compiler settings only to builds and keep supported programmer speed overrides separate.
- Warn when a local image was built with different parameters. Save fingerprints in the activity journal without recording raw parameter values.

## 1.0.0 — 2026-12-29

First stable release of Firmware Workbench. Build and upload PlatformIO projects, inspect firmware, review device operations and monitor a serial port from one terminal.

- Resolve project and PlatformIO board directories before choosing a board definition. Stop on an unreadable definition to avoid falling back to a different board.
- Recheck the target before accessing a device and again after backups, immediately before writing.
- Keep the console usable with damaged profile or history data. Skip linked history files and report invalid home directories at the command line.
- Test current commands, profiles and backups independently of earlier candidates. The Linux suite uses the integrated UART monitor and no longer needs an external firmware checkout.

## 1.0.0-rc.6 — 2026-12-29

- Prevent inherited PlatformIO upload targets from running during Build. Use a consistent port for review, identification and upload.
- Resolve nested project settings and active build directories. Preserve and recheck reviewed upload files, including partition images. Warn about custom commands and scripts.
- Check Intel HEX addresses, overlap and capacity. Reject changed images and AVRDUDE verification warnings. Report the number of bytes compared.
- Require complete erase sectors and a recognized STM32 layout for direct restore. Validate configured product IDs and recognize classic ESP32 package names.
- Record AVR device or simulator origin in version 2 backups. Restore requires matching origin. Create fresh AVR backups after upgrading from RC5.
- Check EEPROM and fuse availability and inputs, including dry-run syntax and decimal offsets with leading zeros.
- Ask before reopening a saved target when the local INI is invalid. Keep port settings tied to the selected environment. Protect concurrent saves and isolate custom profile histories.
- Show the active UART when sending, preserve capture names on failed opens and restore POSIX terminal settings. Stop lingering POSIX job groups.
- Handle disappearing artifacts and match memory reports by ELF content. Add regression tests for all 26 findings from the RC5 review.

## 1.0.0-rc.5 — 2026-12-29

- Rename the project to Firmware Workbench. Install `fwbench` or `firmware-workbench`. Read earlier profiles without changing the old store.
- Separate PlatformIO, optional scripts, device adapters, serial I/O, artifacts and history. Restore project and environment preferences without copying ports between targets.
- Show board metadata and check upload inputs, image integrity and device identity where available.
- Add F8 device operations, F9 build files and memory reports, and F10 activity history.
- Review and back up data before direct device writes. Add independent verification, firmware restore, EEPROM changes and part-specific fuse masks.
- Add text and hex transmission with Ctrl+T and a hex view with raw receive capture.


## 1.0.0-rc.4 — 2026-12-29

- Prefer an explicit target, then the current PlatformIO project, then the last profile. Leave the target empty if none applies.
- Restore preferences only for a matching project or script. Start a separate session for a different target and confirm before replacing a saved profile. Save relative target paths as absolute paths.
- Show the active project in the header, including in settings and the expanded console.

## 1.0.0-rc.3 — 2026-12-29

- Open a valid PlatformIO project in the launch directory when no saved profile or explicit target is available.
- Leave the selection empty if the local file is missing or invalid. Never search other checkouts or select a script automatically.

## 1.0.0-rc.2 — 2026-12-29

- Start with an empty target and ports unless a saved profile or explicit command-line option supplies them. Use `--project .` to open the current PlatformIO project.
- Remove automatic project and script discovery, including during imports and recovery from malformed profiles.
- Show build settings from the selected profile or project configuration. Scripts resolve inherited defaults without a board-specific header or environment prefix in the console.
- Keep programmer reset warnings applicable to different boards. Existing profiles remain unchanged.

## 1.0.0-rc.1 — 2026-12-29

First local release candidate for Firmware Build · Flash · Monitor.

- Build, upload and inspect firmware in PlatformIO environments or through a compatible external `utool.py`.
- Save project profiles, preview commands, confirm programming operations and capture serial data.
- Install the Python wheel or extract the offline archive. Portable builds include Python and the serial receiver. External scripts still require their own interpreter.
- Identify the installed version with `--version`. Check portable builds with `--self-test` and review their licenses with `--licenses`.

The Python distribution uses version `1.0.0rc1`. This candidate is for local testing. No stable version has been released.
