"""The package manager a project's dependencies come from.

    deps.json   "manager": "conan" (the default when it's missing), "fetch"
                or "system"

conan   Conan installs every package before CMake configures: profiles/, the
        presets' conan_toolchain.cmake, conan.lock, conanfile.py.
fetch   CMake downloads each package's source while it configures
        (FetchContent), from the package's "fetch" entry in deps.json. The git
        tag or the archive's sha256 is the pin, so there is nothing to lock or
        install.
system  CMake finds what the system already has (find_package). Nothing is
        downloaded; the system's package manager installs it.

deps.json stays the one place packages are declared: its "cmake" section
(package, targets) is what every manager finds and links. Cross builds,
'pk verify', 'pk package' and 'pk release' still need Conan, and so do the
'pk dep' commands but 'switch'.

'pk dep switch MANAGER' moves a project from one to another: it writes
"manager", fills in the "fetch" entries QCDX knows, and adds or drops the
native presets' Conan toolchain.
"""

from __future__ import annotations

import json
import os
import re
from typing import Dict, List, Tuple

MANAGERS = ("conan", "fetch", "system")
DEFAULT = "conan"

MEANING = {
    "conan": "Conan installs them first",
    "fetch": "CMake fetches their sources while configuring",
    "system": "CMake finds what the system has",
}

# Where QCDX knows to fetch a package from; the tag matches the version the
# template's conan.lock pins. module_path goes on CMAKE_MODULE_PATH (Catch2's
# 'include(Catch)').
KNOWN_FETCH: Dict[str, Dict[str, str]] = {
    "catch2": {"git": "https://github.com/catchorg/Catch2.git", "tag": "v3.8.1", "module_path": "extras"},
    "gtest": {"git": "https://github.com/google/googletest.git", "tag": "v1.17.0"},
    "doctest": {"git": "https://github.com/doctest/doctest.git", "tag": "v2.5.3", "module_path": "scripts/cmake"},
}

TYPES = ("Debug", "Release", "RelWithDebInfo", "MinSizeRel")
TOOLCHAIN = '"toolchainFile": "${{sourceDir}}/build/{type}/generators/conan_toolchain.cmake",'


class ManagerError(Exception):
    pass


def manifest_path(root: str) -> str:
    return os.path.join(root, "deps.json")


def read(root: str) -> str:
    try:
        with open(manifest_path(root), encoding="utf-8") as file:
            data = json.load(file)
    except (OSError, ValueError):
        return DEFAULT
    manager = data.get("manager", DEFAULT) if isinstance(data, dict) else DEFAULT
    return manager if manager in MANAGERS else DEFAULT


def write_text(path: str, text: str) -> None:
    with open(path, "w", encoding="utf-8", newline="\n") as file:
        file.write(text)


def set_presets(path: str, conan: bool) -> bool:
    """Adds (conan) or drops the Conan toolchain of the native build type
    presets (debug-base ... minsizerel-base). Cross presets keep theirs: cross
    builds need Conan. False when nothing changed."""
    try:
        with open(path, encoding="utf-8") as file:
            text = file.read()
    except OSError:
        return False
    before = text
    for build_type in TYPES:
        line = TOOLCHAIN.format(type=build_type)
        block = re.compile(rf'("name": "{build_type.lower()}-base",\r?\n([ \t]*)"hidden": true,\r?\n)'
                           rf'([ \t]*{re.escape(line)}\r?\n)?')
        if conan:
            text = block.sub(lambda m, line=line: m.group(1) + (m.group(3) or f"{m.group(2)}{line}\n"), text)
        else:
            text = block.sub(lambda m: m.group(1), text)
    if text == before:
        return False
    write_text(path, text)
    return True


def switch(root: str, presets: str, manager: str) -> Tuple[List[str], List[str]]:
    """Moves the project to `manager`; returns what changed and the packages
    that still need a "fetch" entry by hand."""
    if manager not in MANAGERS:
        raise ManagerError(f"'{manager}' is not a package manager QCDX knows: {', '.join(MANAGERS)}")
    path = manifest_path(root)
    try:
        with open(path, encoding="utf-8") as file:
            data = json.load(file)
    except OSError:
        data = {"schema": 1, "packages": {}}
    except ValueError as error:
        raise ManagerError(f"deps.json is not valid JSON: {error}") from error

    ordered = {"schema": data.get("schema", 1)}
    if manager != DEFAULT:
        ordered["manager"] = manager
    ordered.update((key, value) for key, value in data.items() if key not in ("schema", "manager"))
    data = ordered

    unknown = []
    if manager == "fetch":
        for name, entry in data.get("packages", {}).items():
            if not isinstance(entry, dict) or entry.get("kind") == "tool" or not entry.get("cmake"):
                continue
            if "fetch" not in entry:
                if name in KNOWN_FETCH:
                    entry["fetch"] = dict(KNOWN_FETCH[name])
                else:
                    unknown.append(name)

    changed = []
    text = json.dumps(data, indent=2) + "\n"
    try:
        with open(path, encoding="utf-8") as file:
            old = file.read()
    except OSError:
        old = ""
    if text != old:
        write_text(path, text)
        changed.append(path)
    if set_presets(presets, manager == "conan"):
        changed.append(presets)
    return changed, unknown
