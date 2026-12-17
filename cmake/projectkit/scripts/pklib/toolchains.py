"""The compiler a build tree uses, picked on purpose instead of from PATH or
CC:

    pk build --toolchain=clang          this tree; it remembers it
    PK_TOOLCHAIN=gcc-14                 the project's default (pk.conf)
    build.toolchain in ~/.pk/config     your default, for every project

NAME is gcc, clang, cc, a versioned one (gcc-14, clang-18), or a path to the
C compiler; the C++ compiler is its sibling (g++, clang++, c++, same suffix
and folder). Without any of them nothing changes: Conan's detection (CC,
CXX, then the first compiler) or the MSYS2 environment decides, as before.

Conan gets the pair through PK_CC/PK_CXX, which the native profile reads (it
detects that compiler's version and sets tools.build:compiler_executables);
CMake gets them as CMAKE_C_COMPILER/CMAKE_CXX_COMPILER.
"""

from __future__ import annotations

import os
import re
import shutil
from typing import NamedTuple, Optional


class Toolchain(NamedTuple):
    name: str
    cc: str
    cxx: str


class ToolchainError(Exception):
    pass


def cxx_for(cc: str) -> str:
    base = os.path.basename(cc)
    stem, ext = os.path.splitext(base) if base.lower().endswith(".exe") else (base, "")
    match = re.match(r"^(.*?)(clang|gcc|cc)((?:-\d+(?:\.\d+)*)?)$", stem)
    if not match:
        raise ToolchainError(f"'{cc}' is not a gcc, clang or cc compiler, so its C++ compiler is unknown")
    prefix, kind, suffix = match.groups()
    cxx = {"clang": "clang++", "gcc": "g++", "cc": "c++"}[kind]
    return cc[:len(cc) - len(base)] + f"{prefix}{cxx}{suffix}{ext}"


def resolve(name: str) -> Toolchain:
    """The C and C++ compilers of NAME, both on PATH (or at the given path)."""
    wanted = name.strip()
    if not wanted:
        raise ToolchainError("an empty toolchain name")
    cc = wanted
    cxx = cxx_for(cc)
    found_cc = shutil.which(cc)
    found_cxx = shutil.which(cxx)
    if not found_cc:
        raise ToolchainError(f"no C compiler '{cc}' on PATH")
    if not found_cxx:
        raise ToolchainError(f"'{cc}' is there, but its C++ compiler '{cxx}' is not on PATH")
    return Toolchain(wanted, found_cc.replace("\\", "/"), found_cxx.replace("\\", "/"))


def same_compiler(cached: str, wanted: str) -> bool:
    """Whether a tree's cached CMAKE_CXX_COMPILER is the wanted one, the way
    CMake compares them: another path to the same file (/usr/bin/c++ and
    /usr/bin/clang++ on macOS) still makes CMake throw its cache away."""
    if not cached:
        return False
    return os.path.normcase(os.path.normpath(cached)) == os.path.normcase(os.path.normpath(wanted))


def user_default(home: Optional[str] = None) -> str:
    """build.toolchain in ~/.pk/config (PK_HOME moves it)."""
    folder = home or os.environ.get("PK_HOME") or os.path.join(os.path.expanduser("~"), ".pk")
    try:
        with open(os.path.join(folder, "config"), encoding="utf-8") as file:
            for line in file:
                key, sep, value = line.strip().partition("=")
                if sep and key.strip() == "build.toolchain":
                    return value.strip().strip("\"'")
    except OSError:
        pass
    return ""
