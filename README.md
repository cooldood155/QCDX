# QCDX

[![ci](https://github.com/cooldood155/QCDX/actions/workflows/ci.yml/badge.svg)](https://github.com/cooldood155/QCDX/actions/workflows/ci.yml) [![release](https://github.com/cooldood155/QCDX/actions/workflows/release.yml/badge.svg)](https://github.com/cooldood155/QCDX/actions/workflows/release.yml) [![template-sync](https://github.com/cooldood155/QCDX/actions/workflows/template-sync.yml/badge.svg)](https://github.com/cooldood155/QCDX/actions/workflows/template-sync.yml)

[![installs](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fcooldood155%2FQCDX%2Fbadges%2Finstalls-total.json)](https://github.com/cooldood155/QCDX/tree/badges) [![installs/month](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fcooldood155%2FQCDX%2Fbadges%2Finstalls-month.json)](https://github.com/cooldood155/QCDX/tree/badges)
[![XERJ Corpus Hub contributor](https://hub.xerj.org/contributors/cooldood155/badge.svg)](https://hub.xerj.org/contributors/cooldood155)

[Docs](#docs)

QCDX sets up C and C++ projects and runs them for you. `pk new game` gives you
a project that already builds, runs, tests and installs. After that it's
`pk build`, `pk run` and `pk test`, and later `pk package` and `pk release`.

It's plain CMake underneath. `cmake --preset native-debug` works on a machine
that has never had pk, `pk adopt` puts pk on a CMake project you already have,
and `pk eject` takes it out again if you stop liking it.

What you get:

- a small library, an application, a test and a build-time tool that already
  work, in C++, C, or C++ behind a C interface; or only an application, only a
  library, only headers (`--kind`)
- names and folders the way you like them: `notepad++` and `2048` are fine names,
  and sources, headers, apps and tests go where you put them (`--layout=flat`,
  `--place=sources=lib/{name}`)
- short CMake files: `pk_create_library(NAME game)` finds the sources, headers
  and settings by itself, and so do `pk_create_app`, `pk_create_test` and
  `pk_create_tool`
- Linux, macOS, Windows and FreeBSD, with GCC, Clang, MSVC, clang-cl or Intel's
  icx, and cross builds to ARM (32-bit too), RISC-V, musl, MinGW, Android, iOS
  and WebAssembly, tested in QEMU, Wine and Node.js
- packages from Conan, or from vcpkg, FetchContent, CPM, xrepo, conda, Spack or
  the system, all listed in one `deps.json`
- errors that say what went wrong and which command fixes it, and `pk fix`,
  which runs that command
- warnings as errors, hardening, sanitizers, clang-tidy, cppcheck, Valgrind,
  coverage, fuzzing and benchmarks, each a flag or a command
- C++ modules, when your compiler is new enough for them (`--modules`)
- `pk watch test`, which tests again when you save, and `pk debug`
- several projects next to each other built and tested as one, each still with its
  own repository and releases (`pk workspace`)
- a CI for GitHub, GitLab or Azure that builds, tests and releases for all of
  these systems, with the licenses of every library in a release and an SBOM
- the infrastructure out of the way in `.pk/` (`--tree=minimal`), or not in the
  project at all (`--kit=shared`)
- completion in bash, zsh, fish, nushell and PowerShell, and files for VS Code
  and Visual Studio (`pk ide`)
- [`dev/stress.py`](docs/STRESS.md), which tries hundreds of odd folders,
  names, compilers, shells and half-broken setups on your own machine

## Docs

| Doc | What it's for |
| :-- | :-- |
| [Running pk](docs/RUNNING_PK.md) | Installing pk, per-user defaults, checking it works, troubleshooting. |
| [From zero to project](docs/FROM_ZERO_TO_PROJECT.md) | From nothing installed to a packaged project, easiest way first: install, create, build, code, verify, package, cross build. |
| [Requirements](docs/REQUIREMENTS.md) | The tools needed to develop a QCDX (`pk new`) project, and their versions. |
| [Platforms](docs/PLATFORMS.md) | Every system a QCDX project's compiled code can be built for and run on. |
| [Building](docs/BUILDING.md) | Native and cross builds: toolchains, ABIs and runtimes. |
| [Stress test](docs/STRESS.md) | `dev/stress.py`: every edge case pk is tested against, on your own machine. |
| [pk](cmake/projectkit/docs/PK.md) | Every `pk` command, flag and setting. |
| [CMake](cmake/projectkit/docs/CMAKE.md) | Every CMake function (`pk_create_library`, ...) and its arguments. |
| [Dependencies](cmake/projectkit/docs/PK_DEP.md) | `deps.json`, `conan.lock`, `pk dep` and `DEPS_*`. |
| [Tree](cmake/projectkit/docs/TREE.md) | Where each part of a project lives: `pk tree` and `pk new --tree`. |
| [Kits](cmake/projectkit/docs/KIT.md) | Vendored and shared kits, `pk kit`, `pk adopt` and `pk eject`. |
| [Verify](cmake/projectkit/docs/VERIFY.md) | The verification pipeline and its targets. |
| [CI](cmake/projectkit/docs/CI.md) | GitHub Actions, GitLab CI, Azure Pipelines and any other CI. |
| [Packaging](cmake/projectkit/docs/PACKAGE.md) | Conan packaging, editable mode and uploads. |
| [Releases](cmake/projectkit/docs/RELEASE.md) | A project's tagged releases: targets, archives, checks, signing. |
| [Versions](docs/DISTRIBUTION.md) | What a major, minor or patch version means, for QCDX and for your project. |
| [Releasing QCDX](docs/RELEASING.md) | How a QCDX release is made. |
| [Analysers](cmake/projectkit/docs/ANALYSER_LAUNCHER.md) | Clang-tidy and cppcheck integration. |
| [Generated files](docs/GENERATED_FILES.md) | `app_paths`, the export and version headers, and generating your own files. |
| [CMake variables](docs/QCDX_CMAKE_VARIABLES.md) | Every CMake variable and option the kit reads. |
| [Changelog](CHANGELOG.md) | What changed in each version. |
| [Security](SECURITY.md) | Reporting a security problem, and what's covered. |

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
| CMake | 3.25 or newer (an older one on `PATH` next to it is no problem) |
| Conan | 2.4 or newer, below 3 (only when a package is on Conan, the default) |
| Ninja | any recent (or make, with `--generator=make`) |
| Git | any recent (not with `pk new --vcs=none`) |
| Compiler | GCC 13+, Clang 18+, AppleClang 15+, MSVC (Visual Studio 2022+), clang-cl or Intel's icx |

On Windows, the compiler comes from MSYS2 (UCRT64's GCC, CLANG64's or
CLANGARM64's Clang) or Visual Studio (MSVC, clang-cl). `pk doctor` checks all
of it, versions included, and prints the command that fixes what's missing.
The details, and why each number is what it is:
[`REQUIREMENTS.md`](docs/REQUIREMENTS.md).

## Quick start

```bash
pk new myproject --description="What this project is" --license=MIT
cd myproject
pk doctor
pk build
pk run
pk test
```

Or just `pk new`: on a terminal it asks for the name and every choice (what kind
of project, language, tree, package manager, test framework, CI, generator,
standards, license), with your saved defaults as the answers Enter keeps.

The first `build` installs the Conan dependencies and configures CMake; later
builds only rebuild. Each step is one line, with the whole output kept in
`build/pk-logs/`; `-v` shows every Conan and CMake command and all of its
output, and `-n` prints the commands without running anything. When something
fails, `pk fix` fixes it and `pk explain` says what the error means.

`pk new --help` lists every option. Some of them:

| Option | |
| :-- | :-- |
| `--kind=app`, `library`, `header-only` | without a library, without an application, only headers |
| `--lang=c`, `--ext=hxx/cxx` | the language, and what the files end with |
| `--layout=flat`, `merged`, `libs`, ... | where sources, headers, apps and tests go; `--place=PART=FOLDER` for one |
| `--tree=minimal`, `--omit=tools,clangd` | where the rest goes, and what to leave out |
| `--namespace=acme::rocket` | the C++ namespace |
| `--cxx-std=20 --c-std=17` | the standards |
| `--modules` | the sample library as a C++ module |
| `--cross=arm-linux-gnueabihf,...`, `none` | the systems it can be cross-built for |
| `--presets='{os}-{arch}-{compiler}-{type}'` | what the CMake presets are called |
| `--deps=vcpkg`, `fetch`, `cpm`, `xrepo`, `conda`, `spack`, `system`, `none` | the package manager; `none` for a project that needs no package at all |
| `--tests=gtest`, `doctest`, `boost`, `none` | the test framework |
| `--ci=github`, `gitlab`, `azure`, `none` | the CI, or several of them |
| `--generator=make`, `--ide=vscode,vs`, `--vcs=none` | the generator, IDE files, no version control |

Options you always pass can be set once:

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
| `pk watch [COMMAND]` | build, test or run again every time a file changes |
| `pk debug [APP]` | the application in gdb or lldb |
| `pk add lib NAME` | one more library, app, test, fuzz test, benchmark, class, module or file |
| `pk stage` | install into `stage/`, check the package and write a report |
| `pk dep ...` | add, change, remove, update and inspect third-party packages |
| `pk coverage` | run the tests and show the lines they never ran |
| `pk fuzz` | look for inputs that break the fuzz tests |
| `pk bench` | run the benchmarks, and show what got slower since a saved run |
| `pk abi` | whether the shared libraries still fit programs built with the last version |
| `pk sbom` | every library of others in the project, with its license |
| `pk bump minor` | raise the project's version |
| `pk std [CXX [C]]` | show or set the project's C and C++ standards |
| `pk generator [NAME]` | show or set the default CMake generator (`pk build -G NAME` for one tree) |
| `pk ide add vscode` | the files VS Code (or Visual Studio: `vs`) needs to build with pk and debug each app |
| `pk ci add gitlab` | the files of one more CI |
| `pk rename NAME` | a new name, everywhere the project has the old one |
| `pk status` | the build trees, their options and dependency state |
| `pk workspace build` | build (or test, format, ...) every project of a workspace, in the right order |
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
hand, here for a project with its packages on Conan:

```bash
conan install . -pr:a profiles/native -s build_type=Debug --build=missing
cmake --preset native-debug
cmake --build --preset native-debug
ctest --preset native-debug
```

Every new project's README has the ones for its own package manager (but for
conda and Spack, whose environments pk makes). Which files pk writes, and what
happens to your edits in them:
[`PK.md`](cmake/projectkit/docs/PK.md#what-pk-writes-and-what-stays-yours).

## Adding code

`pk add` makes the files and the CMake call that builds them, in the place this
project has for them:

```bash
pk add lib engine               # a library with its tests
pk add app viewer --link=engine
pk add class engine/Camera      # a header and a source
pk add fuzz engine/scene        # a fuzz test
pk add module engine/render     # a C++ module
```

By hand it is not much more. Each kind of target lives in its own directory, named
after the target (a project can have [other places](cmake/projectkit/docs/TREE.md#where-your-code-goes)):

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

Every function and argument: [`CMAKE.md`](cmake/projectkit/docs/CMAKE.md). The full
walkthrough, including tools and cross builds, is in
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
pk dep search json                 # what there is, with its newest versions
pk dep add sqlite3                 # declare it, lock (pin) it, find its CMake package and target
pk dep add "zlib/[>=1.3 <2]"       # with a range of your own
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

Conan is the default package manager. `pk new --deps=MANAGER` (or
`pk dep switch MANAGER`) takes them from vcpkg, from their sources while CMake
configures (`fetch`, `cpm`), from xmake's `xrepo`, from a conda or Spack
environment pk makes under `build/`, or from what the system has (`system`). A
package's own `"manager"` takes just that one from somewhere else:
[`PK_DEP.md`](cmake/projectkit/docs/PK_DEP.md#package-managers).

## Cross builds

Each cross target is a Conan profile in `profiles/` plus matching presets:

```bash
pk list
pk build -x x86_64-mingw-w64
pk build -x wasm32-emscripten        # also: aarch64-linux-gnu, x86_64-linux-musl,
                                     # aarch64-linux-android, arm64-apple-ios, ...
```

`pk` builds the host tools natively first, then the cross build. `pk test -x
aarch64-linux-gnu` runs its tests in QEMU, `-x x86_64-mingw-w64` in Wine, WebAssembly
in Node.js. `pk cross add` gives the project one more target: 32-bit ARM or x86,
RISC-V, or one of your own. Every target: [`PLATFORMS.md`](docs/PLATFORMS.md).

## Verification and CI

`verify.py` runs the full pipeline for each build type: the preset workflow,
every library type, installation, a consumer project that sees only the
installed files, CPack and the host tools.

```bash
pk verify list
pk verify run --build_type=Debug,Release
```

Every project comes with a GitHub Actions workflow that runs it for every push
and pull request to `main` that changes code. It runs on Linux (`x86_64`,
`armv8`), macOS (`armv8`) and Windows (MSYS2 UCRT64), and cross builds for
Windows `x86_64` (MinGW-w64) and `arm64` (llvm-mingw).

On GitLab or Azure, `pk new --ci=gitlab` (or `azure`, or both) writes that one's
file instead, and `pk ci add gitlab` adds it to a project you have. What the jobs do
is in `pk ci run`, so it is three lines in any other CI as well:
[`CI.md`](cmake/projectkit/docs/CI.md).

## Packaging

```bash
pk package create --build_type=Debug,Release
```

This builds the Conan package, then builds a small consumer against it. Other
projects use it like any Conan package:

```cmake
find_package(myproject CONFIG REQUIRED)
target_link_libraries(other PRIVATE myproject::myproject)
```

## Releases

Push a version tag and CI builds, tests and archives every target, then
creates a draft GitHub release with checksums (on GitLab a release you start with
one click, on Azure an artifact):

```bash
pk bump 1.2.0
git commit -am "myproject 1.2.0"
git tag -s v1.2.0 -m "myproject 1.2.0"
git push origin main v1.2.0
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
pk kit use 0.7.0             # later: the next release's kit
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

Where each part goes can be changed, when you make the project or later
(`pk tree apply`): [`TREE.md`](cmake/projectkit/docs/TREE.md).

## Without pk new

The kit is also a CMake package, for a project of your own layout:

```cmake
find_package(QCDX X.Y REQUIRED)    # X.Y as in 'pk --version'; 'pk cmake-dir' prints where it is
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

## When not to use it

- For one `.cpp` file. `g++ main.cpp` is faster than any project.
- When your team already builds with Bazel or Meson and is happy with it. QCDX
  sits on top of CMake, it doesn't replace it.
- In a big CMake repository with rules of its own, try `pk adopt` on a branch
  first. It adds files and two lines in `CMakeLists.txt`, and `pk eject` takes
  them away again.
- When you need something that never changes. QCDX is still before 1.0
  ([what that means](docs/DISTRIBUTION.md#before-100-now)). Your project keeps
  the kit it was made with until you run `pk sync`. A new release can't break
  it, and it would still build if there were never another one.

## Contributing

Work on QCDX from a clone installed as `pk_dev`, next to the released `pk`
([how](docs/RUNNING_PK.md#2-install-from-a-clone)). `python -m pytest` runs
the tests, and [`python dev/stress.py --quick`](docs/STRESS.md) tries pk on
your machine. A change users would notice goes in [`CHANGELOG.md`](CHANGELOG.md)
under `## [Unreleased]`, in the same pull request. Issues and ideas:
[GitHub issues](https://github.com/cooldood155/QCDX/issues).

## License

MIT, see [`LICENSE`](LICENSE).
