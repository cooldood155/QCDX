"""The CMake generator a build tree uses: the low-level build system CMake
writes for (CMake itself is always the meta build system).

    CMakePresets.json  "generator" of the "base" preset: the project's default
    pk build -G NAME   this build tree's, remembered in its CMake cache like
                       every other option until changed again

A multi-config generator (Ninja Multi-Config, Visual Studio, Xcode) still
gets one build tree per build type here: pk sets CMAKE_CONFIGURATION_TYPES to
that one type and passes --config / -C, so pk run, test, install and stage
work the same with every generator, and binaries stay in <tree>/bin. The
presets say the same (set_project()), for 'cmake --build --preset NAME', an
IDE and 'pk verify'.

Conan always builds the dependencies with a single-config generator (the
profiles' tools.cmake.cmaketoolchain:generator), so its output stays one
folder per build type, where the presets look for it.

The Visual Studio generators pick MSVC (or clang-cl: pk sets the ClangCL
toolset), Xcode its own clang; NMake and Ninja with MSVC-style compilers get
Visual Studio's environment from pk (msvc.py).
"""

from __future__ import annotations

import json
import os
import re
from typing import Dict, List, Optional, Tuple

# generator -> the tool it needs on PATH
SINGLE: Dict[str, str] = {
    "Ninja": "ninja",
    "Unix Makefiles": "make",
    "MinGW Makefiles": "mingw32-make",
    "MSYS Makefiles": "make",
    "NMake Makefiles": "nmake",
}
MULTI: Dict[str, str] = {
    "Ninja Multi-Config": "ninja",
    "Xcode": "xcodebuild",
}
VISUAL_STUDIO = re.compile(r"^Visual Studio \d+ \d{4}$")

ALIASES: Dict[str, str] = {
    "ninja": "Ninja",
    "make": "Unix Makefiles", "makefiles": "Unix Makefiles", "unix": "Unix Makefiles",
    "mingw": "MinGW Makefiles", "mingw-make": "MinGW Makefiles",
    "msys": "MSYS Makefiles", "msys-make": "MSYS Makefiles",
    "nmake": "NMake Makefiles",
    "multi": "Ninja Multi-Config", "ninja-multi": "Ninja Multi-Config", "ninja-multi-config": "Ninja Multi-Config",
    "xcode": "Xcode",
    "vs": "Visual Studio 17 2022", "vs2022": "Visual Studio 17 2022", "msbuild": "Visual Studio 17 2022",
    "vs2026": "Visual Studio 18 2026", "vs2019": "Visual Studio 16 2019",
}

# Every generator but these is accepted, and only these have been built with
# by QCDX's tests and CI so far.
TESTED = ("Ninja", "Unix Makefiles", "Ninja Multi-Config", "NMake Makefiles", "Xcode", "Visual Studio 17 2022")


def known() -> List[str]:
    return [*SINGLE, *MULTI, "Visual Studio 17 2022", "Visual Studio 18 2026"]


def resolve(name: str) -> Optional[str]:
    """CMake's spelling of a generator: its own name in any case, or a short
    alias (make, mingw, multi, vs ...)."""
    wanted = name.strip()
    for generator in [*SINGLE, *MULTI]:
        if generator.lower() == wanted.lower():
            return generator
    if VISUAL_STUDIO.match(wanted):
        return wanted
    return ALIASES.get(wanted.lower().replace("_", "-").replace(" ", "-"))


def is_visual_studio(generator: str) -> bool:
    return bool(VISUAL_STUDIO.match(generator))


def is_multi(generator: str) -> bool:
    return generator in MULTI or bool(VISUAL_STUDIO.match(generator))


def tool(generator: str) -> str:
    if VISUAL_STUDIO.match(generator):
        return "msbuild"
    return {**SINGLE, **MULTI}.get(generator, "")


def conan_generator(generator: str) -> str:
    """What Conan builds the dependencies with for this project generator."""
    return generator if generator in SINGLE else "Ninja"


def preset_generator(root: str, preset: str) -> str:
    """The "generator" a configure preset ends up with, through "inherits"."""
    try:
        with open(os.path.join(root, "CMakePresets.json"), encoding="utf-8", errors="surrogateescape") as file:
            presets = {item.get("name"): item for item in json.load(file).get("configurePresets", [])}
    except (OSError, ValueError, AttributeError):
        return ""
    seen = set()

    def walk(name: str) -> str:
        if name in seen or name not in presets:
            return ""
        seen.add(name)
        item = presets[name]
        if item.get("generator"):
            return str(item["generator"])
        parents = item.get("inherits", [])
        for parent in [parents] if isinstance(parents, str) else parents:
            found = walk(parent)
            if found:
                return found
        return ""

    return walk(preset)


def build_types(text: str) -> Dict[str, str]:
    """{configure preset: its CMAKE_BUILD_TYPE}, through "inherits"."""
    try:
        presets = {item.get("name"): item for item in json.loads(text).get("configurePresets", [])}
    except (AttributeError, ValueError):
        return {}

    def walk(name: str, seen: tuple = ()) -> str:
        if name in seen or name not in presets:
            return ""
        value = (presets[name].get("cacheVariables") or {}).get("CMAKE_BUILD_TYPE")
        if isinstance(value, dict):
            value = value.get("value")
        parents = presets[name].get("inherits", [])
        for parent in [parents] if isinstance(parents, str) else parents:
            value = value or walk(parent, (*seen, name))
        return str(value or "")

    return {name: walk(name) for name in presets}


def section(text: str, key: str) -> Tuple[int, int]:
    """Where the list "key": [...] of CMakePresets.json starts and ends."""
    found = re.search(rf'"{key}"\s*:\s*\[', text)
    if not found:
        return 0, 0
    depth = 0
    for token in re.finditer(r'"(?:\\.|[^"\\])*"|[\[\]]', text[found.end() - 1:]):
        depth += {"[": 1, "]": -1}.get(token.group(), 0)
        if not depth:
            return found.start(), found.end() - 1 + token.end()
    return 0, 0


def fit_presets(text: str, generator: str) -> str:
    """CMakePresets.json's text with the one type a multi-config generator's tree
    builds: in the configure presets (CMAKE_CONFIGURATION_TYPES) and in the
    build and test presets ("configuration"). Other generators need neither."""
    multi = is_multi(generator)
    types = build_types(text)
    text = re.sub(r'("CMAKE_BUILD_TYPE":[ \t]*"([^"]*)")(?:,\s*"CMAKE_CONFIGURATION_TYPES":[ \t]*"\2")?',
                  lambda m: m.group(1) + (f', "CMAKE_CONFIGURATION_TYPES": "{m.group(2)}"' if multi else ""), text)

    def configured(match: "re.Match[str]") -> str:
        build_type = types.get(match.group(2), "")
        if not build_type or match.group(3) not in (None, build_type):
            return match.group(0)
        return match.group(1) + (f', "configuration": "{build_type}"' if multi else "")

    for key in ("buildPresets", "testPresets"):
        start, end = section(text, key)
        text = text[:start] + re.sub(r'("configurePreset":[ \t]*"([^"]*)")(?:,\s*"configuration":[ \t]*"([^"]*)")?',
                                     configured, text[start:end]) + text[end:]
    return text


def set_project(root: str, profiles: str, generator: str) -> List[str]:
    """The project's default: the base preset's "generator" with what the
    presets need for it, and the generator Conan builds the dependencies with
    in every profile."""
    changed = []
    presets = os.path.join(root, "CMakePresets.json")
    try:
        with open(presets, encoding="utf-8", errors="surrogateescape") as file:
            text = file.read()
    except OSError:
        text = ""
    new = re.sub(r'("name": "base",\s*\n\s*"hidden": true,\s*\n\s*"generator": )"[^"]*"',
                 lambda m: f'{m.group(1)}"{generator}"', text, count=1)
    new = fit_presets(new, generator)
    if new != text:
        with open(presets, "w", encoding="utf-8", errors="surrogateescape", newline="\n") as file:
            file.write(new)
        changed.append(presets)

    conan = conan_generator(generator)
    try:
        names = sorted(os.listdir(profiles))
    except OSError:
        names = []
    for name in names:
        path = os.path.join(profiles, name)
        if not os.path.isfile(path):
            continue
        with open(path, encoding="utf-8", errors="surrogateescape") as file:
            text = file.read()
        new = re.sub(r"^(tools\.cmake\.cmaketoolchain:generator=).*$", lambda m: m.group(1) + conan, text,
                     flags=re.MULTILINE)
        if new != text:
            with open(path, "w", encoding="utf-8", errors="surrogateescape", newline="\n") as file:
                file.write(new)
            changed.append(path)
    return changed
