# QCDX

[![ci](https://github.com/cooldood155/QCDX/actions/workflows/ci.yml/badge.svg)](https://github.com/cooldood155/QCDX/actions/workflows/ci.yml) [![release](https://github.com/cooldood155/QCDX/actions/workflows/release.yml/badge.svg)](https://github.com/cooldood155/QCDX/actions/workflows/release.yml) [![template-sync](https://github.com/cooldood155/QCDX/actions/workflows/template-sync.yml/badge.svg)](https://github.com/cooldood155/QCDX/actions/workflows/template-sync.yml)

[![installs](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fcooldood155%2FQCDX%2Fbadges%2Finstalls-total.json)](https://github.com/cooldood155/QCDX/tree/badges) [![installs/month](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fcooldood155%2FQCDX%2Fbadges%2Finstalls-month.json)](https://github.com/cooldood155/QCDX/tree/badges)
[![XERJ Corpus Hub contributor](https://hub.xerj.org/contributors/cooldood155/badge.svg)](https://hub.xerj.org/contributors/cooldood155)

[Documentation](#documentation)

QCDX creates, builds, tests, packages and releases C and C++ projects with
CMake and Conan. `pk new` makes a project that already has a working library,
application, test and build-time tool, so it configures, builds, tests,
installs and packages before you start writing code. `pk` then runs every
day-to-day step for you.

- **CMake 3.30+, Ninja and Conan 2**, with presets for native builds, host
  tools and cross builds.
- **One call per target**: `pk_create_library`, `pk_create_app`,
  `pk_create_test` and `pk_create_tool` find their sources, headers and
  settings by convention.
- **C and C++**: C++ libraries, C libraries, and C interfaces implemented in
  C++, each with a generated export header (`export.hpp` or `export.h`). The
  standards are the project's choice (`pk std`).
- **Static, shared or both** from one build, chosen per project or pinned per
  library.
- **Checks built in**: warnings, hardening, sanitizers, clang-tidy, cppcheck,
  Valgrind and coverage, each one option away.
- **Your tree**: put each part of the project where you want it, hide the
  infrastructure in `.pk/` (`pk new --tree=minimal`), and add folders of your
  own that CMake finds with `pk_tree_dir()`.
- **Git or not**: `pk new --vcs=none` makes no repository, and `pk sync`,
  `pk rename` and `pk tree apply` work without one.
- **Your IDE**: `pk ide add vscode` (or `vs`) writes the tasks and debug
  configurations VS Code (or Visual Studio) needs; CLion and Xcode open the
  project as it is.
- **Shared kits**: install the kit once per machine and keep none in your
  projects (`pk new --kit=shared`, `pk kit share`); change any of its files
  per project, or save your changes as a kit of your own for other projects.
- **Any CMake project**: `pk adopt` brings pk to an existing one, `pk eject`
  leaves a plain CMake project behind.
- **`pk`**, one command line for all of it. Conan and CMake rarely have to be
  typed by hand, and when something fails `pk` says why and how to fix it.

## Install

```bash
pipx install qcdx              # pk, with your own Conan, CMake and Ninja
pipx install "qcdx[tools]"     # pk, plus Conan, CMake and Ninja
```

On MSYS2, install CMake and Ninja with pacman and use the first line: PyPI
has no CMake or Ninja built for MSYS2's Python. `uv tool install qcdx` works
the same way. No installer? Every
[release](https://github.com/cooldood155/QCDX/releases) has `pk.pyz`, all of
QCDX in one file: `python pk.pyz new myproject`. Every way to install it, and
how to make your shell find `pk`, is in
[`RUNNING_PK.md`](docs/RUNNING_PK.md).

## Requirements

| Tool | Version |
| :-- | :-- |
| Python | 3.9 or newer |
| CMake | 3.30 or newer |
| Conan | 2.4 or newer, below 3 (only when a package is on Conan, the default) |
| Ninja | any recent (or make, with `--generator=make`) |
| Git | any recent (not with `pk new --vcs=none`) |
| Compiler | GCC 13+, Clang 18+, AppleClang 15+, MSVC (Visual Studio 2022+), clang-cl or Intel's icx |

On Windows, the compiler comes from MSYS2: UCRT64 (GCC), CLANG64 or
CLANGARM64 (Clang). `pk doctor` checks all of it, versions included, and
prints the command that fixes what's missing. The details, and why each number
is what it is: [`REQUIREMENTS.md`](docs/REQUIREMENTS.md).

## Quick start

```bash
pk new myproject --description="What this project is" --license=MIT
cd myproject
pk doctor --fix
pk build
pk run
pk test
```

Or just `pk new`: on a terminal it asks for the name and every choice (tree,
package manager, test framework, generator, standards, license), with your
saved defaults as the answers Enter keeps.

The first `build` installs the Conan dependencies and configures CMake; later
builds only rebuild. Each step is one line, with the whole output kept in
`build/pk-logs/`; `-v` shows every Conan and CMake command and all of its
output, and `-n` prints the commands without running anything. When something
fails, `pk fix` fixes it and `pk explain` says what the error means.

`pk new --help` lists every option: the tree (`--tree=minimal`), parts to
leave out (`--omit=tools,clangd`), the standards (`--cxx-std=20 --c-std=17`),
the package manager (`--deps=vcpkg`, `fetch`, `cpm`, `xrepo`, `conda`, `spack`,
`system`, or `--deps=none` for a project that needs no package at all), the test framework (`--tests=gtest`), the generator
(`--generator=make`), IDE files (`--ide=vscode,vs`), no version control (`--vcs=none`). Options you always pass can be set once:

```bash
pk config set new.license MIT
pk config set new.author "Your Name <you@example.com>"
pk config set new.tree minimal
```

`pk list` shows every project `pk` knows about.

## Everyday commands

| Command | What it does |
| :-- | :-- |
| `pk build [TYPE]` | install dependencies, configure and build, each only when needed |
| `pk run [APP] -- ARGS` | build one application and run it |
| `pk test [TYPE]` | build with tests and run them with ctest |
| `pk stage` | install into `stage/`, check the package and write a report |
| `pk dep ...` | add, change, remove, update and inspect third-party packages |
| `pk std [CXX [C]]` | show or set the project's C and C++ standards |
| `pk generator [NAME]` | show or set the default CMake generator (`pk build -G NAME` for one tree) |
| `pk ide add vscode` | the files VS Code (or Visual Studio: `vs`) needs to build with pk and debug each app |
| `pk status` | the build trees, their options and dependency state |
| `pk doctor` | tools, versions and environment, with the fix for each problem |
| `pk sync` | bring kit updates from QCDX into the project |
| `pk full-clean` | remove everything the build generated |
| `pk help COMMAND` | every flag a command accepts |

Build types are `debug` (default), `release`, `relwithdebinfo` and
`minsizerel`. Options such as `--werror`, `--lib=shared` or
`--sanitize=address,undefined` are remembered per build tree. Every command,
flag and setting: [`PK.md`](cmake/projectkit/docs/PK.md).

Every project also carries its own `scripts/pk.py`, so it builds on a machine
without QCDX installed: `./scripts/pk.py build` (`python scripts\pk.py build`
from PowerShell or cmd).

### Without pk

`pk` only decides which of these steps are needed. They can always be run by
hand:

```bash
./scripts/package.py install --build_type=Debug
cmake --preset native-debug
cmake --build build/native-debug
ctest --test-dir build/native-debug --output-on-failure
```

## Adding code

Each kind of target lives in its own directory, named after the target:

| Target | Sources | Declared in |
| :-- | :-- | :-- |
| Library | `src/<name>/`, public headers in `include/<name>/` | `src/CMakeLists.txt` |
| Application | `apps/<name>/` | `apps/CMakeLists.txt` |
| Tests (Catch2, GoogleTest, doctest, Boost.Test or plain) | `tests/<name>/` | `tests/CMakeLists.txt` |
| Build-time tool | `tools/` | `tools/CMakeLists.txt` |

```cmake
pk_create_library(NAME myproject REQUIRE_SOURCES REQUIRE_PUBLIC_HEADERS)
pk_create_app(NAME myproject DEFAULT_DIRS LINK_PRIVATE myproject::myproject)
pk_create_test(NAME myproject)
```

A library with a C interface and a C++ implementation takes `LANGUAGE C`: its
public headers are `.h` files, its export header becomes `export.h`, and its
private headers in `src/<name>/` can be C++.

The full walkthrough, including tools and cross builds, is in
[`FROM_ZERO_TO_PROJECT.md`](docs/FROM_ZERO_TO_PROJECT.md).

## Standards

New projects are C++23 and C23. Pick others when creating the project, or
change them at any time:

```bash
pk new myproject --cxx-std=20 --c-std=17
pk std               # C++20  C17   from profiles/standards
pk std 23 23
```

The standards apply to the project only; dependencies keep the default
profile's, so Conan Center's prebuilt binaries still match. How it works:
[`PK.md`](cmake/projectkit/docs/PK.md#standards).

## Dependencies

Third-party packages are declared once, in `deps.json`, and pinned in
`conan.lock`; both are committed. `conanfile.py` and the CMake creators read
`deps.json`.

```bash
pk dep add "sqlite3/[>=3.45 <4]"   # declare, lock (pin) and discover package/target
pk dep ls                          # what is declared, locked and used by what
pk dep why zlib                    # who pulls this package in and who uses it
pk dep update sqlite3              # newest version within the range
pk dep check                       # deps.json, CMake and the lock all match
```

```cmake
pk_create_library(NAME myproject ... DEPS_PRIVATE sqlite3)
```

Versions only change when you ask (`add`, `update`, or a new range); builds
fail rather than resolve past the lock. Details:
[`PK_DEP.md`](cmake/projectkit/docs/PK_DEP.md).

Conan is the default package manager. `pk new --deps=MANAGER` (or `pk dep
switch MANAGER`) takes them from vcpkg, from their sources while CMake
configures (`fetch`, `cpm`), from xmake's `xrepo`, from a conda or Spack
environment pk makes under `build/`, or from what the system has (`system`);
and a package's own `"manager"` takes just that one from somewhere else:
[`PK_DEP.md`](cmake/projectkit/docs/PK_DEP.md#package-managers).

## Cross builds

Each cross target is a Conan profile in `profiles/` plus matching presets:

```bash
pk list
pk build -x x86_64-mingw-w64
pk build -x wasm32-emscripten        # also: aarch64-linux-gnu, x86_64-linux-musl,
                                     # aarch64-linux-android, arm64-apple-ios, ...
```

`pk` builds the host tools natively first, then the cross build. Binaries built
for another system can't run here: tests are built but not run on cross
builds. Every target: [`PLATFORMS.md`](docs/PLATFORMS.md).

## Verification and CI

`verify.py` runs the full pipeline for each build type: the preset workflow,
every library type, installation, a consumer project that sees only the
installed files, CPack and the host tools.

```bash
pk verify list
pk verify run --build_type=Debug,Release
```

Every project comes with a GitHub Actions workflow that runs it for every push
and pull request to `main` that changes code: on Linux (`x86_64`, `armv8`),
macOS (`armv8`) and Windows (MSYS2 UCRT64), and as cross builds for Windows
`x86_64` (MinGW-w64) and `arm64` (llvm-mingw).

## Packaging

```bash
pk package create --build_type=Debug,Release
```

This builds the Conan package, then builds a small consumer against it. Other
projects use it like any Conan package:

```cmake
find_package(myproject REQUIRED)
target_link_libraries(other PRIVATE myproject::myproject)
```

## Releases

Push a version tag and CI builds, tests and archives every target, then
creates a draft GitHub release with checksums:

```bash
git tag -s v1.2.0 -m "myproject 1.2.0"
git push origin v1.2.0
```

The tag must match `project(VERSION)`. Targets, archive contents, signing and
a separate releases repository are set in
`scripts/helpers/release/release.conf`, and every step also runs locally:

```bash
pk release stage linux-x86_64
pk release pack linux-x86_64
```

Details: [`RELEASE.md`](cmake/projectkit/docs/RELEASE.md). What a version
number promises to the people using your project:
[`DISTRIBUTION.md`](docs/DISTRIBUTION.md).

## Keeping the kit up to date

Every project carries its own copy of the kit (`cmake/projectkit/` and the
scripts), so upgrading QCDX never changes a project by itself. When QCDX
improves, bring the changes in with one command:

```bash
pk sync -n
pk sync
```

Only QCDX's changes are applied, as a 3-way merge: changes made to the kit in
your project are kept. The result is a single commit.

Or keep no copy at all: on a shared kit, the kit is installed once per machine
(`~/.pk/kits`) and every project on it uses that one copy, with the files you
change pulled into the project and laid over it.

```bash
pk kit share                 # this project: its kit moves out to ~/.pk/kits
pk kit pull Dependencies.cmake   # a kit file to change, in this project only
pk kit save mykit --use      # those changes as a kit of your own, for other projects too
pk kit use 0.6.0             # later: the next release's kit
pk kit list                  # the kits here, and how many projects use each
```

Details: [`KIT.md`](cmake/projectkit/docs/KIT.md).

## Layout

The classic tree (`pk tree` shows a project's own; `pk tree minimal` another):

```text
myproject/
  CMakeLists.txt           project(), pk_project_setup and the subdirectories
  CMakePresets.json        native, host-tools and cross presets
  conanfile.py             Conan recipe, version read from CMakeLists.txt
  deps.json, conan.lock    the dependencies and their pinned versions
  profiles/                Conan profiles: native, standards, cross targets, CI
  include/<name>/          public headers
  src/<name>/              library sources and private headers
  apps/<name>/             applications
  tests/<name>/            tests
  tools/                   build-time tools
  cmake/projectkit/        the kit, updated with pk sync
  scripts/                 pk.py, verify.py, package.py, release.py, bootstrap.py, settings
  AGENTS.md                how to work on the project, for AI agents and new contributors
```

Where each part goes can be changed: [`TREE.md`](cmake/projectkit/docs/TREE.md).

## Without pk new

The kit is also a CMake package, for a project of your own layout:

```cmake
find_package(QCDX 0.4 REQUIRED)    # 'pk cmake-dir' prints where it is
include(ProjectKit)
```

or straight from a release, with nothing installed:

```cmake
include(FetchContent)
FetchContent_Declare(qcdx
  URL      https://github.com/cooldood155/QCDX/releases/download/vX.Y.Z/qcdx-X.Y.Z.tar.gz
  URL_HASH SHA256=...)     # from the release's SHA256SUMS
FetchContent_MakeAvailable(qcdx)
find_package(QCDX X.Y REQUIRED)
include(ProjectKit)
```

Or let pk adopt it: `pk adopt` adds what pk needs next to the project's own
files (presets, settings, profiles, the kit, two lines after `project()`), so
`pk build`, `pk test` and the rest work on it; `pk eject` takes it all back.
`pk eject` in a `pk new` project leaves a plain CMake project, with the kit's
CMake modules as the project's own in `cmake/modules/`
([`KIT.md`](cmake/projectkit/docs/KIT.md#adopting-and-ejecting)).

[QCDX-template](https://github.com/cooldood155/QCDX-template) is what
`pk new qcdx` creates, kept up to date on every release, for anyone who wants a
GitHub template ("Use this template") instead.

## Documentation

| Document | Covers |
| :-- | :-- |
| [`FROM_ZERO_TO_PROJECT.md`](docs/FROM_ZERO_TO_PROJECT.md) | from nothing installed to a packaged project, easiest way first: install, create, build, code, verify, package, cross build |
| [`RUNNING_PK.md`](docs/RUNNING_PK.md) | installing pk, per-user defaults, checking it works, troubleshooting |
| [`REQUIREMENTS.md`](docs/REQUIREMENTS.md) | the tools needed to develop a QCDX (`pk new`) project, and their versions |
| [`PLATFORMS.md`](docs/PLATFORMS.md) | every system a QCDX project's compiled code can be built for and run on |
| [`BUILDING.md`](docs/BUILDING.md) | native and cross builds: toolchains, ABIs and runtimes |
| [`PK.md`](cmake/projectkit/docs/PK.md) | every `pk` command, flag and setting |
| [`PK_DEP.md`](cmake/projectkit/docs/PK_DEP.md) | `deps.json`, `conan.lock`, `pk dep` and `DEPS_*` |
| [`TREE.md`](cmake/projectkit/docs/TREE.md) | where each part of a project lives: `pk tree` and `pk new --tree` |
| [`KIT.md`](cmake/projectkit/docs/KIT.md) | vendored and shared kits, `pk kit`, `pk adopt` and `pk eject` |
| [`VERIFY.md`](cmake/projectkit/docs/VERIFY.md) | the verification pipeline and its targets |
| [`PACKAGE.md`](cmake/projectkit/docs/PACKAGE.md) | Conan packaging, editable mode and uploads |
| [`RELEASE.md`](cmake/projectkit/docs/RELEASE.md) | a project's tagged releases: targets, archives, checks, signing |
| [`DISTRIBUTION.md`](docs/DISTRIBUTION.md) | what a major, minor or patch version means, for QCDX and for your project |
| [`RELEASING.md`](docs/RELEASING.md) | how a QCDX release is made |
| [`ANALYSER_LAUNCHER.md`](cmake/projectkit/docs/ANALYSER_LAUNCHER.md) | clang-tidy and cppcheck integration |
| [`GENERATED_FILES.md`](docs/GENERATED_FILES.md) | `app_paths`, the export header, and generating your own files |
| [`QCDX_CMAKE_VARIABLES.md`](docs/QCDX_CMAKE_VARIABLES.md) | every CMake variable and option the kit reads |

## Contributing

Work on QCDX from a clone installed as `pk_dev`, next to the released `pk`
([how](docs/RUNNING_PK.md#2-install-from-a-clone)). `python -m pytest` runs
the tests. A change users would notice goes in [`CHANGELOG.md`](CHANGELOG.md)
under `## [Unreleased]`, in the same pull request. Issues and ideas:
[GitHub issues](https://github.com/cooldood155/QCDX/issues).

## License

MIT, see [`LICENSE`](LICENSE).
