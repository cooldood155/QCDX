# pk.py

One command line for every day-to-day workflow of a projectkit'd project. `pk`
decides which Conan and CMake steps a request needs and runs only those, one
line per step (`--verbose` shows every command and all of its output). When
something fails it says why, how to fix it and where to read more, and
`pk fix` applies the fix.

```bash
./scripts/pk.py build            # deps + configure + build, Debug
./scripts/pk.py run -- --help    # build the app and run it
./scripts/pk.py test release     # Release, tests on, then ctest
./scripts/pk.py stage            # install into stage/, check it, write a report
./scripts/pk.py full-clean       # remove everything the project generated
./scripts/pk.py sync             # pull kit updates from the QCDX template
./scripts/pk.py help build       # every flag 'build' accepts
```

## Install as a shell command

```bash
echo 'eval "$(/path/to/project/scripts/pk.py shell-init)"' >> ~/.bashrc
```

This defines a `pk` function that runs the nearest `scripts/pk.py` above the
**current directory** (or the `pk.py` wherever `.pk/tree.conf` puts the
scripts), `pk build` then works anywhere inside the project, with
tab completion for commands, flags, build types and app names.

If you want to define a `pk` function that works in any `QCDX` templated
project, save the function to a file once, then nothing depends on where the
script is located. Replace `$HOME` with any absolute prefix you wish:

```bash
grep -n '.pk.bash' ~/.bashrc
/path/to/project_or_global/scripts/pk.py shell-init > "$HOME/.pk.bash"
printf '\n# ProjectKit pk command\n[ -f "$HOME/.pk.bash" ] && . "$HOME/.pk.bash"\n' >> "$HOME/.bashrc"
source "$HOME/.bashrc"
type pk
```

## Commands

| Command     | What it does                                                    |
|-------------|-----------------------------------------------------------------|
| `build`     | deps, configure and build, each only when needed                |
| `run`       | build one app (`<name>_app`) and run it, args after `--`        |
| `test`      | turn tests on, build, run ctest (`-R`, `-L`, args after `--`)   |
| `configure` | deps, then always reconfigure (args after `--` go to CMake)     |
| `deps`      | Conan install for one build type (args after `--` go to Conan)  |
| `dep`       | manage `deps.json` and `conan.lock`; `dep switch` the manager   |
| `install`   | build, then `cmake --install` into `stage/` or `--prefix`       |
| `stage`     | fresh install into `stage/`, checked like verify, with a report |
| `rebuild`   | delete the build tree, then build                               |
| `clean`     | delete one tree; `--deps` also its Conan output                 |
| `full-clean`| delete everything the project generates (`clean --all` too)     |
| `analyze`   | clang-tidy + cppcheck build in `build/<preset>-analyze`         |
| `memcheck`  | Valgrind-labelled tests in `build/<preset>-memcheck` (Linux)    |
| `sanitize`  | tests with sanitizers in `build/<preset>-sanitize`              |
| `format`    | clang-format all C/C++ files, `--check` only reports            |
| `status`    | build trees, their options, Conan output, compile_commands.json |
| `list`      | build types, apps, cross targets and whether each is ready      |
| `doctor`    | tools, versions, standards; `--fix` creates Conan's profile     |
| `fix`       | apply the last error's fix, then run the failed command again   |
| `explain`   | what an error code means (`why` too); the last error without one|
| `sync`      | update the kit from the QCDX template, as one commit            |
| `tree`      | show, check, draw or change where each part lives (`TREE.md`)   |
| `verify`    | runs `scripts/verify.py` with the given arguments               |
| `package`   | runs `scripts/package.py` with the given arguments              |
| `release`   | runs `scripts/release.py` with the given arguments              |
| `rename`    | runs `scripts/bootstrap.py` with the given arguments            |
| `std`       | show or set the project's C and C++ standards (`pk std 20 17`)  |
| `generator` | show or set the project's default CMake generator               |
| `ide`       | write the files VS Code or Visual Studio need ([IDEs](#ides))   |
| `shell-init`| prints the `pk` function and completion for `~/.bashrc`         |

Shortcuts: `b` build, `r` run, `t` test, `c` configure, `i` install,
`st` status, `ls` list, `fmt` format, `purge` or `distclean` full-clean,
`upgrade` sync, plus any *unambiguous* prefix.

Build types are `debug` (`d`), `release` (`r`), `relwithdebinfo` (`rwd`) and
`minsizerel` (`msr`), given as a bare word or with `-t`. The default is Debug.

## What pk decides for you

**Dependencies.** After each install pk writes `build/<Type>/pk-deps.stamp`
with a checksum of `conanfile.py`, `deps.json`, `conan.lock` and the profiles
used (`profiles/standards` included). Conan runs again only when that checksum changes, the toolchain is
missing, `--update` is given, or the tests need Catch2 and the last install
skipped it. Without tests pk passes `tools.build:skip_test=True` and
`tools.graph:skip_test=True`, so Catch2 is neither downloaded nor built.

**Configure.** CMake is configured only when the tree is new, its last
configure did not finish, the dependencies were reinstalled, `--reset` is
given, or a flag asks for a value the CMake cache does not already define.
Repeating a flag **costs nothing**.

**Options are remembered per tree.** They live in the tree's CMake cache,
`pk build --werror` followed by `pk run` keeps `-Werror` without rebuilding.
`--reset` returns the tree to its defaults. Tests start off; `test`,
`memcheck` and `sanitize` turn them on, and they stay on until `--no-tests`.

**Cross builds.** `-x NAME` uses `profiles/NAME` and the `NAME-<type>` preset.
pk first builds the host tools natively in the same build type (the
`host-tools` preset), then installs the cross dependencies and builds. Binaries
cannot be run: `run`, `test`, `memcheck` and `sanitize` refuse `-x`.

**Variants.** `--variant=NAME` builds in `build/<preset>-NAME`, a separate tree
with its own remembered options. `analyze`, `memcheck` and `sanitize` use one
automatically so your normal tree keeps compiling quick.

## Tools

pk runs CMake, CTest, Ninja (or make), Conan, git and, for some commands,
clang-format, clang-tidy, cppcheck, ccache and Valgrind. It finds each one in
this order:

1. `PK_<TOOL>`: an environment variable naming the program or its path
   (`PK_CMAKE`, `PK_CTEST`, `PK_NINJA`, `PK_CONAN`, `PK_GIT`, `PK_MAKE`,
   `PK_CLANG_FORMAT`, `PK_CLANG_TIDY`, `PK_CPPCHECK`, `PK_CCACHE`, ...). One
   that names nothing is an error (PK303), never a silent fallback.
2. `ctest` and `cpack` from the folder `cmake` came from, so one CMake never
   runs another one's tests.
3. `PATH`, then the newest versioned name on it (`clang-format-19`, as Debian
   and Ubuntu install them).
4. Where installers put tools without adding them to `PATH`: the Python
   running pk (pip and pipx's `cmake`, `ninja`, `conan`), `~/.local/bin`,
   Homebrew (its `llvm` is keg-only), MacPorts, `CMake.app`, `/snap/bin`,
   `/usr/lib/llvm-*/bin`, and on Windows Program Files (CMake, LLVM, Git,
   Cppcheck), the CMake and Ninja Visual Studio carries, Scoop, Chocolatey,
   WinGet and Python's `Scripts` folders.

The folders of tools found in 1 and 4 go on `PATH` for everything pk runs
(an override's first, a found folder's last), so Conan and CMake use the same
tools. `PK_TOOLS_PATH=0` leaves `PATH` alone. `pk doctor` shows where each tool
came from when it was not `PATH`.

A tree made with the Ninja generator is built by running its ninja (the
`CMAKE_MAKE_PROGRAM` in its cache) directly, which is what `cmake --build`
does after starting CMake; `PK_CMAKE_BUILD=1` builds through `cmake --build`.

## Toolchains

Which compiler builds a tree is picked on purpose, not by whatever is first on
`PATH` or in `CC`:

```bash
pk build --toolchain=clang        # this tree; it remembers it
pk build --toolchain=gcc-14       # a versioned one
pk build --toolchain=/opt/llvm/bin/clang
pk build --toolchain=msvc         # MSVC (cl), on Windows
pk build --toolchain=clang-cl     # LLVM's clang-cl, MSVC's ABI
pk build --toolchain=icx          # Intel's oneAPI compiler (icx/icpx)
pk build --toolchain=auto         # back to detection
```

`PK_TOOLCHAIN=clang` in `scripts/helpers/pk/pk.conf` is the project's default,
`pk config set build.toolchain clang` yours (every project). The flag wins,
then the tree's remembered one, the project's, yours; with none of them,
detection decides: `CC`/`CXX`, the MSYS2 environment, Visual Studio's `cl` in
a Developer Prompt, and in PowerShell or cmd the gcc (else clang) on `PATH`,
which pk names for CMake and Conan both (Conan's own detection would take
Visual Studio's MSVC there); then Conan's default. The tree remembers `auto`
for a detected compiler.

The C++ compiler is the C compiler's sibling (`clang` -> `clang++`, `gcc-14`
-> `g++-14`, same folder). CMake gets both as `CMAKE_C_COMPILER` and
`CMAKE_CXX_COMPILER`; Conan gets them through `PK_CC`/`PK_CXX`, which the
native profile reads (it detects that compiler's version and sets
`tools.build:compiler_executables`), and they're part of the dependency
checksum, so switching reinstalls the dependencies for the new compiler. A
tree that changes compiler configures from scratch. The banner and
`pk status` show it; `pk doctor` checks your default.

Projects made before QCDX 0.4.0 need the native profile's `PK_CC` lines for
Conan to follow (copy them from QCDX's `template/profiles/native`); on the
fetch and system managers it works without them.

### Compilers on Windows

`msvc` (or `cl`), `clang-cl` and `icx` are one program for C and C++ (off
Windows, icx's C++ is `icpx`). They need Visual Studio's environment
(`INCLUDE`, `LIB`, the tools on `PATH`), which pk loads itself outside a
Developer Command Prompt: it finds Visual Studio (or its Build Tools) with the
C++ workload through `vswhere` (`PK_VS_PATH` names another installation), runs
its `vcvarsall.bat` for this machine (x64 or arm64) and keeps what it set in
`build/pk-msvc-env.json` until `vcvarsall.bat` changes. It works from an
MSYS2 shell too; NMake Makefiles get the same environment.

Conan builds the dependencies for that compiler's ABI: the template's native
profile gives MSVC-style compilers Windows settings of their own (MSVC's
dynamic runtime, `compiler.runtime_version` from the toolset for clang-cl),
not the default profile's, which in MSYS2 is gcc's. Conan's `msvc` takes
C++14 to C++23 and C11 or C17 only, so a project on C23 stops with PK401 and
the `pk std` that fits (`pk std 23 17`); `pk doctor` says so first. Conan's
`intel-cc` has no C standard at all: for icx the native profile leaves
`profiles/standards` out and pk passes the C++ one itself. Projects made before
QCDX 0.6.0 need the template's `profiles/native` for these compilers.

The Visual Studio generators pick their compiler themselves: MSVC, or
clang-cl through the `ClangCL` toolset (`pk build -G vs --toolchain=clang-cl`);
any other `--toolchain` stops with PK300. Xcode builds with Xcode's clang,
and stops the same way with another one.

The kit gives clang-cl and icx on Windows MSVC's options (`/W4`, `/WX`,
hardening), by their frontend: their compiler ids are Clang and IntelLLVM,
but they take what `cl` takes.

## Generators

CMake is always the meta build system; the generator is the build system it
writes for. The project's default is the `base` preset's `"generator"` in
`CMakePresets.json`; `-G` picks another for one build tree:

```bash
pk generator                    # the default, and each tree's
pk generator "Unix Makefiles"   # change the default (aliases: make, mingw, msys, multi, nmake, xcode, vs, vs2026)
pk build -G multi               # this tree only; it remembers it
pk new rocket --generator=make  # from the start
```

A tree that changes generator is configured from scratch (`--fresh`). The
banner and `pk status` show a tree's generator when it isn't Ninja, and
`pk doctor` asks for that generator's tool (`ninja`, `make`,
`mingw32-make` ...) instead of Ninja.

A multi-config generator (Ninja Multi-Config, Visual Studio, Xcode) still
gets one tree per build type: pk sets `CMAKE_CONFIGURATION_TYPES` to that one
type and passes `--config` to the build and install and `-C` to ctest, and the
kit builds into `bin/` and `lib/` with no `<config>/` folder. So `run`,
`test`, `install` and `stage` work the same with every generator.

Conan builds the dependencies with the project's generator when it's
single-config, and with Ninja otherwise, so its output stays one folder per
build type where the presets look for it (`pk generator` sets every
profile's `tools.cmake.cmaketoolchain:generator`).

Built and tested: Ninja, Unix Makefiles, Ninja Multi-Config, and (in CI's
`toolchains` job) Visual Studio 17 2022 with MSVC and with clang-cl, NMake
Makefiles with MSVC, and Xcode. MinGW and MSYS Makefiles go through the same
code as Unix Makefiles, Visual Studio 18 2026 (CMake 4.2 or newer) as 2022.
`pk verify` uses the project's default generator.

## IDEs

`pk ide add vscode` (or `vs`, or both) writes what an IDE needs to build the
project with pk and debug its applications; `pk new --ide=vscode,vs` does it
when the project is made. `pk ide` says which IDEs have their files, and how
to open the project in each:

| IDE | Files | Opening the project |
| :-- | :-- | :-- |
| VS Code | `.vscode/settings.json`, `tasks.json`, `launch.json`, `extensions.json` | open the folder: `pk: build` is the default build task (Ctrl+Shift+B), `pk: test` the test task, F5 debugs `pk: <app>` |
| Visual Studio | `.vs/launch.vs.json` | File > Open > Folder: Visual Studio reads `CMakePresets.json`; `pk: <app>` debugs an app |
| CLion | none | open the folder: CLion reads `CMakePresets.json` |
| Xcode | none | `pk build -G xcode`, then open `build/native-debug/<project>.xcodeproj` |

The presets find the dependencies where pk installs them, so build once with
pk (`pk build`, with `--toolchain=msvc` for Visual Studio) before an IDE
configures. VS Code's settings keep CMake Tools from configuring on its own
(`cmake.configureOnOpen`), point IntelliSense and clangd at the
`compile_commands.json` the kit links into the project root, and its tasks
run the project's own `pk.py` (`python3`, `python` on Windows). A debug
configuration per application starts `build/native-debug/bin/<app>` after
`pk: build`: with gdb (lldb on macOS), or with Visual Studio's debugger
(`cppvsdbg`) when `PK_TOOLCHAIN` in `pk.conf` is `msvc`, `clang-cl` or an
`icx` on Windows.

The files are the project's: `add` swaps `.gitignore`'s `.vscode/` (or
`.vs/`) line for lines that let pk's files into git and keep the rest of the
folder out. pk owns only what it put in them, its `pk: ...` tasks and
configurations, its settings and the extensions it recommends; everything
else in the files is yours and stays where it is. `pk ide update` writes them
again after an application is added or removed, and `pk tree apply` runs it
when the scripts move. `pk ide remove vscode` takes out only what pk wrote. A
file with comments or trailing commas (VS Code allows them) is left alone,
with a message: pk rewrites only plain JSON.

## Standards

The project's C and C++ standards live in two places that `pk std` keeps the
same:

- `profiles/standards`, a Conan profile that every other profile includes.
  It sets `&:compiler.cppstd` and `&:compiler.cstd`: the `&:` means *this
  project only*. Conan's toolchain hands them to CMake, so they win.
- `pk_project_setup(CXX_STANDARD .. C_STANDARD ..)` in `CMakeLists.txt`,
  which CMake uses when it configures without Conan.

```bash
pk std              # C++23  C23   from profiles/standards
pk std 20           # C++20, C stays
pk std 17 11        # C++17 and C11
pk std --c=17 -n    # what would change, nothing written
```

C++ takes 17, 20, 23 or 26; C takes 99, 11, 17 or 23. The next build
reinstalls the dependencies (the profile is in their checksum) and configures
again.

Dependencies are built with the default profile's standard (Conan's
`profile detect` picks the compiler's own, e.g. `gnu17`), not the project's.
Conan Center has prebuilt binaries for those, and Conan only checks plain
`compiler.cstd` against the compiler, so GCC 13 builds a C23 project
(CMake passes `-std=c2x`).

When no package is on Conan there is no Conan toolchain, and
`pk_project_setup()`'s standards are the ones CMake uses (vcpkg, CPM, xrepo,
conda and Spack build their packages with their own settings).

A project made with QCDX 0.3.x or older has no `profiles/standards`: its
profiles set the standards themselves, for the dependencies too. `pk std` shows them, and
`pk std CXX C` creates `profiles/standards` and makes every profile include
it (the native profile loses its `compiler.cppstd`/`compiler.cstd` lines,
cross and CI profiles their `&:` ones). `pk doctor` says when the profile and
`pk_project_setup()` disagree.

## Output and errors

Each step is one line; the time is added once it is done:

```text
demo  build  Debug  native  tree build/native-debug
==> deps Debug (native): not installed yet  2.1s
==> configure native-debug: new tree  1.6s
src/demo/core.cpp: In function 'int unused(int)':
src/demo/core.cpp:15:28: warning: unused variable 'y' [-Wunused-variable]
==> build build/native-debug  1.4s, 1 warning
done in 5.3s
```

On a terminal the step's line shows what the tool is doing right now. Only
what needs reading is printed: compiler and CMake warnings when they happen,
messages your own `CMakeLists.txt` prints, failing tests, and the error. The
whole output of every step is kept in `build/pk-logs/<tree>.<step>.log`
(`native-debug.build.log`, ...), overwritten by the next run of that step. On
GitHub Actions a failed step also prints its whole output, folded in a group.

`-v`/`--verbose` shows everything instead: each command line and every line
of its output, live, with the tools at their most detailed (Conan `-vvv`,
CMake `--log-level=TRACE`, `cmake --build -v`, `ctest -VV`). `PK_VERBOSE=1`
in `pk.conf` or the environment makes it the default. `-n` prints the
commands without running them.

When a step fails, the tool's own lines that matter come first (Conan's
`ERROR` lines, CMake's `CMake Error` block, the failed compile), then the
error, always in this shape:

```text
error[PK401]: conan install failed for Debug (native)
   why  Conan's profile plugin rejects compiler.cstd=23 for gcc 13; it takes 99, gnu99, 11, gnu11, 17, gnu17
   fix  set compiler.cstd=17 in profiles/native
        'pk fix' does it for you, then runs the failed command again
    or  use a newer gcc, one Conan allows compiler.cstd=23 for
   log  build/pk-logs/native-debug.deps.log
  docs  https://docs.conan.io/2/reference/extensions/profile_plugin.html
        https://docs.conan.io/2/reference/config_files/profiles.html
        pk explain PK401
```

`why` is the cause pk read from the output, `fix` what to do (commands to
copy, or a change pk can make), `docs` where to read more: this kit's
documents, CMake's and Conan's. Paths and links are clickable in terminals
that support it (`PK_LINKS=0` turns that off).

**pk fix.** The last error is kept in `build/pk-last-error.json`. `pk fix`
shows what it will do, asks, does it (runs the command, or edits the file),
then runs the command that failed again. Typos are fixed the same way:
`pk biuld` and `pk build --wererror` record the command they most likely
meant. Errors only you can fix, like a compile error, are shown again
instead. `pk fix -n` only shows the plan, `pk fix --yes` does not ask. A
command that works afterwards forgets the error.

**pk explain.** Every error has a code; `pk explain PK401` (or `401`) says what
it means, the usual causes and links to read more, online ones included.
Without a code it explains the last error; `pk explain --list` lists them.
The global `pk` explains codes outside a project too.

**Readers.** pk's core knows steps (deps, configure, build, test, install),
not tools. What a tool prints is read by one module per tool in
`scripts/pklib/readers/`: `cmake.py`, `ninja.py`, `compilers.py` (GCC, Clang,
MSVC and their linkers, under any build tool), `ctest.py` and `conan.py`. A
reader explains an error (code, why, fix), picks what a quiet step prints and
which of the tool's lines go above the error, and names the tool's own
documents for `pk explain`. A tool without a reader still works: its output
is printed in full and a failure gets the step's general code. Supporting
another package manager, build tool or compiler is one more module there.

A project can add its own in `scripts/helpers/pk/readers/*.py` (wherever
`pk tree` puts the helpers), loaded after the kit's, e.g. to explain an
error of its own CMake code:

```python
from pklib.problems import fix_hint
from pklib.readers import Diagnosis, reader

@reader("configure", order=5)  # lower runs first; the kit's run at 10 to 70
def no_assets(text, context):
    if "assets/ is missing" in text:
        return Diagnosis("PK500", "the assets were not downloaded", [fix_hint("./get-assets.sh")])
```

| Codes   | About                                                           |
|---------|-----------------------------------------------------------------|
| `PK1xx` | what was typed: commands, flags, values                         |
| `PK2xx` | the project: its tree, presets, settings, cross targets         |
| `PK3xx` | tools and the machine                                           |
| `PK4xx` | dependencies: Conan, `pk dep`, `pk package`                     |
| `PK5xx` | configure: CMake                                                |
| `PK6xx` | build and install: the compiler and linker                      |
| `PK7xx` | run and test                                                    |
| `PK8xx` | `sync` and git                                                  |
| `PK9xx` | the other tools: `tree`, `rename`, `release`, `verify`, `new`   |

## stage: a checked install you can parse

`stage` builds the tree you work in (remembered options untouched), then runs
the same checks as `verify.py`'s install and consumer stages:

1. `stage/` is emptied and the tree is installed into it; every file is listed.
2. The package files `pk_expected_install_files` names (Config, ConfigVersion,
   Targets, `.pc`) must exist, and `pkg-config` must read the `.pc` when it is
   installed. Skipped when `<PREFIX>_LIBRARY_TYPE=NONE` or `<PREFIX>_INSTALL=OFF`.
3. verify's consumer project is built against `stage/` with `find_package` and
   run. Skipped for cross builds and with `--no-consumer`.

Everything, including each check, is written to `stage/pk-stage.txt`, one
`kind|field|value` record per line:

```text
meta|type|Release
meta|preset|native-release
file|lib/cmake/qcdx/qcdxConfig.cmake
check|pkg-config reads qcdx.pc|pass
check|run consumer (Release)|pass
result|passed
```

```bash
grep '^check|' stage/pk-stage.txt | grep -v '|pass$'   # anything not passing
sed -n 's/^file|//p' stage/pk-stage.txt                # installed files
sed -n 's/^result|//p' stage/pk-stage.txt              # passed or failed
```

The exit status is non-zero when any check fails. `pk status` shows the last
report's type, preset, time and result. `install` stays the quick version: no
emptying, no checks, any `--prefix`.

## full-clean: everything the project generates

`full-clean` lists what exists, with sizes, asks, then removes:

- `build/` (every tree, variant, host-tools tree and Conan output)
- `stage/` (or `PK_STAGE_DIR`), `_install/` and `compile_commands.json`
- verify's scratch directory and its consumer project under `$TMPDIR`
- `cmake/projectkit/test_package/build/` from `package.py create`
- `.cache/clangd/` (clangd's index), `CMakeUserPresets.json`,
  `ConanPresets.json`, `.ninja_deps`, `.ninja_log`
- other CMake build directories: `build-*`, `cmake-build-*`
- sanitizer logs in the project root: `asan.log.*`, `ubsan.log.*`

`--keep-deps` deletes all of that except Conan's output: every folder in
`build/` that has Conan's toolchain (`build/Debug/`, `build/Release/`, a cross
target's...) and the presets Conan wrote (`CMakeUserPresets.json`,
`ConanPresets.json`). The next build only configures and compiles, nothing is
reinstalled.

`--cache` also removes this package from the local Conan cache (what
`package.py create` put there). `-n` only lists, `-y` skips the question, and
without a terminal pk refuses to delete unless `-y` is given.

The list is explicit on purpose. `git clean -X` would also delete ignored files
the build does not own, like `.vscode/` or `docs/notes/`; those are printed
afterwards as "left alone".

## sync: kit updates from the template

Every project made from QCDX carries its own copy of the kit. `pk sync` brings
the template's later kit changes into it, from anywhere, with nothing but Git:

```bash
pk sync -n                       # what would change, nothing touched
pk sync                          # fetch, merge, commit
pk sync --from /k/Templates/QCDX # a local clone, including unpushed commits
```

1. The template's branch is fetched into `refs/projectkit/upstream`, a ref
   that is never pushed and never checked out.
2. The base is the template commit the kit was last synced to, read from
   `scripts/helpers/pk/upstream.conf`. On the first sync pk finds it: the
   template commit whose kit is closest to this project's, and it lists the
   files that differ locally.
3. Only the template's changes from that base to its newest commit, and only
   in the synced paths (`cmake/projectkit`, `scripts/pk.py`,
   `scripts/verify.py`, `scripts/package.py`), are applied with
   `git apply --3way`. Changes made to the kit in this project are kept.
   In a project whose tree puts the kit or the scripts elsewhere (see
   `TREE.md`), each QCDX path is mapped to where it lives here, and a left
   out `pk-setup` action is skipped.
4. The result is committed as `Sync projectkit from QCDX <commit>`, together
   with the updated `upstream.conf`. Your other uncommitted work is left
   alone and is not part of the commit.

If both sides changed the same lines, the files get conflict markers; resolve
them, `git add` the files and commit with the printed message, or undo the
whole sync with `git reset --merge`.

A sync refuses to start with staged changes, or with uncommitted changes in
the synced paths. In the template repository itself it does nothing. A URL
given with `--from` is remembered for everyone; a local path is used for that
one sync only, so the committed file never points at one person's disk.

### Without version control

A project that isn't in a git repository (`pk new --vcs=none`) syncs too, with
the same 3-way merge done file by file. Its base is `.pk/sync-base.zip`, the
kit's files as they came from QCDX: `pk new` writes it, and every sync replaces
it with the QCDX it synced to. The new kit comes from the QCDX that runs `pk`
(the installed one, so `pipx upgrade qcdx` then `pk sync` is the whole update),
or from `--from`: a QCDX folder (a clone, an unpacked release) or a release's
`.tar.gz` or `.zip`; without git, `--from` takes no URL.

```bash
pk sync -n                          # A, M, D or C (conflict) per kit file, nothing touched
pk sync                             # from the QCDX running pk
pk sync --from qcdx-0.6.0.tar.gz    # from a release archive
```

A file only QCDX changed takes QCDX's lines, one only the project changed
keeps them, and lines both changed get conflict markers as git's do: fix them,
and the next sync starts from the new QCDX. `upstream.conf` records its version
(`commit=v0.6.0`). A project with no `.pk/sync-base.zip` (made with `--no-git`
before QCDX 0.6.0) gets one on its first sync from the same QCDX version as its
kit; from another, `--base` names that version's folder or archive.

The other commands that use git do without it: `pk rename` renames (there's no
`git diff` to review it with, so try `--dry-run` first), `pk tree apply` moves
the files without a commit, `pk format` finds the C and C++ files itself,
`pk verify` and `pk doctor` don't ask for git, and `pk release` reads the
version from `project(VERSION)` as it always does.

## Flags

| Flag                                | Meaning                                         |
|-------------------------------------|-------------------------------------------------|
| `-t`, `--type=TYPE`                 | build type                                      |
| `-x`, `--cross=NAME`                | cross target from `profiles/`                   |
| `--variant=NAME`                    | separate build tree                             |
| `--tests`, `--no-tests`             | build the test suite                            |
| `--apps`, `--no-apps`               | build `apps/`                                   |
| `--lib=static\|shared\|both\|none`  | library artifacts                               |
| `--werror`, `--lto`, `--coverage`   | project options (each has `--no-...`)           |
| `--sanitize=LIST`, `--no-sanitize`  | e.g. `address,undefined`                        |
| `--analyze`, `--no-analyze`         | clang-tidy + cppcheck in this tree              |
| `-O`, `--option NAME=VALUE`         | sets `<PREFIX>_NAME`, e.g. `-O LTO=ON`          |
| `-D NAME=VALUE`                     | any CMake cache variable                        |
| `--reset`                           | reconfigure from scratch                        |
| `--update`                          | reinstall dependencies                          |
| `-j`, `--jobs=N`                    | parallel jobs for build and ctest               |
| `--target=NAME`                     | build one target, repeatable                    |
| `-R`, `--filter` / `-L`, `--label`  | ctest selection                                 |
| `--prefix=DIR`                      | install location                                |
| `--no-consumer`                     | `stage` without the consumer project            |
| `--keep-deps`                       | `full-clean` keeps Conan's output in `build/`   |
| `--cache`                           | `full-clean` also empties the Conan cache entry |
| `-y`, `--yes`                       | do not ask first (delete, `fix`)                |
| `--from=URL\|PATH`                  | `sync` from another template URL or local clone |
| `--branch=NAME`                     | `sync` from another template branch             |
| `--base=COMMIT`                     | `sync` from this template commit, not the guess |
| `--no-commit`                       | `sync` stages the update instead of committing  |
| `-n`, `--dry-run`                   | print commands only                             |
| `-v`, `--verbose`                   | every command and all of its output, live       |

Each command accepts only the flags that mean something to it; anything else
is an error that names the command's help page.

## Configuration

`scripts/helpers/pk/pk.conf` is sourced when present (the paths here are the
classic tree's; `pk tree` shows where they are in this project):

```bash
PK_DEFAULT_TYPE=Release                  # instead of Debug
PK_DEFAULT_JOBS=8                        # default -j
PK_STAGE_DIR=stage                       # install's default prefix
PK_NATIVE_PROFILE=native                 # profiles/<name> for native builds
PK_FORMAT_EXCLUDE="cmake/projectkit/ build/ stage/ _install/"
PK_UPSTREAM_URL=https://github.com/cooldood155/QCDX.git # sync's template
PK_UPSTREAM_BRANCH=main
PK_SYNC_PATHS="cmake/projectkit scripts/pk.py scripts/verify.py scripts/package.py scripts/release.py scripts/bootstrap.py .github/actions/pk-setup"
PK_VERBOSE=1                             # --verbose by default
```

A fork of the template should set `PK_UPSTREAM_URL` to its own repository.

Defaults for new projects (`pk new`) are per user, not per project: `pk
config`, in [`RUNNING_PK.md`](https://github.com/cooldood155/QCDX/blob/main/docs/RUNNING_PK.md#per-user-defaults).

`NO_COLOR=1` turns colors off, `PK_LINKS=0` the clickable links.

## Limits

- Changes to `~/.conan2/profiles/default` are not tracked; use `--update`.
- `build/host-tools` is one tree for every build type (following `verify.py`),
  switching a cross build's type rebuilds it.
- `compile_commands.json` follows the most recently configured tree, variant
  trees included.
- `tools.graph:skip_test` is marked experimental by Conan.

Compatible with bash 3.2 (macOS `/bin/bash`), like the rest of the kit.
