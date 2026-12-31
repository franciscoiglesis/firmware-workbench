# Firmware Workbench

Build firmware, review the active board, work with device memory and exchange serial data in one terminal. The PlatformIO project supplies the toolchain and environments. Device adapters add operations for hardware they can identify.

![Firmware Workbench showing an ATmega328P project with Build + upload selected in Dry run mode](docs/workspace.png)

For **1.8.0**, [start from source](#start-from-source). Use **F9 → Export for mobile** to transfer a HEX image and its recorded build settings. The [Android app](docs/android.md) includes offline USB programming, readback verification and serial monitoring. [Earlier 1.7.1 tests on Android 15](docs/android.md#phone-validation) covered programming and verifying an ATtiny3217 and an ATtiny1616 through jtag2updi, plus two-way UART communication on a separate connection.
The [Android editions](docs/android.md#development) share all firmware features. Community has no Internet permission. The [Play launch](distribution/google-play/README.md) and [website](website/deployment/README.md) are in preparation.

## Install Firmware Workbench 1.3.0

Download a package and [SHA256SUMS](https://github.com/franciscoiglesis/firmware-workbench/releases/download/v1.3.0/SHA256SUMS) from the [1.3.0 release](https://github.com/franciscoiglesis/firmware-workbench/releases/tag/v1.3.0). On Linux, run `sha256sum --check --ignore-missing SHA256SUMS` in the download folder and check that your file reports `OK`. On Windows, compare the output of `Get-FileHash .\firmware-workbench-1.3.0-offline.zip` with the matching entry.

| Download | How to start |
| --- | --- |
| [Linux x86-64 executable](https://github.com/franciscoiglesis/firmware-workbench/releases/download/v1.3.0/firmware-workbench-1.3.0-linux-x86_64) | Run `chmod +x firmware-workbench-1.3.0-linux-x86_64`, then `./firmware-workbench-1.3.0-linux-x86_64`. Python is bundled. |
| [Python wheel](https://github.com/franciscoiglesis/firmware-workbench/releases/download/v1.3.0/firmware_workbench-1.3.0-py3-none-any.whl) | Run `pipx install ./firmware_workbench-1.3.0-py3-none-any.whl`, then `fwbench`. |
| [Offline ZIP](https://github.com/franciscoiglesis/firmware-workbench/releases/download/v1.3.0/firmware-workbench-1.3.0-offline.zip) | Extract the archive, enter the extracted folder and run `python3 start.py` or `py -3 start.py` on Windows. The ZIP includes the Python dependencies. |
| [Source archive](https://github.com/franciscoiglesis/firmware-workbench/releases/download/v1.3.0/firmware_workbench-1.3.0.tar.gz) | Extract the archive and follow the [source installation](#start-from-source) steps. |

### Additional downloads for community testing

Both packages are unsigned. Use the same checksum manifest as the other downloads.

| Download | How to start |
| --- | --- |
| [Windows x64 executable](https://github.com/franciscoiglesis/firmware-workbench/releases/download/v1.3.0/firmware-workbench-1.3.0-windows-x64.exe) | In PowerShell, compare `Get-FileHash .\firmware-workbench-1.3.0-windows-x64.exe` with the manifest. Run `.\firmware-workbench-1.3.0-windows-x64.exe --self-test`, then run it without arguments. Tested under Wine only. Native Windows feedback is welcome. |
| [Arch Linux x86-64 package](https://github.com/franciscoiglesis/firmware-workbench/releases/download/v1.3.0/firmware-workbench-1.3.0-1-x86_64.pkg.tar.zst) | Run `sha256sum --check --ignore-missing SHA256SUMS` and confirm the package reports `OK`. Install with `sudo pacman -U ./firmware-workbench-1.3.0-1-x86_64.pkg.tar.zst`. Run `fwbench --self-test` as a regular user, then `fwbench`. |

Please [report results](https://github.com/franciscoiglesis/firmware-workbench/issues) with the package name, OS version, terminal and steps to reproduce any problem. Remove private paths, credentials and device data from logs.

### Requirements

The wheel, offline ZIP and source archive require Python 3.11 or newer. Use a UTF-8 terminal with at least 80 columns and 24 rows. At 110 columns or more, the menu, form and output appear side by side. During a job in a narrower terminal, the form folds away to leave the log, menu and Stop control visible. PlatformIO, board packages, drivers, device tools, firmware projects and optional scripts remain external. See the [tool requirements](docs/tools.md) and [local Arch Linux packaging steps](docs/releasing.md#local-arch-package).

Use `--version` to identify the running package. Use `--self-test` to exercise the interface, a simulated build and serial monitor help without opening a port. Portable builds also support `--licenses`. To try the workbench with separate settings, add `--config ./trial.json` when launching the console. If you tested a prerelease, create a fresh [device backup](docs/devices.md#backups-and-write-review) before making changes.

## Start from source

Run `./run.sh` in a prepared checkout. For a new checkout install the package in a virtual environment.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -c requirements-runtime.txt .
.venv/bin/fwbench --help
.venv/bin/fwbench --project ~/projects/controller -e debug
```

The installed commands `fwbench` and `firmware-workbench` open the same TUI. Portable binaries and `start.py` accept the same flags. Running the launcher preserves the working directory.

## Choose a project

1. Use `--project` with a folder or `platformio.ini`, optionally adding `-e` for a particular environment. Use `--script` for a compatible external script.
2. Without an explicit path, a valid PlatformIO project in the current directory takes priority.
3. Otherwise the last active profile supplies the target.
4. Without any of these, the console opens empty with Run disabled.

The parser looks for named `[env:name]` sections, including nested `extra_configs`. A single environment or a single valid default is selected automatically. Use **F3** when several choices remain. If the local INI cannot be resolved, the console asks before reopening a saved target. Press Esc to start empty. Selecting a linked `platformio.ini` uses the folder containing the link.

Opening a project does not start a build or probe a device. Only open trusted projects. Build scripts and custom upload commands can execute arbitrary project code.

Check the header before using hardware. The project, environment, MCU, clock, protocol and port appear when available. Board metadata comes from the INI file, common settings, inherited sections and local board manifests. Unknown or computed values can be missing. Complex PlatformIO expressions and scripts may change these at build time.

## Controls

| Key | Action |
| --- | --- |
| F1 | Help |
| F2, Esc | Focus commands or close a dialog |
| ↑ ↓, Tab, Shift+Tab | Select a command and move between its options |
| F3 | Choose project, environment, ports and preferences |
| F4 | Save or update a named profile |
| F5, F6 | Run the selected command or stop the active job |
| F7 | Expand or restore the console |
| F8 | Identify hardware and review memory operations |
| F9 | Browse build files, hashes and memory usage or export a HEX package |
| F10 | Review local activity |
| Ctrl+B | Inspect and edit build parameters for the active PlatformIO environment |
| Ctrl+P | Review the full command, paths and effective parameters |
| Ctrl+K or `/` from the menu | Focus the read-only project console while idle |
| Ctrl+L | Clear the monitor display or idle log |
| Ctrl+T | Send a line, plain text or hex bytes during a serial session |
| Ctrl+Q | Quit after handling active jobs and unsaved edits |

Selecting a command shows a short summary. Press **Ctrl+P** or click **Preview** for the full command. Esc returns to your options. Check the environment in the header. A missing or invalid input disables Run until you correct it.

Start with **Build** and **Dry run** to inspect the command without invoking the toolchain. Turn off Dry run to compile. When the environment defines [default targets](https://docs.platformio.org/en/latest/projectconf/sections/env/options/build/targets.html), **Build** explicitly requests `buildprog` to avoid an inherited upload. **Build + upload** uses the project's upload target. **Upload only** requires an existing image, combines `nobuild` and `upload` and disables automatic cleanup. See [upload checks](docs/devices.md#before-an-upload). The project must support the requested targets. **Size report** may build files. **Clean** deletes build outputs.

Build, Build + upload and Upload only follow new output automatically. The log header shows the original job and updates elapsed time every quarter second. Common upload progress bars show their percentage in the header. Repeated updates replace the current line. Progress depends on what the uploader emits.

PlatformIO **Upload only** has two optional [repeat modes](docs/devices.md#upload-retries). Both retry recoverable failures after one second. **Retry indefinitely** stops at the first success.

**Bulk upload** counts down before the first upload and after each success. Adjust the pause beside the checkbox (default 7 seconds), then press F5. Move the programmer during the countdown or the same board can be written again. Press F6 to stop.

## Project console

Press **Ctrl+K** while idle or click the prompt below the log. If your terminal intercepts Ctrl+K, press **F2** then **/**. The prompt shows `Console` when ready. Enter `help` for the command list. Up and Down recall the last 50 commands in memory. Esc returns to the command menu.

| Command | Result |
| --- | --- |
| `version`, `pwd`, `status`, `ports` | Workbench version, project folder, current settings or serial adapters |
| `envs` | PlatformIO environments with the active one marked by `*` |
| `ls`, `ls src`, `stat "build log.txt"` | Folder entries or file size in bytes |
| `cat platformio.ini`, `head -n 5 src/main.cpp`, `tail log.txt` | File contents or the first or last lines. The default is ten lines. |
| `grep -i board platformio.ini` | Lines containing literal text. Use `-i` to ignore case. |
| `clear` | Clear the display |

Commands run inside the application. The console has no shell, executable lookup, redirection, pipes or elevation commands. Paths are relative to the PlatformIO project or the selected script's directory. Quote names containing spaces. File access excludes parent traversal, links and special files. Reads and searches cover the first 16 KiB of a file, or the last 16 KiB for `tail`. Listings show up to 500 entries. Keep sensitive text off shared screens. Console input and output stay out of F10 history. Continue to use trusted projects for external builds and uploads.

## Build parameters

Press **Ctrl+B** to see the settings detected for your PlatformIO environment. Each row shows the source and default. Change a value, press **Ctrl+Enter** to use it in this session and select **Build** and press **Ctrl+P**. Press **F4** to keep a named profile such as Development, Diagnostics or Production. **Write INI** shows a diff and asks for confirmation before changing the active environment.

In **Upload only**, the middle pane shows the image name, byte size, short SHA-256 and build time. **Built with** lists up to three recorded parameters, with changed settings first. Press **Ctrl+P** to see all recorded values or **Ctrl+B** to edit the next build. Rebuild to apply a change. An image without a matching record shows its modification time and a notice when parameters are unavailable.

**F5** starts the upload log with the reviewed firmware and all recorded parameters. Press **F7** and **Home** to read the first lines again.

The workbench keeps [private build records](docs/parameters.md#private-build-records) outside the project. The [build parameters guide](docs/parameters.md) covers discovery, scope, reset controls and optional `fwbench.toml` definitions.

## Profiles and migration

Profiles are saved under `$XDG_CONFIG_HOME/firmware-workbench/profiles.json`, defaulting to `~/.config/firmware-workbench/profiles.json`. A new installation reads the former `firmware-build-flash-monitor` profile store if the new store does not exist. The first save or explicit load writes to the new location. Malformed profile stores are preserved and block saving until repaired. Use `--config PATH` to isolate preferences. Profiles are plain text.

A matching active profile restores preferences. A different target starts a clean session. Explicit environment selection and changes in F3 can restore a unique profile for that exact project and environment. Choose among ambiguous profiles with **Load**. Switching environments keeps edits in memory. An asterisk marks unsaved changes. Save each environment with unsaved build changes before quitting. F4 in a new session asks for a name and confirms before replacing an existing profile. Relative target paths become absolute when saved.

**Programmer** and **Monitor / UART** settings, including the capture filename and follow mode, apply to all environments in the same PlatformIO project. An empty upload override still inherits each environment's project settings. Build parameters, Dry run and Verbose remain independent. F4 updates the connection fields of all profiles for that project. The active profile supplies the initial connection when it belongs to the project. Otherwise the workbench uses the unique saved configuration or asks you to choose when existing profiles disagree. The picker shows the fields that differ. Opening a project alone leaves saved files unchanged.

On a routine prompt, select **Do not ask again for this project** and confirm to remember just that action across environments. This takes effect immediately, independently of F4. **F3 → Reset confirmations** restores prompts for this project. The preference file appends `.confirmations.json` to the selected configuration filename. Keep it private. A damaged or linked preference file leaves prompts enabled. Upload checks still run. Fuse programming, direct writes, USB recovery, interrupting programming, losing edits, overwriting profiles and editing the INI always require review.

A saved profile with ports and no environment requires you to choose an environment before using it. Concurrent saves preserve changes to other profiles. If another session changed the same profile, reopen it or save your edits under a different name. Hidden `.lock` files beside profiles and history coordinate access across sessions.

## Device tools

Open **F8** and select an operation. Unavailable operations explain the missing tool, configuration or capability. The [device guide](docs/devices.md) covers signatures, verification, backup formats, EEPROM edits, fuse validation, flash regions and limitations.

![AVRDUDE simulator reporting ATtiny3217 fuse bytes and writable masks](docs/device.png)

Read access can reset a target. Confirm the project, wiring and service procedure before connecting. On supported devices an F8 write first reads the previous value and shows the proposed change. Type the displayed MCU and select **Write and verify** to authorize it. A second identity and memory check precedes the backup and write. The ordinary PlatformIO upload and external script paths use their own programming procedures.

## Build outputs and activity

F9 inspects HEX, ELF, BIN and MAP files in the selected environment's build folder. Use the arrows to inspect a file's path, SHA-256 and starting bytes. Reopen F9 to refresh the list after a clean or rebuild. The memory display uses PlatformIO's report when the ELF path and SHA-256 match a successful build. Otherwise allocated ELF sections provide an estimate. Linker layouts, partitions, reserved memory and runtime allocation can affect actual usage.

F10 shows up to 200 local build and device events with timestamps, target paths, environments, results and durations. The default `profiles.json` store uses `history.jsonl` in the same directory. Other filenames get their own journal, for example `--config trial.json` uses `trial.json.history.jsonl`. The console preserves unrecognized files and reports a history error. Raw logs, EEPROM bytes and serial payloads are excluded. Keep this directory private.

## Serial monitor

**List ports**, the port selectors and `ports` omit entries missing a meaningful hardware ID or description. Selectors rescan when opened and prefer a persistent Linux by-id path when available. You can enter a port manually.

Select **Serial monitor** and enter a port and baud rate. The monitor uses 8N1. Set seconds to zero for continuous capture. **Hex display** changes the view while the optional capture file receives the original bytes. Choose an unused filename. A relative path starts in the launch directory. **Quiet** requires a capture file. Ctrl+T sends UTF-8 with LF, UTF-8 without a terminator, or hex pairs such as `01 FF 00`. Sending is explicit. Only received bytes go to the capture file. F6 stops the session.

Toggle **Follow output** during monitoring, including in F7, to hold your reading position or return to the latest data. The log keeps up to 5,000 lines. **Clear** or Ctrl+L clears the display without interrupting capture. **Send** opens the Ctrl+T dialog. Clearing an idle log returns to the project overview.

Select **Recover USB** below **List ports** in the left menu and press F5. The [recovery dialog](docs/devices.md#recover-usb) can reconnect the active native monitor, or reset an eligible adapter while idle.

The native monitor locks connection settings while active. Ctrl+T shows the actual destination. Stop the session before changing ports. A failed port open leaves the capture name available. On POSIX systems, new captures are private to the owner. The monitor restores the previous terminal settings on a normal close or a graceful F6 stop.

## Optional scripts

Use `fwbench --script /path/to/tool.py` or choose **External script** in F3. Scripts must follow the command and flag conventions in the [script adapter](src/firmware_workbench/adapters/script.py). The script controls its own environment, hardware operations, dry runs and receive-only monitor. Portable builds find an external Python interpreter on PATH. PlatformIO and the integrated device adapters work independently of this extension.

## Development and verification

```sh
.venv/bin/python -m pip install -c requirements-runtime.txt -e '.[dev]'
.venv/bin/ruff check src tests tools
.venv/bin/ruff format --check src tests tools
PATH="$PWD/.venv/bin:$PATH" .venv/bin/python -m pytest -q -rs
```

The Linux test suite uses temporary projects and scripts, the built-in monitor with pseudo-terminals and AVRDUDE 8.3's `dryrun` simulator. Put `.venv/bin` on PATH for the PlatformIO Core 6.2.0 scheduler tests. The tests intercept the scheduler before dispatch to a programmer. Other transport tests use controlled tool responses. See [release preparation](docs/releasing.md) and [tools](docs/tools.md).

The Textual interface delegates process creation to `runner.py`, project metadata to `native.py` and `targets.py`, and command planning to the adapters. `devices.py` coordinates read, review, backup and write operations. `artifacts.py` and `history.py` handle local reports.

## License

Unless otherwise stated, this project is licensed under
Apache-2.0 for software and firmware, and CERN-OHL-P-2.0
for hardware designs and associated manufacturing files,
where applicable.

Third-party materials retain their respective licenses.

## Disclaimer

This project and its accompanying materials are provided “as is”, without warranties of any kind, express or implied, including warranties of accuracy, reliability, safety, or fitness for a particular purpose.

You are responsible for assessing whether the project is suitable for your intended use, testing it under the expected conditions, and putting appropriate safeguards in place. Consider the consequences of failure or misuse, especially where people, property, or data could be at risk.

To the fullest extent permitted by applicable law, the authors and contributors disclaim liability for any loss, injury, or damage arising from the use, misuse, modification, distribution, or inability to use this project or anything derived from it. This includes personal injury, property damage, data loss, and financial loss.

This notice does not modify the applicable license terms, override separate written agreements, or limit any rights or obligations that cannot be waived by law.
