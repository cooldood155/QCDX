"""Registry of every target the ProjectKit verify script knows how to verify.

Record fields: name, kind, os, arch, env, probe, description
  os     host OS family required: linux, macos, windows, any
  arch   host arch required: x86_64, armv8, any
  env    MSYS2 environment required (MSYSTEM value), or "-"
  probe  executable that must be on PATH, or "-"; a cross target's C++
         compiler has to be there with it (missing_compiler)

A target is only reported as runnable when every field it names is satisfied,
an environment you don't have installed shows up as such rather than being
attempted and failing. The "possible" mode checks only os and arch.
"""

from __future__ import annotations

import os
import re
from typing import Dict, List, Optional, Tuple, Union

from . import crosses, presets, toolchains
from . import tree as pktree
from .common import capture, have, host_arch, host_platform, tool_env


def _cross(cross: "crosses.Cross") -> Tuple[str, ...]:
    system = {"musl": "linux", "ios": "macos"}.get(cross.family, "any")
    return f"cross-{cross.name}", "cross", system, "any", "-", cross.compiler, f"Cross to {cross.about}"


RECORDS = (
    ("linux-x86_64", "native", "linux", "x86_64", "-", "-", "Linux x86_64, native toolchain"),
    ("linux-armv8", "native", "linux", "armv8", "-", "-", "Linux armv8, native toolchain"),
    ("macos-x86_64", "native", "macos", "x86_64", "-", "-", "macOS x86_64, Apple Clang"),
    ("macos-armv8", "native", "macos", "armv8", "-", "-", "macOS armv8, Apple Clang"),
    ("windows-ucrt64", "native", "windows", "x86_64", "UCRT64", "gcc",
     "Windows x86_64, MSYS2 UCRT64 (GCC, UCRT)"),
    ("windows-clang64", "native", "windows", "x86_64", "CLANG64", "clang",
     "Windows x86_64, MSYS2 CLANG64 (Clang, libc++)"),
    ("windows-clangarm64", "native", "windows", "armv8", "CLANGARM64", "clang",
     "Windows armv8, MSYS2 CLANGARM64 (Clang, libc++)"),
    *(_cross(crosses.find(name)) for name in crosses.STANDARD),
)

# Where profiles/aarch64-linux-android looks for the NDK
NDK = ("ANDROID_NDK_HOME", "ANDROID_NDK_ROOT", "ANDROID_NDK_LATEST_HOME")

DEFAULT_TYPE_STAGES = ["workflow", "library_matrix", "auto_discovery", "install", "consumer",
                       "cpack", "host_tools"]


def profiles(root: str) -> List[str]:
    """The names of the project's cross profiles."""
    folder = pktree.load_or_exit(root).path(root, "profiles")
    others = ("native", "standards", "default", os.environ.get("PK_NATIVE_PROFILE") or "native")
    return [name for name in (sorted(os.listdir(folder)) if os.path.isdir(folder) else ())
            if name not in others and not name.startswith(("ci-", ".")) and os.path.isfile(os.path.join(folder, name))]


def cross(name: str, root: str) -> "Optional[crosses.Cross]":
    """One of 'pk cross', or what the project's own profile of that name says."""
    known = crosses.find(name)
    if known is None and root and name in profiles(root):
        with open(pktree.profile(root, name), encoding="utf-8", errors="replace") as file:
            known = crosses.described(name, file.read())
    return known


def record(name: str, root: str = "") -> Optional[Tuple[str, ...]]:
    """The target of this name; with the project's root also one that only the project has."""
    for entry in RECORDS:
        if entry[0] == name:
            return entry
    word = name[len("cross-"):] if name.startswith("cross-") else ""
    known = cross(word, root) if word else None
    if known is None or crosses.find(word):
        return _cross(known) if known else None
    compiler = known.compiler if known.triple != word else "-"  # the profile names none
    return name, "cross", "any", "any", "-", compiler, f"Cross to {word} ({known.about})"


def here(root: str) -> List[Tuple[str, ...]]:
    """Every target this project can have: the native ones, and those it has a profile for."""
    names = profiles(root)
    added = [record(f"cross-{name}", root) for name in names if name not in crosses.STANDARD]
    return [entry for entry in RECORDS if entry[1] == "native" or entry[0][len("cross-"):] in names] + [
        entry for entry in added if entry]


def machine(name: str = "", compiler: str = "") -> "presets.Machine":
    """This machine as the presets' names have it; a target with a compiler of its own has that one."""
    entry = record(name)
    word = compiler or (entry[5] if entry and entry[1] == "native" else "-")
    if word == "-" and not compiler:
        word = {"apple-clang": "clang"}.get(toolchains.detected()[1], toolchains.detected()[1]) or "gcc"
    return presets.Machine(host_platform(), {"armv8": "arm64"}.get(host_arch(), host_arch()), word)


def missing_compiler(name: str, probe: str) -> str:
    """What a cross target's toolchain lacks here, or ''."""
    if "-linux-android" in name:
        variable = next((variable for variable in NDK if os.environ.get(variable)), "")
        if not variable:
            return f"no Android NDK ({NDK[0]} names its folder)"
        folder = os.environ[variable]
        found = os.path.isfile(os.path.join(folder, "build", "cmake", "android.toolchain.cmake"))
        return "" if found else f"no Android NDK in {folder} ({variable})"
    if probe == "xcrun":
        # The Command Line Tools have xcrun too, and no iOS SDK
        sdk = "iphonesimulator" if name.endswith("-simulator") else "iphoneos"
        return ("" if have(probe) and capture([probe, "--sdk", sdk, "--show-sdk-path"])[0] == 0
                else "no iOS SDK: it comes with Xcode")
    # Alpine's own compilers build for musl, under their own names
    if probe == "-":
        return ""  # the profile finds it
    names = [probe] + ([probe.replace("-linux-", "-alpine-linux-", 1)] if "-linux-musl" in probe else [])
    compiler = next((each for each in names if have(each)), "")
    if not compiler:
        return f"{probe} not on PATH"
    cxx = re.sub(r"gcc$", "g++", re.sub(r"clang$", "clang++", re.sub(r"emcc$", "em++", compiler)))
    return "" if have(cxx) else f"{cxx} not on PATH ({compiler} is there)"


def availability(name: str, root: str, mode: str = "strict") -> Optional[Tuple[bool, str]]:
    entry = record(name, root)
    if entry is None:
        return None
    _, kind, want_os, want_arch, want_env, probe, _ = entry

    if want_os != "any" and want_os != host_platform():
        return False, f"needs {want_os} host, this is {host_platform()}"
    if want_arch != "any" and want_arch != host_arch():
        return False, f"needs {want_arch} host, this is {host_arch()}"

    # os and arch are the only properties of the machine itself: everything below
    # is something you could install or a terminal you could open.
    if mode == "possible":
        return True, ""

    # PATH decides which MSYS2 environment builds: an MSYS2 launcher puts its own
    # bin first, and outside one (PowerShell, cmd, Git Bash) it is whichever bin
    # the user added. MSYSTEM alone proves nothing: Git Bash sets MINGW64.
    if want_env != "-" and tool_env(probe) != want_env:
        active = os.environ.get("MSYSTEM")
        shell = f", this shell is {active}" if active else ""
        return False, f"needs {want_env}'s {probe} first on PATH{shell}"

    if kind == "native" and probe != "-" and not have(probe):
        return False, f"{probe} not on PATH"

    if kind == "cross":
        missing = missing_compiler(name, probe)
        if missing:
            return False, missing
        triple = name[len("cross-"):]
        if not os.path.isfile(pktree.profile(root, triple)):
            return False, f"no {pktree.load_or_exit(root).rel('profiles', triple)}"

    return True, ""


def runnable(name: str, root: str, mode: str = "strict") -> bool:
    result = availability(name, root, mode)
    return bool(result and result[0])


def configure(name: str, root: str) -> Optional[Dict[str, Union[str, List[str]]]]:
    entry = record(name, root)
    if entry is None and not name.startswith("cross-"):
        return None
    settings: Dict[str, Union[str, List[str]]] = {
        "platform_label": entry[6] if entry else "",
        "build_profile": pktree.profile(root, "native"),
        "host_profile": "",
        "preset_prefix": "native",
        "library_types": ["STATIC", "SHARED", "STATIC+SHARED"],
        "required_tools": ["conan", "cmake", "ctest", "ninja", "git"],
        "setup_stages": ["environment", "clean_slate"],
        "type_stages": list(DEFAULT_TYPE_STAGES),
        "final_stages": ["reset"],
    }
    if name.startswith("cross-"):
        triple = name[len("cross-"):]
        settings.update({
            "host_profile": pktree.profile(root, triple),
            "preset_prefix": triple,
            "library_types": ["STATIC", "SHARED"],
            "required_tools": ["conan", "cmake", "ninja", "git"],
            "type_stages": ["host_tools_for_cross", "cross_build", "library_matrix"],
        })
    return settings
