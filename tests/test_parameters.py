"""Project-defined compilation settings across discovery, builds and the terminal."""

import asyncio
from dataclasses import replace
from pathlib import Path

import pytest

from firmware_workbench.app import Workbench
from firmware_workbench.commands import Settings
from firmware_workbench.native import NativeProject
from firmware_workbench.profiles import Profiles
from firmware_workbench.runner import Job


@pytest.fixture
def lab(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    for key in ("DEMO_LOG", "DEMO_RATE", "PLATFORMIO_BUILD_FLAGS", "PLATFORMIO_BUILD_UNFLAGS"):
        monkeypatch.delenv(key, raising=False)
    Path("platformio.ini").write_text(
        "[platformio]\ndefault_envs = dev\n[env]\nplatform = native\n"
        "extra_scripts = pre:flags.py\ncustom_rate = 9600\n"
        "[env:dev]\ncustom_log = INFO\n[env:prod]\n"
    )
    Path("src").mkdir()
    Path("src/config.hpp").write_text(
        "#ifndef DEMO_LOG\n#define DEMO_LOG 0\n#endif\n"
        "#ifndef DEMO_RATE\n#define DEMO_RATE 115200\n#endif\n"
        "#ifndef BUILD_ID\n#define BUILD_ID 0\n#endif\n"
    )
    Path("flags.py").write_text(
        'from pathlib import Path\nPath("executed").touch()\n'
        'levels = {"OFF": 0, "INFO": 1, "DEBUG": 2, "TRACE": 3}\n'
        'level = os.environ.get("DEMO_LOG", env.GetProjectOption("custom_log", fallback)).upper()\n'
        'rate = int(os.getenv("DEMO_RATE", env.GetProjectOption("custom_rate", "115200")))\n'
        "if rate not in (9600, 57600, 115200): raise ValueError()\n"
        'env.Append(CPPDEFINES=[("DEMO_LOG", levels[level]), ("DEMO_RATE", rate)])\n'
        'env.Append(CPPDEFINES=[("BUILD_ID", f"{digest}UL")])\n'
    )
    return Settings(project=str(tmp_path), environment="dev")


def test_preview_reads_hook_without_executing_it(lab, monkeypatch):
    plan = lab.plan("build")
    assert "DEMO_LOG=INFO" in plan.preview and "DEMO_RATE=9600" in plan.preview
    assert "BUILD_ID=" not in plan.preview
    monkeypatch.setenv("DEMO_LOG", "TRACE")
    assert "DEMO_LOG=TRACE" in lab.plan("build-upload").preview
    assert not Path("executed").exists()
    params = NativeProject.read(".").parameters("dev")
    assert params["DEMO_LOG"].choices == ("OFF", "INFO", "DEBUG", "TRACE")
    assert params["DEMO_LOG"].source == "Environment"
    assert params["DEMO_LOG"].default == "OFF"
    assert params["DEMO_RATE"].choices == ("9600", "57600", "115200")
    assert params["BUILD_ID"].binding == "generated"


def test_source_flags_inheritance_and_generated_values(lab):
    Path("include").mkdir()
    Path("include/features.h").write_text(
        "#ifndef ENABLE_FEATURE\n#define ENABLE_FEATURE 1\n#endif\n"
        "#ifndef SENSOR_COUNT\n#define SENSOR_COUNT 2\n#endif\n"
        "#if SENSOR_COUNT > 8\n#error Too many\n#endif\n"
        '#ifndef SITE_NAME\n#define SITE_NAME "Lab"\n#endif\n'
        "#ifndef FEATURES_H\n#define FEATURES_H\n#endif\n"
    )
    Path("platformio.ini").write_text(
        "[env:base]\nplatform=native\nbuild_flags = -D RATE=5 -DTEST=1 -DREMOVED=10\n"
        "[env:dev]\nextends=env:base\nbuild_unflags = -DREMOVED=10\n"
    )
    preview = lab.plan("build").preview
    assert "RATE=5" in preview and "SENSOR_COUNT=2" in preview
    assert "FEATURES_H" not in preview and "REMOVED" not in preview
    fields = NativeProject.read(".").parameters("dev")
    assert fields["SENSOR_COUNT"].maximum == 8
    assert fields["ENABLE_FEATURE"].kind == "boolean"
    assert fields["SITE_NAME"].value == "Lab"
    assert fields["SITE_NAME"].kind == "string"
    assert fields["RATE"].source == "build_flags"


def test_metadata_types_environment_and_safety(lab):
    Path("fwbench.toml").write_text(
        '[parameters.MODE]\nlabel = "Mode"\ntype = "enum"\nchoices = ["one","two"]\n'
        'default = "one"\nbinding = "environment"\n'
        '[parameters.COUNT]\ntype = "int"\nmin = 1\nmax = 9\ndefault = 2\n'
        '[parameters.ACTIVE]\ntype = "bool"\ndefault = true\n'
        '[parameters.TITLE]\ntype = "string"\ndefault = "sample"\n'
    )
    assert "MODE=one" in lab.plan("build").preview
    fields = NativeProject.read(".").parameters("dev")
    assert fields["MODE"].label == "Mode"
    assert fields["COUNT"].minimum == 1 and fields["COUNT"].maximum == 9
    assert fields["ACTIVE"].kind == "boolean" and fields["TITLE"].kind == "string"
    for data in (
        '[parameters.PATH]\nbinding="environment"',
        '[parameters.BUILD_ID]\ntype="int"',
        '[parameters.BAD]\ntype="enum"\nchoices=[]',
        '[parameters.BAD]\ntype="unknown"',
    ):
        Path("fwbench.toml").write_text(data)
        with pytest.raises(ValueError):
            lab.plan("build")


def test_unknown_inputs_stay_hidden(lab, monkeypatch):
    monkeypatch.setenv("MY_API_TOKEN", "never-print-this")
    Path("flags.py").write_text(
        'x = os.getenv("MY_API_TOKEN", "private")\n'
        'y = os.environ.get("PATH", "path")\n'
        'z = os.getenv("CALIBRATION")\n'
        'env.Append(CPPDEFINES=[("GENERATED", make_version())])\n'
    )
    Path("src/secret.h").write_text('#ifndef PASSWORD\n#define PASSWORD "private"\n#endif')
    Path("external.h").write_text("#ifndef ESCAPE\n#define ESCAPE 1\n#endif")
    Path("src/link.h").symlink_to(Path.cwd() / "external.h")
    preview = lab.plan("build").preview
    assert "DEMO_LOG=0" in preview
    for text in ("never-print-this", "private", "PATH", "ESCAPE", "CALIBRATION", "GENERATED="):
        assert text not in preview
    assert not Path("executed").exists()


def test_real_subprocess_receives_profile_values_only_for_builds(lab, monkeypatch, tmp_path):
    monkeypatch.setenv("DEMO_LOG", "TRACE")
    monkeypatch.setenv("PATH", str(tmp_path) + ":/usr/bin")
    Path("pio").write_text('#!/bin/sh\nprintf \'%s %s\' "$DEMO_LOG" "$DEMO_RATE"\n')
    Path("pio").chmod(0o755)
    original = Path("platformio.ini").read_bytes()
    edited = replace(lab, parameters={"DEMO_LOG": "DEBUG", "DEMO_RATE": "57600"})
    plan = edited.plan("build")
    assert "DEMO_LOG=DEBUG" in plan.preview
    output = []
    assert asyncio.run(Job(plan).execute(output.append)) == 0
    assert "DEBUG 57600" in "".join(output)
    assert "DEMO_LOG=TRACE" in lab.plan("build").preview
    assert (
        edited.plan("build-upload").parameters
        == plan.parameters
        == edited.plan("report").parameters
    )
    for command in ("upload", "clean", "ports", "monitor", "help"):
        other = replace(edited, debug_port="PORT").plan(command)
        assert not other.updates and not other.project_config and not other.parameters
    assert Path("platformio.ini").read_bytes() == original
    path = Path("profiles.json")
    Profiles.initial().save(path, "Development", edited).save(path, "Production", lab)
    saved = Profiles.read(path)
    assert saved.items["Development"].parameters == edited.parameters
    assert not saved.items["Production"].parameters


def test_temporary_defines_and_custom_options_preserve_project(lab, tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path) + ":/usr/bin")
    ini = Path("platformio.ini")
    original = (
        "[env:dev]\nplatform=native\nbuild_flags = -Wall -DFEATURE=4 ; preserve this\n"
        "    -g\ncustom_mode = auto\n[env:prod]\nplatform=native\n"
    )
    ini.write_text(original)
    Path("fwbench.toml").write_text('[parameters.TITLE]\ntype="string"\n')
    Path("pio").write_text(
        '#!/bin/sh\nwhile [ $# -gt 0 ]; do if [ "$1" = --project-conf ]; then '
        'printf \'%s\' "$2" > arg; cat "$2"; exit; fi; shift; done; exit 1\n'
    )
    Path("pio").chmod(0o755)
    edited = replace(
        lab, parameters={"FEATURE": "5", "custom_mode": "manual", "TITLE": "test label"}
    )
    plan = edited.plan("build")
    assert "FEATURE=5" in plan.preview
    assert not Path("arg").exists()
    output = []
    assert asyncio.run(Job(plan).execute(output.append)) == 0
    conf = "".join(output)
    assert "-DFEATURE=5" in conf and "-DFEATURE=4" not in conf and "custom_mode = manual" in conf
    assert "-Wall" in conf and "-g" in conf and "test label" in conf
    assert conf.count("[env:prod]") == 1 and not Path(Path("arg").read_text()).exists()
    assert ini.read_text() == original


def test_dry_run_and_invalid_inputs(lab):
    initial = set(Path().iterdir())
    plan = replace(lab, dry_run=True, parameters={"DEMO_RATE": "57600"}).plan("build")
    output = []
    assert asyncio.run(Job(plan).execute(output.append)) == 0
    assert "DEMO_RATE=57600" in "".join(output)
    assert set(Path().iterdir()) == initial
    for values in (
        {"DEMO_LOG": "LOUD"},
        {"BUILD_ID": "1"},
        {"GONE": "x"},
        {"DEMO_RATE": "-5"},
        {"DEMO_RATE": "123\n456"},
        {"PATH": "/test"},
    ):
        with pytest.raises(ValueError):
            replace(lab, parameters=values).plan("build")


def test_project_edits_are_reviewed_and_checked_for_concurrent_changes(lab):
    ini = Path("platformio.ini")
    raw = ini.read_bytes().replace(b"INFO", b"INFO ; project default").replace(b"\n", b"\r\n")
    ini.write_bytes(raw)
    ini.chmod(0o640)
    values = {"DEMO_LOG": "DEBUG", "DEMO_RATE": "57600"}
    edit = NativeProject.read(".").review_parameters("dev", values)
    assert "custom_log = DEBUG" in edit.diff and "custom_rate = 57600" in edit.diff
    assert ini.read_bytes() == raw
    ini.write_bytes(raw + b"; other change\r\n")
    with pytest.raises(ValueError, match="changed"):
        edit.apply()
    assert ini.read_bytes().endswith(b"; other change\r\n")
    NativeProject.read(".").review_parameters("dev", values).apply()
    assert ini.stat().st_mode & 0o777 == 0o640
    content = ini.read_bytes()
    assert b"DEBUG ; project default\r\n" in content
    assert b"\n" not in content.replace(b"\r\n", b"")
    project = NativeProject.read(".")
    assert project.parameters("dev")["DEMO_RATE"].value == "57600"
    assert project.parameters("prod")["DEMO_RATE"].value == "9600"
    assert project.parameters("prod")["DEMO_LOG"].value == "OFF"


def test_tui_edits_resets_saves_and_isolates_parameters(lab):
    from textual.widgets import Select, Static

    config = Path("profiles.json")
    original = Path("platformio.ini").read_bytes()
    app = Workbench(config)

    async def scenario():
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.press("ctrl+b")
            assert len(app.screen.query("#param-DEMO_LOG")) == 1
            panel = app.screen
            assert not panel.query("#param-BUILD_ID")
            assert "Generated" in str(panel.query_one("#origin-BUILD_ID", Static).content)
            level = panel.query_one("#param-DEMO_LOG", Select)
            assert level.value == "INFO"
            level.value = "DEBUG"
            await pilot.pause()
            panel.query_one("#reset-DEMO_LOG").press()
            await pilot.pause()
            assert level.value == "INFO"
            level.value = "TRACE"
            await pilot.pause()
            await pilot.press("escape")
            assert not app.form.read().parameters
            await pilot.press("ctrl+b")
            app.screen.query_one("#param-DEMO_LOG", Select).value = "DEBUG"
            await pilot.press("ctrl+enter")
            assert app.form.read().parameters == {"DEMO_LOG": "DEBUG"}
            assert app.dirty()
            await pilot.press("f4")
            app.screen.query_one("#name").value = "Development"
            await pilot.press("enter")
            assert Profiles.read(config).current.parameters == {"DEMO_LOG": "DEBUG"}
            await pilot.press("f3")
            app.query_one("#environment", Select).value = "prod"
            await pilot.pause()
            assert not app.form.read().parameters
            app.query_one("#environment", Select).value = "dev"
            await pilot.pause()
            assert app.form.read().parameters == {"DEMO_LOG": "DEBUG"}
            await pilot.press("ctrl+b")
            app.screen.query_one("#reset-parameters").press()
            await pilot.pause()
            app.screen.query_one("#use-parameters").press()
            await pilot.pause()
            assert not app.form.read().parameters
            assert Path("platformio.ini").read_bytes() == original

    asyncio.run(scenario())


def test_tui_validation_and_project_confirmation(lab):
    from textual.widgets import Checkbox, Input, Static

    Path("fwbench.toml").write_text(
        '[parameters.LIMIT]\ntype = "integer"\ndefault = 1\nmin = 0\nmax = 3\n'
        '[parameters.USE_MODE]\ntype = "boolean"\ndefault = true\n'
        '[parameters.SITE]\ntype = "string"\ndefault = "Test"\n'
    )
    original = Path("platformio.ini").read_bytes()
    app = Workbench(Path("profiles.json"))

    async def scenario():
        async with app.run_test(size=(110, 32)) as pilot:
            await pilot.press("ctrl+b")
            assert len(app.screen.query("#param-LIMIT")) == 1
            panel = app.screen
            panel.query_one("#param-LIMIT", Input).value = "7"
            await pilot.press("ctrl+enter")
            assert app.screen is panel and "3" in str(
                panel.query_one("#parameter-error", Static).content
            )
            panel.query_one("#param-LIMIT", Input).value = "3"
            panel.query_one("#param-USE_MODE", Checkbox).value = False
            panel.query_one("#param-SITE", Input).value = "East"
            panel.query_one("#apply-project").press()
            await pilot.pause()
            assert (
                app.screen.heading == "Apply to platformio.ini?"
                and "-DLIMIT=3" in app.screen.detail
            )
            await pilot.press("escape")
            assert app.screen is panel and Path("platformio.ini").read_bytes() == original
            panel.query_one("#apply-project").press()
            await pilot.pause()
            app.screen.query_one("#confirm").press()
            await pilot.pause()
            assert b"-DLIMIT=3" in Path("platformio.ini").read_bytes()
            assert not app.form.read().parameters

    asyncio.run(scenario())


def test_build_parameter_warning_follows_actual_artifact(lab, monkeypatch):
    from textual.widgets import Static

    ini = Path("platformio.ini")
    ini.write_text(
        ini.read_text().replace(
            "platform = native", "platform = atmelavr\nupload_protocol = dryrun"
        )
    )
    monkeypatch.setenv("PATH", lab.project + ":/usr/bin")
    Path("pio").write_text(
        '#!/bin/sh\n[ "$DEMO_LOG" = "TRACE" ] && exit 1\n'
        'mkdir -p .pio/build/dev\nprintf "%s" "$DEMO_LOG" > .pio/build/dev/firmware.hex\n'
    )
    Path("pio").chmod(0o755)
    config = Path("prefs.json")
    app = Workbench(config)

    async def scenario():
        async with app.run_test() as pilot:
            await pilot.press("down", "down", "down", "down", "f5")
            await app.workers.wait_for_complete()
            assert "Exit 0" in str(app.query_one("#exit", Static).content)
            app.form.parameters = {"DEMO_LOG": "TRACE"}
            app.refresh_inputs()
            assert "rebuild" in str(app.query_one("#status", Static).content).lower()
            await pilot.press("f5")
            await app.workers.wait_for_complete()
            assert "Exit 1" in str(app.query_one("#exit", Static).content)
            assert "rebuild" in str(app.query_one("#status", Static).content).lower()
        second = Workbench(config)
        async with second.run_test() as pilot:
            second.form.parameters = {"DEMO_LOG": "TRACE"}
            second.command = "upload"
            second.refresh_inputs()
            assert "rebuild" in str(second.query_one("#status", Static).content).lower()
        assert "TRACE" not in app.history_path.read_text()

    asyncio.run(scenario())


def test_replace_multiline_flag_and_keep_trailing_comment(lab):
    ini = Path("platformio.ini")
    ini.write_text(
        "[env:dev]\nplatform=native\nbuild_flags =\n    -Wall\n    -DCOUNT=2 ; units\n    -DENABLE_A=1\n"
    )
    plan = replace(lab, parameters={"COUNT": "8"}).plan("build")
    assert "-DCOUNT=8 ; units" in plan.project_config
    assert "-DCOUNT=2" not in plan.project_config
    assert plan.project_config.count("COUNT=") == 1
    assert "-DENABLE_A=1" in plan.project_config


def test_included_override_never_claims_a_change(lab):
    ini = Path("platformio.ini")
    raw = ini.read_text().replace("[platformio]", "[platformio]\nextra_configs=local.ini")
    ini.write_text(raw)
    Path("local.ini").write_text("[env:dev]\ncustom_log=OFF\ncustom_mode=active\n")
    with pytest.raises(ValueError, match="override|included"):
        NativeProject.read(".").review_parameters("dev", {"DEMO_LOG": "TRACE"})
    with pytest.raises(ValueError, match="override|included"):
        replace(lab, parameters={"custom_mode": "manual"}).plan("build")
    assert ini.read_text() == raw
    assert "DEMO_LOG=TRACE" in replace(lab, parameters={"DEMO_LOG": "TRACE"}).plan("build").preview


def test_private_interpolations_and_internal_options_never_appear(lab, monkeypatch):
    monkeypatch.setenv("MY_ACCESS_TOKEN", "private-value")
    Path("platformio.ini").write_text(
        "[env:dev]\nplatform=native\ncustom_auth = ${sysenv.MY_ACCESS_TOKEN}\n"
        "custom_fwbench_address = 0\nbuild_flags = -DBEARER=${sysenv.MY_ACCESS_TOKEN}\n"
    )
    assert "private-value" not in lab.plan("build").preview
    fields = NativeProject.read(".").parameters("dev")
    assert (
        "custom_fwbench_address" not in fields
        and "BEARER" not in fields
        and "custom_auth" not in fields
    )


def test_unflags_conflict_and_bounds_are_enforced_on_overrides(lab):
    Path("src/count.h").write_text(
        "#ifndef WIDTH\n#define WIDTH 2\n#endif\n#if WIDTH > 8\n#error too wide\n#endif\n"
    )
    Path("platformio.ini").write_text(
        "[env:dev]\nplatform=native\nbuild_flags = -DWIDTH=4\nbuild_unflags=-DWIDTH=5\n"
    )
    for text in ["9", "5", "2 extra", "3\n--bad"]:
        with pytest.raises(ValueError):
            replace(lab, parameters={"WIDTH": text}).plan("build")
    assert "-DWIDTH=6" in replace(lab, parameters={"WIDTH": "6"}).plan("build").project_config


def test_scalar_and_environment_inputs_are_applied_without_overriding_metadata(lab):
    Path("fwbench.toml").write_text(
        '[parameters.TITLE]\ntype = "string"\ndefault = "Start"\n'
        '[parameters.FEATURE]\ntype="boolean"\ndefault=true\n'
    )
    project = NativeProject.read(".")
    project.review_parameters("dev", {"TITLE": "Next page", "FEATURE": "0"}).apply()
    plan = lab.plan("build")
    assert "TITLE=Next page" in plan.preview and "FEATURE=0" in plan.preview
    assert not plan.project_config


def test_unbound_environment_settings_cannot_inject_flags(lab):
    Path("fwbench.toml").write_text(
        '[parameters.CUSTOM]\nbinding="environment"\noption="custom_value"\n'
    )
    for text in [
        "${sysenv.PATH}",
        "text\nupload_protocol=custom",
        "foo ; extra",
        "!python test.py",
    ]:
        with pytest.raises(ValueError):
            NativeProject.read(".").review_parameters("dev", {"CUSTOM": text})


def test_programmer_speed_is_bound_only_to_upload(lab):
    hook = Path("flags.py")
    hook.write_text(
        'if "BOARD_LINK" in os.environ:\n'
        '    speed = int(os.environ["BOARD_LINK"])\n'
        "    env.Replace(UPLOAD_SPEED=speed)\n" + hook.read_text()
    )
    fields = NativeProject.read(".").parameters("dev")
    assert "BOARD_LINK" in fields
    assert fields["BOARD_LINK"].binding == "programmer"
    edited = replace(lab, parameters={"BOARD_LINK": "57600", "DEMO_LOG": "TRACE"})
    build = edited.plan("build")
    assert "BOARD_LINK" not in build.preview
    upload = edited.plan("upload")
    assert dict(upload.updates) == {"BOARD_LINK": "57600"}
    assert "BOARD_LINK=57600" in upload.preview and "DEMO_LOG" not in upload.preview
    both = edited.plan("build-upload")
    assert dict(both.updates) == {"DEMO_LOG": "TRACE", "BOARD_LINK": "57600"}
    assert both.parameters == build.parameters
    with pytest.raises(ValueError):
        replace(lab, parameters={"BOARD_LINK": "0"}).plan("upload")


def test_profile_save_from_parameters_and_invalidated_options(lab):
    from textual.widgets import Select

    app = Workbench(Path("prefs.json"))

    async def scenario():
        async with app.run_test(size=(90, 30)) as pilot:
            await pilot.press("ctrl+b")
            app.screen.query_one("#param-DEMO_LOG", Select).value = "TRACE"
            await pilot.press("f4")
            assert len(app.screen.query("#preset-diagnostics")) == 1
            app.screen.query_one("#preset-diagnostics").press()
            await pilot.pause()
            await pilot.press("enter")
            await pilot.pause()
            saved = Profiles.read(app.path)
            assert saved.active == "Diagnostics" and saved.current.parameters == {
                "DEMO_LOG": "TRACE"
            }
            await pilot.press("ctrl+b")
            app.screen.query_one("#reset-DEMO_LOG").press()
            await pilot.pause()
            await pilot.press("ctrl+enter")
            assert app.form.read().parameters == {}

    asyncio.run(scenario())


def test_malformed_metadata_is_actionable_and_does_not_run_code(lab):
    for invalid in (
        '[parameters.X]\ntype="bool"\ndefault=1.5',
        '[parameters.X]\nchoices=["\\n", "test"]',
        '[parameters.X]\ntype="integer"\nchoices=["abc"]',
        '[parameters.X]\ntype="string"\noption="custom_fwbench_address"\nbinding="option"',
        '[parameters.X]\ntype="enum"\nchoices=["one", "one"]',
        '[parameters.X]\ntype="enum"\nchoices="bad"',
        "[parameters.X]\nmin=2\nmax=1",
    ):
        Path("fwbench.toml").write_text(invalid)
        with pytest.raises(ValueError, match="fwbench.toml"):
            lab.plan("build")
    assert not Path("executed").exists()


def test_build_confirmation_tracks_overrides_not_only_the_command_line(lab, monkeypatch):
    from firmware_workbench.preflight import Upload

    ini = Path("platformio.ini")
    ini.write_text(
        ini.read_text().replace(
            "platform = native",
            "platform=atmelavr\nboard=uno\nboard_build.mcu=atmega328p\nupload_protocol=dryrun",
        )
    )
    monkeypatch.setenv("DEMO_LOG", "INFO")
    review = Upload.inspect(lab, "build-upload")
    monkeypatch.setenv("DEMO_LOG", "TRACE")
    with pytest.raises(ValueError, match="changed"):
        review.recheck()


def test_env_does_not_replace_declared_input_or_change_protected_execution(lab):
    Path("fwbench.toml").write_text(
        '[parameters.LD_PRELOAD]\nbinding="environment"\ndefault="lib.so"\n'
    )
    with pytest.raises(ValueError):
        lab.plan("build")
    Path("fwbench.toml").write_text('[parameters.MY_MODE]\nbinding="environment"\nlabel="Test"\n')
    assert "MY_MODE" in NativeProject.read(".").parameters("dev")
    assert "MY_MODE=" not in lab.plan("build").preview
    assert "MY_MODE=real" in replace(lab, parameters={"MY_MODE": "real"}).plan("build").preview


def test_temporary_project_parameter_cannot_redirect_reviewed_target(lab):
    Path("platformio.ini").write_text(
        "[env:dev]\nplatform=atmelavr\nboard=uno\ncustom_link=COM1\n"
        "upload_protocol=arduino\nupload_port=${this.custom_link}\n"
    )
    for command in ("build", "build-upload"):
        with pytest.raises(ValueError, match="target|upload"):
            replace(lab, parameters={"custom_link": "COM7"}).plan(command)
    assert "--upload-port=COM1" in lab.plan("upload").args


def test_source_is_preserved_when_adding_definition_to_empty_section(lab):
    Path("platformio.ini").write_bytes(b"[env]\nplatform=native\n[env:dev]")
    project = NativeProject.read(".")
    edit = project.review_parameters("dev", {"DEMO_LOG": "2"})
    assert "[env:dev]\nbuild_flags" in edit.after
    assert edit.after.count("-DDEMO_LOG=2") == 1


def test_build_stamp_survives_a_failed_link(lab):
    from firmware_workbench.artifacts import build_identity

    files = [Path("firmware.hex"), Path("firmware.elf")]
    for f in files:
        f.write_bytes(b"image")
    current = build_identity(files, lab.plan("build").parameters)
    files[-1].unlink()
    assert build_identity(files[:1], lab.plan("build").parameters) == current
    files[0].write_bytes(b"new")
    assert build_identity(files[:1], lab.plan("build").parameters) != current


def test_inherited_booleans_survive_use_and_reset_without_overrides(lab, monkeypatch):
    from textual.widgets import Checkbox

    with Path("platformio.ini").open("a") as ini:
        ini.write("[env:other]\ncustom_enabled = true\ncustom_disabled = False\n")
    Path("fwbench.toml").write_text(
        '[parameters.LAB_FLAG]\ntype="boolean"\nbinding="environment"\ndefault=false\n'
    )
    monkeypatch.setenv("LAB_FLAG", "TRUE")
    path = Path("prefs.json")
    Profiles.initial().save(path, "Profile", replace(lab, environment="other"))
    app = Workbench(path)

    async def scenario():
        async with app.run_test(size=(90, 32)) as pilot:
            await pilot.press("ctrl+b")
            panel = app.screen
            control = panel.query_one("#param-custom_enabled", Checkbox)
            assert control.value and panel.query_one("#param-LAB_FLAG", Checkbox).value
            assert not panel.query_one("#param-custom_disabled", Checkbox).value
            control.toggle()
            await pilot.press("ctrl+enter")
            assert app.form.read().parameters == {"custom_enabled": "0"}
            await pilot.press("ctrl+b")
            panel = app.screen
            panel.query_one("#reset-custom_enabled").press()
            await pilot.pause()
            assert panel.query_one("#param-custom_enabled", Checkbox).value
            await pilot.press("ctrl+enter")
            assert not app.form.read().parameters

    asyncio.run(scenario())


def test_parameter_reset_can_restore_inherited_nonstandard_value(lab, monkeypatch):
    from textual.widgets import Select

    monkeypatch.setenv("DEMO_LOG", "debug")
    edited = replace(lab, parameters={"DEMO_LOG": "TRACE"})
    path = Path("prefs.json")
    Profiles.initial().save(path, "Profile", edited)
    app = Workbench(path)

    async def scenario():
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.press("ctrl+b")
            panel = app.screen
            panel.query_one("#reset-DEMO_LOG").press()
            await pilot.pause()
            assert panel.query_one("#param-DEMO_LOG", Select).value == "debug"
            await pilot.press("ctrl+enter")
            assert not app.form.read().parameters

    asyncio.run(scenario())


def test_boolean_without_a_default_is_not_set_to_zero(lab, monkeypatch):
    Path("fwbench.toml").write_text(
        '[parameters.LAB_FLAG]\ntype="boolean"\nbinding="environment"\n'
    )
    monkeypatch.delenv("LAB_FLAG", raising=False)
    app = Workbench(Path("prefs.json"))

    async def scenario():
        async with app.run_test() as pilot:
            await pilot.press("ctrl+b")
            assert app.screen.value("LAB_FLAG") == ""
            await pilot.press("ctrl+enter")
            assert not app.form.read().parameters

    asyncio.run(scenario())
