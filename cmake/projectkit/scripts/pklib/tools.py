"""Where pk finds the tools it runs (cmake, ctest, ninja, conan, git,
clang-format, ...), in this order:

  PK_<TOOL>        an environment variable naming the tool or its path:
                   PK_CMAKE, PK_CTEST, PK_NINJA, PK_CONAN, PK_GIT, PK_MAKE,
                   PK_CLANG_FORMAT, PK_CLANG_TIDY, PK_CPPCHECK, PK_CCACHE, ...
  next to cmake    ctest and cpack come from the folder cmake came from, so
                   one CMake's ctest never runs another's tests
  PATH             as always
  clang-format-NN  the newest versioned name on PATH (Debian, Ubuntu)
  known places     where installers put tools without adding them to PATH:
                   the Python running pk (pip/pipx's cmake, ninja, conan),
                   ~/.local/bin, Homebrew (llvm is keg-only), MacPorts,
                   CMake.app, /snap/bin, /usr/lib/llvm-*/bin, Program Files
                   (CMake, LLVM, Git, Cppcheck), the CMake and Ninja that
                   Visual Studio carries, Scoop, Chocolatey, WinGet

setup_path() puts the folders of tools found outside PATH on PATH, so what pk
runs (Conan builds with cmake, CMake runs ninja) finds the same tools. A
PK_<TOOL> folder goes first, a known place last: tools on PATH still win.

Standard library only; imports nothing from pklib.
"""

from __future__ import annotations

import glob
import os
import re
import shutil
import sys
from functools import lru_cache
from typing import Dict, List, Optional, Tuple

SIBLINGS = {"ctest": "cmake", "cpack": "cmake"}
VERSIONED = ("clang-format", "clang-tidy", "clangd", "clang", "clang++", "run-clang-tidy")
# What setup_path() makes reachable: the tools pk, Conan and CMake run.
PK_TOOLS = ("cmake", "ctest", "ninja", "conan", "git", "make", "clang-format", "clang-tidy", "cppcheck", "ccache",
            "valgrind", "pkg-config")


def variable(tool: str) -> str:
    """PK_CMAKE, PK_CLANG_FORMAT, PK_CXX for c++ ..."""
    return "PK_" + re.sub(r"[^A-Z0-9]", "_", tool.upper().replace("++", "XX"))


def _expand(pattern: str) -> List[str]:
    pattern = os.path.expandvars(os.path.expanduser(pattern))
    if "$" in pattern or "%" in pattern:  # a variable that is not set
        return []
    found = glob.glob(pattern) if any(char in pattern for char in "*?[") else [pattern]
    return sorted((path for path in found if os.path.isdir(path)), key=_version_key, reverse=True)


def _version_key(path: str) -> Tuple[int, ...]:
    return tuple(int(number) for number in re.findall(r"\d+", path)) or (0,)


def known_places() -> List[str]:
    """Folders installers put tools in without putting them on PATH, for this
    system only (no Windows folders on Linux or macOS, and the other way
    round); folders that do not exist are left out."""
    places = [os.path.dirname(os.path.abspath(sys.executable))]
    if os.name == "nt":
        places.append(os.path.join(os.path.dirname(os.path.abspath(sys.executable)), "Scripts"))
        patterns = [
            "%USERPROFILE%/.local/bin",
            "%ProgramFiles%/CMake/bin", "%ProgramFiles(x86)%/CMake/bin",
            "%ProgramFiles%/LLVM/bin", "%ProgramFiles%/Git/cmd", "%ProgramFiles%/Cppcheck",
            "%ProgramFiles%/Microsoft Visual Studio/*/*/Common7/IDE/CommonExtensions/Microsoft/CMake/CMake/bin",
            "%ProgramFiles%/Microsoft Visual Studio/*/*/Common7/IDE/CommonExtensions/Microsoft/CMake/Ninja",
            "%ProgramFiles(x86)%/Microsoft Visual Studio/*/*/Common7/IDE/CommonExtensions/Microsoft/CMake/CMake/bin",
            "%ProgramFiles(x86)%/Microsoft Visual Studio/*/*/Common7/IDE/CommonExtensions/Microsoft/CMake/Ninja",
            "%USERPROFILE%/scoop/shims", "%ChocolateyInstall%/bin", "%ProgramData%/chocolatey/bin",
            "%LOCALAPPDATA%/Microsoft/WinGet/Links",
            "%APPDATA%/Python/Python3*/Scripts", "%LOCALAPPDATA%/Programs/Python/Python3*/Scripts",
        ]
    elif sys.platform == "darwin":
        patterns = ["~/.local/bin", "/opt/homebrew/bin", "/usr/local/bin", "/opt/local/bin",
                    "/Applications/CMake.app/Contents/bin", "/opt/homebrew/opt/llvm/bin", "/usr/local/opt/llvm/bin",
                    "~/Library/Python/3.*/bin"]
    else:
        patterns = ["~/.local/bin", "/usr/local/bin", "/snap/bin", "/home/linuxbrew/.linuxbrew/bin",
                    "~/.linuxbrew/bin", "/usr/lib/llvm-*/bin"]
    for pattern in patterns:
        places += _expand(pattern)
    seen, unique = set(), []
    for place in places:
        key = os.path.normcase(os.path.abspath(place))
        if key not in seen:
            seen.add(key)
            unique.append(place)
    return unique


def _in(folder: str, tool: str) -> Optional[str]:
    found = shutil.which(tool, path=folder)
    return os.path.normpath(found) if found else None


def _which(tool: str) -> Optional[str]:
    found = shutil.which(tool)
    return os.path.normpath(found) if found else None


def _versioned(tool: str) -> Optional[str]:
    """clang-format-19 for clang-format: the newest one on PATH."""
    best: Tuple[Tuple[int, ...], str] = ((-1,), "")
    pattern = re.compile(re.escape(tool) + r"-(\d+)(?:\.exe)?$", re.IGNORECASE)
    for folder in os.environ.get("PATH", "").split(os.pathsep):
        try:
            names = os.listdir(folder)
        except OSError:
            continue
        for name in names:
            match = pattern.match(name)
            if match:
                key = (int(match.group(1)),)
                path = os.path.join(folder, name)
                if key > best[0] and os.access(path, os.X_OK):
                    best = (key, path)
    return best[1] or None


@lru_cache(maxsize=None)
def lookup(tool: str) -> Tuple[Optional[str], str]:
    """(path, where it came from) of a tool; (None, why) when not found."""
    override = os.environ.get(variable(tool), "").strip()
    if override:
        found = _which(override) if not os.path.dirname(override) else \
            (os.path.normpath(override) if os.path.isfile(override) else _which(override))
        if found:
            return found, variable(tool)
        return None, f"{variable(tool)}={override} is not a program"
    on_path = _which(tool)
    if tool in SIBLINGS:
        partner, _ = lookup(SIBLINGS[tool])
        if partner:
            found = _in(os.path.dirname(partner), tool)
            if found:
                same = on_path and os.path.normcase(on_path) == os.path.normcase(found)
                return found, "PATH" if same else f"next to {SIBLINGS[tool]}"
    if on_path:
        return on_path, "PATH"
    if tool in VERSIONED:
        found = _versioned(tool)
        if found:
            return found, "PATH, versioned"
    for folder in known_places():
        found = _in(folder, tool)
        if found:
            return found, folder
    return None, "not found"


def find(tool: str) -> Optional[str]:
    """The tool's path, or None. A name with a folder in it is checked as it is."""
    if os.path.dirname(tool):
        return tool if os.path.isfile(tool) else shutil.which(tool)
    return lookup(tool)[0]


def where(tool: str) -> str:
    """Where find() found the tool: 'PATH', 'PK_CMAKE', 'next to cmake', a
    folder, or why it did not."""
    return lookup(tool)[1]


def bad_overrides() -> List[str]:
    """PK_<TOOL> variables of pk's tools that name nothing."""
    found = []
    for tool in PK_TOOLS:
        path, why = lookup(tool)
        if path is None and why.startswith("PK_"):
            found.append(why)
    return found


def setup_path(env: Optional[Dict[str, str]] = None) -> List[str]:
    """Puts the folders of pk's tools that are not on PATH on it (env, default
    os.environ); returns the folders added."""
    env = os.environ if env is None else env
    paths = env.get("PATH", "").split(os.pathsep)
    keys = {os.path.normcase(os.path.abspath(path)) for path in paths if path}
    first: List[str] = []
    last: List[str] = []
    for tool in PK_TOOLS:
        path, why = lookup(tool)
        if not path or why in ("PATH", "PATH, versioned", "next to cmake"):
            continue
        folder = os.path.dirname(os.path.abspath(path))
        key = os.path.normcase(folder)
        if key in keys:
            continue
        keys.add(key)
        (first if why.startswith("PK_") else last).append(folder)
    if first or last:
        env["PATH"] = os.pathsep.join(first + [path for path in paths if path] + last)
    return first + last
