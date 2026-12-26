# Development Requirements

*External tools needed to develop a QCDX (`pk new`) project, along with their
oldest and newest supported versions.*

Every single number in this document comes from a file in *this* repository
(QCDX) or from the tool's source, listed under the **Enforced by** column of
the table below.

The machines and operating systems the **compiled code runs on** are listed in
[`PLATFORMS.md`](PLATFORMS.md).

## Required

| Tool | Minimum | Maximum | Enforced by |
| :-- | :-- | :-- | :-- |
| Python | 3.9 | none declared | `pyproject.toml` `requires-python`; CI tests 3.9 and 3.13 |
| CMake | 3.25 | none declared | `cmake_minimum_required`, `CMakePresets.json` `cmakeMinimumRequired`, `pk` before it runs CMake (PK502), `pk doctor`; CI tests 3.25.0 |
| Conan | 2.4, raised by systems compiler (see below) | < 3 | `pyproject.toml` `tools` extra; features used by the profiles and recipe |
| Ninja | none declared | none declared | every profile sets `generator=Ninja` |
| Git | none declared | none declared | `pk new`, `pk sync`, `pk tree apply`, `pk rename`, `pk format` use it in a git repository; a `pk new --vcs=none` project needs none, and `pk doctor` only asks for it inside a repository |
| C and C++ compiler | see [Compilers](#compilers) | see [Compilers](#compilers) | the project's standards (`pk std`), CMake's compile features, the Conan versions that list it |

#### `pk doctor`

checks that each of these is on `PATH`, and the versions: Python 3.9+, CMake
3.25+, Conan 2.4 or newer below 3, the compiler against the project's
standards (the table under [Compilers](#compilers)), and the MSYS2
environment. Every problem comes with the command that fixes it.

#### `pipx install "qcdx[tools]"`

installs Conan, CMake and Ninja along with `pk`, within the same limits
(`conan>=2.4,<3`, `cmake>=3.25`, `ninja`). The system is responsible for
providing a compiler. PyPI has no CMake or Ninja built for MSYS2's Python:
there, pacman installs them and `pipx install qcdx` leaves the extra out.

### Python

`pk`, `verify.py`, `package.py`, `release.py` and `bootstrap.py` only use the
standard library and need Python 3.9, the version the package declares and CI
tests. The launchers in `scripts/` start on any Python, and go on in a newer
`python3.X` on `PATH` or say what pk needs. The one 3.12-only call
(`shutil.rmtree(onexc=...)`) sits behind version checks.

Configuration with static analysis on (`pk analyze`) looks for `Python3 3.8`
through CMake's `find_package`, and any interpreter that runs `pk` already
satisfies it.

### CMake

| What | Minimum | Why |
| :-- | :-- | :-- |
| A `pk new` project | 3.25 | presets version 6 (`workflowPresets`) and the kit; built and tested with 3.25, 3.26, 3.27, 3.28, 3.29, 3.31 and 4.0 to 4.5 |
| A project made before QCDX 0.6.0 | 3.30 | its own `CMakeLists.txt` and `CMakePresets.json` say so; after `pk sync` both can say 3.25 |
| Kit as a CMake package (`find_package(QCDX)`, `cmake --install`) | 3.25 | QCDX's own `CMakeLists.txt` |
| Kit through `FetchContent` | 3.25 | same file; it also uses `CMAKE_FIND_PACKAGE_REDIRECTS_DIR` (3.24) |
| CMake that Conan builds dependencies with | 3.30 to < 5 | `deps.json`: `cmake/[>=3.30 <5]` as a `tool_requires` |

The last row of the table is a Conan package (not CMake on `PATH`), except on
FreeBSD, which ConanCenter's `cmake` has no build for: there it is CMake on
`PATH`. The system's CMake has no upper bound in the project files (e.g.,
CMake 4.x works).

pk takes the first CMake on `PATH` (then where installers put one) that is new
enough for the project, so a distribution's older one can stay installed.
CMake 3.24 and older can't read the presets.

### Conan

`pyproject.toml` accepts any Conan 2 version greater than or equal to 2.4.

Conan doesn't accept a `compiler.version` its `settings.yml` doesn't list. The
native profile reads the version from the compiler; newer compilers need newer
Conan:

| Compiler (major) | Oldest Conan version listing it |
| :-- | :-- |
| GCC 14 | 2.3 |
| GCC 15 | 2.16 |
| GCC 16 | 2.29 |
| Clang 18 | 2.2 |
| Clang 19 | 2.8 |
| Clang 20 | 2.14 |
| Clang 21 | 2.20 |
| Clang 22 | 2.27 |
| Clang 23 | 2.33 |
| AppleClang 16 | 2.7 |
| AppleClang 17 | 2.15 |
| AppleClang 21 | 2.28 |

CI pins Conan **2.33.0** (`.github/actions/pk-setup/action.yml`) to cover it
all.

Compilers to oldest supported Conan version (the table above) were found by
checking the last patch release of every Conan 2.x minor line (e.g., 2.29.1
for the 2.29 line).

Conan needs a default profile for the machine. The first build makes it when
there is none (`conan profile detect`; `pk doctor --fix` does, too).
`profiles/native` includes it, and it is the fallback when a project has no
`profiles/native`. Dependencies are built with its C++ standard.

## Compilers

New projects are C++23 and C23. The standards are the project's own
(`pk std`, `pk new --cxx-std= --c-std=`), and they set the floor for the
compiler:

| Toolchain | Minimum for C++23 / C23 | Newest Conan 2.33 knows | Limited by |
| :-- | :-- | :-- | :-- |
| GCC | 13 | 16.2 | CI builds with 13 (cross), 14 (Linux) and 16 (MSYS2); CMake can ask for C++23 from GCC 11 and C23 from 9; GCC 9 builds a new project at C++20 (`pk std 20`) |
| Clang | 18 | 23 | 18 and 20 are tried next to GCC 14's libstdc++; Clang 14 builds a new project at C++20 there (`pk std 20`), and can't read that library's C++23 headers (PK401) |
| AppleClang | 15 | 21 | `cppstd=23` from AppleClang 13; 15 is the oldest any QCDX doc lists |
| MSVC | Visual Studio 2022, C++23 with C17 | not checked | Conan's `msvc` takes C11 and C17 only; a C23 project builds as C23 with CMake 4.2 and Visual Studio 2022 17.9, else as C17; CI builds with Visual Studio 2022's, as `cl` and as clang-cl |

The standards profile (`profiles/standards`) sets them for the project only
(`&:compiler.cppstd`, `&:compiler.cstd`). Conan's profile plugin checks only
plain `compiler.cstd` against the compiler, so a project-only C23 is not
refused for GCC 13; CMake passes it as `-std=c2x`. Dependencies build with
the default profile's standard.

`pk doctor` compares the compiler with the project's standards using CMake's
compile features:

| Standard | GCC | Clang | AppleClang |
| :-- | :-- | :-- | :-- |
| C++17 | 7 | 5 | 10 |
| C++20 | 8 | 5 | 10 |
| C++23 | 11 | 12 | 13 |
| C++26 | 14 | 17 | 16 |
| C99 / C11 | 4 / 5 | 4 / 4 | 4 / 4 |
| C17 | 8 | 7 | 11 |
| C23 | 9 | 9 | 11 |

A compiler can take the flag for a standard long before it has all of that
standard's features; these are floors, not guarantees. The minimums in the
first table are what QCDX is tested with.

`<PREFIX>_CXX_STANDARD` and `<PREFIX>_C_STANDARD` accept 17, 20, 23, 26 and 99,
11, 17, 23; `pk std` takes the same.

### Cross Toolchains

| Cross target | Toolchain | Version | Source |
| :-- | :-- | :-- | :-- |
| `x86_64-linux-gnu` | `x86_64-linux-gnu-gcc` | detected | Debian/Ubuntu `g++-x86-64-linux-gnu` |
| `aarch64-linux-gnu` | `aarch64-linux-gnu-gcc` | detected | Debian/Ubuntu `g++-aarch64-linux-gnu` |
| `x86_64-mingw-w64` | `x86_64-w64-mingw32-gcc` (posix threads) | detected | Debian/Ubuntu `g++-mingw-w64-x86-64` |
| `aarch64-mingw-llvm-w64` | `aarch64-w64-mingw32-clang` | llvm-mingw 20260616 (LLVM 22.1.8), UCRT build | pinned with its SHA-256 in `pk-setup` |

The others are in [`PLATFORMS.md`](PLATFORMS.md#the-newer-targets), and
`pk cross` says what a target needs on this machine. Running their tests takes
`qemu-user`, Wine or Node.js
([`PK.md`](../cmake/projectkit/docs/PK.md#running-what-was-cross-built)).

The Linux cross profiles detect `compiler.version` from their
triple-prefixed GCC binary (falling back to native `gcc` when running on a
matching Linux host architecture) so binaries are cached under the actual
toolchain version's package ID.

## Optional

| Tool | Used by | Minimum | Maximum | Notes |
| :-- | :-- | :-- | :-- | :-- |
| clang-format | `pk format` | 16 | none | `.clang-format` uses `LineEnding` and `InsertNewlineAtEOF` (16); an older one is passed over for a `clang-format-NN` |
| clang-tidy | `pk analyze` | 18 when found by a versioned name | 22 by versioned name | found as `clang-tidy`, or `clang-tidy-22` down to `clang-tidy-18` |
| cppcheck | `pk analyze` | none declared | none | |
| ccache or sccache | every build when installed | any | - | turned off with `<PREFIX>_CCACHE=OFF` |
| pkg-config / pkgconf | verify's pkg-config stage | any | - | |
| Valgrind | `pk memcheck` | any | - | Linux only |
| gdb or lldb | `pk debug` | any | - | the one that is there, or `--with=` |
| gcov or `llvm-cov` | `pk coverage` | the compiler's own | - | comes with GCC and Clang |
| libFuzzer | `pk fuzz` | ships with Clang (on macOS with Homebrew's `llvm`) | - | checked by compiling a probe |
| Google Benchmark or Catch2 | `pk bench` | 1.8.3 / 3.7.1 | none | a package of the project (`pk dep add benchmark`), not of the system; a benchmark with its own `main()` needs neither |
| abidiff (libabigail) | `pk abi` | 1.8 | - | Linux and the BSDs, tried with 2.4. Debian and Ubuntu: `abigail-tools`, openSUSE and Alpine: `libabigail-tools`, others: `libabigail`. Without it: `nm` or `llvm-nm`, on Windows `llvm-readobj`, `dumpbin` or `objdump` |
| AFL++ | `<PREFIX>_FUZZER=afl` | any | - | needs `afl-clang-fast++` or `afl-g++-fast` as the compiler; tried with 4.09 |
| pre-commit | `.pre-commit-config.yaml` | 3.2.0 | none | hook versions are pinned, see below |
| pipx or uv | installing `pk` globally | any | - | `uvx qcdx` and `pipx run qcdx` run it without installing |
| GitHub CLI (`gh`) | creating a repository from the template | any | - | only for that step |

### Pre-Commit Hooks

The hooks run in pre-commit's environments; these versions don't have to be
installed:

| Hook repository | Pinned revision |
| :-- | :-- |
| `pre-commit/pre-commit-hooks` | v6.0.0 |
| `pre-commit/mirrors-clang-format` | v23.1.3 |
| `astral-sh/ruff-pre-commit` | v0.17.0 |
| `python-jsonschema/check-jsonschema` | 0.38.2 |

## Per Dev Machine

### Linux

```bash
sudo apt install g++ cmake ninja-build git python3-pip pipx
pipx install "conan>=2.4,<3"
```

This is for Ubuntu 24.04, as CI uses. Its default GCC 13 builds the default
C++23 / C23 project. CI installs `g++-14` and sets `CC=gcc-14 CXX=g++-14` to
test with a newer one; do the same to match it. A distribution whose packaged
CMake is older than 3.25 (Ubuntu 22.04, Debian 11) needs CMake from `pipx
install cmake`, the `qcdx[tools]` extra, or Kitware's packages; the packaged
one can stay. On other distributions `pk doctor` names their own packages and
package manager: Fedora, Arch, Alpine, openSUSE, Gentoo, Void, NixOS, Solus,
Termux and the BSDs.

### macOS

```bash
xcode-select --install
brew install cmake ninja pipx
pipx install "conan>=2.4,<3"
```

AppleClang comes from Xcode or the Command Line Tools. If `CC` is unset, the
native profile detects AppleClang. Setting `CC` to a Homebrew `clang` switches
the profiles to `compiler=clang`, which the `macos-*` targets don't expect.

### Windows (MSYS2)

| MSYS2 environment | Status | Compiler | C++ runtime |
| :-- | :-- | :-- | :-- |
| `UCRT64` | supported, primary | GCC | libstdc++ |
| `CLANG64` | supported | Clang | libc++ |
| `CLANGARM64` | supported (Windows on Arm) | Clang | libc++ |
| `MINGW64` | **unsupported** | GCC | links `msvcrt.dll` |
| `MSYS` | **unsupported** | GCC | links `msys-2.0.dll`, not a native Windows program |

```bash
pacman -S --needed git \
  mingw-w64-ucrt-x86_64-toolchain \
  mingw-w64-ucrt-x86_64-cmake \
  mingw-w64-ucrt-x86_64-ninja \
  mingw-w64-ucrt-x86_64-python-pip \
  mingw-w64-ucrt-x86_64-pkgconf
python -m pip install --break-system-packages "conan>=2.29,<3"
```

Swap `ucrt-x86_64` for `clang-x86_64` (CLANG64) or `clang-aarch64`
(CLANGARM64). MSYS2's Python is marked as *externally managed* (PEP 668), this
is why `pip` needs `--break-system-packages`; `pipx` avoids this.

`pk` chooses the MSYS2 environment from the first compiler found on `PATH`.

From PowerShell or cmd (no `MSYSTEM`), with no `--toolchain`, no `CC` and no
Visual Studio `cl` on `PATH`, pk takes the gcc (else clang) on `PATH`, MSYS2's
when its `bin` folder is there, and names it for CMake and Conan both: Conan's
own detection would take Visual Studio's MSVC when Visual Studio is installed.
A Developer Prompt (`cl` on `PATH`) builds with MSVC, and so does a machine
where the installed Visual Studio is the only compiler; `--toolchain` or
`CC`/`CXX` pick any other. `pk doctor` says which compiler it found.

### Windows (Visual Studio)

Visual Studio 2022 or newer, or its Build Tools, with the "Desktop
development with C++" workload, then from PowerShell:

```powershell
py -m pip install --user pipx
py -m pipx install "qcdx[tools]"
pk build --toolchain=msvc        # or clang-cl, icx
```

pk finds Visual Studio and loads its environment itself, from any shell
([`PK.md`](../cmake/projectkit/docs/PK.md#compilers-on-windows)), and builds
with it by itself when there is no other compiler;
`pk config set build.toolchain msvc` makes it your default next to one. Projects
on MSVC are C17 (`pk new --c-std=17`, or `pk std 23 17`).

## Versions Pinned in CI

These are GitHub's. On GitLab and Azure `pk ci` installs the same Conan and
llvm-mingw, and Emscripten 7.0.5 for its target
([`CI.md`](../cmake/projectkit/docs/CI.md)).

| What | Version | Where |
| :-- | :-- | :-- |
| Conan | 2.33.0 | `.github/actions/pk-setup/action.yml` |
| Python (pk-setup, Linux and macOS) | 3.12 | same |
| Python (QCDX pytest) | 3.9 and 3.13 | `.github/workflows/ci.yml` |
| CMake (QCDX pytest) | 3.25.0 next to Python 3.9, else the runner's own | same |
| GCC (Linux runners) | 14 (`g++-14`) | `pk-setup` sets `CC=gcc-14` |
| llvm-mingw | 20260616 (LLVM 22.1.8) | `pk-setup` |
| CMake (Linux and macOS) | latest from `lukka/get-cmake` v4.4.2 | `pk-setup` |
| MSYS2 packages | latest at run time (`update: true`) | `pk-setup` |
