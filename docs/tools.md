# Tool inventory

This snapshot records the Linux x86-64 verification environment for version 0.1.0. Projects choose their own platforms and tools. The offline archive contains the console and the Python packages in [requirements-runtime.txt](../requirements-runtime.txt). It requires a local Python 3.11+ interpreter.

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

Dependency metadata and license files are under `packages/*.dist-info/` in the extracted archive.

## External firmware tools

The following versions came from the local project manifests, command output and package list. No device or probe firmware version was queried.

| Tool or package | Observed version |
| --- | --- |
| Python | 3.14.10 |
| PlatformIO Core | 6.2.0 |
| atmelmegaavr | 1.10.0 |
| framework-arduino-megaavr-megatinycore | 2.6.11 |
| toolchain-atmelavr | 3.70300.220127, avr-g++ 7.3.0 |
| tool-avrdude | 1.80100.0, AVRDUDE 8.1 |
| tool-scons | 4.41101.0 |
| Bash | 5.3.20 |
| Host C++ compiler | GCC 16.2.1 |
| CMake | 4.5.2 |
| clang-format and clang-tidy | 23.1.7 |
| ripgrep | 16.0.0 |
| Git | 2.98.0 |

The reference `utool.py` has no package version. Its SHA-256 was `2982a6b0245086a5502be6329f70fd0abd7d4403a6bf991e8bd6b06237e6694a`. The script checks for Core 6.2.0 for real PlatformIO operations. Keep the script beside its original firmware directory. The generic backend runs the selected project's own tools.

Use **Packages** in PlatformIO mode or **Status** in script mode to inspect the current setup. Run `pio pkg list -e ENVIRONMENT` in a project to compare installed packages. Tools, platform packages, frameworks, libraries, firmware and board-specific scripts remain external. Prepare these separately before building without network access.

## Development tools

The verification run used hatchling 1.33.0, pip 26.2.2 for packaging, pytest 9.2.0 and Ruff 0.17.8.
