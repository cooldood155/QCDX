"""The systems a project can be built for from another one ('pk build -x NAME').

A cross target is a Conan profile, a CMake toolchain file and presets, all under
one name. 'pk new' and 'pk cross add' write them from what is here, and from
then on they are the project's.

    x86_64-linux-gnu, arm-linux-gnueabihf ...    GCC, named for its GNU triple
    x86_64-linux-musl ...                        GCC for musl
    x86_64-mingw-w64, i686-mingw-w64             MinGW-w64's GCC, for Windows
    aarch64-mingw-llvm-w64 ...                   llvm-mingw's Clang, for Windows
    aarch64-linux-android ...                    the Android NDK's Clang
    arm64-apple-ios, arm64-apple-ios-simulator   Xcode's
    wasm32-emscripten                            Emscripten's

This module stands alone (it imports nothing of pklib).
"""

from __future__ import annotations

import posixpath
import re
from typing import Dict, List, NamedTuple, Optional, Tuple


class Cpu(NamedTuple):
    arch: str                  # Conan's word for it
    about: str
    machines: Tuple[str, ...]  # what 'uname -m' says on one
    qemu: str                  # qemu-NAME runs its programs


CPUS: Dict[str, Cpu] = {
    "x86_64": Cpu("x86_64", "64-bit x86", ("x86_64", "amd64"), "x86_64"),
    "i686": Cpu("x86", "32-bit x86", ("i686", "i586", "i386"), "i386"),
    "aarch64": Cpu("armv8", "64-bit ARM", ("aarch64", "arm64"), "aarch64"),
    "arm": Cpu("armv7hf", "32-bit ARM", ("armv7l", "armv8l"), "arm"),
    "riscv64": Cpu("riscv64", "64-bit RISC-V", ("riscv64",), "riscv64"),
    "powerpc64le": Cpu("ppc64le", "64-bit POWER", ("ppc64le",), "ppc64le"),
    "s390x": Cpu("s390x", "IBM Z", ("s390x",), "s390x"),
    "loongarch64": Cpu("loongarch64", "64-bit LoongArch", ("loongarch64",), "loongarch64"),
}


class Cross(NamedTuple):
    name: str      # of the profile, the toolchain file and the presets
    family: str    # gnu, musl, mingw, llvm-mingw, android, ios, emscripten
    about: str     # Linux armv7hf
    system: str    # Conan's os
    arch: str      # Conan's architecture
    cpu: str       # CMAKE_SYSTEM_PROCESSOR, and the first word of the triple
    triple: str    # what the compilers' names start with
    extra: str     # one more word in its build folder, where another target has the same system and architecture

    @property
    def folder(self) -> str:
        """Conan's output is in build/FOLDER-<build type>/."""
        return "-".join(word for word in (self.system.lower(), self.arch, self.extra) if word)

    @property
    def compiler(self) -> str:
        """The program that has to be there."""
        return {"gnu": f"{self.triple}-gcc", "musl": f"{self.triple}-gcc", "mingw": f"{self.triple}-gcc",
                "llvm-mingw": f"{self.triple}-clang", "emscripten": "emcc", "ios": "xcrun", "android": "-"}[self.family]

    @property
    def words(self) -> Dict[str, str]:
        """For preset names: {os}-{arch}-{compiler}."""
        compiler = {"gnu": "gcc", "emscripten": "emcc", "android": "ndk", "ios": self.extra or "clang"}.get(
            self.family, self.family)
        return {"os": self.system.lower(), "arch": {"armv8": "arm64", "wasm": "wasm32"}.get(self.arch, self.arch),
                "compiler": compiler}


# What a new project has
STANDARD = ("x86_64-linux-gnu", "aarch64-linux-gnu", "x86_64-mingw-w64", "aarch64-mingw-llvm-w64", "x86_64-linux-musl",
            "aarch64-linux-musl", "wasm32-emscripten", "aarch64-linux-android", "arm64-apple-ios")
# What 'pk cross add' can also make; more GNU triples work than are named here
MORE = ("arm-linux-gnueabihf", "i686-linux-gnu", "riscv64-linux-gnu", "powerpc64le-linux-gnu", "s390x-linux-gnu",
        "loongarch64-linux-gnu", "i686-mingw-w64", "x86_64-mingw-llvm-w64", "i686-mingw-llvm-w64",
        "arm-linux-musleabihf", "i686-linux-musl", "riscv64-linux-musl", "x86_64-linux-android",
        "armv7a-linux-androideabi", "i686-linux-android", "arm64-apple-ios-simulator")
KNOWN = STANDARD + MORE
WORDS = {"gnu": "Linux {arch} via {triple}", "musl": "Linux {arch} with musl via {triple}-gcc",
         "mingw": "Windows {arch} via MinGW-w64 GCC", "llvm-mingw": "Windows {arch} via llvm-mingw",
         "android": "Android {arch} (API 24+) via the Android NDK"}
ANDROID = {"armv8": "arm64-v8a", "armv7": "armeabi-v7a"}

_LINUX = re.compile(r"(?P<cpu>\w+)-linux-(?P<libc>gnu|musl)(?P<abi>eabihf)?")
_WINDOWS = re.compile(r"(?P<cpu>\w+)-mingw(?P<llvm>-llvm)?-w64")
_ANDROID = re.compile(r"(?P<cpu>\w+)-linux-android(?:eabi)?")


def find(name: str) -> Optional[Cross]:
    """The target of this name, None for one nothing here knows how to make."""
    if name == "wasm32-emscripten":
        return Cross(name, "emscripten", "WebAssembly via Emscripten (emcc)", "Emscripten", "wasm", "wasm32", name, "")
    if name in ("arm64-apple-ios", "arm64-apple-ios-simulator"):
        simulator = name.endswith("simulator")
        about = "the iOS simulator on Apple silicon via Xcode's iphonesimulator SDK" if simulator else \
            "iOS arm64 (iOS 15+) via Xcode's iphoneos SDK"
        return Cross(name, "ios", about, "iOS", "armv8", "arm64", name, "simulator" if simulator else "")
    found, family = _ANDROID.fullmatch(name), "android"
    if not found:
        found = _LINUX.fullmatch(name)
        family = found.group("libc") if found else ""
    if not found:
        found = _WINDOWS.fullmatch(name)
        family = "" if not found else "llvm-mingw" if found.group("llvm") else "mingw"
    if not found:
        return None
    word = found.group("cpu")
    cpu = CPUS.get("arm" if word == "armv7a" and family == "android" else word)
    if cpu is None:
        return None
    if family in ("gnu", "musl") and bool(found.group("abi")) != (word == "arm"):
        return None  # arm-linux-gnu says nothing about its floating point, and only ARM has an eabihf
    if family == "android" and word not in ("aarch64", "x86_64", "i686", "armv7a") or \
            word == "armv7a" and not name.endswith("eabi") or word != "armv7a" and name.endswith("androideabi"):
        return None
    if family == "mingw" and word not in ("x86_64", "i686") or \
            family == "llvm-mingw" and word not in ("x86_64", "i686", "aarch64"):
        return None
    system = {"android": "Android", "mingw": "Windows", "llvm-mingw": "Windows"}.get(family, "Linux")
    arch = "armv7" if word == "armv7a" else cpu.arch
    triple = f"{word}-w64-mingw32" if system == "Windows" else name
    extra = "musl" if family == "musl" else "llvm" if family == "llvm-mingw" and word != "aarch64" else ""
    about = WORDS[family].format(arch=ANDROID.get(arch, arch) if family == "android" else arch, triple=triple)
    return Cross(name, family, about, system, arch, {"arm": "armv7l"}.get(word, word), triple, extra)


def described(name: str, profile: str) -> Optional[Cross]:
    """A target of the project's own, from the text of its Conan profile."""
    def setting(word: str) -> str:
        found = re.findall(rf"^[ \t]*{word}[ \t]*=[ \t]*([\w.]+)", profile, re.MULTILINE)
        return found[-1] if found else ""

    system, arch = setting("os"), setting("arch")
    if not system or not arch:
        return None
    compiler = re.search(r"([\w.-]+)-(?:gcc|clang)\b", re.sub(r"^\s*#.*", "", profile, flags=re.MULTILINE))
    triple = compiler.group(1) if compiler else name
    clang = bool(compiler) and compiler.group().endswith("clang")
    family = {"Linux": "musl" if "musl" in triple else "gnu", "Windows": "llvm-mingw" if clang else "mingw",
              "Android": "android", "iOS": "ios", "Emscripten": "emscripten"}.get(system, "gnu")
    return Cross(name, family, f"{system} {arch}", system, arch, triple.split("-")[0], triple, "")


def cpu_of(arch: str) -> Optional[Cpu]:
    """The processor that Conan calls this: armv7, armv7hf and armv6 are all 32-bit ARM."""
    word = "armv7hf" if arch.startswith("arm") and arch not in ("armv8", "arm64ec") else arch
    return next((cpu for cpu in CPUS.values() if cpu.arch == word), None)


def suggestions(name: str) -> List[str]:
    """Names to try for one that isn't known: raspberry-pi, win32, aarch64."""
    import difflib

    word = name.lower()
    meant = {"win32": "i686-mingw-w64", "win64": "x86_64-mingw-w64", "windows": "x86_64-mingw-w64",
             "arm64": "aarch64-linux-gnu", "aarch64": "aarch64-linux-gnu", "armhf": "arm-linux-gnueabihf",
             "arm": "arm-linux-gnueabihf", "armv7": "arm-linux-gnueabihf", "raspberry": "arm-linux-gnueabihf",
             "i386": "i686-linux-gnu", "x86": "i686-linux-gnu", "wasm": "wasm32-emscripten", "web": "wasm32-emscripten",
             "android": "aarch64-linux-android", "ios": "arm64-apple-ios", "riscv": "riscv64-linux-gnu",
             "musl": "x86_64-linux-musl"}
    right = [target for key, target in meant.items() if word.startswith(key)][:1]
    return right + [each for each in difflib.get_close_matches(word, KNOWN, n=3, cutoff=0.6) if each not in right]


def package(cross: Cross, system: str) -> str:
    """The system's package with the target's compilers, '' where it has none. `system` is a Linux
    distribution's family (common.linux_distro()) or macos."""
    word = cross.triple.split("-")[0]
    if cross.family == "gnu":
        return {"debian": f"g++-{debian(cross.triple)}",
                "arch": f"{cross.triple}-gcc" if word in ("aarch64", "riscv64") else ""}.get(system, "")
    if cross.family == "musl" and system == "alpine":
        return "g++"
    if cross.family == "mingw":
        bits = "32" if word == "i686" else "64"
        return {"debian": f"g++-mingw-w64-{debian(word)}", "fedora": f"mingw{bits}-gcc-c++", "arch": "mingw-w64-gcc",
                "alpine": "mingw-w64-gcc" if bits == "64" else "i686-mingw-w64-gcc",
                "suse": f"mingw{bits}-cross-gcc-c++", "macos": "mingw-w64"}.get(system, "")
    return ""


def conan_folders() -> List[str]:
    """The folders in build/ that Conan's files for a cross target can be in."""
    return [f"{cross.folder}-{build_type}" for cross in filter(None, map(find, KNOWN))
            for build_type in ("debug", "release", "relwithdebinfo", "minsizerel")]


# Where the compilers come from that no system has a package of
MAKERS = {
    "gnu": "https://developer.arm.com/downloads/-/arm-gnu-toolchain-downloads (ARM), or a container of Debian's",
    "musl": "https://github.com/richfelker/musl-cross-make, or build on Alpine Linux",
    "mingw": "https://www.mingw-w64.org/downloads/",
    "llvm-mingw": "https://github.com/mstorsjo/llvm-mingw/releases: unpack it, and put its bin/ on PATH",
    "android": "Android Studio's SDK Manager, or https://developer.android.com/ndk/downloads; then "
               "ANDROID_NDK_HOME=DIR",
    "ios": "Xcode from the App Store (its command line tools have no iOS SDK)",
    "emscripten": "https://emscripten.org/docs/getting_started/downloads.html, then: source emsdk_env.sh",
}


# -- the profile ----------------------------------------------------------------

HEAD = """\
# Cross target: @WHAT@
#
# Composed as
#   conan install . -pr:b native -pr:h @PROFILES@/@NAME@ --build=missing
#   cmake --workflow --preset @PRESET@
#
@WHY@#
# Change build_folder_vars here and it breaks the matching preset's
# toolchainFile, which points at
# build/@FOLDER@-release/generators/conan_toolchain.cmake.

"""
WHY = {
    "gnu": """\
# Named for the GNU triple, which is what its CMake toolchain file has as
# @PREFIX@_TARGET_TRIPLE and what the compiler binaries are called.
# Conan's own spelling of the architecture (@ARCH@) is what lands in the
# build folder, so the two names differ on purpose.
""",
    "musl": """\
# Conan has no libc setting, so a package built for glibc and one for musl
# would get the same package ID, and ConanCenter's (glibc) binaries would be
# taken. user.pk:libc=musl is made part of the package ID instead
# (tools.info.package_id:confs), so every package is built for musl, once,
# and shared with the native musl profile (Alpine) that says the same.
""",
    "mingw": """\
# Named for the toolchain, not the triple, because the ARM64 target needs a
# different vendor (llvm-mingw) for the same system and the triple alone
# would not say so.
#
# No plain compiler.cstd: Ubuntu 24.04's MinGW-w64 GCC is 13 and Conan only
# accepts cstd=23 from GCC 14. The project's own standards come from
# 'standards' ('&:' only), which Conan doesn't check, so it still builds as
# C23 (-std=c2x).
""",
    "llvm-mingw": """\
# llvm-mingw, not MinGW-w64 GCC: binutils/gcc have no aarch64-w64-mingw32
# target, so clang is the only option for Windows on ARM. llvm-mingw does
# install @TRIPLE@-gcc and -g++ as compatibility wrappers, but
# they are clang underneath, so compiler=clang is what describes the binary.
# Its UCRT build needs no -mucrt, which is an option of MinGW-w64's GCC.
#
# compiler.version is read from the compiler itself. Conan refuses a clang
# newer than the ones its settings.yml lists: take the llvm-mingw before it,
# or a newer Conan.
""",
    "android": """\
# The NDK is ANDROID_NDK_HOME, else ANDROID_NDK_ROOT, else
# ANDROID_NDK_LATEST_HOME (GitHub's runners). Conan's toolchain includes the
# NDK's own android.toolchain.cmake from it (tools.android:ndk_path), with
# ANDROID_ABI, ANDROID_PLATFORM and ANDROID_STL from these settings. Change
# os.api_level for an older or newer minimum Android.
""",
    "ios": """\
# Conan's toolchain sets CMAKE_SYSTEM_NAME iOS, the SDK and the deployment
# target from these settings. Apps for a device need signing, which is
# Xcode's job: this builds the libraries and programs. 'pk cross add
# arm64-apple-ios-simulator' is for the simulator.
""",
    "emscripten": """\
# Programs come out as <name>.js next to <name>.wasm; run one with 'pk run
# -x wasm32-emscripten' or node. emcc comes from the Emscripten SDK (emsdk):
# activate it ('source emsdk_env.sh') before building, or put its emscripten
# folder on PATH.
""",
}
DETECT = {
    "gnu": """\
{% set compiler, version, compiler_exe = detect_api.detect_gcc_compiler("@TRIPLE@-gcc") %}
{% if not compiler and platform.machine() in [@MACHINES@] %}
  {% set compiler, version, compiler_exe = detect_api.detect_gcc_compiler("gcc") %}
{% endif %}
""",
    "musl": """\
{% set compiler, version, compiler_exe = detect_api.detect_gcc_compiler("@TRIPLE@-gcc") %}
{% set prefix = "@TRIPLE@-" %}
{% if not compiler and platform.machine() in [@MACHINES@] and detect_api.detect_libc()[0] == "musl" %}
{%   set compiler, version, compiler_exe = detect_api.detect_gcc_compiler("gcc") %}
{%   set prefix = "" %}
{% endif %}
""",
    "mingw": """\
{% set compiler, version, compiler_exe = detect_api.detect_gcc_compiler("@TRIPLE@-gcc") %}
""",
    "llvm-mingw": """\
{% set compiler, version, compiler_exe = detect_api.detect_clang_compiler("@TRIPLE@-clang") %}
""",
    "android": """\
{% set ndk = os.getenv("ANDROID_NDK_HOME") or os.getenv("ANDROID_NDK_ROOT")
             or os.getenv("ANDROID_NDK_LATEST_HOME") or "" %}
{% set host = {"Linux": "linux-x86_64", "Darwin": "darwin-x86_64",
               "Windows": "windows-x86_64"}.get(platform.system(), "linux-x86_64") %}
{% set compiler, version, compiler_exe = detect_api.detect_clang_compiler(
         ndk + "/toolchains/llvm/prebuilt/" + host + "/bin/clang") %}
""",
    "ios": """\
{% set compiler, version, compiler_exe = detect_api.detect_clang_compiler("clang") %}
""",
    "emscripten": """\
{% set compiler, version, compiler_exe = detect_api.detect_emcc_compiler("emcc") %}
""",
}
# compiler, its version, the packages' C++ standard, the C++ library
COMPILERS = {
    "gnu": ("{{ compiler }}", "{{ detect_api.default_compiler_version(compiler, version) }}", "gnu17", "libstdc++11"),
    "musl": ("{{ compiler }}", "{{ detect_api.default_compiler_version(compiler, version) }}", "gnu17", "libstdc++11"),
    "mingw": ("gcc", "{{ detect_api.default_compiler_version(compiler, version) }}", "23", "libstdc++11"),
    "llvm-mingw": ("clang", "{{ detect_api.default_compiler_version(compiler, version) }}", "23", "libc++"),
    "android": ("clang", '{{ detect_api.default_compiler_version(compiler, version) if compiler else "18" }}', "gnu17",
                "c++_shared"),
    "ios": ("apple-clang", '{{ detect_api.default_compiler_version(compiler, version) if compiler else "16" }}',
            "gnu17", "libc++"),
    "emscripten": ("emcc", "{{ version }}", "gnu17", "libc++"),
}
SYSTEM = {"android": "os.api_level=24\n", "ios": "os.version=15.0\nos.sdk=@SDK@\n"}
AFTER_SETTINGS = {"mingw": """
# ConanCenter's prebuilt MinGW binaries are usually indexed under these two.
# Uncomment only if you consume prebuilt Windows-gcc packages; setting them
# changes every package ID, so flipping them later invalidates the cache.
#compiler.threads=posix
#compiler.exception=seh
"""}
PROGRAMS = {
    "musl": '{"c": "{{ prefix }}gcc", "cpp": "{{ prefix }}g++"}',
    "mingw": '{"c": "@TRIPLE@-gcc", "cpp": "@TRIPLE@-g++"}',
    "llvm-mingw": '{"c": "@TRIPLE@-clang", "cpp": "@TRIPLE@-clang++"}',
    "emscripten": '{"c": "emcc", "cpp": "em++"}',
}
LIBC = 'user.pk:libc=musl\ntools.info.package_id:confs=["user.pk:libc"]\n'
SYSROOT = """
# Baked into conan_toolchain.cmake as CMAKE_SYSROOT, so a plain
# cmake --preset works with no environment activation. The toolchain file
# reads CMAKE_SYSROOT (not this variable) and appends it to
# CMAKE_FIND_ROOT_PATH, so the name below is ours to choose.
#
# Set only when @SYSROOT@ is exported. A distro cross toolchain
# (Debian/Ubuntu g++-@DEBIAN@, which is what CI uses) knows its
# own sysroot and must NOT be given one; a bare Linaro/vendor toolchain, and
# any non-Linux build machine, must be given one.

{% if os.getenv("@SYSROOT@") %}
tools.build:sysroot={{ os.getenv("@SYSROOT@") }}
{% endif %}
"""
WHAT = {
    "gnu": "@ABOUT@ Linux, via @TRIPLE@.",
    "musl": "@ABOUT@ Linux with musl libc, via @TRIPLE@-gcc (musl-cross-make,\n"
            "# musl.cc), or this machine's own gcc on a musl @ABOUT@ system (Alpine).",
    "mingw": "@ABOUT@ Windows via MinGW-w64 GCC (@TRIPLE@).",
    "llvm-mingw": "@ABOUT@ Windows via llvm-mingw (@TRIPLE@).",
    "android": "@ABOUT@ Android (@ABI@), API level 24 and newer, via\n# the Android NDK's clang.",
    "ios": "iPhone and iPad (arm64), iOS 15 and newer, via Xcode's\n# clang and the @SDK@ SDK. macOS only.",
    "emscripten": "WebAssembly in a browser or Node.js, via Emscripten (emcc).",
}


def _cpu(cross: Cross) -> Cpu:
    return next((cpu for cpu in CPUS.values() if cpu.arch == cross.arch),
                CPUS["arm"] if cross.arch == "armv7" else CPUS["aarch64"])


def fill(text: str, cross: Cross, prefix: str, profiles: str = "profiles", preset: str = "") -> str:
    """A template with this target's words; prefix is what the project's variables start with."""
    cpu = _cpu(cross)
    word = cross.triple.split("-")[0]
    return (text.replace("@WHAT@", WHAT[cross.family]).replace("@WHY@", WHY[cross.family])
            .replace("@NAME@", cross.name).replace("@TRIPLE@", cross.triple).replace("@ARCH@", cross.arch)
            .replace("@ABOUT@", cpu.about).replace("@ABI@", ANDROID.get(cross.arch, cross.arch))
            .replace("@SDK@", "iphonesimulator" if cross.extra == "simulator" else "iphoneos")
            .replace("@MACHINES@", ", ".join(f'"{machine}"' for machine in cpu.machines))
            .replace("@SYSROOT@", f"{prefix}_{word.upper()}_SYSROOT").replace("@DEBIAN@", debian(cross.triple))
            .replace("@FOLDER@", cross.folder).replace("@PREFIX@", prefix).replace("@CPU@", cross.cpu)
            .replace("@PROFILES@", profiles).replace("@PRESET@", preset or f"{cross.name}-release"))


def debian(triple: str) -> str:
    """Debian's packages have no underscore in their names."""
    return triple.replace("_", "-")


def profile(cross: Cross, prefix: str, profiles: str = "profiles", toolchains: str = "cmake/toolchains",
            generator: str = "Ninja", preset: str = "") -> str:
    """The Conan profile. The folders are the tree's, for the way from one to the other."""
    compiler, version, cppstd, library = COMPILERS[cross.family]
    way = ", ".join(f'"{part}"' for part in posixpath.relpath(toolchains, profiles).split("/"))
    folder_vars = ['"settings.os"', '"settings.arch"', *([f'"const.{cross.extra}"'] if cross.extra else []),
                   '"settings.build_type"']
    text = (HEAD + DETECT[cross.family] + "\ninclude(standards)\n\n[settings]\n"
            f"os={cross.system}\n{SYSTEM.get(cross.family, '')}arch={cross.arch}\ncompiler={compiler}\n"
            f"compiler.version={version}\ncompiler.cppstd={cppstd}\n"
            + ("compiler.cstd=23\n" if cross.family == "llvm-mingw" else "")
            + f"compiler.libcxx={library}\nbuild_type=Release\n{AFTER_SETTINGS.get(cross.family, '')}\n[conf]\n"
            f"tools.cmake.cmaketoolchain:generator={generator}\n"
            + ('tools.android:ndk_path={{ ndk | replace("\\\\", "/") }}\n' if cross.family == "android" else "")
            + "# Forward slashes on purpose: Conan reads this as a quoted string, and the\n"
            "# backslashes os.path.join makes on Windows would turn \"\\t\" and \"\\x86\" into\n"
            "# other characters.\n"
            f'tools.cmake.cmaketoolchain:user_toolchain=["{{{{ os.path.join(profile_dir, {way}, "{cross.name}.cmake")'
            ' | replace("\\\\", "/") }}"]\n'
            f"tools.cmake.cmake_layout:build_folder_vars=[{', '.join(folder_vars)}]\n"
            + (f"tools.build:compiler_executables={PROGRAMS[cross.family]}\n" if cross.family in PROGRAMS else "")
            + (LIBC if cross.family == "musl" else "") + "tools.build:skip_test=True\n"
            + (SYSROOT if cross.family == "gnu" else ""))
    return fill(text, cross, prefix, profiles, preset)


# -- the CMake toolchain file -----------------------------------------------------

FIND = """
if(CMAKE_SYSROOT)
  list(APPEND CMAKE_FIND_ROOT_PATH "${CMAKE_SYSROOT}")
endif()

set(CMAKE_FIND_ROOT_PATH_MODE_PROGRAM NEVER)
set(CMAKE_FIND_ROOT_PATH_MODE_LIBRARY BOTH)
set(CMAKE_FIND_ROOT_PATH_MODE_INCLUDE BOTH)
set(CMAKE_FIND_ROOT_PATH_MODE_PACKAGE BOTH)
"""
SYSTEM_LINES = """\
set(CMAKE_SYSTEM_NAME      @SYSTEM@)
set(CMAKE_SYSTEM_PROCESSOR @CPU@)

set(@PREFIX@_TARGET_TRIPLE @TRIPLE@)

"""
TOOLCHAINS = {
    "gnu": SYSTEM_LINES + """\
find_program(CMAKE_C_COMPILER   ${@PREFIX@_TARGET_TRIPLE}-gcc)
find_program(CMAKE_CXX_COMPILER ${@PREFIX@_TARGET_TRIPLE}-g++)

if(NOT CMAKE_C_COMPILER OR NOT CMAKE_CXX_COMPILER)
  set(helpful_hint "install a cross toolchain providing ${@PREFIX@_TARGET_TRIPLE}-gcc and -g++")

  if(CMAKE_HOST_WIN32)
    set(helpful_hint
      "no ${@PREFIX@_TARGET_TRIPLE} toolchain is packaged for MSYS2. Use ARM's or "
      "Linaro's Windows-host GNU toolchain and put its bin/ on PATH, or cross-compile "
      "in a container or WSL")
  elseif(CMAKE_HOST_APPLE)
    set(helpful_hint "on macOS use a container; Homebrew has no ${@PREFIX@_TARGET_TRIPLE} GCC")
  elseif(CMAKE_HOST_UNIX)
    set(helpful_hint "on Debian/Ubuntu: sudo apt install g++-@DEBIAN@")
  endif()

  message(FATAL_ERROR
    "Cannot cross-compile for ${@PREFIX@_TARGET_TRIPLE}: compiler not found on PATH.\\n"
    "${helpful_hint}")
endif()

find_program(CMAKE_AR           ${@PREFIX@_TARGET_TRIPLE}-gcc-ar)
find_program(CMAKE_RANLIB       ${@PREFIX@_TARGET_TRIPLE}-gcc-ranlib)
find_program(CMAKE_STRIP        ${@PREFIX@_TARGET_TRIPLE}-strip)
find_program(CMAKE_OBJCOPY      ${@PREFIX@_TARGET_TRIPLE}-objcopy)
""" + FIND,
    "musl": SYSTEM_LINES + """\
# musl-cross-make's (and musl.cc's) names; on a musl system of this
# architecture (Alpine) its own gcc is the musl compiler already.
find_program(CMAKE_C_COMPILER   NAMES ${@PREFIX@_TARGET_TRIPLE}-gcc @ALPINE@-gcc)
find_program(CMAKE_CXX_COMPILER NAMES ${@PREFIX@_TARGET_TRIPLE}-g++ @ALPINE@-g++)

if(NOT CMAKE_C_COMPILER OR NOT CMAKE_CXX_COMPILER)
  message(FATAL_ERROR
    "Cannot cross-compile for ${@PREFIX@_TARGET_TRIPLE}: no ${@PREFIX@_TARGET_TRIPLE}-gcc and -g++ on PATH.\\n"
    "Get a musl cross toolchain (https://github.com/richfelker/musl-cross-make, or musl.cc's), or "
    "build on Alpine Linux, where the system's gcc is musl's.")
endif()

get_filename_component(_@LOWER@_bin "${CMAKE_C_COMPILER}" DIRECTORY)
get_filename_component(_@LOWER@_cc "${CMAKE_C_COMPILER}" NAME)
string(REGEX REPLACE "gcc$" "" _@LOWER@_prefix "${_@LOWER@_cc}")
find_program(CMAKE_AR      ${_@LOWER@_prefix}gcc-ar     HINTS "${_@LOWER@_bin}")
find_program(CMAKE_RANLIB  ${_@LOWER@_prefix}gcc-ranlib HINTS "${_@LOWER@_bin}")
find_program(CMAKE_STRIP   ${_@LOWER@_prefix}strip      HINTS "${_@LOWER@_bin}")
find_program(CMAKE_OBJCOPY ${_@LOWER@_prefix}objcopy    HINTS "${_@LOWER@_bin}")
""" + FIND,
    "mingw": SYSTEM_LINES + """\
find_program(CMAKE_C_COMPILER   ${@PREFIX@_TARGET_TRIPLE}-gcc     REQUIRED)
find_program(CMAKE_CXX_COMPILER ${@PREFIX@_TARGET_TRIPLE}-g++     REQUIRED)
find_program(CMAKE_AR           ${@PREFIX@_TARGET_TRIPLE}-gcc-ar)
find_program(CMAKE_RANLIB       ${@PREFIX@_TARGET_TRIPLE}-gcc-ranlib)
find_program(CMAKE_STRIP        ${@PREFIX@_TARGET_TRIPLE}-strip)
find_program(CMAKE_OBJCOPY      ${@PREFIX@_TARGET_TRIPLE}-objcopy)
""" + FIND,
    "llvm-mingw": SYSTEM_LINES + """\
# llvm-mingw, not MinGW-w64 GCC: there is no aarch64-w64-mingw32 GCC. The
# -gcc/-g++ names do exist in llvm-mingw as wrappers around clang, but naming
# clang directly keeps this file honest about what it is invoking.
find_program(CMAKE_C_COMPILER   ${@PREFIX@_TARGET_TRIPLE}-clang   REQUIRED)
find_program(CMAKE_CXX_COMPILER ${@PREFIX@_TARGET_TRIPLE}-clang++ REQUIRED)
find_program(CMAKE_RC_COMPILER  ${@PREFIX@_TARGET_TRIPLE}-windres)

# llvm-mingw ships llvm-ar/llvm-ranlib/llvm-strip under the plain triple
# names. It does NOT ship -gcc-ar or -gcc-ranlib, so asking for those yields
# CMAKE_AR-NOTFOUND and static archives fail at link time with an error that
# points nowhere near this file.
find_program(CMAKE_AR           ${@PREFIX@_TARGET_TRIPLE}-ar      REQUIRED)
find_program(CMAKE_RANLIB       ${@PREFIX@_TARGET_TRIPLE}-ranlib  REQUIRED)
find_program(CMAKE_STRIP        ${@PREFIX@_TARGET_TRIPLE}-strip)

if(EXISTS "/usr/${@PREFIX@_TARGET_TRIPLE}")
  list(APPEND CMAKE_FIND_ROOT_PATH "/usr/${@PREFIX@_TARGET_TRIPLE}")
endif()

set(CMAKE_FIND_ROOT_PATH_MODE_PROGRAM NEVER)
set(CMAKE_FIND_ROOT_PATH_MODE_LIBRARY BOTH)
set(CMAKE_FIND_ROOT_PATH_MODE_INCLUDE BOTH)
set(CMAKE_FIND_ROOT_PATH_MODE_PACKAGE BOTH)
""",
    "android": """\
set(@PREFIX@_TARGET_TRIPLE @TRIPLE@)

# Conan's toolchain includes the NDK's android.toolchain.cmake (from the
# profile's tools.android:ndk_path), which sets everything else; this only
# says what is missing when there is no NDK.
if(NOT DEFINED ENV{ANDROID_NDK_HOME} AND NOT DEFINED ENV{ANDROID_NDK_ROOT}
   AND NOT DEFINED ENV{ANDROID_NDK_LATEST_HOME} AND NOT ANDROID_NDK)
  message(FATAL_ERROR
    "Cannot cross-compile for @TRIPLE@: no Android NDK.\\n"
    "Install one (Android Studio's SDK Manager, or https://developer.android.com/ndk/downloads) and set "
    "ANDROID_NDK_HOME to its folder.")
endif()
""",
    "ios": """\
set(@PREFIX@_TARGET_TRIPLE @TRIPLE@)

# Conan's toolchain sets CMAKE_SYSTEM_NAME iOS, CMAKE_OSX_SYSROOT and the
# deployment target; this only says what is missing off macOS.
if(NOT CMAKE_HOST_APPLE)
  message(FATAL_ERROR "Cannot cross-compile for @TRIPLE@ off macOS: it needs Xcode and its iOS SDK.")
endif()
# No signing identity in a build: a program for a device is signed by Xcode.
set(CMAKE_XCODE_ATTRIBUTE_CODE_SIGNING_ALLOWED NO)
""",
    "emscripten": """\
set(@PREFIX@_TARGET_TRIPLE @TRIPLE@)

# Emscripten's own toolchain file, found from emcc (on PATH once emsdk is
# active) or EMSDK; it sets the system (Emscripten), the compilers and the
# find paths.
find_program(@PREFIX@_EMCC emcc HINTS "$ENV{EMSDK}/upstream/emscripten")
if(NOT @PREFIX@_EMCC)
  message(FATAL_ERROR
    "Cannot cross-compile for wasm32-emscripten: emcc is not on PATH.\\n"
    "Install the Emscripten SDK (https://emscripten.org/docs/getting_started/downloads.html) and activate it: "
    "source <emsdk>/emsdk_env.sh (emsdk_env.bat on Windows).")
endif()
get_filename_component(_@LOWER@_emcc "${@PREFIX@_EMCC}" REALPATH)
get_filename_component(_@LOWER@_emscripten "${_@LOWER@_emcc}" DIRECTORY)
set(_@LOWER@_platform "${_@LOWER@_emscripten}/cmake/Modules/Platform/Emscripten.cmake")
if(NOT EXISTS "${_@LOWER@_platform}")
  message(FATAL_ERROR "emcc is ${@PREFIX@_EMCC}, and there is no ${_@LOWER@_platform} next to it.")
endif()
include("${_@LOWER@_platform}")
""",
}


def toolchain(cross: Cross, prefix: str) -> str:
    """The CMake toolchain file."""
    alpine = cross.triple.replace("-linux-", "-alpine-linux-", 1)
    text = TOOLCHAINS[cross.family].replace("@SYSTEM@", cross.system).replace("@ALPINE@", alpine)
    return fill(text.replace("@LOWER@", prefix.lower()), cross, prefix)
