import asyncio
import json
from dataclasses import replace

import pytest
from textual.widgets import Button, Input, Select

from firmware_workbench.app import Workbench
from firmware_workbench.commands import Settings
from firmware_workbench.native import NativeProject
from firmware_workbench.profiles import Profiles


@pytest.fixture
def board(tmp_path):
    (tmp_path / "boards").mkdir()
    (tmp_path / "boards/controller.json").write_text(
        json.dumps(
            {
                "build": {"mcu": "atmega328p", "f_cpu": "16000000L"},
                "upload": {"protocol": "usbasp", "maximum_size": 32256, "maximum_ram_size": 2048},
            }
        )
    )
    (tmp_path / "platformio.ini").write_text(
        "[env]\nplatform = atmelavr@5\nboard = controller\n"
        "[env:one]\n[env:two]\nupload_protocol = arduino\nupload_port = COM1\n"
        "[env:host]\nplatform = native\n"
    )
    return Settings(driver="pio", project=str(tmp_path), environment="one")


def test_target_resolves_inheritance_board_and_overrides(board):
    project = NativeProject.read(board.project)
    assert hasattr(project, "target")
    first = project.target("one")
    assert first.board == "controller" and first.architecture == "AVR"
    assert first.mcu == "atmega328p" and first.frequency == "16 MHz"
    assert first.protocol == "usbasp" and first.flash == 32256 and first.ram == 2048
    assert project.target("two").protocol == "arduino"
    assert project.target("two").port == "COM1"


def test_project_connections_and_environment_build_options(board, tmp_path):
    path = tmp_path / "profiles.json"
    lab = replace(board, port="COM7", debug_port="COM8", verbose=True)
    other = replace(board, environment="two", port="COM9")
    Profiles.initial().save(path, "Two", other).save(path, "Lab", lab)
    before = path.read_bytes()
    app = Workbench(path, project=tmp_path, environment="two")
    assert app.initial == replace(other, port="COM7", debug_port="COM8")
    assert Workbench(path, project=tmp_path, environment="host").initial == replace(
        board, environment="host", port="COM7", debug_port="COM8"
    )

    async def scenario():
        app = Workbench(path)
        async with app.run_test(size=(130, 35)) as pilot:
            assert "atmega328p" in app.screen._compositor.render_strips()[0].text
            assert "usbasp" in app.screen._compositor.render_strips()[0].text
            await pilot.press("f3")
            app.query_one("#port", Input).value = "COM11"
            await pilot.pause()
            env = app.query_one("#environment", Select)
            env.value = "two"
            await pilot.pause()
            assert app.form.read() == replace(other, port="COM11", debug_port="COM8")
            env.value = "host"
            await pilot.pause()
            assert app.form.read() == replace(
                board, environment="host", port="COM11", debug_port="COM8"
            )
            await pilot.press("f3", "down", "down", "down", "down", "down")
            assert app.command == "build-upload"
            assert app.query_one("#execute", Button).disabled
            await pilot.press("f5")
            assert not app.job and not app.has_output
            await pilot.press("f3")
            env.value = "one"
            await pilot.pause()
            assert app.form.read() == replace(lab, port="COM11")
            assert app.dirty()

    asyncio.run(scenario())
    assert path.read_bytes() == before


def test_artifact_browser_and_local_history(board, tmp_path):
    import shutil
    import sys

    folder = tmp_path / ".pio/build/one"
    folder.mkdir(parents=True)
    shutil.copyfile(sys.executable, folder / "firmware.elf")
    for name in ["firmware.hex", "other.bin", "firmware.map", "notes.txt"]:
        (folder / name).write_text("abcd")
    (folder / "escape.bin").symlink_to(tmp_path / "platformio.ini")
    path = tmp_path / "profiles.json"
    Profiles.initial().save(path, "Bench", replace(board, dry_run=True))

    async def scenario():
        app = Workbench(path)
        async with app.run_test(size=(120, 36)) as pilot:
            await pilot.press("f9")
            text = "\n".join(line.text for line in app.screen._compositor.render_strips())
            assert "SHA-256" in text and "Flash" in text and "RAM" in text
            assert "other.bin" in text and "firmware.map" in text and "firmware.hex" in text
            assert "escape.bin" not in text and "notes.txt" not in text
            await pilot.press("end")
            assert "other.bin" in str(app.screen.query_one("#file-detail").content)
            await pilot.press("escape", "down", "down", "down", "down", "f5")
            await app.workers.wait_for_complete()
            await pilot.press("f10")
            text = "\n".join(line.text for line in app.screen._compositor.render_strips())
            assert "History" in text and "build" in text and "dry run" in text and "one" in text
        assert "build" in (tmp_path / "history.jsonl").read_text()

    asyncio.run(scenario())


def test_espressif_board_defaults_and_inheritance(tmp_path):
    (tmp_path / "platformio.ini").write_text(
        "[base]\nplatform=espressif32@6.10.0\nboard=dev\nboard_build.mcu=esp32s3\n"
        "[env:usb]\nextends=base\n[env:ota]\nextends=base\nupload_protocol=espota\n"
    )
    project = NativeProject.read(str(tmp_path))
    assert project.target("usb").protocol == "esptool"
    assert project.target("ota").protocol == "espota"


def test_inactive_draft_warns_before_quitting(board, tmp_path):
    path = tmp_path / "profiles.json"
    Profiles.initial().save(path, "Two", replace(board, environment="two")).save(path, "One", board)

    async def scenario():
        app = Workbench(path)
        async with app.run_test() as pilot:
            await pilot.press("f3")
            app.query_one("#port", Input).value = "COM5"
            app.query_one("#verbose").value = True
            await pilot.pause()
            app.query_one("#environment", Select).value = "two"
            await pilot.pause()
            assert app.form.read().port == "COM5" and not app.form.read().verbose
            assert app.dirty()
            await pilot.press("ctrl+q")
            assert "Quit without saving" in app.screen.heading

    asyncio.run(scenario())


def test_prefer_platformio_partition_report_over_elf_estimate(board, tmp_path):
    folder = tmp_path / ".pio/build/one"
    folder.mkdir(parents=True)
    image = folder / "firmware.elf"
    image.write_bytes(b"ELF")
    exe = tmp_path / ".venv/bin/pio"
    exe.parent.mkdir(parents=True)
    exe.write_text(
        "#!/bin/sh\necho 'RAM: [= ] 5% (used 21 bytes from 420 bytes)'\necho 'Flash: [== ] 10% (used 2341 bytes from 23410 bytes)'\n"
    )
    exe.chmod(0o755)
    config = tmp_path / "profiles.json"
    Profiles.initial().save(config, "Test", board)

    async def scenario():
        app = Workbench(config)
        async with app.run_test(size=(135, 34)) as pilot:
            await pilot.press("down", "down", "down", "down", "f5")
            await app.workers.wait_for_complete()
        reopened = Workbench(config)
        async with reopened.run_test(size=(135, 34)) as pilot:
            await pilot.press("f9")
            text = "\n".join(line.text for line in reopened.screen._compositor.render_strips())
            assert "2,341 B / 23,410 B" in text and "21 B / 420 B" in text
            await pilot.press("escape")
            image.write_bytes(b"different file")
            await pilot.press("f9")
            assert "2,341 B" not in "\n".join(
                line.text for line in reopened.screen._compositor.render_strips()
            )

    asyncio.run(scenario())


def test_header_identifies_clock_protocol_and_port(board, tmp_path):
    path = tmp_path / "profile.json"
    Profiles.initial().save(path, "Bench", replace(board, port="usb"))

    async def scenario():
        app = Workbench(path)
        async with app.run_test(size=(125, 30)) as pilot:
            await pilot.pause()
            header = app.screen._compositor.render_strips()[0].text
            assert "16 MHz" in header and "usbasp · usb" in header

    asyncio.run(scenario())


@pytest.mark.parametrize(
    ("setting", "directory"),
    [
        ("boards_dir = ${PROJECT_DIR}/custom", "custom"),
        ("core_dir = .local", ".local/boards"),
        ("platforms_dir = ${PROJECT_DIR}/packages", "packages/atmelavr/boards"),
    ],
)
def test_project_directories_select_the_intended_board(tmp_path, monkeypatch, setting, directory):
    for name in ("CORE", "BOARDS", "PLATFORMS"):
        monkeypatch.delenv(f"PLATFORMIO_{name}_DIR", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    root = tmp_path / "app"
    folder = root / directory
    folder.mkdir(parents=True)
    (root / "platformio.ini").write_text(
        f"[platformio]\n{setting}\n[env:board]\nplatform=atmelavr\nboard=custom-board\n"
    )
    (folder / "custom-board.json").write_text(
        json.dumps({"build": {"mcu": "atmega328p"}, "upload": {"protocol": "usbasp"}})
    )
    target = NativeProject.read(str(root)).target("board")
    assert (target.mcu, target.protocol) == ("atmega328p", "usbasp")


def test_broken_local_board_never_selects_a_global_board(board, tmp_path, monkeypatch):
    monkeypatch.setenv("PLATFORMIO_CORE_DIR", str(tmp_path / "global"))
    global_boards = tmp_path / "global/boards"
    global_boards.mkdir(parents=True)
    (global_boards / "controller.json").write_text('{"build":{"mcu":"attiny85"}}')
    (tmp_path / "boards/controller.json").write_text("{")
    with pytest.raises(ValueError, match="controller.json"):
        NativeProject.read(board.project).target("one")


def test_missing_local_manifest_link_blocks_fallback(board, tmp_path):
    path = tmp_path / "boards/controller.json"
    path.unlink()
    path.symlink_to("missing.json")
    with pytest.raises(ValueError, match="controller.json"):
        NativeProject.read(board.project).target("one")


@pytest.mark.parametrize("name", ["platformio.ini", "boards/controller.json"])
def test_special_project_files_are_rejected_before_open(board, tmp_path, monkeypatch, name):
    import os
    from pathlib import Path

    path = tmp_path / name
    path.unlink()
    os.mkfifo(path)
    original = Path.open

    def guarded_open(file, *args, **kwargs):
        assert file != path, "Opening a FIFO would hang the console"
        return original(file, *args, **kwargs)

    monkeypatch.setattr(Path, "open", guarded_open)
    with pytest.raises(ValueError, match=path.name):
        NativeProject.read(board.project).target("one")


def test_save_shared_connection_and_concurrent_edits(board, tmp_path):
    path = tmp_path / "profiles.json"
    saved = Profiles.initial().save(path, "A", replace(board, verbose=True))
    saved = saved.save(path, "B", replace(board, environment="two"))
    changed = replace(
        saved.current,
        debug_port="COM7",
        baud="9600",
        duration="2",
        quiet=True,
        output="rx.log",
        hex_view=True,
    )
    saved.save(path, "B", changed)
    assert Profiles.read(path).items["A"] == replace(changed, environment="one", verbose=True)
    with pytest.raises(ValueError, match="changed"):
        saved.save(path, "A", replace(board, debug_port="COM8"))


def test_legacy_connection_choice(board, tmp_path):
    from dataclasses import asdict

    path = tmp_path / "profiles.json"
    items = {
        "A": replace(board, port="COM2"),
        "B": replace(board, environment="two", port="COM3"),
        "Other": Settings(),
    }
    path.write_text(
        json.dumps(
            {"version": 1, "active": "Other", "profiles": {k: asdict(v) for k, v in items.items()}}
        )
    )
    initial = path.read_bytes()

    async def scenario():
        app = Workbench(path, project=tmp_path, environment="one")
        async with app.run_test() as pilot:
            assert app.screen.query("#connection-choices")
            await pilot.press("end", "enter")
            assert app.form.read() == replace(board, port="COM3")
            assert path.read_bytes() == initial
            await pilot.press("f3")
            app.query_one("#environment", Select).value = "two"
            await pilot.pause()
            assert app.form.read() == items["B"]
            await pilot.press("f4", "enter")
            assert Profiles.read(path).items["A"].port == "COM3"
            assert not app.dirty()

    asyncio.run(scenario())


def test_shared_edit_does_not_revert_when_an_environment_has_a_draft(board, tmp_path):
    path = tmp_path / "config.json"
    Profiles.initial().save(path, "Two", replace(board, environment="two")).save(path, "One", board)

    async def scenario():
        app = Workbench(path)
        async with app.run_test() as pilot:
            await pilot.press("f3")
            env = app.query_one("#environment", Select)
            app.query_one("#verbose").value = True
            await pilot.pause()
            env.value = "two"
            await pilot.pause()
            app.query_one("#port", Input).value = "COM8"
            await pilot.press("f4", "enter")
            env.value = "one"
            await pilot.pause()
            assert app.form.read() == replace(board, port="COM8", verbose=True)
            env.value = "two"
            await pilot.pause()
            assert app.form.read() == replace(board, port="COM8", environment="two")

    asyncio.run(scenario())


def test_legacy_active_profile_supplies_project_connection(board, tmp_path):
    from dataclasses import asdict

    path = tmp_path / "config.json"
    one = replace(board, port="COM3", debug_port="COM4", baud="9600", follow=False)
    other = replace(board, environment="two", port="COM9", verbose=True)
    path.write_text(
        json.dumps(
            {"version": 1, "active": "One", "profiles": {"One": asdict(one), "Two": asdict(other)}}
        )
    )
    original = path.read_bytes()
    app = Workbench(path, project=tmp_path, environment="two")
    assert app.initial == replace(one, environment="two", verbose=True)
    assert path.read_bytes() == original


def test_concurrent_new_profile_cannot_replace_shared_changes(board, tmp_path):
    path = tmp_path / "config.json"
    base = Profiles.initial().save(path, "base", board)
    another = Profiles.read(path)
    base.save(path, "from_a", replace(board, port="COM1"))
    with pytest.raises(ValueError, match="changed"):
        another.save(path, "from_b", replace(board, port="COM2"))
    assert Profiles.read(path).items["base"].port == "COM1"
