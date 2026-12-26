"""Per-user defaults for 'pk new', and 'pk config' to read and change them.

    ~/.pk/config  # PK_HOME moves ~/.pk

One KEY=value per line, '#' starts a comment. Flags given to 'pk new' always
win over the file. A team can share one file: copy it to each ~/.pk/config,
or point PK_HOME at a shared folder.

    new.tree=minimal
    new.omit=tools,clangd
    new.author=Evan R. Reumann <evanrileyreumann@gmail.com>
    new.license=MIT
    new.git=off
    new.cxx-std=20
    new.c-std=17
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Callable, Dict, List, NamedTuple, Optional, Tuple

from . import errors, registry, resources, system

HEADER = """\
# pk's per-user defaults ('pk config --help'). Flags given to a command win
# over these. Written by 'pk config set'; edit it by hand just as well.
"""

TRUE = ("1", "on", "yes", "true")
FALSE = ("0", "off", "no", "false")


class Key(NamedTuple):
    name: str
    meaning: str
    check: Callable[[str], str]


class ConfigError(Exception):
    pass


def any_text(value: str) -> str:
    if '"' in value or "\n" in value:
        return "cannot contain quotes or newlines"
    return ""


def switch(value: str) -> str:
    return "" if value.lower() in TRUE + FALSE else "is on or off"


def one_of(*choices: str) -> Callable[[str], str]:
    def check(value: str) -> str:
        return "" if value in choices else f"is one of {', '.join(choices)}"
    return check


def words(value: str) -> List[str]:
    return [word for word in re.split(r"[,\s]+", value) if word]


def kit_choice(value: str) -> str:
    if value in ("vendored", "shared") or re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:[-+][0-9A-Za-z.+-]+)?", value):
        return ""
    if re.fullmatch(r"[A-Za-z][A-Za-z0-9_.-]{0,63}", value) and resources.kits().find(value):
        return ""
    return "is vendored, shared, a version or a kit 'pk kit list' shows"


def tree_choice(value: str) -> str:
    trees = resources.kit_tree()
    try:
        trees.resolve(os.path.expanduser(value))
        return ""
    except trees.TreeError:
        return f"is {', '.join(trees.preset_names())} or a tree file"


def layout_choice(value: str) -> str:
    trees = resources.kit_tree()
    try:
        trees.resolve_layout(os.path.expanduser(value))
        return ""
    except trees.TreeError as error:
        return f"is {', '.join(trees.layout_names())} or a layout file" if "no layout" in str(error) else str(error)


def places(value: str) -> str:
    trees = resources.kit_tree()
    try:
        trees.arranged(trees.Tree(), "", [word.strip() for word in value.split(",") if word.strip()])
        return ""
    except trees.TreeError as error:
        return "is PART=PATH,...: " + " ".join(str(error).split())


def namespace(value: str) -> str:
    from .new import kit_names

    problem = kit_names().namespace_problem(value.replace("{name}", "name"))
    return f"is a C++ namespace: {problem}" if problem else ""


def parts(value: str) -> str:
    trees = resources.kit_tree()
    optional = [part.key for part in trees.PARTS if part.optional]
    return "" if all(trees.omit_key(word) in optional for word in words(value)) else f"is any of {', '.join(optional)}"


def generator_choice(value: str) -> str:
    from .new import kit_module

    return "" if kit_module("generators").resolve(value) else "is a CMake generator, or ninja, make, multi, xcode, vs"


def ides(value: str) -> str:
    from .new import kit_module

    known = kit_module("ide")
    return "" if all(known.resolve(word) for word in words(value)) else f"is any of {', '.join(known.IDES)}"


def cis(value: str) -> str:
    from .new import kit_module

    known = kit_module("cihost")
    try:
        known.parse(value)
        return ""
    except ValueError:
        return f"is any of {', '.join(known.CIS)}, or none"


def cross_choice(value: str) -> str:
    from .new import kit_module

    known = kit_module("crosses")
    wrong = [word for word in words(value) if word not in ("none", "default") and not known.find(word)]
    return f"is 'pk cross' targets, like {', '.join(known.STANDARD[:3])}, or none" if wrong else ""


def presets_choice(value: str) -> str:
    from .new import kit_module

    problem = kit_module("presets").problem(value)
    return f"is a pattern for preset names ({problem})" if problem else ""


def kind_choice(value: str) -> str:
    from .new import kit_module

    known = kit_module("kinds").KINDS
    return "" if value in known else f"is one of {', '.join(known)}"


def ext_choice(value: str) -> str:
    from .new import NewError, extensions

    try:
        extensions(value)
        return ""
    except NewError as error:
        return str(error).replace("--ext ", "", 1)


def semver(value: str) -> str:
    return "" if re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", value) else "is X.Y.Z"


KEYS = (
    Key("new.kind", "what new projects are: full, library, header-only or app", kind_choice),
    Key("new.lang", "language of new projects' sample code: c++ or c", one_of("c++", "c")),
    Key("new.ext", "what new projects' C++ files end with: hpp/cpp, h/cpp, hh/cc, ...", ext_choice),
    Key("new.namespace", "C++ namespace of new projects; {name} becomes the project's name: acme::{name}", namespace),
    Key("new.tree", "tree of new projects: classic, minimal, yours, or a tree file", tree_choice),
    Key("new.layout", "where new projects' code goes: classic, single, flat, merged, libs, tiny, yours, or a file",
        layout_choice),
    Key("new.place", "parts new projects have somewhere else, comma separated (tests=test,sources=src/.)", places),
    Key("new.omit", "parts new projects leave out, comma separated (tools,clangd,...)", parts),
    Key("new.author", "recipe author, e.g. 'Name <mail>' (default: git's user.name/email)", any_text),
    Key("new.license", "SPDX license of new projects, e.g. MIT", any_text),
    Key("new.url", "recipe url of new projects; {name} becomes the project's name", any_text),
    Key("new.version", "first version of new projects, X.Y.Z", semver),
    Key("new.git", "create a git repository and first commit (on, off)", switch),
    Key("new.vcs", "version control of new projects: git or none", one_of("git", "none")),
    Key("new.cxx-std", "C++ standard of new projects", one_of("17", "20", "23", "26")),
    Key("new.c-std", "C standard of new projects", one_of("99", "11", "17", "23")),
    Key("new.deps", "package manager of new projects: conan, vcpkg, fetch, cpm, xrepo, system, conda, spack "
        "or none", one_of("conan", "vcpkg", "fetch", "cpm", "xrepo", "system", "conda", "spack", "none")),
    Key("new.tests", "test framework of new projects: catch2, gtest, doctest, boost or none",
        one_of("catch2", "gtest", "doctest", "boost", "none")),
    Key("build.toolchain", "compiler every build uses unless a project or flag says otherwise: gcc, clang, "
        "gcc-14, a path, or auto", any_text),
    Key("new.generator", "CMake generator of new projects: Ninja, Unix Makefiles, multi, ...", generator_choice),
    Key("new.kit", "where new projects' kit is: vendored (a copy in each), shared, or a kit 'pk kit list' "
        "shows", kit_choice),
    Key("new.ide", "IDE files new projects get, comma separated: vscode, vs", ides),
    Key("new.ci", "CI files new projects get, comma separated: github, gitlab, azure, or none", cis),
    Key("new.modules", "write the sample of new C++ projects as a C++ module (on, off)", switch),
    Key("new.cross", "the cross targets of new projects, comma separated, or none", cross_choice),
    Key("new.presets", "what the presets of new projects are called: {target}-{type}, [{target}-]{type}, "
        "{os}-{arch}-{compiler}-{type}", presets_choice),
)
NAMES = [key.name for key in KEYS]

USAGE = """\
usage: pk config [list]           every setting, and where the file is
       pk config get KEY          one setting's value (exit 1 when unset)
       pk config set KEY VALUE    change one
       pk config unset KEY        back to pk's own default
       pk config path             the file's path

Per-user defaults, in {path}. Flags given to a command
always win over them. PK_HOME moves ~/.pk.

keys:
{keys}"""


def config_file() -> Path:
    return registry.home() / "config"


def find(name: str) -> Optional[Key]:
    return next((key for key in KEYS if key.name == name), None)


def parse(text: str, origin: str) -> Dict[str, str]:
    values: Dict[str, str] = {}
    for number, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        name, sep, value = line.partition("=")
        name, value = name.strip(), value.strip().strip("\"'")
        if not sep or not name:
            raise ConfigError(f"{origin}:{number}: '{line}' is not KEY=value")
        values[name] = value
    return values


def load() -> Dict[str, str]:
    """Every setting in the file; {} when there is no file."""
    path = config_file()
    try:
        text = system.read_text(path)
    except FileNotFoundError:
        return {}
    except OSError as error:
        raise ConfigError(f"cannot read {path}: {error}") from error
    return parse(text, str(path))


def save(values: Dict[str, str]) -> None:
    """Keeps the file's comments and order; new keys go at the end."""
    path = config_file()
    try:
        old = system.read_text(path).splitlines()
    except FileNotFoundError:
        old = HEADER.splitlines()
    left = dict(values)
    lines: List[str] = []
    for line in old:
        name = line.partition("=")[0].strip()
        if line.strip() and not line.strip().startswith("#") and "=" in line:
            if name in left:
                lines.append(f"{name}={left.pop(name)}")
            continue
        lines.append(line)
    lines += [f"{name}={value}" for name, value in left.items()]
    system.write_atomic(path, "\n".join(lines).rstrip("\n") + "\n")


def problem(name: str, value: str) -> str:
    key = find(name)
    if key is None:
        right = errors.closest(name, NAMES)
        return f"no key '{name}'" + (f" (did you mean {right}?)" if right else "")
    why = key.check(value)
    return f"{name} {why}, not '{value}'" if why else ""


def no_such_toolchain(value: str) -> str:
    """Why builds can't use this build.toolchain on this machine, or ''. Visual Studio's compilers are only
    found once pk loads their environment."""
    from .new import kit_module

    toolchains = kit_module("toolchains")
    if value == "auto" or toolchains.msvc_family(value):
        return ""
    try:
        toolchains.resolve(value)
        return ""
    except toolchains.ToolchainError as error:
        return str(error)


def flag(value: str) -> bool:
    return value.lower() in TRUE


def defaults() -> Tuple[Dict[str, str], List[str]]:
    """The 'pk new' defaults, and a warning per setting that is ignored
    because it is wrong (a broken file never stops 'pk new')."""
    try:
        values = load()
    except ConfigError as error:
        return {}, [f"{error}; ignoring {config_file()}"]
    good: Dict[str, str] = {}
    warnings = []
    for name, value in values.items():
        why = problem(name, value)
        if why:
            warnings.append(f"{config_file()}: {why}; ignored")
        else:
            good[name] = value
    return good, warnings


def main(argv: List[str]) -> int:
    try:
        return run(argv)
    except OSError as error:
        errors.report("PK906", f"pk config: cannot write {config_file()}: {error.strerror or error}",
                      fixes=["PK_HOME=DIR    (a folder you can write, instead of ~/.pk)"])
        return 1


def run(argv: List[str]) -> int:
    path = config_file()
    command = argv[0] if argv else "list"
    args = argv[1:]
    if command in ("-h", "--help", "help"):
        width = max(len(name) for name in NAMES)
        print(USAGE.format(path=path, keys="\n".join(f"  {key.name:<{width}}  {key.meaning}" for key in KEYS)))
        return 0
    if command == "path":
        print(path)
        return 0
    try:
        values = load()
    except ConfigError as error:
        errors.report("PK906", f"pk config: {error}", fixes=[f"fix or delete {path}"])
        return 1

    if command == "list" and not args:
        if not values:
            print(f"nothing set yet ({path}): 'pk config set KEY VALUE', 'pk config --help' lists the keys")
            return 0
        width = max(len(name) for name in values)
        for name, value in values.items():
            why = problem(name, value)
            print(f"{name:<{width}}  {value}" + (f"    <- ignored: {why}" if why else ""))
        print(f"\n({path})")
        return 0
    if command == "get" and len(args) == 1:
        if find(args[0]) is None:
            errors.report("PK906", f"pk config: {problem(args[0], '')}", fixes=["pk config --help    (the keys)"])
            return 2
        if args[0] not in values:
            return 1
        print(values[args[0]])
        return 0
    if command == "set" and len(args) >= 2:
        name, value = args[0], " ".join(args[1:])
        if name == "new.tree" and os.path.isfile(os.path.expanduser(value)):
            value = os.path.abspath(os.path.expanduser(value))  # pk new runs in another folder
        why = problem(name, value)
        if why:
            errors.report("PK906", f"pk config: {why}", fixes=["pk config --help    (keys and values)"])
            return 2
        values[name] = value
        save(values)
        print(f"{name}={value}")
        missing = no_such_toolchain(value) if name == "build.toolchain" else ""
        if missing:
            print(f"note: {missing}, and builds stop until it is there ('pk config unset {name}' takes it back)")
        return 0
    if command == "unset" and len(args) == 1:
        if args[0] not in values:
            print(f"{args[0]} is not set")
            return 0
        del values[args[0]]
        save(values)
        print(f"unset {args[0]}")
        return 0
    right = errors.closest(command, ["list", "get", "set", "unset", "path"])
    errors.report("PK106", f"pk config: cannot read '{' '.join(argv)}'",
                  fixes=([f"pk config {right} ..."] if right and right != command else [])
                  + ["pk config --help    (every form)"])
    return 2
