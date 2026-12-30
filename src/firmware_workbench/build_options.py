"""Translate reviewed build values into child process settings or scoped INI edits."""

import difflib
import os
import re
import stat
from dataclasses import dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile

from .parameters import check_ini, flag_definitions
from .targets import options as target_options
from .targets import section_options


@dataclass(frozen=True)
class ProjectEdit:
    path: Path
    before: str
    after: str

    @property
    def diff(self):
        return "".join(
            difflib.unified_diff(
                self.before.splitlines(True),
                self.after.splitlines(True),
                "platformio.ini",
                "proposed platformio.ini",
                n=0,
            )
        )

    def apply(self):
        """Replace only the exact file reviewed, without rewriting other project files."""
        path = self.path
        if path.is_symlink() or not path.is_file():
            raise ValueError("Project file changed. Review it again.")
        with NamedTemporaryFile(dir=path.parent, delete=False) as out:
            tmp = Path(out.name)
            try:
                out.write(self.after.encode("utf-8"))
                out.close()
                tmp.chmod(stat.S_IMODE(path.stat().st_mode))
                if (
                    path.is_symlink()
                    or not path.is_file()
                    or path.read_bytes() != self.before.encode("utf-8")
                ):
                    raise ValueError("Project file changed. Review it again.")
                tmp.replace(path)
            finally:
                tmp.unlink(missing_ok=True)


def section_edit(text, environment, options, defines, inherited):
    """Preserve comments, line endings and declarations outside the active environment."""
    lines = text.splitlines(keepends=True)
    newline = "\r\n" if "\r\n" in text else "\n"
    sections = {
        i: m[1] for i, line in enumerate(lines) if (m := re.match(r"^\s*\[([^\]]+)\]", line))
    }
    label = "env:" + environment
    if label not in sections.values():
        raise ValueError(f"Edit [{label}] in its included configuration file.")
    start = next(i for i, v in sections.items() if v == label)
    if not lines[start].endswith("\n"):
        lines[start] += newline
    end = next((i for i in sections if i > start), len(lines))
    body = lines[start + 1 : end]
    keys = {}
    for i, line in enumerate(body):
        match = re.match(
            r"^(\s*([\w][\w.-]*)\s*[=:][ \t]*)(.*?)([ \t]+[;#].*|[ \t]*)(\r?\n)?$", line
        )
        if match:
            keys[match[2].lower()] = (i, match)
    additions = []
    for key, value in options.items():
        check_ini(value)
        if key not in keys:
            additions.append(f"{key} = {value}")
            continue
        i, m = keys[key]
        if i + 1 < len(body) and re.match(r"^[ \t]+[^\s;#]", body[i + 1]):
            raise ValueError(f"Cannot replace multiline option {key}.")
        body[i] = m[1] + value + m[4] + (m[5] or "")
    if defines:
        if "build_flags" in keys:
            first = keys["build_flags"][0]
            last = next((i for i, _ in keys.values() if i > first), len(body))
            block = body[first:last]
        else:
            first = last = 0
            block = ["build_flags =" + newline]
            block.extend("    " + v + newline for v in inherited.splitlines() if v.strip())
        for key, token in defines.items():
            pattern = re.compile(
                r"(?<!\S)(?:'-D"
                + key
                + r'="[^"]*"'
                + r"'|-D[ \t]*"
                + key
                + r"(?:=[\w.+:/-]+)?)(?=\s|$)"
            )
            found = 0
            for i, line in enumerate(block):
                if line.lstrip().startswith(("#", ";")):
                    continue
                head = re.split(r"\s[;#]", line, maxsplit=1)[0]
                updated, n = pattern.subn(token, head)
                block[i] = updated + line[len(head) :]
                found += n
            if not found:
                if any(k == key for k, _ in flag_definitions(inherited)):
                    raise ValueError(f"Cannot safely replace complex build flag {key}.")
                if not block[-1].endswith("\n"):
                    block[-1] += newline
                block.append("    " + token + newline)
        body[first:last] = block
    prefix = "".join(lines[: start + 1] + body)
    if additions:
        if not prefix.endswith("\n"):
            prefix += newline
        prefix += newline.join(additions) + newline
    return prefix + "".join(lines[end:])


def make_edit(project, environment, options, defines):
    path = project.root / "platformio.ini"
    if path.is_symlink() or not path.is_file():
        raise ValueError("Edit the original project instead of a linked platformio.ini.")
    text = path.read_bytes().decode("utf-8")
    inherited = section_options(project.config, "env:" + environment).get("build_flags", "")
    after = section_edit(text, environment, options, defines, inherited)
    candidate = project.read(str(project.root), ini_text=after)
    before_options = target_options(project.config, environment)
    after_options = target_options(candidate.config, environment)
    for key in before_options.keys() | after_options.keys():
        if key in options or key in ("build_flags", "build_src_flags"):
            continue
        if before_options.get(key) != after_options.get(key):
            raise ValueError(
                f"This change also modifies target option {key}. Review the INI manually."
            )
    final = section_options(candidate.config, "env:" + environment)
    applied = dict(flag_definitions(final.get("build_flags", "")))
    if any(final.get(k) != v for k, v in options.items()) or any(
        applied.get(k) != dict(flag_definitions(v)).get(k) for k, v in defines.items()
    ):
        raise ValueError("An included configuration or expression overrides these parameters.")
    return ProjectEdit(path, text, after)


def compile_options(project, environment, values, *, persist=False, command="build"):
    fields = project.parameters(environment)
    for key, value in values.items():
        if key not in fields:
            raise ValueError(f"Unknown parameter {key}. Reset stale overrides in Build parameters.")
        fields[key].validate(value)
    effective = {}
    updates = {}
    options = {}
    defines = {}
    for key, item in fields.items():
        if item.binding == "generated":
            continue
        value = values.get(key, item.value)
        if item.binding == "programmer" and not persist:
            if (
                command in ("upload", "build-upload")
                and value
                and (key in values or item.source == "Environment")
            ):
                updates[key] = value
            continue
        if command == "upload" or not value:
            continue
        effective[key] = value
        if key not in values and (persist or item.source != "Metadata" or not value):
            continue
        item.validate(value)
        if item.binding == "environment" and not persist:
            updates[key] = value
        elif item.binding == "define":
            if any(
                name == key for name, _ in flag_definitions(os.getenv("PLATFORMIO_BUILD_FLAGS", ""))
            ):
                raise ValueError(f"Remove {key} from PLATFORMIO_BUILD_FLAGS before overriding it.")
            defines[key] = f"'-D{key}=\"{value}\"'" if item.quoted else f"-D{key}={value}"
            unflags = (
                section_options(project.config, "env:" + environment).get("build_unflags", "")
                + "\n"
                + os.getenv("PLATFORMIO_BUILD_UNFLAGS", "")
            )
            if set(flag_definitions(defines[key])).intersection(flag_definitions(unflags)):
                raise ValueError(f"build_unflags removes {key} with this value.")
        elif item.option:
            if persist and item.binding in ("environment", "programmer") and key in os.environ:
                raise ValueError(f"Unset {key} first. Its environment value overrides the project.")
            options[item.option] = value
        else:
            raise ValueError(f"{key} has no project option. Save it in a profile instead.")
    edit = make_edit(project, environment, options, defines) if options or defines else None
    return tuple(sorted(effective.items())), tuple(sorted(updates.items())), edit
