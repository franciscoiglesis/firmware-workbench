# Local release preparation

Keep the version in `pyproject.toml` in Python distribution format. The examples below use `1.0.0rc6` from Git tag `v1.0.0-rc.6`. Update the example paths for each new candidate. Build in a clean checkout and use a fresh output directory for each candidate. Keep release files and private configuration out of Git.

During prerelease, test the current commands and data formats. Use profiles and backups created by the build under test. Exclude tests for backward compatibility with prior candidates. Keep checks for damaged data, incorrect targets and simulator backups used on physical devices.

## Python and offline packages

Run the [development checks](../README.md#development-and-verification) in a Python 3.11+ virtual environment. With that environment active, run the following commands from the repository root.

```sh
out=dist/v1.0.0-rc.6
python -m build --outdir "$out"
python -m twine check --strict "$out"/*.whl "$out"/*.tar.gz
python tools/bundle.py --dist "$out"
python tools/verify_bundle.py --dist "$out"
(cd "$out" && sha256sum --check --strict SHA256SUMS)
```

For an offline build, supply the runtime wheels with `--wheelhouse /path/to/wheels` when invoking `tools/bundle.py`. Test the wheel and source archive in separate clean environments. Run `firmware-workbench --version` and `firmware-workbench --self-test` from outside the checkout. Confirm that the wheel includes the stylesheet and Apache license and that the source package includes the tests, build scripts, notices and documentation.

## Portable applications

Use a separate environment on each target architecture. This example uses uv with managed CPython. Install the two requirements files and the candidate wheel in one environment so that the license collector can read distribution metadata.

```sh
uv run --no-project --isolated --managed-python --python 3.13.18 \
  --with-requirements requirements-runtime.txt \
  --with-requirements tools/portable/requirements.txt \
  --with "$out/firmware_workbench-1.0.0rc6-py3-none-any.whl" \
  python tools/portable/build.py
python tools/portable/verify.py dist/portable/firmware-workbench-1.0.0rc6-linux-x86_64
```

Pass the generated file to the verifier on each platform. It runs without Python on PATH from a temporary folder with spaces and Unicode characters. It checks help, version, license notices, noninteractive error handling and the offline self-test.

- Linux builds produce a single ELF for x86-64 or ARM64. Test on a compatible glibc system with zlib and an executable temporary directory.
- Windows x64 builds produce an unsigned EXE. Confirm the file version and run the EXE from PowerShell and Explorer on Windows before a public release.
- macOS builds require the Xcode command-line tools. Build on Apple silicon and Intel separately. The ZIP contains an ad hoc signed app targeting macOS 15+. Verify that Finder opens the program in Terminal.

### Local Arch package

On Arch Linux x86-64 with base-devel and Python, wrap the verified Linux binary with its desktop entry, icon, README and license. The package is for local installation. Standard makepkg build metadata can include local paths and installed package names.

```sh
export PKGDEST="$(realpath "$out")"
(cd tools/arch && BUILDDIR="$(mktemp -d)" makepkg --clean)
pacman -Qip "$out"/*.pkg.tar.zst
pacman -Qlp "$out"/*.pkg.tar.zst
```

Extract the package in a temporary directory with `bsdtar -xf` and run its `usr/bin/firmware-workbench --self-test`. Use `pacman -R firmware-workbench` with administrator privileges to remove an installed copy.

## Final checks

Copy only verified executables for the current candidate from `dist/portable/` into the candidate directory. Rebuild the checksum manifest after adding all files.

```sh
(cd "$out" && sha256sum firmware* > SHA256SUMS && sha256sum --check --strict SHA256SUMS)
```

Launch with a new profile file from an empty folder or one with an invalid `platformio.ini`. Confirm that no target is selected and Run is disabled. Relaunch from a valid sample project and check that its folder and default environment are selected. A local script alone must never select a target. Select **Build**, enable **Dry run** and press F5. Expect the selected environment in the preview and a successful exit. Save with F4, quit with Ctrl+Q and reopen the same profile. Test serial capture with a pseudo-terminal. No board is needed.

Save a profile with test ports for one project. Launch from another valid project and check the header, preview and empty port fields. Confirm that F4 asks before replacing the first profile. Cancel and quit. Launch again from the first project to verify that its settings return. Repeat from an empty directory to check the profile fallback. Verify that an explicit target overrides the working directory.

Review the diff, commit the tested source and annotate the candidate locally. Keep the stable version, tag and GitHub publication separate until the candidate has been accepted. For a stable build, update the version, classifier, examples and changelog, then rebuild and repeat the checks. Never relabel candidate binaries as stable.

## RC6 validation matrix

At tag `v1.0.0-rc.6`, all 197 tests passed on Linux x86-64 with CPython 3.11.18 and 3.14.10. That suite included the 73 cases from the RC5 review and additional boundary cases in `tests/test_review.py` and `tests/test_safeguards.py`. PlatformIO Core 6.2.0 compiled the following environments locally using F5. The F9 reports and F10 events were checked for each build.

| Platform | Board | Protocol | Test |
| --- | --- | --- | --- |
| atmelavr 5.3.0 | uno | usbasp | ATmega328P minimal build |
| atmelavr 5.3.0 | megaatmega2560 | wiring | ATmega2560 minimal build |
| atmelmegaavr 1.10.0 | ATtiny3217 | jtag2updi | ATtiny3217 minimal build with a project upload target |
| ststm32 20.1.0 | bluepill_f103c8 | stlink | STM32F103C8T6 bare-metal build |
| espressif32 6.10.0 | esp32dev | esptool | Arduino build |

Recreate each environment in a disposable project with the platform, board and `upload_protocol` above. Disconnect programmers and boards. The ESP32 example uses `framework = arduino` with empty `setup` and `loop` functions. The other examples use a `main` function with an infinite loop. Provide the C runtime `_exit` hook only for the bare-metal ARM example.

In the ATtiny3217 test environment only, set `targets = upload`. Select **Build**, check that the preview requests `-t buildprog` and abort if it does not. Run the build from the console. A bare `pio run` in this fixture would request an upload. The scheduler regression tests intercept the dispatch, and the local build check allowed only the expected compile command. Compare RAM and Flash in F9 with the toolchain report and check the resulting event in F10.

AVRDUDE 8.3 dryrun covered simulated AVR signatures, Flash verification, backup and restoration, EEPROM editing and fuse guards. Serial tests use Linux pseudo-terminals. ESP32, ST-Link and pymcuprog device interactions use controlled test doubles. These checks do not qualify physical hardware. Test the relevant adapter and exact board independently before a production rollout.

F6 process-group cancellation was exercised on Linux, including a child that held the output stream open after the parent exited. On Windows the console terminates the direct process and bounds the wait for output. Check child processes on native Windows and test macOS on its target architectures before distributing those builds.
