# Release preparation

Use the version in `pyproject.toml` for Python packages and add a leading `v` to the stable Git tag. The examples use `1.8.1` and `v1.8.1`. Build from a clean checkout and use a fresh output directory for each version. Keep release files and private configuration out of Git.

Test current commands and data formats with profiles and backups created by the build under test. Keep checks for damaged data, incorrect targets and simulator backups used on physical devices.

## Python and offline packages

Run the [development checks](../README.md#development-and-verification) in a Python 3.11+ virtual environment. With that environment active, run the following commands from the repository root.

```sh
out=dist/v1.8.1
python -m build --outdir "$out"
python -m twine check --strict "$out"/*.whl "$out"/*.tar.gz
python tools/bundle.py --dist "$out"
python tools/verify_bundle.py --dist "$out"
(cd "$out" && sha256sum --check --strict SHA256SUMS)
```

For an offline build, supply the runtime wheels with `--wheelhouse /path/to/wheels` when invoking `tools/bundle.py`. Test the wheel and source archive in separate clean environments. Run `firmware-workbench --version` and `firmware-workbench --self-test` from outside the checkout. Confirm that the wheel includes the stylesheet and Apache license and that the source package includes the tests, build scripts, notices and documentation.

## Portable applications

Use a separate environment on each target architecture. This example uses uv with managed CPython. Install the two requirements files and the application wheel in one environment so that the license collector can read distribution metadata.

```sh
uv run --no-project --isolated --managed-python --python 3.13.18 \
  --with-requirements requirements-runtime.txt \
  --with-requirements tools/portable/requirements.txt \
  --with "$out/firmware_workbench-1.8.1-py3-none-any.whl" \
  python tools/portable/build.py
python tools/portable/verify.py dist/portable/firmware-workbench-1.8.1-linux-x86_64
```

Pass the generated file to the verifier on each platform. It runs without Python on PATH from a temporary folder with spaces and Unicode characters. It checks help, version, license notices, noninteractive error handling and the offline self-test.

- Linux builds produce a single ELF for x86-64 or ARM64. Test on a compatible glibc system with zlib and an executable temporary directory.
- Windows x64 builds produce an unsigned EXE. Confirm the file version and record where the checks ran. Native Windows validation includes launching from PowerShell and Explorer and checking F6 cancellation with child processes. Label Wine-only builds as community downloads and note that native testing is pending.
- macOS builds require the Xcode command-line tools. Build on Apple silicon and Intel separately. The ZIP contains an ad hoc signed app targeting macOS 15+. Verify that Finder opens the program in Terminal.

### Local Arch package

On Arch Linux x86-64 with base-devel and Python, wrap the verified Linux binary with its desktop entry, icon, README and license. Keep the raw makepkg output local. Its `.BUILDINFO` can include private paths and installed package names.

```sh
export PKGDEST="$(pwd)/dist/local/$(basename "$out")"
mkdir -p "$PKGDEST"
(cd tools/arch && BUILDDIR="$(mktemp -d)" makepkg --clean)
pacman -Qip "$PKGDEST"/*.pkg.tar.zst
pacman -Qlp "$PKGDEST"/*.pkg.tar.zst
```

Extract the package in a temporary directory with `bsdtar -xf` and run its `usr/bin/firmware-workbench --self-test`. Use `pacman -R firmware-workbench` with administrator privileges to remove an installed copy.

### Community downloads

The public Arch package omits `.BUILDINFO` and its `.MTREE` entry. Compare every installed file, permission and link with the original package and check the public copy with `pacman -Qip`. Include the public Arch package and the unsigned Windows executable in the release checksum manifest. Document the environments used to test them and any native checks still pending.

## Build parameters

Open a disposable project with a guarded default and a local pre-build hook. Change the values with Ctrl+B, save a profile and check the build output. Confirm the original INI is byte-identical. Review a Write INI diff, cancel it and then repeat with confirmation. Check inherited options and confirm the previous image warning after changing a value. See the [parameter guide](parameters.md).

## Final checks

Copy only verified executables for the current version from `dist/portable/` into `$out`. Keep local packages in a separate folder. Rebuild the checksum manifest after adding all files.

```sh
(cd "$out" && sha256sum firmware* > SHA256SUMS && sha256sum --check --strict SHA256SUMS)
```

Launch with a new profile file from an empty folder or one with an invalid `platformio.ini`. Confirm that no target is selected and Run is disabled. Relaunch from a valid sample project and check that its folder and default environment are selected. A local script alone must never select a target. Select **Build**, enable **Dry run** and press Ctrl+P. Check the environment in the preview. Press Esc and F5 and expect a successful exit. Save with F4, quit with Ctrl+Q and reopen the same profile. Test serial capture with a pseudo-terminal. No board is needed.

Save a profile with test ports for one project. Launch from another valid project and check the header, preview and empty port fields. Confirm that F4 asks before replacing the first profile. Cancel and quit. Launch again from the first project to verify that its settings return. Repeat from an empty directory to check the profile fallback. Verify that an explicit target overrides the working directory.

Check the menu, log and dialogs in a full-color terminal and with `NO_COLOR=1`. During a virtual serial session, resize from 109×30 to 110×30 and back to 80×24. Verify that Follow output, Clear and Send are readable, F7 restores the latest text, and disabling Follow output holds the reading position. Confirm that Recover USB opens only from the left menu.

Review the diff and commit the tested source. Use an annotated tag. For a stable release, update the version, classifier, examples and changelog before building. Repeat the checks and rebuild every asset from the stable source. Push the branch and the stable tag, then upload the verified packages and checksum manifest to a draft GitHub release. Compare the uploaded files with the manifest before publishing. Check the public downloads after publication.

## Platform validation matrix

Run the Linux suite on x86-64 with CPython 3.11 and 3.14. Use PlatformIO Core 6.2.0 to compile the following environments locally using F5. Check the F9 reports and F10 events for each build.

| Platform | Board | Protocol | Test |
| --- | --- | --- | --- |
| atmelavr 5.3.0 | uno | usbasp | ATmega328P minimal build |
| atmelavr 5.3.0 | megaatmega2560 | wiring | ATmega2560 minimal build |
| atmelmegaavr 1.10.0 | ATtiny3217 | jtag2updi | ATtiny3217 minimal build with a project upload target |
| ststm32 20.1.0 | bluepill_f103c8 | stlink | STM32F103C8T6 bare-metal build |
| espressif32 6.10.0 | esp32dev | esptool | Arduino build |

Recreate each environment in a disposable project with the platform, board and `upload_protocol` above. Disconnect programmers and boards. The ESP32 example uses `framework = arduino` with empty `setup` and `loop` functions. The other examples use a `main` function with an infinite loop. Provide the C runtime `_exit` hook only for the bare-metal ARM example.

In the ATtiny3217 test environment only, set `targets = upload`. Select **Build**, press Ctrl+P and check that the preview requests `-t buildprog` and abort if it does not. Run the build from the console. A bare `pio run` in this fixture would request an upload. The scheduler regression tests intercept the dispatch, and the local build check allowed only the expected compile command. Compare RAM and Flash in F9 with the toolchain report and check the resulting event in F10.

AVRDUDE 8.3 dryrun covered simulated AVR signatures, Flash verification, backup and restoration, EEPROM editing and fuse guards. Serial tests use Linux pseudo-terminals. ESP32, ST-Link and pymcuprog device interactions use controlled test doubles. These checks do not qualify physical hardware. Test the relevant adapter and exact board independently before a production rollout.

F6 process-group cancellation was exercised on Linux, including a child that held the output stream open after the parent exited. On Windows the console terminates the direct process and bounds the wait for output. Native Windows behavior still needs confirmation. Test macOS on its target architectures before distributing those builds.

## Android release

Use the [Android build instructions](android.md#development). Gradle reads the desktop version from `pyproject.toml`. Run the debug unit, lint and connected checks. On an Android phone with USB host, verify the following on spare hardware before distributing an APK:

1. Compile separate known test images for ATtiny3217 and ATtiny1616. Export from F9. Compare each digest and recorded parameters with the phone. Open a plain HEX and select the MCU manually. Reject a corrupted image and a wrong target before writing.
2. Connect an ATmega328 running jtag2updi through CH340. Check USB denial, grant and unplug handling. Confirm identification, a single reviewed write and an independent verification on each part. Compare flash with an independent desktop read, including unchanged partial pages. A different image must fail verification. Do not disturb active writes.
3. Exercise a separate UART and an independent port on a supported multichannel adapter. Exchange text and hex, export a raw capture and compare incoming bytes. Verify that outgoing bytes and raw payloads are absent from history. Test stop and reconnect.
4. Test a narrow display, soft keyboard, dark theme, Back, rotation, notifications and background return. The selected file, inputs and operation status must survive recreation without dispatching a second job. After process loss, review the interruption before starting again.

Keep developer-controlled keys outside the checkout with encrypted external backups. Each version reserves 1,000 build numbers. Use a new increasing buildNumber from 0 to 999 for every track upload, recording the last used number in release records. With two digits each for minor and patch, 1.8.1 build 1 becomes 10801001. The default build is 0.

Run the [submission checks](../distribution/google-play/README.md) before signing. Supply the Community and upload keystore paths, upload alias and bundletool JAR as environment variables. Configure real Play values only after account verification. Use Android build tools on PATH. Run from the root and enter passwords interactively.

```sh
set -eu
version=$(python -c 'import tomllib; print(tomllib.load(open("pyproject.toml", "rb"))["project"]["version"])')
out="dist/v$version"
mkdir -p "$out"
(cd android && ./gradlew -PbuildNumber="${BUILD_NUMBER:?}" assembleGithubRelease bundlePlayRelease)
apk="$out/firmware-workbench-$version-android-community.apk"
aab="$out/firmware-workbench-$version-android-play.aab"
apksigner sign --ks "$FWBENCH_KEYSTORE" --out "$apk" android/build/outputs/apk/github/release/*-unsigned.apk
apksigner verify --verbose --print-certs "$apk"
jarsigner -keystore "$PLAY_UPLOAD_KEYSTORE" -signedjar "$aab" android/build/outputs/bundle/playRelease/*.aab "$PLAY_UPLOAD_ALIAS"
jarsigner -verify -verbose -certs "$aab"
python tools/verify_android.py "$apk" "$aab" "$BUNDLETOOL"
(cd "$out" && sha256sum firmware* > SHA256SUMS && sha256sum --check --strict SHA256SUMS)
```

Compare certificate fingerprints against the controlled release identities. Repeat the device checks on signed distributions. After explicit release authorization, upload the AAB to Play internal testing. Publish the signed Community APK, source archive, certificate fingerprint, checksums and installation instructions through GitHub Releases only after all gates pass. Keep the AAB out of public downloads and generate a separate public checksum list excluding private outputs. Never publish unsigned or development artifacts.
