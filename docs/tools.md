# Tool inventory

This inventory distinguishes the bundled Python libraries from the external tools observed on the reference Linux x86-64 workstation. Projects choose their own platforms and tools. The offline archive contains the console and the Python packages in [requirements-runtime.txt](../requirements-runtime.txt). It requires a local Python 3.11+ interpreter.

## Included runtime

| Distribution | Version |
| --- | --- |
| textual | 8.2.8 |
| pyserial | 3.5 |
| rich | 15.0.0 |
| markdown-it-py | 4.4.0 |
| mdit-py-plugins | 0.8.0 |
| linkify-it-py | 2.2.3 |
| mdurl | 0.1.2 |
| platformdirs | 4.16.0 |
| Pygments | 2.21.1 |
| typing_extensions | 4.16.0 |

Dependency metadata and license files are under `packages/*.dist-info/` in the extracted archive. The [pySerial license](licenses/pyserial-3.5.txt) comes from the 3.5 source distribution because the wheel omits it. Portable executables print bundled notices with `--licenses`.

## External firmware tools

Each project selects its own compiler, framework, uploader and other build dependencies. A compatible script can also enforce its own tool versions. The console does not require a particular board, project directory or firmware header.

Use **Packages** in PlatformIO mode or **Status** in script mode to inspect the current setup. Run `pio pkg list -e ENVIRONMENT` in a project to compare installed packages. Tools, platform packages, frameworks, libraries, firmware and board-specific scripts remain external. Prepare these separately before building without network access.

See [device tools](devices.md) for direct adapter requirements and limitations. The monitor uses pySerial for receive capture and explicit transmission.

## Development tools

Firmware Workbench 1.7.1 uses Hatchling for Python packages and PyInstaller 6.22.3 with CPython 3.13.18 for the portable applications. See the [release guide](releasing.md) for the packaging steps and platform checks.

## Android

The [Android build](android.md#development) uses JDK 17, the Gradle wrapper, Android Gradle Plugin, Kotlin, Jetpack Compose, Chaquopy and usb-serial-for-android. Versions are pinned in the Android project. The release APK bundles its own Python runtime, serial drivers and the shared core. PlatformIO, AVRDUDE, Textual and pySerial stay on the desktop.
