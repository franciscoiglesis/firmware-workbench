# Firmware Build · Flash · Monitor

A keyboard-driven terminal application for building firmware, uploading images and capturing serial output. Choose a PlatformIO project and environment, or point the console at a compatible `utool.py` to use its board-specific operations. Each profile keeps its own project, ports, build options and capture settings.

![Command menu, upload form, command preview and console with the previous help output](docs/workspace.png)

## Local release candidate

**v1.0.0-rc.4** is the fourth candidate for 1.0.0. The Python packages and the command report `1.0.0rc4`. See the [changelog](CHANGELOG.md) and [release guide](docs/releasing.md).

Use a UTF-8 terminal with at least 80 columns and 24 rows. A wider terminal shows the command menu, form and output side by side. The examples below start in `dist/v1.0.0-rc.4/`. Verify the files with `sha256sum --check SHA256SUMS` on Linux. In PowerShell, compare `Get-FileHash .\firmware-build-flash-monitor-1.0.0rc4-windows-x64.exe` with its entry in `SHA256SUMS`.

| Package | How to start |
| --- | --- |
| Linux x86-64 portable | Run `./firmware-build-flash-monitor-1.0.0rc4-linux-x86_64`. Use `chmod +x` on the file if needed. |
| Arch Linux or EndeavourOS x86-64 | Install with `sudo pacman -U ./firmware-build-flash-monitor-1.0.0rc4-1-x86_64.pkg.tar.zst`. Open the application menu or run `firmware-build-flash-monitor` as a regular user. |
| Windows x64 portable | Run `.\firmware-build-flash-monitor-1.0.0rc4-windows-x64.exe` in PowerShell. This unsigned candidate was tested with Wine. |
| Python wheel | Run `pipx install ./firmware_build_flash_monitor-1.0.0rc4-py3-none-any.whl` and then `firmware-build-flash-monitor`. |
| Offline ZIP | Extract `firmware-build-flash-monitor-1.0.0rc4-offline.zip`, enter the extracted directory and run `python3 start.py` or `py -3 start.py` on Windows. |
| Source archive | Extract `firmware_build_flash_monitor-1.0.0rc4.tar.gz` and follow the [source installation](#start-from-source) steps. |

The Linux and Windows executables include Python and the serial receiver. The Python packages and offline ZIP need Python 3.11+. The ZIP includes the dependencies and needs no pip installation. Firmware projects, PlatformIO, board packages, drivers and `utool.py` remain external.

Use `--version` to identify the running package. Use `--self-test` to exercise the interface, a simulated build and serial receiver help without opening a port. Portable builds also support `--licenses`. To try the candidate with separate settings, add `--config ./trial.json` when launching the console.

## Start from source

**Prepared source checkout.** With the local virtual environment in place, run the launcher from any directory.

```sh
./run.sh
./run.sh --project ~/projects/controller -e debug
./run.sh --utool ~/projects/controller/utool.py
```

**New installation.** From the repository root, create a virtual environment and install the package. The runtime lock matches the offline archive.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -c requirements-runtime.txt .
.venv/bin/firmware-build-flash-monitor --help
.venv/bin/firmware-build-flash-monitor
```

All launchers accept the same options. `--project` takes a folder or a `platformio.ini` file. `-e` selects an environment for that project. `--utool` selects a script. `--config /path/to/profiles.json` uses a separate profile store. Save with F4 to keep session overrides.

Firmware tools and projects are external. Install the project's build dependencies before a real build or upload. PlatformIO may download missing packages. See the [tool inventory](docs/tools.md) for the tested versions and offline boundaries.

## First run

1. Press **F3** and select the project type. Use only trusted projects and scripts. Build systems can execute project code.
2. For **PlatformIO**, type the project folder or choose **…** and open its `platformio.ini`. Pick an environment. For **utool.py**, enter the path to the original script on the left.
3. Set the ports. The **…** buttons offer local adapters and names from the last successful **List ports** scan. You can also type a path or port manually.
4. Enable **Dry run**. Press **F4**, enter a profile name and press Enter. Use **F3** to return.
5. Select **Build** with the arrow keys and press **F5**. Review the preview and log. Clear **Dry run** when ready to perform the operation. Upload, cleanup and board-specific programmer access require confirmation.

## Startup selection

Check the project name in the header before programming a board. Every launch uses the first applicable option in this order.

1. An explicit `--project` or `--utool`. Use `-e` with `--project` to override the environment.
2. The current working directory if its `platformio.ini` is readable and defines at least one named environment.
3. The last saved or loaded profile.
4. An empty target with Run disabled.

When the active profile points to the same PlatformIO project or the same script, the console restores its preferences. A different target starts a **Session** with fresh options, including empty upload and monitor ports. PlatformIO can still supply its own project defaults. For multiple environments without a saved selection or a default, choose one in F3.

Startup leaves profiles unchanged. The console does not search parent directories or your home directory for projects, auto-select scripts, run build commands or probe devices. Use `--config` with a new filename to test without saved profiles.

## Controls

| Key | Action |
| --- | --- |
| ↑ / ↓ | Select a command without executing it |
| Tab / Shift+Tab | Move between fields and actions |
| Enter / Space | Activate a button, list or checkbox |
| F1 | Open the console guide |
| F2 / Esc | Return to commands or close the current dialog |
| F3 | Edit all settings or return to the workspace |
| F4 | Save changes to the current profile or save a copy |
| F5 | Run the selected command from the workspace |
| F6 | Interrupt the active process |
| F7 | Expand or restore the output console |
| Ctrl+Q | Quit, with a prompt for unsaved edits |

The command preview follows edits. The console retains the last run's output, elapsed time and exit status. Only one process runs at a time. F6 sends an interrupt to the process group on Linux. Interrupting a write can leave partial firmware. The console asks again before stopping a programming operation.

## Profiles

Changes take effect for the next invocation. An asterisk marks unsaved edits. **F4** updates the active profile if you keep its name. Entering a new name saves a copy. In a **Session**, F4 starts with a blank name and asks before replacing an existing profile. **Load** switches profiles and remembers the selection for startup. **Defaults** resets command options while retaining the selected project.

Saving resolves a relative target path against the current directory. Older profiles with relative paths cannot establish a match at startup. Load them from their original directory, verify the target in F3 and save with F4 to record an absolute path.

The default store is `${XDG_CONFIG_HOME:-$HOME/.config}/firmware-build-flash-monitor/profiles.json`. Saves replace the JSON atomically. A malformed file is preserved and saving is blocked until you repair it or choose another file using `--config`. The console does not create a temporary INI or edit the project's configuration. Profiles are plain text. Avoid storing credentials in paths or port strings.

## PlatformIO projects

Choose a folder containing `platformio.ini`. The environment selector reads literal `[env:name]` sections from that file and ordinary `extra_configs` paths or globs. A single default or a sole environment is selected automatically. Otherwise select one explicitly. Complex computed include paths may require a project-specific wrapper.

The backend runs in the selected folder. It prefers `.venv/bin/pio` or `.venv/Scripts/pio.exe`, then searches PATH for `pio` or `platformio`. The active environment appears in the header. Build settings, upload protocol and normal upload speed come from the project.

| Command | Operation |
| --- | --- |
| Packages | `pio pkg list -e ENV` |
| List ports | `pio device list` |
| Size report | `pio run -e ENV -t size`, which may build the image |
| Build | `pio run -e ENV` |
| Build + upload | `pio run -e ENV -t upload` |
| Upload only | `pio run -e ENV -t nobuild -t upload` |
| Serial monitor | Bundled pySerial receiver, raw capture and optional time limit |
| Static checks | `pio check -e ENV` |
| Clean | `pio run -e ENV -t clean` |
| CLI help | General help or help for the selected command |

Leave the upload port empty for project settings or automatic detection. Select a port explicitly when more than one board is attached. The platform must support the requested targets, especially `size` and `nobuild`. The artifact overview looks under the conventional `.pio/build/ENV` directory. The native dry run displays the planned command without starting it.

## Compatible utool.py projects

Choose a trusted script that implements the commands below. Keep it in its original project. The Python installation and offline ZIP invoke that script with the console's Python interpreter. The portable apps use an external `python3` or `python` on PATH. Activate the appropriate Python environment before starting the app if the script needs additional libraries. The script owns the environment, tool version checks, programming and verification. Use the PlatformIO backend for other environments.

| Command | Script action |
| --- | --- |
| Status | `status` reports tools, hashes and build identity without device access |
| List ports | `ports` lists adapters |
| Artifact report | `report` audits the current HEX, ELF and map |
| Build | `build` compiles the firmware |
| Build + upload | `build-upload` uploads only after a successful build |
| Upload HEX | `upload` uses the existing HEX without rebuilding |
| Diagnose | `diagnose` reads fuses and compares flash with the existing HEX |
| Program fuses | `fuses` writes and verifies the project's fuse values |
| UART monitor | `monitor` starts the script's Linux receive-only monitor |
| Host checks | `check` runs the project's tests, sanitizers, formatter and analysis |
| Clean | `clean` removes generated target files |
| CLI help | `help` or `help COMMAND` displays the original documentation |

**Build settings.** Log level accepts Inherit, OFF, INFO, DEBUG or TRACE. Debug baud is the compiled UART speed. Inherit leaves the option to the script. The console can display `custom_log_level` and `custom_debug_baud` from a selected project's `firmware/platformio.ini` or a `platformio.ini` beside the script. The label `script` means the value is unknown to the console. An explicit profile value uses the script's CLI flag. Upload speed controls the programmer link independently. Verbose and dry-run flags are passed only to supported commands.

**Hardware.** The script requires an explicit programmer port. Check the service procedure before connecting. Even read-only programmer access can reset the board and activate connected outputs. To compare the current image with device flash, diagnose before rebuilding. Fuse programming is a separate operation. These hardware-specific actions are available only through the script.

## Monitor and capture

Select the UART port and match the baud of the flashed image. The script uses a dedicated adapter on Linux. PlatformIO mode can reuse the upload port once programming ends. Opening a serial adapter may reset a board. Both receivers use 8N1 and send no application commands.

Set **Seconds** to `0` for continuous capture or enter a positive duration. Use a new **Capture file** for raw bytes. Relative paths start in the directory from which the console was launched. The parent directory must exist. Existing files are never overwritten. **Quiet** requires a file. If you save a capture path in a profile, change it before recording a second session.

The display decodes UTF-8 with replacement, filters control characters and splits very long lines. Use F7 and the arrow keys to inspect the latest 5,000 lines. The optional raw file preserves the original data.

## Development and verification

```sh
.venv/bin/python -m pip install -c requirements-runtime.txt -e '.[dev]'
.venv/bin/ruff check src tests tools
.venv/bin/ruff format --check src tests tools
.venv/bin/python -m pytest -q
```

See [Local release preparation](docs/releasing.md) to build and verify the packages.

Set `UTOOL_TEST_SCRIPT` to the absolute path of a trusted compatible script to enable the optional integration checks. The tests never discover scripts automatically. Tests use simulated commands, dry runs and Linux pseudo-terminals. They do not program devices. To build the offline archive with a prepared wheel directory, pass `--wheelhouse /path/to/wheels` to `tools/bundle.py`. The archive verification launches Python without site packages and runs a headless dry run.

`commands.py` validates settings and creates argument lists. `native.py` and `project.py` read project metadata. `profiles.py` owns persistence. `runner.py` streams subprocess output and handles interruption. `serial_rx.py` provides capture for generic projects. Textual views and styles are in `app.py`, `form.py`, `dialogs.py` and `styles.tcss`.

## License

[Apache-2.0](LICENSE). The [tool inventory](docs/tools.md) describes bundled dependencies and their notices.
