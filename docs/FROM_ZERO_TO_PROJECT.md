# From nothing to a working project

The whole path is here!! Install QCDX, create a project, build it, add your own
code and dependencies, verify it, package it, use it from another project,
cross build it, and keep its kit up to date. The short version:

```bash
pipx install "qcdx[tools]"
pk new myproject --description="What this project is" --license=MIT
cd myproject
pk doctor
pk build
pk run
pk test
```

Each step below says what it does, what it does for you, and the other ways
to do it when the easiest one doesn't fit.

## 1. Install

### 1.1 A compiler, Python and Git

QCDX needs Python 3.9 or newer, Git, and a C and C++ compiler. Conan, CMake
and Ninja come with it (1.2) unless you already have them. Pick your system:

**Linux** (Ubuntu 24.04; GCC 13 or newer, or Clang 18 or newer elsewhere):

```bash
sudo apt install g++ git pipx
pipx ensurepath
```

**macOS** (AppleClang 15 or newer comes with the Command Line Tools):

```bash
xcode-select --install
brew install pipx
pipx ensurepath
```

**Windows, MSYS2 UCRT64** (GCC), from the UCRT64 shell:

```bash
pacman -S --needed git \
  mingw-w64-ucrt-x86_64-toolchain \
  mingw-w64-ucrt-x86_64-cmake \
  mingw-w64-ucrt-x86_64-ninja \
  mingw-w64-ucrt-x86_64-python-pipx
pipx ensurepath
```

MSYS2 brings CMake and Ninja itself: PyPI has no CMake or Ninja built for
MSYS2's Python, so install pk without the `tools` extra there (1.2). CLANG64
and CLANGARM64 work the same way with their own packages.

**Windows, Visual Studio** (MSVC or clang-cl): Visual Studio 2022 or newer, or
its Build Tools, with the "Desktop development with C++" workload, plus
[Python](https://www.python.org/downloads/) and
[Git](https://git-scm.com/download/win). From PowerShell:

```powershell
py -m pip install --user pipx
py -m pipx ensurepath
```

Open a new shell after `ensurepath`. Every version and why it is what it is:
[`REQUIREMENTS.md`](REQUIREMENTS.md).

### 1.2 Install pk

```bash
pipx install "qcdx[tools]"     # pk, plus Conan, CMake and Ninja
```

On MSYS2, and anywhere Conan, CMake and Ninja are installed already:

```bash
pipx install qcdx
pipx install "conan>=2.4,<3"   # only if Conan isn't installed yet
```

Check it:

```bash
pk --version
```

This installs `pk` (and the same command as `qcdx`) on `PATH`, so it works
from every shell. Tools already on the system are used before the ones the
extra brings, unless they are too old (CMake before 3.25, Conan before 2.4).
`pipx upgrade qcdx` updates it; existing projects don't change until you
`pk sync` them (10).

### 1.3 Other ways to get pk

| Way | Command | When |
| :-- | :-- | :-- |
| uv | `uv tool install "qcdx[tools]"` | you use uv instead of pipx |
| pip | `python -m pip install --user qcdx` | neither pipx nor uv is available; you put its folder on `PATH` yourself |
| No install | `uvx qcdx new myproject` or `pipx run qcdx new myproject` | try it once, or create a project and use its own `scripts/pk.py` after |
| One file | `python pk.pyz new myproject` | `pk.pyz` from a [release](https://github.com/cooldood155/QCDX/releases), nothing to install |
| From a clone | `pipx install -e . --suffix=_dev` | working on QCDX itself, as `pk_dev` next to the released `pk` |

Each of them, how to make your shell find `pk`, and what to do when it
doesn't: [`RUNNING_PK.md`](RUNNING_PK.md).

## 2. Create the project

### 2.1 pk new

```bash
pk new myproject --description="What this project is" --license=MIT
cd myproject
```

Or just `pk new`: on a terminal it asks for the name and every choice, with
your saved defaults as the answers Enter keeps.

The project has a library, an application, tests and a build-time tool, all
named `myproject` (also the C++ namespace), and it builds right away. It is a
git repository with one commit, and the kit records which QCDX commit it came
from, for `pk sync` (10). Not on git? `--vcs=none` makes no repository, and
every command still works without one, `pk sync` included.

`pk new --help` lists every choice. The ones that change what you get:

| Choice | Examples |
| :-- | :-- |
| what it is | `--kind=library`, `header-only`, `app` (only an application); `--lang=c` |
| where your code goes | `--layout=merged` (headers next to their sources), `single`, `flat`, `libs`, `tiny`; `--place=sources=code,tests=test` for any other place ([`TREE.md`](../cmake/projectkit/docs/TREE.md#where-your-code-goes)) |
| what things are called | names like `my-lib` and `Notepad++`; `--namespace=acme::rocket`, `--ext=h/cpp` ([`PK.md`](../cmake/projectkit/docs/PK.md#names)) |
| what else is in it | `--tree=minimal` (the kit and settings out of sight in `.pk/`), `--omit=tools,clangd`, `--ide=vscode,vs`, `--ci=gitlab` |
| packages and tests | `--deps=vcpkg`, `--tests=gtest` |
| how it is built | `--cxx-std=20 --c-std=17`, `--generator=make`, `--kit=shared` |

All of it can be changed later too, by `pk tree`, `pk add`, `pk rename`, `pk ci`
and the others. Choices you always make can be saved once:

```bash
pk config set new.license MIT
pk config set new.author "Your Name <you@example.com>"
```

On GitHub, with the [GitHub CLI](https://cli.github.com):

```bash
gh repo create myproject --source=. --public --push
```

Visual Studio has C23 only with a new CMake, and builds the C code as C17
otherwise: `--c-std=17` starts the project there (3).

### 2.2 From the GitHub template

[QCDX-template](https://github.com/cooldood155/QCDX-template) is what
`pk new qcdx` creates, kept up to date on every QCDX release. Use it when you
want a repository first and nothing installed:

```bash
gh repo create my-project --template cooldood155/QCDX-template --public --clone
cd my-project
```

Without the GitHub CLI, press **Use this template** on its page, create the
repository and clone it. Then give the project its own name. The rename covers
directories, file names and file contents, and refuses to run on a dirty tree
so `git diff` shows exactly what it changed (`--dry-run` shows the plan
first). `--allow-ambiguous` is needed because the template's name, `qcdx`, is
also a word of the kit; the template's own docs go first, since they are about
QCDX:

```bash
git rm -rq docs CHANGELOG.md && git commit -qm "Drop the template's own docs"
./scripts/pk.py rename myproject --allow-ambiguous --description="What this project is" --version=0.1.0
git diff --stat
git add -A && git commit -m "Rename to myproject"
```

`pk rename` is the same command when pk is installed. Then check `url` in
`conanfile.py`, and rewrite `README.md`, which still describes the template.

### 2.3 A CMake project you already have

```bash
cd existing-project
pk adopt
```

It adds what pk needs next to the project's own files (presets, settings,
profiles, the kit, two lines after `project()`), so `pk build`, `pk test` and
the rest work on it. `pk eject` takes it all back:
[`KIT.md`](../cmake/projectkit/docs/KIT.md#adopting-and-ejecting).

### 2.4 No pk at all

A project made with pk doesn't need pk to build. Whoever clones it can use
CMake (and Conan, when the packages come from there) with the presets in
`CMakePresets.json`; the commands are in the project's own README and in
[section 3](#3-first-build).

The kit is also a CMake package (`find_package(QCDX)`, or `FetchContent` from
a release) for a project of your own layout and your own build commands:
[`README.md`](https://github.com/cooldood155/QCDX#without-pk-new).

## 3. First build

```bash
pk doctor
pk build
pk run
pk test
```

`doctor` checks the tools, their versions and the compiler against the
project's standards, and prints the command that fixes each problem. `build`
installs the dependencies, configures and builds, each only when needed, one
line per step: `-v` shows every command and all of its output, and
`build/pk-logs/` keeps it either way. Conan needs a default profile on every
machine; the first build makes it when there is none (`pk doctor --fix` does,
too). `run` builds the application and starts it. `test` turns the tests on in
the tree, builds and runs ctest.

When something fails, `pk fix` applies the fix pk printed and runs the command
again, and `pk explain` says what the error means. `pk watch test` does it all
again after every save, and `pk debug` starts the application in gdb or lldb.

Build types are `debug` (default), `release`, `relwithdebinfo` and
`minsizerel`: `pk build release`. Options are remembered per build tree:

```bash
pk build --werror --lto
pk test --sanitize=address,undefined
```

Pick the compiler on purpose rather than whatever is first on `PATH`
([`PK.md`](../cmake/projectkit/docs/PK.md#toolchains)):

```bash
pk build --toolchain=clang
pk build --toolchain=msvc          # Windows: pk loads Visual Studio's environment itself
pk build --toolchain=gcc           # Windows: MSYS2's gcc (from PowerShell the one on PATH anyway)
pk config set build.toolchain msvc # your default, for every project
```

On a machine without QCDX installed, every project carries its own
`scripts/pk.py`: `./scripts/pk.py build` (`python scripts\pk.py build` from
PowerShell or cmd).

To work in an IDE, `pk ide add vscode` (or `vs`) writes its files: tasks that
run pk, and a debug configuration per application. CLion opens the folder as
it is, and `pk build -G xcode` makes an Xcode project. `pk ide` says how for
each ([`PK.md`](../cmake/projectkit/docs/PK.md#ides)).

`pk` only decides which steps are needed; they can always be run by hand:

```bash
conan install . -pr:a profiles/native -s build_type=Debug --build=missing
cmake --preset native-debug
cmake --build --preset native-debug
ctest --preset native-debug
```

`conan install` writes `build/Debug/generators/conan_toolchain.cmake` and the
dependency data files. The presets point at that toolchain, so it comes first.
Without a package on Conan (`--deps=none`, `fetch`, `cpm`, `system`) there is
no such step.
`cmake --preset native-debug` configures; the kit checks that Conan's output
exists for that build type and belongs to it, so a mismatch stops there with a
readable message. `cmake --workflow --preset native-debug` is configure, build
and test in one command.

## 4. Add your own code

A new file in a folder that is there is built with the next `pk build`. For
anything more, `pk add` writes the files, the CMake call and the test:

```bash
pk add lib engine                # one more library, with a test
pk add app viewer --link=engine  # an application that uses it
pk add class engine/HttpServer   # a header and a source
```

What it writes is what the sections below describe, for doing it by hand
([`PK.md`](../cmake/projectkit/docs/PK.md#adding-code)). The paths are the
default layout's; `pk tree` shows this project's.

### 4.1 A library

The code a new project starts with is a sample to replace: `core.hpp`,
`core.cpp`, the application's `main.cpp`, the test, and
`scripts/helpers/verify/consumer.cpp`, the program `pk stage` and `pk verify`
build against the installed library. Change that one with the headers and
functions it uses.

Put sources in `src/<project>/` and public headers in `include/<project>/`,
then in `src/CMakeLists.txt`:

```cmake
pk_create_library(
  NAME myproject
  REQUIRE_SOURCES
  REQUIRE_PUBLIC_HEADERS)
```

The kind is deduced from what exists: sources mean a compiled library, public
headers with no sources mean header-only, nothing means an interface library.
It is static unless you ask for another: `pk build --lib=shared` (or `both`), or
`-DBUILD_SHARED_LIBS=ON` with plain CMake. `LOCKED_STATIC`, `LOCKED_SHARED` or
`LOCKED_STATIC_SHARED` in the call pins it to one.

Public headers need the generated export macro, or a shared build exports
nothing:

```cpp
#include <myproject/export.hpp>

MYPROJECT_EXPORT const char* myproject_version();
```

A library with a C interface and a C++ implementation takes `LANGUAGE C`: its
public headers are `.h` files and its export header becomes `export.h`.

### 4.2 An application

Sources in `apps/<project>/`, and in `apps/CMakeLists.txt`:

```cmake
pk_create_app(
  NAME myproject
  DEFAULT_DIRS
  LINK_PRIVATE myproject::myproject)
```

`TARGET_NAME` accepts several names when one set of sources should produce more
than one executable, with `OUTPUT_NAME` matched to it one for one.

C and C++ applications also get a generated `<project>/app_paths.h` (C) or
`<project>/app_paths.hpp` (C++), with the program's location on the system
and the per-user config, data, cache and log folders, all found when the
program runs:

```cpp
#include <myproject/app_paths.hpp>

std::ofstream log{myproject::app_paths().logs / "myproject.log", std::ios::app};
```

```c
#include <myproject/app_paths.h>

const myproject_paths* paths = myproject_app_paths();
if (paths == NULL) {
    fprintf(stderr, "%s\n", myproject_app_paths_error());
    return 1;
}
printf("Settings are in %s\n", paths->config);
```

[`GENERATED_FILES.md`](GENERATED_FILES.md) explains how these work and how to
generate headers and sources of your own.

### 4.3 Tests

Sources in `tests/<project>/`, and in `tests/CMakeLists.txt`:

```cmake
pk_create_test(NAME myproject)
```

The test framework is Catch2 unless the project was made with
`pk new --tests=gtest|doctest|boost|none` or the call says otherwise.
`pk_create_test` finds the framework's package and includes its CMake module
itself, so `FRAMEWORK` is all a test needs:

```cmake
pk_create_test(NAME myproject FRAMEWORK gtest)
```

| `FRAMEWORK` | Package (deps.json) | Links | CTest tests |
| :-- | :-- | :-- | :-- |
| `catch2` (default) | `catch2` | `Catch2::Catch2WithMain` | one per test case (`catch_discover_tests`) |
| `gtest` | `gtest` | `GTest::gtest_main` | one per test case (`gtest_discover_tests`) |
| `doctest` | `doctest` | `doctest::doctest`; one source defines `DOCTEST_CONFIG_IMPLEMENT_WITH_MAIN` | one per test case (`doctest_discover_tests`) |
| `boost` | `boost` (header-only) | `Boost::headers`; one source defines `BOOST_TEST_MODULE` and includes `boost/test/included/unit_test.hpp` | one per executable |
| `none` | none | nothing | one per executable: it passes when `main()` returns 0 |

With MinGW (MSYS2), GoogleTest and doctest executables are one CTest test
each too, run with the compiler's runtime DLLs first on `PATH`; their
discovery runs the executable before that `PATH` fix can apply.

A test can include the library's private headers too, from the directories
(or files) given to `PRIVATE_INCLUDES`, relative to `tests/CMakeLists.txt` or
the project root:

```cmake
pk_create_test(NAME myproject PRIVATE_INCLUDES src/myproject)
```

Only header-only private code, or code built into the static library, links
from a test: a shared library exports only what is marked
`MYPROJECT_EXPORT`.

The creator builds one test executable per library variant, so a
`STATIC+SHARED` build tests both.

`pk coverage` runs the tests and shows the lines of the project they never ran
([`PK.md`](../cmake/projectkit/docs/PK.md#every-day)), and `pk bench` the
benchmarks among them ([`PK.md`](../cmake/projectkit/docs/PK.md#benchmarks)).

### 4.4 Dependencies

Third-party packages are declared once, in `deps.json`, and pinned in
`conan.lock`; both are committed. The test framework comes from there too.

```bash
pk dep search sqlite               # what is it called?
pk dep add sqlite3                 # its newest version, or: "sqlite3/[>=3.45 <4]"
```

```cmake
pk_create_library(NAME myproject ... DEPS_PRIVATE sqlite3)
```

Versions only change when you ask (`pk dep update`, or a new range).
[`PK_DEP.md`](../cmake/projectkit/docs/PK_DEP.md) covers versions, locking,
reports and the other package managers (vcpkg, FetchContent, CPM, xrepo,
conda, Spack, the system's).

### 4.5 A build-time tool

Sources in `tools/`, and in `tools/CMakeLists.txt`:

```cmake
pk_create_tool(
  NAME myproject_codegen
  EXPORT_FILE "${PROJECT_BINARY_DIR}/myprojectHostToolsConfig.cmake"
  SOURCES "codegen.cpp")
```

Tools run on the build machine. A cross build (8) needs them built natively
first; `pk build -x` does that itself, and by hand you point
`<project>HostTools_DIR` at the native build, which is what
`pk_require_host_tools` looks for.

## 5. Verify

```bash
pk verify list
pk verify run --build_type=Debug
pk verify run --build_type=Debug,Release,RelWithDebInfo,MinSizeRel
```

This runs the full pipeline per build type: workflow, library type matrix,
auto-discovery probe, install, a consumer project that only sees installed
files, CPack, and host tools. It starts from nothing: `build/` and `stage/` are
removed first, your own build trees too. `--keep` leaves what it built in place
while you debug. Full detail in [`VERIFY.md`](../cmake/projectkit/docs/VERIFY.md).

For a quicker check of only the tree you are working in, `stage` installs it
into `stage/`, checks the result and writes every finding to
`stage/pk-stage.txt`:

```bash
pk stage
```

Every project also has a GitHub Actions workflow that runs the verification
on Linux, macOS and Windows for each push and pull request to `main`. `pk ci add
gitlab` (or `azure`) writes the same for GitLab CI and Azure Pipelines, and any
other CI needs one job with one command: [`CI.md`](../cmake/projectkit/docs/CI.md).

## 6. Package

```bash
pk package create --build_type=Debug,Release
pk package list
```

`create` builds the Conan package, then builds a small consumer against it.
Full detail in [`PACKAGE.md`](../cmake/projectkit/docs/PACKAGE.md).

A release for people who only want the program is made by the CI, for every
system, when a tag like `v0.1.0` arrives:

```bash
pk bump 0.1.0                    # project(VERSION), or: pk bump minor
git commit -am "myproject 0.1.0"
git tag -s v0.1.0 -m "myproject 0.1.0"
git push origin main v0.1.0
```

It builds, tests and archives every target, each with the licenses of the
libraries in it (`pk sbom` lists them), and leaves a draft to publish:
[`RELEASE.md`](../cmake/projectkit/docs/RELEASE.md).

## 7. Use it from another project

From the Conan cache, in the other project's `conanfile.py`:

```python
def requirements(self):
    self.requires("myproject/0.1.0")
```

Then:

```cmake
find_package(myproject CONFIG REQUIRED)
target_link_libraries(other PRIVATE myproject::myproject)
```

While developing both at once, skip packaging entirely: with the two projects side
by side, `pk workspace init` in the folder above lets each take the other from its
folder ([Workspaces](../cmake/projectkit/docs/PK.md#workspaces)):

```bash
cd path/to                       # has myproject/ and other-project/
pk workspace init

cd other-project
pk dep add myproject
pk build                         # builds myproject first, when it has to
```

## 8. Cross builds

```bash
pk list                          # the cross targets this project has
pk build -x x86_64-mingw-w64
pk build -x wasm32-emscripten
```

The toolchain comes from Conan, also in a project that has no package there.

`pk` builds the host tools natively first, then the cross build. Its tests and
programs run here too when something can run them:

```bash
pk test -x aarch64-linux-gnu     # in QEMU (the package qemu-user)
pk run -x x86_64-mingw-w64       # in Wine
```

Every target and what it needs installed: [`PLATFORMS.md`](PLATFORMS.md) and
[`BUILDING.md`](BUILDING.md); `pk cross` says what is missing on this machine.

One more target, or one less:

```bash
pk cross add arm-linux-gnueabihf                  # one pk knows: pk cross list --all
pk cross add my-board --like=arm-linux-gnueabihf  # one of your own, a copy to change
pk cross remove arm64-apple-ios
```

That is a Conan profile (`profiles/my-board`), a CMake toolchain file
(`cmake/toolchains/my-board.cmake`) and presets (`my-board-debug`, ...). `pk
verify` and releases know it from there (`cross-my-board`):

```bash
pk verify list-possible
pk verify run --cross
pk package create --profile=native --host-profile=x86_64-mingw-w64
```

Cross presets keep Conan's output in a folder per triple rather than
`build/<Type>/`; the kit reads that folder from the toolchain file rather than
guessing it from the build type.

## 9. Static analysis

```bash
pk analyze
pk analyze -O SA_OUTPUT=files
```

`analyze` builds in its own tree, `build/native-debug-analyze`, so the normal
tree keeps compiling at full speed; reports land under
`build/native-debug-analyze/analysis/`. By hand, in the normal tree:

```bash
cmake --preset native-debug -DMYPROJECT_SA_ALL=ON
cmake --preset native-debug -DMYPROJECT_SA_ALL=ON -DMYPROJECT_SA_OUTPUT=files
```

Reports then land under `build/native-debug/analysis/`. `pk sanitize`,
`pk memcheck` (Valgrind) and `pk format` are next to it. Full detail in
[`ANALYSER_LAUNCHER.md`](../cmake/projectkit/docs/ANALYSER_LAUNCHER.md).

## 10. Keeping the kit up to date

Every project carries its own copy of the kit (`cmake/projectkit/` and the
scripts), so upgrading QCDX never changes a project by itself. Bring QCDX's
later changes in with:

```bash
pk sync -n      # what would change
pk sync
```

Only QCDX's changes since the last sync are applied, as a 3-way merge:
changes you made to the kit in this project are kept, and where both sides
changed the same lines you get conflict markers to resolve
(`git reset --merge` undoes the whole sync). The result is one commit, with
`scripts/helpers/pk/upstream.conf` recording the QCDX commit for the next
sync. Don't update by copying a newer `cmake/projectkit` over this one: that
throws away every change made to the kit here.

Or keep no copy at all: a shared kit is installed once per machine
(`~/.pk/kits`) and used by every project on it, with the files you change kept
in the project:

```bash
pk kit share       # this project's kit moves out to ~/.pk/kits
pk kit use 0.7.0   # later: the next release's kit
```

A fork of QCDX sets `PK_UPSTREAM_URL` in `scripts/helpers/pk/pk.conf`.
Details: [`PK.md`](../cmake/projectkit/docs/PK.md#sync-kit-updates-from-the-template)
and [`KIT.md`](../cmake/projectkit/docs/KIT.md).

## 11. Layout

`pk tree` draws a project's own tree; this is the classic one:

```text
myproject/
|-- .github/workflows/     verify.yml and release.yml (CI)
|-- apps/                  applications
|-- cmake/
|   |-- projectkit/        the kit, updated with pk sync
|   `-- toolchains/        cross toolchain files
|-- include/               public headers, include/<project>/
|-- profiles/              Conan profiles: native, standards, cross targets, CI
|-- scripts/               pk.py, verify.py, package.py, release.py, bootstrap.py
|   `-- helpers/           their settings
|-- src/                   library sources and private headers, src/<project>/
|-- tests/                 tests, tests/<project>/
|-- tools/                 build-time tools
|-- CMakeLists.txt         project(), pk_project_setup and the subdirectories
|-- CMakePresets.json      native, host-tools and cross presets
|-- conanfile.py           Conan recipe, version read from CMakeLists.txt
|-- deps.json, conan.lock  the dependencies and their pinned versions
`-- AGENTS.md              how to work on the project, for AI agents and new contributors
```

Each part can live somewhere else (`pk tree minimal` hides the
infrastructure in `.pk/`): [`TREE.md`](../cmake/projectkit/docs/TREE.md).

## 12. First-run checklist

```text
[ ] pipx install "qcdx[tools]"   (or 1.3)
[ ] pk new myproject             (or 2.2 to 2.4)
[ ] pk doctor                    ends with 'ready'
[ ] pk build
[ ] pk test
[ ] pk verify run --build_type=Debug
[ ] pk package create
[ ] git push                     (gh repo create myproject --source=. --public --push)
```

## 13. Troubleshooting the first hour

| Symptom | Cause |
| :-- | :-- |
| `pk: command not found` | The installer's folder isn't on `PATH` yet: open a new shell after `pipx ensurepath`, or see [`RUNNING_PK.md`](RUNNING_PK.md#troubleshooting). |
| `error[PK...]` | `pk explain` says what it means, `pk fix` applies the fix. |
| `no connection to github.com` (PK402) | No network, or a proxy: set `HTTPS_PROXY`. More in [`PK_DEP.md`](../cmake/projectkit/docs/PK_DEP.md#behind-a-proxy-offline-or-with-a-mirror). |
| `the project needs CMake 3.25 or newer` (PK502) | The only CMake here is older (Ubuntu 22.04's, Debian 11's). `pk fix` installs a newer one, which pk takes even when the old one comes first on `PATH`. |
| `gcc 9 has no C++23` (PK401) | The compiler is older than the project's standards: `pk fix` lowers them to its newest (`pk std 20 23`), or install a newer compiler. |
| `CMake can't build in a folder with ';' in its path` (PK904 from `pk new`, PK214 in a project) | CMake or Ninja reads the sign as something else. Move the project; spaces, accents and brackets are fine. |
| `rocket.exe is still running` (PK608) | Windows doesn't replace a program that runs. Close it; without a window it is in the Task Manager. |
| `had no memory left for the compiler` (PK607) | Too many compilers at once for this machine: `pk fix` takes half, `pk build -j1` one. |
| `the compiler crashed` (PK609) | A bug in the compiler, or the machine's memory. `pk fix` tries with one job; the same crash again needs another version of it (`pk build --toolchain=NAME`). |
| `Smart App Control ... blocks a program` (PK216) | Windows 11 blocks new programs nobody has signed, the ones you build too: `pk explain PK216`. |
| `files ... were dated in the future` | A zip from another time zone, or a clock that was ahead. pk has fixed it. |
| `A build type must be specified` | Configured with plain `cmake`, without a preset. Use `pk build`, or `cmake --preset native-debug`. |
| `Conan has not generated dependencies for Debug yet` | The dependencies weren't installed for this build type. `pk build` installs them when needed (`pk deps` by itself). |
| `is not the Conan output for that build type` | The preset's toolchain belongs to another build type. Use the matching preset, or pass `-DCMAKE_TOOLCHAIN_FILE` explicitly. |
| `no sources found for '<project>'` | Sources are not under `src/<project>/`, or a rename left a directory behind. |
| `C23 is built as C17` with MSVC | CMake has no flag for its C23 (older than 4.2, or Visual Studio older than 17.9). `pk std 23 17` when the code should stay at what it has. |
| Shared build links but the consumer sees undefined symbols | Public headers are missing the `<PROJECT>_EXPORT` macro. |
| `cannot determine the project name` from a script | The script ran outside the project, or `project()` is not in the top-level `CMakeLists.txt`. |
| Two projects in one tree fight over options | They don't: options are prefixed per project. Set `<PROJECT>_BUILD_TESTS`, not a bare `BUILD_TESTS`. |
