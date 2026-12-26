"""How this system installs the tools pk needs: its package manager, and what
that calls them (ninja is 'ninja-build' in Debian and Fedora, a C++ compiler
'build-base' in Alpine, 'gcc-c++' in Fedora ...).

A Linux distribution is told by /etc/os-release, any other one by the package
manager it has. On Windows it is MSYS2's pacman inside MSYS2, else winget,
Scoop or Chocolatey, whichever is there.
"""

from __future__ import annotations

import os
import shutil
from typing import Dict, List, NamedTuple, Tuple

from . import crosses, tools
from .common import host_platform, linux_distro, shown


class Manager(NamedTuple):
    program: str
    command: str
    packages: Dict[str, str]  # only the tools whose package has another name


SAME = {"ctest": "cmake", "c++": "g++", "clang++": "clang"}  # tools that come with another one
_CLANG_TOOLS = ("clang-format", "clang-tidy")


def _tools(clang_tools: str, **names: str) -> Dict[str, str]:
    packages = {name.replace("_", "-"): package for name, package in names.items()}
    packages.update({tool: packages.get(tool, clang_tools) for tool in _CLANG_TOOLS})
    if "gcc" in packages:
        packages["g++"] = packages["cc"] = packages["gcc"]
    packages.setdefault("abidiff", "libabigail")
    return packages


LINUX: Dict[str, Manager] = {
    "debian": Manager("apt-get", "sudo apt install", {"gcc": "build-essential", "g++": "build-essential",
                                                      "cc": "build-essential", "ninja": "ninja-build",
                                                      "node": "nodejs", "abidiff": "abigail-tools"}),
    "fedora": Manager("dnf", "sudo dnf install", _tools("clang-tools-extra", gcc="gcc-c++", ninja="ninja-build",
                                                        node="nodejs")),
    "rhel": Manager("dnf", "sudo dnf install", _tools("clang-tools-extra", gcc="gcc-c++", ninja="ninja-build",
                                                      node="nodejs")),
    "arch": Manager("pacman", "sudo pacman -S", _tools("clang", gcc="base-devel", pkg_config="pkgconf",
                                                       pipx="python-pipx", node="nodejs")),
    "alpine": Manager("apk", "sudo apk add", _tools("clang-extra-tools", gcc="build-base", pkg_config="pkgconf",
                                                    node="nodejs", qemu_user="qemu-aarch64 qemu-arm qemu-x86_64",
                                                    abidiff="libabigail-tools")),
    "suse": Manager("zypper", "sudo zypper install", _tools("clang-tools", gcc="gcc-c++", pipx="python3-pipx",
                                                            node="nodejs", qemu_user="qemu-linux-user",
                                                            abidiff="libabigail-tools")),
    "gentoo": Manager("emerge", "sudo emerge", _tools("llvm-core/clang", cmake="dev-build/cmake",
                                                      ninja="dev-build/ninja", ccache="dev-util/ccache",
                                                      cppcheck="dev-util/cppcheck", valgrind="dev-debug/valgrind",
                                                      pipx="dev-python/pipx", node="net-libs/nodejs",
                                                      abidiff="dev-util/libabigail",
                                                      qemu_user="app-emulation/qemu",
                                                      wine="app-emulation/wine-vanilla")),
    "void": Manager("xbps-install", "sudo xbps-install -S", _tools("clang-tools-extra", gcc="base-devel",
                                                                   pipx="python3-pipx")),
    "nixos": Manager("nix-shell", "nix-shell -p", _tools("clang-tools", pkg_config="pkg-config", make="gnumake",
                                                         node="nodejs", qemu_user="qemu",
                                                         wine="wineWowPackages.stable")),
    "solus": Manager("eopkg", "sudo eopkg install", _tools("llvm-clang", gcc="-c system.devel")),
    "termux": Manager("pkg", "pkg install", _tools("clang", gcc="clang")),
}
OTHERS: Dict[str, Manager] = {
    "freebsd": Manager("pkg", "sudo pkg install", _tools("llvm", gcc="llvm", pkg_config="pkgconf", make="gmake",
                                                         pipx="devel/py-pipx")),
    "dragonfly": Manager("pkg", "sudo pkg install", _tools("llvm", pkg_config="pkgconf", make="gmake",
                                                           pipx="devel/py-pipx")),
    "openbsd": Manager("pkg_add", "doas pkg_add", _tools("clang-tools-extra", make="gmake", pipx="py3-pipx")),
    "netbsd": Manager("pkgin", "sudo pkgin install", _tools("clang-tools-extra", ninja="ninja-build",
                                                           pkg_config="pkgconf", make="gmake", pipx="py312-pipx")),
}
MACOS = (
    Manager("brew", "brew install", _tools("llvm", gcc="llvm", pkg_config="pkgconf")),
    Manager("port", "sudo port install", _tools("clang-20", gcc="clang-20", pkg_config="pkgconfig")),
)
WINDOWS = (
    Manager("winget", "winget install", _tools("LLVM.LLVM", gcc="BrechtSanders.WinLibs.POSIX.UCRT", clang="LLVM.LLVM",
                                               cmake="Kitware.CMake", ninja="Ninja-build.Ninja", git="Git.Git",
                                               ccache="Ccache.Ccache", cppcheck="Cppcheck.Cppcheck",
                                               node="OpenJS.NodeJS")),
    Manager("scoop", "scoop install", _tools("llvm", clang="llvm")),
    Manager("choco", "choco install", _tools("llvm", gcc="mingw", clang="llvm", pkg_config="pkgconfiglite")),
)


# RHEL, Rocky, Alma and CentOS have these in a repository that is not on by itself
EPEL = "sudo dnf install epel-release"
REPOSITORIES = {"ninja-build": "sudo dnf config-manager --set-enabled crb", "ccache": EPEL, "cppcheck": EPEL,
                "pipx": EPEL, "libabigail": EPEL}

# (clang's, gcc's) sanitizer and coverage libraries, where they are packages of their own
RUNTIMES: Dict[str, Tuple[str, str]] = {
    "debian": ("libclang-rt-dev", "build-essential"), "fedora": ("compiler-rt", "libasan libubsan libtsan liblsan"),
    "rhel": ("compiler-rt", "libasan libubsan libtsan liblsan"),
    "arch": ("compiler-rt", "gcc"), "alpine": ("compiler-rt", ""), "void": ("compiler-rt", ""),
}


def runtime_hint(kind: str) -> str:
    """How to install the libraries clang, gcc or Visual Studio links for a sanitizer or coverage."""
    if kind == "msvc":
        return "Visual Studio's installer: Modify, and tick 'C++ AddressSanitizer'"
    clang = kind == "clang"
    system, prefix = host_platform(), os.environ.get("MINGW_PACKAGE_PREFIX")
    if system == "windows" and prefix and clang:
        return f"pacman -S {prefix}-compiler-rt"
    names = RUNTIMES.get(linux_distro() if system == "linux" else "", ("", ""))[0 if clang else 1]
    if names:
        return f"{as_user(LINUX[linux_distro()].command)} {names}"
    return "install compiler-rt, clang's runtime library" if clang else "install libasan and libubsan, gcc's libraries"


def sanitizer_hints() -> List[str]:
    """Which compiler has sanitizers on Windows: not GCC, nor Clang in the MSYS2 environments GCC belongs to."""
    return ["pk sanitize --toolchain=msvc    (Visual Studio's compiler, the address sanitizer)",
            "or Clang in MSYS2's CLANG64 shell: pacman -S mingw-w64-clang-x86_64-toolchain    (address and undefined)"]


def fuzzer_hints(compiler: str = "") -> List[str]:
    """Where libFuzzer comes from, for a compiler (CMake's name for it) that has none."""
    system = host_platform()
    if system == "windows":
        return ["pk fuzz --toolchain=msvc    (Visual Studio's compiler has it, from 2019 on)"]
    if system == "macos":
        return ["brew install llvm    (Apple's clang comes without it)"]
    if "clang" in compiler.lower():
        return [runtime_hint("clang")]
    return [f"pk fuzz --toolchain=clang    ({hint('clang')})"]


def cross_hint(cross: "crosses.Cross") -> str:
    """How to get the compilers of a cross target here."""
    system = host_platform()
    package = crosses.package(cross, linux_distro() if system == "linux" else system)
    if not package:
        return f"get it: {crosses.MAKERS[cross.family]}"
    return " ".join([as_user(manager()[0].command), package])


def is_termux() -> bool:
    return "com.termux" in os.environ.get("PREFIX", "")


def manager() -> Tuple[Manager, bool]:
    """(this system's package manager, whether it is known to be here)."""
    system = host_platform()
    if system == "windows":
        if os.environ.get("MSYSTEM"):
            prefix = os.environ.get("MINGW_PACKAGE_PREFIX") or "mingw-w64-ucrt-x86_64"
            names = _tools(f"{prefix}-clang-tools-extra", gcc=f"{prefix}-toolchain", git="git",
                           pkg_config=f"{prefix}-pkgconf")
            for tool in ("cmake", "ninja", "clang", "cppcheck", "ccache", "xmake"):
                names[tool] = f"{prefix}-{tool}"
            names["pipx"] = f"{prefix}-python-pipx"
            return Manager("pacman", "pacman -S", names), True
        return next(((found, True) for found in WINDOWS if shutil.which(found.program)), (WINDOWS[0], False))
    if system == "macos":
        return next(((found, True) for found in MACOS if shutil.which(found.program)), (MACOS[0], False))
    if system in OTHERS:
        return OTHERS[system], True
    if is_termux():
        return LINUX["termux"], True
    family = linux_distro()
    if family in LINUX:
        return LINUX[family], True
    for found in LINUX.values():
        if found.program != "pkg" and shutil.which(found.program):
            return found, True
    return LINUX["debian"], False


def as_user(command: str) -> str:
    """Without sudo for root (a container has none)."""
    root = hasattr(os, "geteuid") and os.geteuid() == 0
    return command.split(" ", 1)[1] if root and command.startswith(("sudo ", "doas ")) else command


def install(*tools: str) -> Tuple[List[str], str]:
    """(the command that installs the tools, a note): how it is done here."""
    found, known = manager()
    if host_platform() == "macos" and set(tools) & {"gcc", "g++", "cc", "clang"}:
        return ["xcode-select", "--install"], "Apple's compiler"
    tools = tuple(SAME.get(tool, tool) for tool in tools)
    names = list(dict.fromkeys(found.packages.get(tool, tool) for tool in tools))
    words = " ".join([as_user(found.command), *names]).split()
    if known:
        first = [REPOSITORIES[name] for name in names if name in REPOSITORIES] if found is LINUX["rhel"] else []
        return words, f"after: {as_user(first[0])}" if first else ""
    return words, "Homebrew: https://brew.sh" if host_platform() == "macos" else "or your system's package manager"


def hint(*tools: str) -> str:
    """The same as one line to type."""
    words, note = install(*tools)
    return " ".join(words) + (f"    ({note})" if note else "")


def get(tool: str) -> str:
    """What to type to get a tool of pk's here: cmake, ninja and conan come from
    Python's packages where that works, few systems have a conan."""
    name = "cmake" if tool == "ctest" else tool
    argv = tools.python_install(name) if name in ("cmake", "ninja", "conan") else []
    if argv:
        return shown(argv)
    return f"{hint('pipx')} && pipx install conan" if name == "conan" else hint(name)


def can_run(words: List[str]) -> bool:
    """Whether pk fix may run it by itself: the program is there, it needs no
    password, and it installs (nix-shell opens a shell with the tool in it)."""
    return bool(words) and words[0] not in ("sudo", "doas", "nix-shell") and shutil.which(words[0]) is not None
