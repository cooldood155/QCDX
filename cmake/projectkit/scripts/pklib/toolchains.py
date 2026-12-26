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
from typing import NamedTuple, Optional, Tuple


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


def _which(program: str) -> str:
    """shutil.which(), which takes C:\\...\\gcc for gcc.exe only since Python 3.12.
    Windows' PATHEXT says .EXE and CMake .exe: a compiler whose name changes by
    a letter makes CMake throw the tree's cache away, your flags with it."""
    found = shutil.which(program) or ""
    if os.name == "nt":
        found = re.sub(r"\.exe$", ".exe", found or shutil.which(f"{program}.exe") or "", flags=re.IGNORECASE)
    return found.replace("\\", "/")


def _find(program: str) -> str:
    if os.path.dirname(program) and os.path.isfile(program):
        return program.replace("\\", "/")
    from . import tools

    return _which(program) or ("" if os.path.dirname(program) else (tools.find(program) or "").replace("\\", "/"))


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
        return Toolchain(wanted, found_cc, found_cxx, family)
    cc = wanted
    cxx = cxx_for(cc)
    found_cc = _which(cc)
    found_cxx = _which(cxx)
    if not found_cc:
        raise ToolchainError(f"no C compiler '{cc}' on PATH")
    if not found_cxx:
        raise ToolchainError(f"'{cc}' is there, but its C++ compiler '{cxx}' is not on PATH")
    return Toolchain(wanted, found_cc, found_cxx)


def kind_of(toolchain: Toolchain, version_text: str) -> str:
    """The toolchain's kind: its own for the MSVC-style ones, else from what
    'cc --version' printed."""
    if toolchain.kind:
        return toolchain.kind
    text = version_text.lower()
    if "apple" in text:
        return "apple-clang"
    return "clang" if "clang" in text else "gcc"


def detected() -> Tuple[str, str]:
    """The C compiler the native profile picks when nobody names one, and its kind; ('', '') without any."""
    from .common import capture, have, host_platform

    msystem = os.environ.get("MSYSTEM", "")
    if msystem.startswith("CLANG"):
        names = ["clang"]
    elif msystem:
        names = ["gcc"]
    else:
        names = [os.path.basename(word) for word in os.environ.get("CC", "").split()
                 if os.path.basename(word) not in ("ccache", "sccache", "distcc")][:1]
        names += ["clang", "cc", "gcc"] if host_platform() == "macos" else ["gcc", "clang", "cc"]
    tool = next((name for name in names if have(name)), "")
    if not tool:
        return "", ""
    text = capture([tool, "--version"], merge=True)[1].lower()
    return tool, "apple-clang" if "apple" in text else "clang" if "clang" in text else "gcc"


def same_compiler(cached: str, wanted: str) -> bool:
    """Whether a tree's cached CMAKE_CXX_COMPILER is the wanted one, the way
    CMake compares them, letter by letter: another path to the same file
    (/usr/bin/c++ and /usr/bin/clang++ on macOS, g++.EXE on Windows) still
    makes CMake throw its cache away."""
    return bool(cached) and os.path.normpath(cached) == os.path.normpath(wanted)


def user_default(home: Optional[str] = None) -> str:
    """build.toolchain in ~/.pk/config (PK_HOME moves it)."""
    folder = home or os.environ.get("PK_HOME") or os.path.join(os.path.expanduser("~"), ".pk")
    try:
        with open(os.path.join(folder, "config"), "rb") as file:
            data = file.read()
    except OSError:
        return ""
    # PowerShell's '>' saves UTF-16
    text = data.decode("utf-16" if data[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig", "replace")
    for line in text.splitlines():
        key, sep, value = line.strip().partition("=")
        if sep and key.strip() == "build.toolchain":
            return value.strip().strip("\"'")
    return ""


def windows_default(nt: bool, env, have) -> str:
    """The compiler a build with no --toolchain gets from a Windows shell
    outside MSYS2 (PowerShell, cmd): the gcc or clang on PATH, which CMake
    takes when Visual Studio's cl isn't there, named for Conan too, whose own
    detection would take Visual Studio's MSVC instead. '' leaves it to
    detection: MSYS2 (MSYSTEM), CC or CXX set, a Developer Prompt (cl on PATH),
    or no such compiler."""
    if not nt or env.get("MSYSTEM") or env.get("CC") or env.get("CXX") or have("cl"):
        return ""
    return next((name for name in ("gcc", "clang") if have(name)), "")
