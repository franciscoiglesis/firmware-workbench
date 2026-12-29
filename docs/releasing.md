# Local release preparation

Keep the version in `pyproject.toml` in Python distribution format. Use `1.0.0rc4` for Git tag `v1.0.0-rc.4`. Build in a clean checkout and use a fresh output directory for each candidate. Keep release files and private configuration out of Git.

## Python and offline packages

Run the [development checks](../README.md#development-and-verification) in a Python 3.11+ virtual environment. With that environment active, run the following commands from the repository root.

```sh
out=dist/v1.0.0-rc.4
python -m build --outdir "$out"
python -m twine check --strict "$out"/*.whl "$out"/*.tar.gz
python tools/bundle.py --dist "$out"
python tools/verify_bundle.py --dist "$out"
(cd "$out" && sha256sum --check --strict SHA256SUMS)
```

For an offline build, supply the runtime wheels with `--wheelhouse /path/to/wheels` when invoking `tools/bundle.py`. Test the wheel and source archive in separate clean environments. Run `firmware-build-flash-monitor --version` and `firmware-build-flash-monitor --self-test` from outside the checkout. Confirm that the wheel includes the stylesheet and Apache license and that the source package includes the tests, build scripts, notices and documentation.

## Portable applications

Use a separate environment on each target architecture. This example uses uv with managed CPython. Install the two requirements files and the candidate wheel in one environment so that the license collector can read distribution metadata.

```sh
uv run --no-project --isolated --managed-python --python 3.13.18 \
  --with-requirements requirements-runtime.txt \
  --with-requirements tools/portable/requirements.txt \
  --with "$out/firmware_build_flash_monitor-1.0.0rc4-py3-none-any.whl" \
  python tools/portable/build.py
python tools/portable/verify.py dist/portable/firmware-build-flash-monitor-1.0.0rc4-linux-x86_64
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

Extract the package in a temporary directory with `bsdtar -xf` and run its `usr/bin/firmware-build-flash-monitor --self-test`. Use `pacman -R firmware-build-flash-monitor` with administrator privileges to remove an installed copy.

## Final checks

Copy only verified executables for the current candidate from `dist/portable/` into the candidate directory. Rebuild the checksum manifest after adding all files.

```sh
(cd "$out" && sha256sum firmware* > SHA256SUMS && sha256sum --check --strict SHA256SUMS)
```

Launch with a new profile file from an empty folder or one with an invalid `platformio.ini`. Confirm that no target is selected and Run is disabled. Relaunch from a valid sample project and check that its folder and default environment are selected. A local script alone must never select a target. Select **Build**, enable **Dry run** and press F5. Expect the selected environment in the preview and a successful exit. Save with F4, quit with Ctrl+Q and reopen the same profile. Test serial capture with a pseudo-terminal. No board is needed.

Save a profile with test ports for one project. Launch from another valid project and check the header, preview and empty port fields. Confirm that F4 asks before replacing the first profile. Cancel and quit. Launch again from the first project to verify that its settings return. Repeat from an empty directory to check the profile fallback. Verify that an explicit target overrides the working directory.

Review the diff, commit the tested source and annotate the candidate locally. Keep the stable version, tag and GitHub publication separate until the candidate has been accepted. For a stable build, update the version, classifier, examples and changelog, then rebuild and repeat the checks. Never relabel candidate binaries as stable.
