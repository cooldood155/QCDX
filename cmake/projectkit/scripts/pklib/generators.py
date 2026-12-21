"""The CMake generator a build tree uses: the low-level build system CMake
writes for (CMake itself is always the meta build system).

    CMakePresets.json  "generator" of the "base" preset: the project's default
    pk build -G NAME   this build tree's, remembered in its CMake cache like
                       every other option until changed again

A multi-config generator (Ninja Multi-Config, Visual Studio, Xcode) still
gets one build tree per build type here: pk sets CMAKE_CONFIGURATION_TYPES to
that one type and passes --config / -C, so pk run, test, install and stage
work the same with every generator, and binaries stay in <tree>/bin.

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
from typing import Dict, List, Optional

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
        with open(os.path.join(root, "CMakePresets.json"), encoding="utf-8") as file:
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


def set_project(root: str, profiles: str, generator: str) -> List[str]:
    """The project's default: the base preset's "generator", and the
    generator Conan builds the dependencies with in every profile."""
    changed = []
    presets = os.path.join(root, "CMakePresets.json")
    try:
        with open(presets, encoding="utf-8") as file:
            text = file.read()
    except OSError:
        text = ""
    new = re.sub(r'("name": "base",\s*\n\s*"hidden": true,\s*\n\s*"generator": )"[^"]*"',
                 lambda m: f'{m.group(1)}"{generator}"', text, count=1)
    if new != text:
        with open(presets, "w", encoding="utf-8", newline="\n") as file:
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
        with open(path, encoding="utf-8") as file:
            text = file.read()
        new = re.sub(r"^(tools\.cmake\.cmaketoolchain:generator=).*$", lambda m: m.group(1) + conan, text,
                     flags=re.MULTILINE)
        if new != text:
            with open(path, "w", encoding="utf-8", newline="\n") as file:
                file.write(new)
            changed.append(path)
    return changed
