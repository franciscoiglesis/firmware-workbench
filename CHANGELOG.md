# Changelog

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
