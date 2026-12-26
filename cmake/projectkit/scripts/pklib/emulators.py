"""What runs the programs of a cross target on this machine, for 'pk test -x' and 'pk run -x'.

    Linux on another processor   QEMU's user mode (qemu-aarch64)
    Windows, off Windows         Wine
    WebAssembly                  Node.js
    this machine's own kind      nothing in front: they run as they are

PK_EMULATOR (the environment, or pk.conf) names another program, with its arguments, and
PK_EMULATOR=none says that there is none.
"""

from __future__ import annotations

import glob
import os
import platform
import shlex
from typing import Dict, List, NamedTuple, Sequence

from . import crosses, systems, tools
from .common import capture, have, host_arch, host_platform, native_path
from .problems import fix_hint

# The loader that a program on Linux asks for, by its processor
LOADERS = {
    "gnu": {"x86_64": "/lib64/ld-linux-x86-64.so.2", "x86": "/lib/ld-linux.so.2", "armv8": "/lib/ld-linux-aarch64.so.1",
            "armv7hf": "/lib/ld-linux-armhf.so.3", "riscv64": "/lib/ld-linux-riscv64-lp64d.so.1",
            "ppc64le": "/lib64/ld64.so.2", "s390x": "/lib/ld64.so.1",
            "loongarch64": "/lib64/ld-linux-loongarch-lp64d.so.1"},
    "musl": {"x86_64": "/lib/ld-musl-x86_64.so.1", "x86": "/lib/ld-musl-i386.so.1",
             "armv8": "/lib/ld-musl-aarch64.so.1", "armv7hf": "/lib/ld-musl-armhf.so.1",
             "riscv64": "/lib/ld-musl-riscv64.so.1"},
}
# What a program for Windows needs of its compiler, and which folder of PATH that is with Wine
DLLS = ("libstdc++-6.dll", "libgcc_s_seh-1.dll", "libgcc_s_dw2-1.dll", "libwinpthread-1.dll", "libc++.dll",
        "libunwind.dll")
SUFFIXES = {"Windows": ".exe", "Emscripten": ".js"}
GIVEN = "PK_EMULATOR='program its arguments' in pk.conf names what runs its programs here"


class Emulator(NamedTuple):
    argv: List[str]  # goes in front of the program; empty when it runs as it is
    about: str       # what to call it: qemu-aarch64, Wine
    works: bool
    why: str = ""    # why there is none
    fixes: Sequence[Dict[str, object]] = ()

    @property
    def runs(self) -> str:
        """For a list of targets, after 'ready'."""
        if not self.works:
            return ", nothing here runs its tests"
        return f", its tests run {'with ' + self.about if self.argv else 'here'}"

    @property
    def cmake(self) -> List[str]:
        """The same for CMAKE_CROSSCOMPILING_EMULATOR, which can't be empty."""
        return self.argv or ["cmake", "-E", "env"]


def suffix(cross: "crosses.Cross") -> str:
    """What the names of the target's programs end with."""
    return SUFFIXES.get(cross.system, "")


def _none(why: str, *fixes: str) -> Emulator:
    return Emulator([], "", False, why, [fix_hint(fix) for fix in fixes])


def find(cross: "crosses.Cross", given: str, folder: str) -> Emulator:
    """What runs this target's programs here. `given` is PK_EMULATOR, and in `folder` pk writes the
    script that starts Wine."""
    if given.strip().lower() == "none":
        return _none("PK_EMULATOR=none")
    if given.strip():
        argv = shlex.split(given, posix=os.name != "nt")
        if not have(argv[0]):
            return _none(f"PK_EMULATOR={given}, and there is no {argv[0]}")
        return Emulator(argv, os.path.basename(argv[0]), True)
    if cross.system == "Linux":
        return _linux(cross)
    if cross.system == "Windows":
        return _windows(cross, folder)
    if cross.system == "Emscripten":
        node = next((name for name in ("node", "nodejs") if have(name)), "")
        return Emulator([node], "Node.js", True) if node else \
            _none("Node.js runs it, and there is none on PATH", systems.hint("node"))
    if cross.system == "Android":
        return _none("an Android device or emulator runs them: adb push, then adb shell")
    if cross.system == "iOS":
        return _none("a device or simulator runs them: Xcode, or xcrun simctl spawn")
    return _none(f"pk knows no program that runs {cross.about} ones", GIVEN)


def _own(cross: "crosses.Cross") -> bool:
    """Whether this machine's processor has the target's instructions."""
    arch = {"armv7": "armv7hf"}.get(host_arch(), host_arch())
    return cross.arch == arch or (arch, cross.arch) == ("x86_64", "x86")


def _linux(cross: "crosses.Cross") -> Emulator:
    if host_platform() != "linux":
        return _none(f"Linux runs them{': WSL, or a container' if os.name == 'nt' else ' (a container)'}")
    loader = LOADERS[cross.family].get(cross.arch, "")
    if _own(cross) and os.path.exists(loader):
        return Emulator([], "this machine", True)
    root = _sysroot(cross)
    cpu = crosses.cpu_of(cross.arch)
    if cpu is None:
        return _none(f"pk knows no program that runs {cross.about} ones", GIVEN)
    qemu = next((name for name in (f"qemu-{cpu.qemu}", f"qemu-{cpu.qemu}-static") if have(name)), "")
    if qemu:
        return Emulator([qemu, *(["-L", root] if root else []), *_library_path(cross, root, "-E")], qemu, True)
    if _own(cross) and root:  # the target's own loader starts a program too
        found = glob.glob(os.path.join(glob.escape(root), "lib*", os.path.basename(loader)))
        if found:
            return Emulator([found[0], "--library-path", os.path.dirname(found[0])], os.path.basename(loader), True)
    return _none(f"qemu-{cpu.qemu} runs {cpu.about} programs here, and it is not on PATH", systems.hint("qemu-user"))


def _sysroot(cross: "crosses.Cross") -> str:
    """The folder with the target's C library: the compiler's, or where distributions have it."""
    said = capture([cross.compiler, "-print-sysroot"])[1].strip() if have(cross.compiler) else ""
    own = os.path.basename(LOADERS[cross.family].get(cross.arch, ""))
    for folder in (said, f"/usr/{cross.triple}", f"/usr/{cross.triple}/sys-root", f"/usr/{cross.triple}/sysroot"):
        if folder and os.path.abspath(folder) != "/" and glob.glob(os.path.join(glob.escape(folder), "lib*", own)):
            return os.path.abspath(folder)
    return ""


def _library_path(cross: "crosses.Cross", root: str, flag: str) -> List[str]:
    """For a C++ library the compiler has outside of its sysroot."""
    path = capture([cross.compiler, "-print-file-name=libstdc++.so.6"])[1].strip() if have(cross.compiler) else ""
    folder = os.path.dirname(os.path.realpath(path)) if os.path.isabs(path) and os.path.exists(path) else ""
    if not folder or root and (folder + "/").startswith((os.path.realpath(root) + "/lib/",
                                                         os.path.realpath(root) + "/lib64/")):
        return []
    return [flag, f"LD_LIBRARY_PATH={folder}"]


def _windows(cross: "crosses.Cross", folder: str) -> Emulator:
    if host_platform() == "windows":
        machine = platform.machine().lower()
        if _own(cross) or machine == "arm64":  # which runs x86 programs too
            return Emulator([], "this machine", True)
        return _none("a PC with an ARM processor runs them")
    if cross.arch == "armv8" and host_arch() != "armv8":
        return _none("Wine runs programs of this machine's processor only")
    wine = next((name for name in ("wine", "wine64") if have(name)), "")
    if not wine:
        return _none("Wine runs Windows programs, and it is not on PATH", systems.hint("wine"))
    if cross.arch == "x86" and _wine_has("x86_64") and not _wine_has("i386"):
        return _none("this Wine has no 32-bit part", "sudo dpkg --add-architecture i386 && sudo apt update && "
                     "sudo apt install wine32:i386    (Debian, Ubuntu)")
    places = []
    for dll in DLLS:
        path = capture([cross.compiler, f"-print-file-name={dll}"])[1].strip()
        if os.path.isabs(path) and os.path.isfile(path):
            places.append(os.path.dirname(os.path.realpath(path)))
    # llvm-mingw has them in the target's own bin/
    beside = os.path.join(os.path.dirname(os.path.dirname(_where(cross.compiler))), cross.triple, "bin")
    if os.path.isdir(beside):
        places.append(beside)
    path = ";".join("Z:" + place.replace("/", "\\") for place in dict.fromkeys(places))
    script = os.path.join(folder, f"wine-{cross.name}.sh")
    text = ("#!/bin/sh\n# Runs a Windows program with Wine, which finds the compiler's DLLs through WINEPATH\n"
            "unset TMPDIR  # Wine 9 crashes with it\n"
            f"WINEPATH={shlex.quote(path)}${{WINEPATH:+;$WINEPATH}}\nexport WINEPATH WINEDEBUG=${{WINEDEBUG:--all}}\n"
            f"exec {wine} \"$@\"\n")
    os.makedirs(folder, exist_ok=True)
    try:
        with open(script, encoding="utf-8", errors="surrogateescape") as file:
            same = file.read() == text
    except OSError:
        same = False
    if not same:
        with open(script, "w", encoding="utf-8", errors="surrogateescape", newline="\n") as file:
            file.write(text)
    return Emulator(["sh", native_path(script)], "Wine", True)


def _wine_has(arch: str) -> bool:
    """Whether Wine's own DLLs for a processor are where one of its packages puts them."""
    folders = ["/usr/lib*", "/usr/lib/*", "/opt/wine*/lib*",
               os.path.join(glob.escape(os.path.dirname(os.path.dirname(_where("wine")))), "lib*")]
    return any(glob.glob(os.path.join(folder, "wine", f"{arch}-windows", "ntdll.dll")) for folder in folders)


def _where(program: str) -> str:
    return os.path.realpath(tools.find(program) or program)
