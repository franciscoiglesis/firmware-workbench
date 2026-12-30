# Build parameters

Select a PlatformIO environment with **F3**, then open **Ctrl+B**. The Build, Build + upload, Size report and Upload only forms also include a **Build parameters** button.

## Choose where to keep a change

| Action | Result |
| --- | --- |
| **Use** or **Ctrl+Enter** | Keep edits in this session. Use Ctrl+P to review effective parameters before pressing F5. |
| **Save F4** | Name the current profile. Development, Production and Diagnostics are suggested names. Each saves your own values with the selected project and environment. |
| **Reset** or **Reset all** | Restore the inherited values in the editor. Choose Use or Save to accept the reset. |
| **Write INI** | Review a diff of the main `platformio.ini`. Apply writes it atomically and clears the session overrides. Existing saved profiles remain unchanged until you save them. |
| **Esc** | Close the editor without accepting its changes. |

Only Write INI modifies the project. Remember that an environment extending the one you edit may inherit new values. The editor preserves other sections, comments and line endings. It refuses linked INI files, conflicting included options, changes that would redirect the reviewed target and edits to a file that changed during review. For complex expressions, edit the project directly and reopen the panel.

## What the workbench reads

- The active environment, including inherited settings, `custom_*` options, simple `-DNAME=value` definitions in `build_flags` and matching removals in `build_unflags`.
- Literal defaults in guarded C/C++ definitions under the project source, include and library directories. The scan skips links, hidden directories and build output. It examines up to 600 source files, 512 KB per file and 8 MB in total.
- Local Python `extra_scripts`, including the legacy `extra_script` option and scripts supplied through `PLATFORMIO_EXTRA_SCRIPTS` or `PLATFORMIO_EXTRA_SCRIPT`. Static analysis recognizes common uses of `os.environ.get`, `os.getenv`, `env.GetProjectOption`, literal maps, membership checks and `CPPDEFINES`. A generated value appears as read-only. A directly recognized `UPLOAD_SPEED` environment override belongs to the programmer.
- Optional project metadata in `fwbench.toml`.

Discovery does not execute scripts or evaluate C++ expressions. Conditional compilation, dynamically built names and custom build systems may prevent detection. Review the build output for the actual compiler settings. Open only trusted projects. A real build executes the project's own scripts.

For example, the following source default can be changed using an integer input with an upper bound of 8.

```cpp
#ifndef SENSOR_COUNT
#define SENSOR_COUNT 2
#endif
#if SENSOR_COUNT > 8
#error Too many sensors
#endif
```

## Optional project metadata

Place `fwbench.toml` next to `platformio.ini`. Use a table per input. The names below are examples for a project whose hook reads `DEMO_LOG` and `custom_log_level`.

```toml
[parameters.DEMO_LOG]
label = "Log level"
type = "enum"
choices = ["OFF", "INFO", "DEBUG", "TRACE"]
default = "OFF"
binding = "environment"
option = "custom_log_level"

[parameters.SENSOR_COUNT]
type = "integer"
min = 1
max = 8
default = 2

[parameters.ENABLE_DISPLAY]
type = "boolean"
default = true

[parameters.SITE_NAME]
type = "string"
default = "Lab"
```

| Binding | How a build receives the input |
| --- | --- |
| `define` (default) | A compiler definition in a temporary PlatformIO configuration. Booleans use 1 or 0. String definitions are quoted. Use a simple identifier or number for unquoted enum values. |
| `environment` | A variable passed only to the child process. Supply `option` if the project's script also accepts a corresponding `custom_*` option for Write INI. |
| `option` | A `custom_*` key in the temporary configuration. Set `option` to the exact option name that the project consumes. |

The workbench does not invent a firmware response to an environment variable or custom option. The build must already consume it. A profile or session choice overrides an inherited value. For recognized environment bindings, an existing environment variable takes precedence over an INI value, followed by the fallback in metadata or source. The temporary configuration is removed after the job. Dry run creates no temporary configuration and runs no project scripts.

Profiles are plain text. Keep credentials out of parameters, presets, labels and build flags. The preview shows parameter values. The activity journal stores a fingerprint of the values and image files when a build succeeds.

## Build and upload

**Build**, **Build + upload** and **Size report** can compile code. **Upload only** requests the existing firmware without recompiling it. Programmer speed applies only to upload operations. Monitor baud is independent of firmware UART configuration.

In **Upload only**, the middle pane shows the image name, size, short SHA-256 and local time below the upload controls. **Built with** lists up to three recorded values, prioritizing those that differ from the current settings. **Ctrl+P** and **Details** in the upload confirmation show the full list and image hashes. Ctrl+B edits the next build. Rebuild to apply those changes.

When you run **Upload only**, the first lines of the log show the reviewed image and all recorded build parameters. The summary scrolls with the output and appears once per run, even in bulk mode. Press **F7**, then **Home** to read it again. **End** returns to the latest output. The log holds up to 5,000 lines.

**Built** gives the time of a recorded successful build. **Modified** gives the file timestamp when no build time is available. Older versions recorded only a fingerprint. For those builds, the workbench can show the values if the current effective parameters match that fingerprint. **Build parameters unavailable** means there is no confirmed list. **No build parameters** means the workbench recorded an empty list.

## Private build records

When a successful project command writes a firmware image, the workbench saves its effective compilation parameters and completion time. Failed runs, dry runs, uploads of an existing image and commands that leave the application image untouched preserve the previous record. The workbench matches the project, environment, file paths and SHA-256 hashes, including companion images. It uses the application ELF if there is no application HEX or BIN.

The recorded values include detected defaults and overrides used for that build. Generated values and programmer options are excluded. Project scripts may change compiler inputs independently. A match does not verify the current source tree or the contents of a connected device.

Each configuration has a separate `builds-*.json` file under `$XDG_STATE_HOME/firmware-workbench/`, defaulting to `~/.local/state/firmware-workbench/`. It holds the latest record for up to 200 distinct images. Values are stored in plain text. Keep credentials out of build parameters. On POSIX the directory and file are accessible only to the owner. If storage is unsafe or inside the project, the workbench reports the problem and skips the write. F10 history continues to store only fingerprints for these parameters.
