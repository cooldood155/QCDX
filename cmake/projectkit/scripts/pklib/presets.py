"""The names of the presets in CMakePresets.json, and the presets of a cross target.

    {target}-{type}                  native-debug, aarch64-linux-gnu-release (the default)
    [{target}-]{type}                debug, aarch64-linux-gnu-release
    {os}-{arch}-{compiler}-{type}    linux-x86_64-gcc-debug, windows-x86_64-mingw-release

What is in [ ] is only for cross targets. The pattern is in the file itself, under
"vendor", where CMake keeps what belongs to other programs.

A name with the system, the processor or the compiler in it needs a preset for each
of them (MACHINES): they inherit from the hidden native-debug, native-release ...,
which keep what every one of them has, and pk takes the one for the machine it runs on.

The file is changed as text: what you wrote in it, and how, stays.

This module stands alone (it imports nothing of pklib but crosses.py).
"""

from __future__ import annotations

import json
import os
import re
from typing import Callable, Dict, Iterable, List, NamedTuple, Optional, Tuple

FILE = "CMakePresets.json"
VENDOR = "qcdx/pk"
DEFAULT = "{target}-{type}"
TOKENS = ("target", "type", "os", "arch", "compiler", "project")
TYPES = ("Debug", "Release", "RelWithDebInfo", "MinSizeRel")
SECTIONS = ("configurePresets", "buildPresets", "testPresets", "workflowPresets")
HOST_TOOLS = "host-tools"

# CMake's name of the system, and its C and C++ compiler
SYSTEMS = {"linux": "Linux", "macos": "Darwin", "windows": "Windows", "freebsd": "FreeBSD"}
COMPILERS = {"gcc": ("gcc", "g++"), "clang": ("clang", "clang++"), "msvc": ("cl", "cl"),
             "clang-cl": ("clang-cl", "clang-cl"), "intel": ("icx", "icpx")}


class Machine(NamedTuple):
    """What a native build is for."""
    os: str
    arch: str
    compiler: str


MACHINES = (
    Machine("linux", "x86_64", "gcc"), Machine("linux", "x86_64", "clang"),
    Machine("linux", "arm64", "gcc"), Machine("linux", "arm64", "clang"),
    Machine("macos", "arm64", "clang"), Machine("macos", "x86_64", "clang"),
    Machine("windows", "x86_64", "gcc"), Machine("windows", "x86_64", "clang"), Machine("windows", "x86_64", "msvc"),
    Machine("windows", "arm64", "clang"), Machine("windows", "arm64", "msvc"),
)


# A preset called like a folder of Conan's (build/Debug, build/linux-armv8-debug) builds in another one
OWN_FOLDER = '      "binaryDir": "${sourceDir}/build/cmake-${presetName}",\n'


class PresetError(Exception):
    pass


def read(root: str) -> str:
    try:
        with open(os.path.join(root, FILE), encoding="utf-8", errors="surrogateescape") as file:
            return file.read()
    except OSError:
        return ""


def write(root: str, text: str) -> None:
    with open(os.path.join(root, FILE), "w", encoding="utf-8", errors="surrogateescape", newline="\n") as file:
        file.write(text)


def pattern_of(text: str) -> str:
    """What the presets of this file are called."""
    try:
        found = json.loads(text).get("vendor", {}).get(VENDOR, {}).get("names")
    except (AttributeError, ValueError):
        return DEFAULT
    return found if isinstance(found, str) and not problem(found) else DEFAULT


def problem(pattern: str) -> str:
    """Why a pattern can't name presets, or ''."""
    words = re.findall(r"\{([^{}]*)\}", pattern)
    unknown = [word for word in words if word not in TOKENS]
    if unknown:
        return f"{{{unknown[0]}}} is not one of {', '.join(f'{{{token}}}' for token in TOKENS)}"
    outside = re.sub(r"\[[^\[\]]*\]", "", pattern)
    if "{type}" not in outside:
        return "it needs {type}: debug and release are two presets"
    if not ({"target"} & set(words) or {"os", "arch"} <= set(words)):
        return "it needs {target}, or {os} and {arch}: a cross target has presets of its own"
    if re.search(r"[\[\]]", outside):
        return "[ ] is around the part that only a cross target has"
    rest = re.sub(r"\{\w+\}|[\[\]]", "", pattern)
    if not re.fullmatch(r"[\w.+-]*", rest):
        return "a name has letters, digits and _ . + -, it is the build folder's too"
    return ""


class Names:
    """The presets' names by one pattern."""

    def __init__(self, pattern: str = DEFAULT, project: str = "", find: Optional[Callable] = None) -> None:
        self.pattern, self.project, self.find = pattern, project, find

    @property
    def machines(self) -> bool:
        """Whether a native build has another name on another machine."""
        return re.search(r"\{(os|arch|compiler)\}", re.sub(r"\[[^\[\]]*\]", "", self.pattern)) is not None

    @property
    def compilers(self) -> bool:
        """... and with another compiler."""
        return "{compiler}" in re.sub(r"\[[^\[\]]*\]", "", self.pattern)

    def _fill(self, pattern: str, build_type: str, values: Dict[str, str]) -> str:
        values = dict(values, type=build_type.lower(), project=self.project)
        return re.sub(r"\{(\w+)\}", lambda match: values.get(match.group(1), ""), pattern)

    def native(self, build_type: str, machine: Optional[Machine] = None) -> str:
        values = machine._asdict() if machine else {}
        return self._fill(re.sub(r"\[[^\[\]]*\]", "", self.pattern), build_type, dict(values, target="native"))

    def cross(self, target: str, build_type: str) -> str:
        """A target whose system nobody told pk of keeps its own name in it."""
        pattern, values = re.sub(r"[\[\]]", "", self.pattern), {"target": target}
        if self.machines:
            known = self.find(target) if self.find else None
            if known is None:
                pattern = DEFAULT
            else:
                values.update(known.words)
                if "{compiler}" not in pattern and known.extra:  # musl and glibc: two targets, one processor
                    values["arch"] += f"-{known.extra}"
        name = self._fill(pattern, build_type, values)
        # a cross build for the system and processor of a native one
        taken = {self.native(build_type, machine) for machine in MACHINES} if self.machines else \
            {self.native(build_type)}
        return f"cross-{name}" if name in taken else name

    def examples(self) -> List[str]:
        return [self.native("Debug", Machine("linux", "x86_64", "gcc")), self.cross("x86_64-mingw-w64", "Release")]


def value(text: str, preset: str, key: str) -> str:
    """What a configure preset ends up with for a key, through "inherits"."""
    try:
        there = {each.get("name"): each for each in json.loads(text).get("configurePresets", [])}
    except (AttributeError, ValueError):
        return ""

    def walk(name: str, seen: Tuple[str, ...] = ()) -> str:
        if name in seen or name not in there:
            return ""
        if there[name].get(key):
            return str(there[name][key])
        parents = there[name].get("inherits", [])
        return next(filter(None, (walk(parent, (*seen, name)) for parent in
                                  ([parents] if isinstance(parents, str) else parents))), "")

    return walk(preset)


def tree(root: str, preset: str) -> str:
    """The folder a configure preset builds in, relative with '/'."""
    folder = value(read(root), preset, "binaryDir") or "build/${presetName}"
    return folder.replace("${sourceDir}/", "").replace("${presetName}", preset)


def names(root: str, project: str = "", find: Optional[Callable] = None) -> Names:
    return Names(pattern_of(read(root)), project, find)


def native_base(naming: Names, build_type: str) -> str:
    """The preset with what every native one of a type has."""
    return f"native-{build_type.lower()}" if naming.machines else naming.native(build_type)


# -- the file as text -------------------------------------------------------------

class Block(NamedTuple):
    start: int
    end: int
    data: dict


def section(text: str, key: str) -> Tuple[int, int]:
    """Where the list "key": [...] of the file starts and ends."""
    found = re.search(rf'"{key}"\s*:\s*\[', text)
    if not found:
        return 0, 0
    depth = 0
    for token in re.finditer(r'"(?:\\.|[^"\\])*"|[\[\]]', text[found.end() - 1:]):
        depth += {"[": 1, "]": -1}.get(token.group(), 0)
        if not depth:
            return found.start(), found.end() - 1 + token.end()
    return 0, 0


def blocks(text: str, key: str) -> List[Block]:
    """The presets of a list, and where in the text each one is."""
    start, end = section(text, key)
    found, depth, began = [], 0, 0
    for token in re.finditer(r'"(?:\\.|[^"\\])*"|[{}]', text[start:end]):
        if token.group() == "{":
            began = token.start() if not depth else began
            depth += 1
        elif token.group() == "}":
            depth -= 1
            if not depth:
                place = (start + began, start + token.end())
                found.append(Block(*place, json.loads(text[place[0]:place[1]])))
    return found


def block(text: str, key: str, name: str) -> Optional[Block]:
    return next((each for each in blocks(text, key) if each.data.get("name") == name), None)


def take_out(text: str, key: str, wanted: Iterable[str]) -> str:
    """The file without these presets of a list, and no empty line or comma too many."""
    gone = set(wanted)
    for each in reversed(blocks(text, key)):
        if each.data.get("name") not in gone:
            continue
        before, after = text[:each.start].rstrip(), text[each.end:]
        if after.lstrip().startswith(","):  # the next one takes its place, with the blank line that was before it
            after = after.lstrip()[1:]
            gap = text[len(before):each.start]
            text = before + (gap if gap.count("\n") > re.match(r"\s*", after).group().count("\n") else  # type: ignore
                             re.match(r"\s*", after).group()) + after.lstrip()  # type: ignore[union-attr]
        else:
            text = (before[:-1] if before.endswith(",") else before) + after
    return text


def put_in(text: str, key: str, new: List[str], after: str = "") -> str:
    """The file with more presets, as text, at the end of a list or after one of it."""
    if not new:
        return text
    there = blocks(text, key)
    joined = ",\n".join(new)
    if not there:
        start, end = section(text, key)
        return text[:end - 1].rstrip() + f"\n{joined}\n  ]" + text[end:] if end else text
    last = next((each for each in there if each.data.get("name") == after), there[-1])
    return text[:last.end] + ",\n" + joined + text[last.end:]


def renamed(text: str, names_: Dict[str, str]) -> str:
    """The file with other names for presets, wherever one is meant."""
    if not names_:
        return text

    def swap(match: "re.Match[str]") -> str:
        return match.group(1) + re.sub(r'"([^"]*)"', lambda word: f'"{names_.get(word.group(1), word.group(1))}"',
                                       match.group(2))

    return re.sub(r'("(?:name|configurePreset|inherits)"\s*:\s*)("[^"]*"|\[[^\]]*\])', swap, text)


def set_vendor(text: str, pattern: str) -> str:
    """The pattern in the file, or out of it when it is the default."""
    text = re.sub(rf'^[ \t]*"vendor":[ \t]*\{{[ \t]*"{re.escape(VENDOR)}":[ \t]*\{{[ \t]*"names":[ \t]*"[^"]*"[ \t]*\}}'
                  r'[ \t]*\},[ \t]*\n', "", text, count=1, flags=re.MULTILINE)
    if pattern == DEFAULT:
        return text
    if '"vendor"' in text and re.search(r'^  "vendor"', text, re.MULTILINE):
        raise PresetError(f'{FILE} has a "vendor" of another program: add "{VENDOR}": {{ "names": "{pattern}" }} to it')
    anchor = re.compile(r'^([ \t]*)"cmakeMinimumRequired":[^\n]*\n', re.MULTILINE)
    line = f'"vendor": {{ "{VENDOR}": {{ "names": "{pattern}" }} }},\n'
    if anchor.search(text):
        return anchor.sub(lambda match: match.group(0) + match.group(1) + line, text, count=1)
    return re.sub(r"\{[ \t]*\n([ \t]*)", lambda match: match.group(0) + line + match.group(1), text, count=1)


# -- cross targets ----------------------------------------------------------------

CROSS = """\
    {
      "name": "@PRESET@",
      "displayName": "Cross / @TYPE@ / @NAME@",
      "description": "Cross to @ABOUT@. Requires: @CONAN@",
      "inherits": "cross-base",
      "toolchainFile": "${sourceDir}/build/@FOLDER@-@LOWER@/generators/conan_toolchain.cmake",
      "cacheVariables": {
        "CMAKE_BUILD_TYPE": "@TYPE@"
      }
    }"""
BUILD = """\
    { "name": "@PRESET@",
      "configurePreset": "@PRESET@" }"""
WORKFLOW = """\
    {
      "name": "@PRESET@",
      "steps": [
        { "type": "configure",
          "name": "@PRESET@"
        },
        { "type": "build",
          "name": "@PRESET@"
        }
      ]
    }"""


def cross_presets(cross, naming: Names, profiles: str = "profiles") -> Dict[str, List[str]]:
    """The text of a cross target's presets, by the list they go in."""
    made: Dict[str, List[str]] = {"configurePresets": [], "buildPresets": [], "workflowPresets": []}
    for build_type in TYPES:
        conan = (f"conan install . -pr:b {profiles}/native -pr:h {profiles}/{cross.name} -s build_type={build_type} "
                 "--build=missing")
        words = {"PRESET": naming.cross(cross.name, build_type), "TYPE": build_type, "LOWER": build_type.lower(),
                 "NAME": cross.name, "ABOUT": cross.about, "FOLDER": cross.folder, "CONAN": conan}
        for key, text in (("configurePresets", CROSS), ("buildPresets", BUILD), ("workflowPresets", WORKFLOW)):
            for word, value in words.items():
                text = text.replace(f"@{word}@", value)
            made[key].append(text)
    return made


def add_cross(text: str, cross, naming: Names, profiles: str = "profiles") -> str:
    for key, new in cross_presets(cross, naming, profiles).items():
        there = {each.data.get("name") for each in blocks(text, key)}
        new = [each for each in new if json.loads(each)["name"] not in there]
        text = put_in(text, key, ["\n" * bool(there) + new[0], *new[1:]] if new else [])
    return text


def remove_cross(text: str, target: str, naming: Names) -> str:
    gone = [naming.cross(target, build_type) for build_type in TYPES]
    for key in SECTIONS:
        text = take_out(text, key, gone)
    return text


# -- other names --------------------------------------------------------------------

def _swap_name(text: str, old: str, new: str) -> str:
    return re.sub(rf'("(?:name|configurePreset)"\s*:\s*"){re.escape(old)}"',
                  lambda match: f'{match.group(1)}{new}"', text)


def distinct(naming: Names) -> List[Machine]:
    """The machines whose names differ, the first of each."""
    found: Dict[str, Machine] = {}
    for machine in MACHINES:
        found.setdefault(naming.native("Debug", machine), machine)
    return list(found.values())


def machine_preset(naming: Names, build_type: str, machine: Machine) -> str:
    """The configure preset of one kind of machine."""
    shown = {"macos": "macOS", "linux": "Linux", "windows": "Windows"}.get(machine.os, machine.os)
    words = [shown, machine.arch] + ([machine.compiler] if naming.compilers else [])
    lines = [f'      "name": "{naming.native(build_type, machine)}"',
             f'      "displayName": "{" ".join(words)} / {build_type}"',
             f'      "inherits": "{native_base(naming, build_type)}"',
             f'      "condition": {{ "type": "equals", "lhs": "${{hostSystemName}}", "rhs": "{SYSTEMS[machine.os]}" }}']
    if naming.compilers:
        cc, cxx = COMPILERS[machine.compiler]
        lines.append(f'      "cacheVariables": {{ "CMAKE_C_COMPILER": "{cc}", "CMAKE_CXX_COMPILER": "{cxx}" }}')
    return "    {\n" + ",\n".join(lines) + "\n    }"


def to_plain(text: str, naming: Names) -> str:
    """native-debug, native-release ... again, each one preset."""
    if not naming.machines:
        renames = {naming.native(each): f"native-{each.lower()}" for each in TYPES}
        return renamed(text, renames)
    for build_type in TYPES:
        base = native_base(naming, build_type)
        each = [preset.data["name"] for preset in blocks(text, "configurePresets")
                if preset.data.get("inherits") == base and "condition" in preset.data]
        for key in SECTIONS[1:]:
            first = next((block(text, key, name) for name in each if block(text, key, name)), None)
            if first:
                text = text[:first.start] + _swap_name(text[first.start:first.end], first.data["name"], base) + \
                    text[first.end:]
            text = take_out(text, key, each)
        text = take_out(text, "configurePresets", each)
        found = block(text, "configurePresets", base)
        if found:
            text = text[:found.start] + re.sub(r'\n[ \t]*"hidden": true,', "", text[found.start:found.end], count=1) + \
                text[found.end:]
    return text


def from_plain(text: str, naming: Names) -> str:
    """... and by a pattern."""
    if not naming.machines:
        return renamed(text, {f"native-{each.lower()}": naming.native(each) for each in TYPES})
    machines = distinct(naming)
    for build_type in TYPES:
        base = native_base(naming, build_type)
        found = block(text, "configurePresets", base)
        if not found:
            continue
        body = text[found.start:found.end]
        if not found.data.get("hidden"):
            body = re.sub(r'("name": "[^"]*",)', r'\1\n      "hidden": true,', body, count=1)
        text = text[:found.start] + body + text[found.end:]
        text = put_in(text, "configurePresets", [machine_preset(naming, build_type, each) for each in machines], base)
        for key in SECTIONS[1:]:
            one = block(text, key, base)
            if one:
                start = text.rfind("\n", 0, one.start) + 1
                copies = [_swap_name(text[start:one.end], base, naming.native(build_type, each)) for each in machines]
                text = text[:start] + ",\n".join(copies) + text[one.end:]
    return text


def own_folders(text: str, conan: Iterable[str]) -> str:
    """The presets named like a folder Conan writes to get one of their own. Windows and macOS
    don't tell debug from Debug."""
    taken = {folder.lower() for folder in conan} | {build_type.lower() for build_type in TYPES}
    text = text.replace(OWN_FOLDER, "")
    for each in reversed(blocks(text, "configurePresets")):
        name = str(each.data.get("name", ""))
        if name.lower() in taken and not each.data.get("hidden"):
            body = re.sub(r'("name": "[^"]*",[ \t]*\n)', lambda match: match.group(1) + OWN_FOLDER,
                          text[each.start:each.end], count=1)
            text = text[:each.start] + body + text[each.end:]
    return text


def add_machine(text: str, naming: Names, machine: Machine) -> str:
    """The presets of one more kind of machine, after the others."""
    for build_type in TYPES:
        base, name = native_base(naming, build_type), naming.native(build_type, machine)
        others = [each.data["name"] for each in blocks(text, "configurePresets")
                  if each.data.get("inherits") == base and "condition" in each.data]
        text = put_in(text, "configurePresets", [machine_preset(naming, build_type, machine)], (others or [base])[-1])
        for key in SECTIONS[1:]:
            there = [each for each in blocks(text, key) if each.data.get("name") in others]
            if there:
                start = text.rfind("\n", 0, there[-1].start) + 1
                copy = _swap_name(text[start:there[-1].end], there[-1].data["name"], name)
                text = put_in(text, key, [copy], there[-1].data["name"])
    return text


def rename(text: str, old: Names, new: Names, targets: Iterable[str], conan: Iterable[str] = ()) -> str:
    """The file with its presets called by another pattern. `targets` are the project's cross targets,
    `conan` the folders in build/ that Conan writes their packages' files to."""
    both = [(old.cross(target, each), new.cross(target, each)) for target in targets for each in TYPES]
    wanted = [name for _old, name in both] + [new.native(each, machine) for each in TYPES
                                              for machine in (distinct(new) if new.machines else [None])]
    twice = sorted({name for name in wanted if wanted.count(name) > 1 or name == HOST_TOOLS})
    if twice:
        raise PresetError(f"two presets would be called {twice[0]}")
    pks = {name for name, _new in both} | {native_base(old, each) for each in TYPES} | {
        old.native(each, machine) for each in TYPES for machine in (distinct(old) if old.machines else [None])}
    own = {each.data.get("name") for key in SECTIONS for each in blocks(text, key)} - pks
    taken = sorted(own & set(wanted))
    if taken:
        raise PresetError(f"the file has a preset {taken[0]} of your own")
    text = renamed(to_plain(text, old), dict(both))
    return set_vendor(own_folders(from_plain(text, new), conan), new.pattern)
