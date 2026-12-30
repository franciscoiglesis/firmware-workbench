"""Discover compilation inputs from project text. Never import project code."""

import ast
import os
import re
import shlex
import tomllib
from dataclasses import dataclass, replace
from pathlib import Path

from .targets import multi_values, options, section_options

NAME = re.compile(r"[A-Za-z_][A-Za-z_0-9]{0,95}")
SECRET = re.compile(
    r"PASSWORD|PASSWD|PASSPHRASE|TOKEN|SECRET|CREDENTIAL|BEARER|(?:^|_)(?:PASS|AUTH|PSK|KEY)(?:_|$)|(?:API|PRIVATE|ACCESS|WIFI|AUTH)_?KEY",
    re.I,
)
SYSTEM = re.compile(
    r"^(?:PATH|HOME|SHELL|USER|COMSPEC|PATHEXT|SYSTEMROOT|TMP|TEMP|TMPDIR|IFS|ENV|BASH_ENV|SHELLOPTS|"
    r"CC|CXX|AR|AS|LD|CFLAGS|CPPFLAGS|CXXFLAGS|LDFLAGS|MAKEFLAGS|GCC_EXEC_PREFIX|"
    r"(?:LD_|DYLD_|PYTHON|PLATFORMIO_|SCONS|GIT_|SSH_|BASH_|PIP_|XDG_|VIRTUAL_ENV|CONDA_|UV_).*)$",
    re.I,
)


def allowed(name):
    return (
        isinstance(name, str)
        and NAME.fullmatch(name)
        and not SECRET.search(name)
        and not name.startswith("__")
    )


def scalar(value):
    if isinstance(value, bool):
        return "1" if value else "0"
    return str(value)


@dataclass(frozen=True)
class Parameter:
    name: str
    value: str
    default: str
    kind: str
    source: str
    location: str
    binding: str = "define"
    option: str = ""
    label: str = ""
    choices: tuple[str, ...] = ()
    minimum: int | None = None
    maximum: int | None = None
    quoted: bool = False

    def validate(self, value):
        if self.binding == "generated":
            raise ValueError(f"{self.name} is generated. Reset this override.")
        if not isinstance(value, str) or not value or len(value) > 256 or not value.isprintable():
            raise ValueError(f"Enter a single printable value for {self.name}.")
        if self.choices and value not in self.choices:
            raise ValueError(f"{self.name} requires one of {', '.join(self.choices)}.")
        if self.kind == "boolean" and value not in ("0", "1"):
            raise ValueError(f"{self.name} requires 0 or 1.")
        if self.kind == "integer":
            if not re.fullmatch(r"-?\d+", value, re.ASCII):
                raise ValueError(f"{self.name} requires an integer.")
            if self.minimum is not None and int(value) < self.minimum:
                raise ValueError(f"{self.name} must be at least {self.minimum}.")
            if self.maximum is not None and int(value) > self.maximum:
                raise ValueError(f"{self.name} must be at most {self.maximum}.")
        if self.binding == "define" and not re.fullmatch(
            r"[\w.+:/-]+(?: [\w.+:/-]+)*" if self.quoted else r"[\w.+:/-]+", value, re.ASCII
        ):
            raise ValueError(f"Unsafe compiler definition for {self.name}.")
        if self.binding == "option":
            check_ini(value)


def check_ini(value):
    if (
        value.strip() != value
        or any(char in value for char in ";#%$!`\\\"'")
        or not value.isprintable()
    ):
        raise ValueError("Choose a literal INI value without expressions or comments.")


def literal(name, text, source, location):
    quoted = len(text) >= 2 and text[0] == text[-1] == '"'
    if quoted:
        kind, text = "string", text[1:-1]
    elif text.lower() in ("true", "false"):
        kind, text = "boolean", str(int(text.lower() == "true"))
    elif text in ("0", "1") and re.search(
        r"(?:^|_)(?:ENABLE|DISABLE|USE|HAS|ENABLED)(?:_|$)", name
    ):
        kind = "boolean"
    elif re.fullmatch(r"-?\d+[uUlL]*", text):
        kind, text = "integer", text.rstrip("uUlL")
    else:
        kind = "string"
    return Parameter(name, text, text, kind, source, location, quoted=quoted)


def local_file(root, path, limit=512_000):
    if not path.is_relative_to(root) or ".." in path.relative_to(root).parts:
        return False
    if any(p.is_symlink() for p in (path, *path.parents) if p.is_relative_to(root)):
        return False
    return path.is_file() and path.stat().st_size <= limit


def headers(project):
    root = project.root
    settings = section_options(project.config, "platformio")
    total = count = 0
    for base in ("src", "include", "lib"):
        folder = root / (
            os.getenv(f"PLATFORMIO_{base.upper()}_DIR") or settings.get(base + "_dir", base)
        ).replace("${PROJECT_DIR}", str(root))
        if (
            not folder.is_relative_to(root)
            or ".." in folder.parts
            or folder.is_symlink()
            or not folder.resolve().is_relative_to(root)
        ):
            continue
        for here, dirs, files in os.walk(folder):
            dirs[:] = sorted(
                d
                for d in dirs
                if not d.startswith(".") and d not in ("build", "test", "tests", "node_modules")
            )
            for file in sorted(files):
                path = Path(here) / file
                if path.suffix.lower() not in (
                    ".h",
                    ".hpp",
                    ".hh",
                    ".c",
                    ".cpp",
                    ".ino",
                    ".hxx",
                ) or not local_file(root, path):
                    continue
                count += 1
                total += path.stat().st_size
                if count > 600 or total > 8_000_000:
                    return
                yield (
                    str(path.relative_to(root)),
                    path.read_text(encoding="utf-8", errors="replace"),
                )


GUARD = re.compile(
    r"(?m)^[ \t]*#[ \t]*ifndef[ \t]+(\w+)[ \t]*\n[ \t]*#[ \t]*define[ \t]+\1[ \t]+"
    r'("[^"\n]*"|-?\d+[uUlL]*|true|false)[ \t]*(?://[^\n]*)?$'
)
LIMIT = re.compile(
    r"(?m)^[ \t]*#\s*if\s+(\w+)\s*(>=|<=|<|>)\s*(-?\d{1,12})[ \t]*\n[ \t]*#\s*error\b"
)


def source_parameters(project):
    fields = {}
    ambiguous = set()
    for file, text in headers(project):
        clean = re.sub(r"/\*.*?\*/", lambda m: "\n" * m[0].count("\n"), text, flags=re.S)
        for m in GUARD.finditer(clean):
            name = m[1]
            if not allowed(name):
                continue
            item = literal(name, m[2], "Source", f"{file}:{clean.count(chr(10), 0, m.start()) + 2}")
            if name in fields and fields[name].value != item.value:
                ambiguous.add(name)
            fields[name] = item
        for name, op, n in LIMIT.findall(clean):
            if name in fields:
                bound = (
                    {"minimum": int(n) + (op == "<=")}
                    if op.startswith("<")
                    else {"maximum": int(n) - (op == ">=")}
                )
                fields[name] = replace(fields[name], **bound)
    return {k: v for k, v in fields.items() if k not in ambiguous}


def flag_definitions(text):
    for line in text.splitlines():
        if line.lstrip().startswith("!"):
            continue
        try:
            tokens = iter(shlex.split(line))
        except ValueError:
            continue
        for token in tokens:
            if token.startswith("-D"):
                key, sep, value = (token[2:] or next(tokens, "")).partition("=")
                if allowed(key) and "$" not in value:
                    yield key, value if sep else "1"


def literal_node(node):
    if isinstance(node, ast.Constant) and type(node.value) in (bool, int, str):
        return scalar(node.value)
    return ""


def literal_choices(node):
    if isinstance(node, ast.Dict):
        return tuple(literal_node(k) for k in node.keys)
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        return tuple(literal_node(k) for k in node.elts)
    return ()


def read_hook(tree, location, fields, config):
    """Follow direct assignments to environment inputs and CPPDEFINES statically."""
    variables = {}
    mappings = {}
    accepted = {}
    definitions = {}
    speeds = []
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Assign)
            and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
        ):
            var = node.targets[0].id
            variables[var] = node.value
            if isinstance(node.value, ast.Dict):
                mappings[var] = dict(
                    zip(
                        literal_choices(node.value),
                        map(literal_node, node.value.values),
                        strict=True,
                    )
                )
            elif choices := literal_choices(node.value):
                accepted[var] = choices
        elif (
            isinstance(node, ast.Compare)
            and isinstance(node.left, ast.Name)
            and isinstance(node.ops[0], ast.NotIn)
        ):
            accepted[node.left.id] = node.comparators[0]
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in ("Append", "Replace", "AppendUnique")
        ):
            for kw in node.keywords:
                if kw.arg == "UPLOAD_SPEED":
                    speeds.append(kw.value)
                if kw.arg == "CPPDEFINES" and isinstance(kw.value, (ast.List, ast.Tuple)):
                    for pair in kw.value.elts:
                        if isinstance(pair, (ast.List, ast.Tuple)) and len(pair.elts) == 2:
                            name = literal_node(pair.elts[0])
                            if allowed(name):
                                definitions[name] = pair.elts[1]

    def input_info(expr):
        env = option = default = ""
        for call in ast.walk(expr):
            if isinstance(call, ast.Subscript) and ast.unparse(call.value) == "os.environ":
                key = literal_node(call.slice)
                if allowed(key) and not SYSTEM.fullmatch(key):
                    env = key
                continue
            if (
                not isinstance(call, ast.Call)
                or not call.args
                or not isinstance(call.func, ast.Attribute)
            ):
                continue
            key = literal_node(call.args[0])
            if call.func.attr == "GetProjectOption" and key.startswith("custom_") and allowed(key):
                option = key
            elif (
                ast.unparse(call.func) in ("os.getenv", "os.environ.get")
                and allowed(key)
                and not SYSTEM.fullmatch(key)
            ):
                env = key
            else:
                continue
            if len(call.args) > 1:
                default = literal_node(call.args[1]) or default
        return env, option, default

    referenced = set()
    for speed in speeds:
        var = speed.id if isinstance(speed, ast.Name) else ""
        expr = variables.get(var, speed)
        key, _, default = input_info(expr)
        if key:
            referenced.add(var)
            fields[key] = Parameter(
                key,
                default,
                default,
                "integer",
                "Programmer",
                f"{location}:{speed.lineno}",
                "programmer",
                "upload_speed",
                minimum=1,
            )
    for name, expr in definitions.items():
        var = expr.slice if isinstance(expr, ast.Subscript) else expr
        var = var.id if isinstance(var, ast.Name) else ""
        origin = variables.get(var, expr)
        env, option, default = input_info(origin)
        prior = fields.get(name)
        where = f"{location}:{expr.lineno}"
        if not env and not option:
            fields[name] = Parameter(
                name, "Automatic", "", "string", "Generated", where, "generated"
            )
            continue
        referenced.add(var)
        mapping = (
            mappings.get(expr.value.id, {})
            if isinstance(expr, ast.Subscript) and isinstance(expr.value, ast.Name)
            else {}
        )
        if mapping:
            choices = tuple(mapping)
        else:
            check = accepted.get(var)
            if isinstance(check, ast.Name):
                check = variables.get(check.id)
            choices = literal_choices(check)
        if not all(choices):
            choices = ()
        if prior and not default:
            default = next((k for k, v in mapping.items() if v == prior.default), prior.default)
        base = literal(
            name, default, "Source" if prior else "Script", prior.location if prior else where
        )
        fields.pop(name, None)
        key = env or name
        fields[key] = replace(
            base,
            name=key,
            choices=choices,
            kind="enum" if choices else base.kind,
            binding="environment" if env else "option",
            option=option,
        )
    for var, expr in variables.items():
        if var in referenced:
            continue
        env, option, default = input_info(expr)
        if env and (option or default) and env not in fields:
            item = literal(env, default, "Script", f"{location}:{expr.lineno}")
            fields[env] = replace(item, binding="environment", option=option)
        elif option and option not in config and not env:
            config[option] = default


def metadata(root, fields):
    path = root / "fwbench.toml"
    if not path.exists() and not path.is_symlink():
        return
    if not local_file(root, path):
        raise ValueError("Use a regular fwbench.toml inside the project.")
    try:
        specs = tomllib.loads(path.read_text(encoding="utf-8")).get("parameters", {})
    except (ValueError, RecursionError) as exc:
        raise ValueError(f"Invalid fwbench.toml · {exc}") from exc
    if not isinstance(specs, dict):
        raise ValueError("Expected a parameters table in fwbench.toml.")
    for name, entry in specs.items():
        error = ValueError(f"Check [parameters.{name}] in fwbench.toml.")
        if (
            not allowed(name)
            or not isinstance(entry, dict)
            or entry.keys()
            - {"label", "default", "binding", "type", "option", "min", "max", "choices"}
        ):
            raise error
        prior = fields.get(name)
        if prior and prior.binding in ("generated", "programmer"):
            raise error
        base = prior or Parameter(name, "", "", "string", "Metadata", "fwbench.toml")
        binding = entry.get("binding", base.binding)
        option = entry.get("option", base.option)
        kind = entry.get("type", base.kind)
        if not isinstance(kind, str) or binding not in ("define", "environment", "option"):
            raise error
        kind = {"int": "integer", "bool": "boolean"}.get(kind, kind)
        if kind not in ("enum", "boolean", "integer", "string") or (
            binding == "environment" and SYSTEM.fullmatch(name)
        ):
            raise error
        if not isinstance(option, str) or (
            (option or binding == "option")
            and (
                not option.startswith("custom_")
                or option.startswith("custom_fwbench_")
                or not allowed(option)
            )
        ):
            raise error
        minimum = entry.get("min", base.minimum)
        maximum = entry.get("max", base.maximum)
        if any(type(x) is not int for x in (minimum, maximum) if x is not None) or (
            minimum is not None and maximum is not None and minimum > maximum
        ):
            raise error
        label = entry.get("label", name)
        choices = entry.get("choices", base.choices)
        if (
            not isinstance(label, str)
            or not label.isprintable()
            or not isinstance(choices, (list, tuple))
            or len(choices) > 128
        ):
            raise error
        if (kind == "enum" and not choices) or any(type(x) not in (int, str) for x in choices):
            raise error
        choices = tuple(map(str, choices))
        if len(set(choices)) != len(choices) or not all(choices):
            raise error
        default = scalar(entry.get("default", base.default))
        item = replace(
            base,
            kind=kind,
            binding=binding,
            option=option,
            choices=choices,
            minimum=minimum,
            maximum=maximum,
            label=label,
            default=default,
            quoted=kind == "string" and binding == "define",
        )
        try:
            for choice in choices:
                item.validate(choice)
            if default:
                item.validate(default)
        except ValueError as exc:
            raise error from exc
        if not prior or base.source == "Source":
            item = replace(
                item, value=default, source="Metadata" if "default" in entry else base.source
            )
        fields[name] = item


def discover(project, environment):
    config = options(project.config, environment, expand_environment=False)
    fields = source_parameters(project)
    flags = config.get("build_flags", "") + "\n" + os.getenv("PLATFORMIO_BUILD_FLAGS", "")
    unflags = config.get("build_unflags", "") + "\n" + os.getenv("PLATFORMIO_BUILD_UNFLAGS", "")
    removed = set(flag_definitions(unflags))
    for key, value in flag_definitions(flags):
        if (key, value) not in removed:
            item = literal(key, value, "build_flags", "platformio.ini")
            if key in fields:
                base = fields[key]
                item = replace(
                    item, default=base.default, minimum=base.minimum, maximum=base.maximum
                )
            fields[key] = item
    for script in multi_values(config.get("extra_scripts", "")):
        path = project.root / script.removeprefix("pre:").removeprefix("post:")
        if not local_file(project.root, path) or path.suffix != ".py":
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
            read_hook(tree, str(path.relative_to(project.root)), fields, config)
        except (SyntaxError, RecursionError, UnicodeError):
            continue
    metadata(project.root, fields)
    linked = {f.option for f in fields.values() if f.option}
    for key, value in config.items():
        if (
            key.startswith("custom_")
            and not key.startswith("custom_fwbench_")
            and allowed(key)
            and key not in linked
            and value.isprintable()
            and "$" not in value
        ):
            fields[key] = replace(
                literal(key, value, "platformio.ini", "platformio.ini"),
                binding="option",
                option=key,
            )
    for name, item in fields.items():
        if item.option in config:
            value = config[item.option]
            item = replace(item, value=value if "$" not in value else "", source="platformio.ini")
        if item.binding in ("environment", "programmer") and name in os.environ:
            item = replace(item, value=os.environ[name], source="Environment")
        fields[name] = item
    return fields
