"""The compiler a build tree uses, picked on purpose instead of from PATH or
CC:

    pk build --toolchain=clang          this tree; it remembers it
    PK_TOOLCHAIN=gcc-14                 the project's default (pk.conf)
    build.toolchain in ~/.pk/config     your default, for every project

NAME is gcc, clang, cc, a versioned one (gcc-14, clang-18), or a path to the
C compiler; the C++ compiler is its sibling (g++, clang++, c++, same suffix
and folder). msvc (or cl), clang-cl and icx are the compilers whose one
program compiles both (icx's C++ is icpx off Windows); on Windows they need
Visual Studio's environment, which pk loads itself (msvc.py). Without any of
them nothing changes: Conan's detection (CC, CXX, then the first compiler)
or the MSYS2 environment decides, as before.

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
    kind: str = ""  # gcc, clang, apple-clang, msvc, clang-cl, intel, intel-cl ('' until known)


# The compilers whose driver speaks MSVC's options and links MSVC's runtime.
MSVC_KINDS = ("msvc", "clang-cl", "intel-cl")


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


def msvc_family(name: str) -> str:
    """'msvc', 'clang-cl', 'intel-cl' or 'intel' for those names (or a path to
    their program), '' for every other compiler."""
    base = os.path.basename(name.strip().replace("\\", "/")).lower()
    if base.endswith(".exe"):
        base = base[:-4]
    if base in ("msvc", "cl"):
        return "msvc"
    if re.match(r"^clang-cl(-\d+)?$", base):
        return "clang-cl"
    if base in ("icx", "icx-cl", "icpx"):
        return "intel-cl" if os.name == "nt" and base != "icpx" else "intel"
    return ""


def _find(program: str) -> str:
    if os.path.dirname(program):
        return program if os.path.isfile(program) else (shutil.which(program) or "")
    found = shutil.which(program)
    if found:
        return found
    from . import tools

    return tools.find(program) or ""


def resolve(name: str) -> Toolchain:
    """The C and C++ compilers of NAME, both on PATH (or at the given path)."""
    wanted = name.strip()
    if not wanted:
        raise ToolchainError("an empty toolchain name")
    family = msvc_family(wanted)
    if family:
        base = os.path.basename(wanted.replace("\\", "/")).lower()
        folder = wanted[:len(wanted) - len(os.path.basename(wanted))]
        if family == "msvc":
            cc = cxx = folder + "cl" if base == "msvc" else wanted
        elif family == "intel":
            cc, cxx = folder + "icx", folder + "icpx"
        else:
            cc = cxx = wanted
        found_cc, found_cxx = _find(cc), _find(cxx)
        if not found_cc:
            where = " (Visual Studio's environment has it: pk loads it on Windows)" if family != "intel" else ""
            raise ToolchainError(f"no '{os.path.basename(cc)}' on PATH{where}")
        if not found_cxx:
            raise ToolchainError(f"'{cc}' is there, but its C++ compiler '{cxx}' is not on PATH")
        return Toolchain(wanted, found_cc.replace("\\", "/"), found_cxx.replace("\\", "/"), family)
    cc = wanted
    cxx = cxx_for(cc)
    found_cc = shutil.which(cc)
    found_cxx = shutil.which(cxx)
    if not found_cc:
        raise ToolchainError(f"no C compiler '{cc}' on PATH")
    if not found_cxx:
        raise ToolchainError(f"'{cc}' is there, but its C++ compiler '{cxx}' is not on PATH")
    return Toolchain(wanted, found_cc.replace("\\", "/"), found_cxx.replace("\\", "/"))


def kind_of(toolchain: Toolchain, version_text: str) -> str:
    """The toolchain's kind: its own for the MSVC-style ones, else from what
    'cc --version' printed."""
    if toolchain.kind:
        return toolchain.kind
    text = version_text.lower()
    if "apple" in text:
        return "apple-clang"
    return "clang" if "clang" in text else "gcc"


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


def windows_default(nt: bool, env, have) -> str:
    """The compiler a build with no --toolchain gets from a Windows shell
    outside MSYS2 (PowerShell, cmd): the gcc or clang on PATH, which CMake
    takes when Visual Studio's cl isn't there, named for Conan too, whose own
    detection would take Visual Studio's MSVC instead. '' leaves it to
    detection: MSYS2 (MSYSTEM), CC set, a Developer Prompt (cl on PATH), or no
    such compiler."""
    if not nt or env.get("MSYSTEM") or env.get("CC") or have("cl"):
        return ""
    return next((name for name in ("gcc", "clang") if have(name)), "")
