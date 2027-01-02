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

## In your shell

```bash
pk shell-init --install                  # with pk installed (pipx install qcdx)
./scripts/pk.py shell-init --install     # from a clone, with nothing installed
```

Run it once, in the shell you use. Every new one then has a `pk` with tab
completion for commands, flags, build types and app names. It runs the
installed `pk` when there is one, else the nearest `scripts/pk.py` above the
**current directory** (or the `pk.py` wherever `.pk/tree.conf` puts the
scripts), so `pk build` works anywhere inside a clone too. In a project made
before QCDX 0.6 that project's older pk answers `shell-init`, so run it from
outside any project.

| Shell | Completion | Loaded from |
| :-- | :-- | :-- |
| bash | yes | `~/.bashrc`; on macOS and Windows, where a terminal starts a login shell, `~/.bash_profile` (or `~/.bash_login`) when it doesn't load `~/.bashrc` |
| zsh | yes | `~/.zshrc` |
| fish | yes | `~/.config/fish/config.fish` |
| nushell | yes | its `config.nu` |
| PowerShell 5.1 and 7 (`powershell`) | yes | `$PROFILE`, each its own; the function only exists while no `pk` is installed |
| `sh`: dash, ksh, mksh, BusyBox | no | `~/.profile`, which only login shells read; `export ENV="$HOME/.pk/shell/pk.sh"` in it gives `pk` to the others |
| cmd, elvish, xonsh, tcsh, any other | no | nothing: the installed `pk` works in them as it is |

The function goes to `~/.pk/shell/`, and one line that loads it to the shell's
own file, once. `pk shell-init zsh --install` names another shell than the
one you are in, `eval "$(pk shell-init)"` is for this bash or zsh only, and
without `--install` the function is just printed.

## Commands

| Command     | What it does                                                    |
|-------------|-----------------------------------------------------------------|
| `build`     | deps, configure and build, each only when needed                |
| `run`       | build one app (`<name>_app`) and run it, args after `--`; an adopted project's only program needs no name |
| `test`      | turn tests on, build, run ctest (`-R`, `-L`, args after `--`)   |
| `watch`     | `build`, `test`, `run`, ... again every time a file changes ([every day](#every-day)) |
| `debug`     | build one app and run it in gdb or lldb                         |
| `configure` | deps, then always reconfigure (args after `--` go to CMake)     |
| `deps`      | Conan install for one build type (args after `--` go to Conan)  |
| `dep`       | manage `deps.json` and `conan.lock`; `dep switch` the manager   |
| `install`   | build, then `cmake --install` into `stage/` or `--prefix`       |
| `stage`     | fresh install into `stage/`, checked like verify, with a report |
| `rebuild`   | delete the build tree, then build it with the options it had    |
| `clean`     | delete one tree; `--deps` also its Conan output                 |
| `full-clean`| delete everything the project generates (`clean --all` too)     |
| `analyze`   | clang-tidy + cppcheck build in `build/<preset>-analyze`         |
| `memcheck`  | Valgrind-labelled tests in `build/<preset>-memcheck` (Linux)    |
| `sanitize`  | tests with sanitizers in `build/<preset>-sanitize`              |
| `coverage`  | tests in `build/<preset>-coverage`, and the lines they ran      |
| `fuzz`      | looks for inputs that break a [fuzz test](#fuzz-tests), in `build/<preset>-fuzz` |
| `bench`     | runs the [benchmarks](#benchmarks) in `build/<preset>-bench`, and compares with a saved run |
| `format`    | clang-format all C/C++ files, `--check` only reports            |
| `status`    | build trees, their options, Conan output, compile_commands.json |
| `list`      | build types, apps, cross targets and whether each is ready      |
| `doctor`    | tools, versions, standards; `--fix` creates Conan's profile     |
| `fix`       | apply the last error's fix, then run the failed command again   |
| `explain`   | what an error code means (`why` too); the last error without one|
| `add`       | one more library, app, test, fuzz test, benchmark or class ([adding code](#adding-code)) |
| `sync`      | update the kit from the QCDX template, as one commit            |
| `tree`      | show, check, draw or change where each part lives (`TREE.md`)   |
| `verify`    | runs `scripts/verify.py` with the given arguments               |
| `package`   | runs `scripts/package.py` with the given arguments              |
| `release`   | runs `scripts/release.py` with the given arguments              |
| `abi`       | do programs built with an older version run with this one's [shared libraries](#shared-libraries) |
| `sbom`      | the libraries of others in it: their licenses, and an SBOM ([`RELEASE.md`](RELEASE.md#licenses-and-sbom)) |
| `rename`    | a new name for the project, or its namespace ([names](#names))  |
| `bump`      | show or raise the project's version (`pk bump minor`)           |
| `std`       | show or set the project's C and C++ standards (`pk std 20 17`)  |
| `generator` | show or set the project's default CMake generator               |
| `presets`   | what the CMake presets are called ([preset names](#preset-names)) |
| `cross`     | cross targets: what each needs here, one more, one less ([cross targets](#cross-targets)) |
| `ide`       | write the files VS Code or Visual Studio need ([IDEs](#ides))   |
| `ci`        | the files GitHub, GitLab and Azure read, and what their jobs do ([`CI.md`](CI.md)) |
| `shell-init`| `pk` and its completion for your shell ([shells](#in-your-shell)) |

Shortcuts: `b` build, `r` run, `t` test, `w` watch, `c` configure, `i` install,
`st` status, `ls` list, `fmt` format, `cov` coverage, `benchmark` bench, `licenses`
sbom, `purge` or `distclean` full-clean, `upgrade` sync, plus any *unambiguous* prefix.

Build types are `debug` (`d`), `release` (`r`), `relwithdebinfo` (`rwd`) and
`minsizerel` (`msr`), given as a bare word or with `-t`. The default is Debug.

## Every day

```bash
pk watch test -R core            # the matching tests again after every save
pk watch run                     # the app is stopped, built and started again
pk debug -- --port 80            # the app in gdb or lldb, with its arguments
pk run --with='valgrind -q'      # any program in front of the app
pk coverage                      # the lines no test runs
pk fuzz --time=5m                # inputs that break it, looked for by libFuzzer
pk bench --compare=before.json   # what got slower since that run
pk bump minor                    # 1.4.2 -> 1.5.0
```

**`pk watch [COMMAND]`** runs a command (`build` without one) and runs it again
when a file of the project changes, until Ctrl+C. What builds write, what git
keeps and the scratch files of editors don't count. A build or test that runs
while you save is finished first.

**`pk debug [APP]`** is `pk run` in a debugger: gdb, or lldb where there is no gdb
and on macOS. `--with=PROGRAM` names another one, and works for `pk run` as well:
`strace -f`, `perf record`, `rr record`.

**`pk coverage`** runs the tests in a tree of its own, whose objects count what
runs, and prints every file of the project with the lines nothing ran:

```text
FILE                    LINES   RUN      NOT RUN
apps/rocket/main.cpp        3    0.0%   5-7
include/rocket/half.hpp     4   75.0%   6
src/rocket/core.cpp         6   33.3%   15-17, 19
all                        13   38.5%
```

The tests themselves and the tools the build runs are not in it, and with
`--no-apps` the apps aren't either. `--min=80` fails below 80 percent (PK704), for
a CI. The tree's `lcov.info` is the same for an editor (VS Code's Coverage
Gutters) or Codecov. It works with GCC and Clang.

**`pk bump`** changes `project(VERSION)` in `CMakeLists.txt`, the one place the
version is: the recipe, the package files, `<NAME>_VERSION_STRING` and the release
read it. `major`, `minor` and `patch` raise it, `1.0.0` sets it. It prints the git
commands of a release and runs none of them.

## Fuzz tests

A fuzz test is a function that is called with one input after the other, and
breaks when the code can't stand one: a crash, a sanitizer's report, an
`abort()`. It is right for whatever reads something from outside, a file, a
packet, a line a user typed.

```bash
pk add fuzz parse                # tests/<library>/fuzz_parse.cpp
pk fuzz                          # a minute in each fuzz test
pk fuzz parse --time=2h          # only that one, longer
pk test                          # with all the others, on the inputs that are there
```

```cpp
extern "C" int LLVMFuzzerTestOneInput(const std::uint8_t* data, std::size_t size) {
    const std::string text(data, data + size);
    rocket::parse(text);
    return 0;
}
```

**`pk fuzz [NAME]`** runs them with libFuzzer, which sees what of your code an
input reaches and goes on from the ones that reach more. It comes with Clang
(on macOS with Homebrew's `llvm`, not with Apple's), so that is the compiler of
this tree, with the address and undefined behaviour sanitizers on. On Windows it is
Visual Studio's, with the address sanitizer: MSYS2's Clang can't link libFuzzer. An
input that breaks a test is kept in the source tree, and pk says where:

```text
error[PK700]: rocket_fuzz_parse: libFuzzer found an input that breaks it
   why  kept as tests/rocket/corpus/fuzz_parse/crash-ef9860355fa6c665, which 'pk test' runs from now on
   fix  pk debug rocket_fuzz_parse --variant=fuzz -- tests/rocket/corpus/fuzz_parse/crash-ef9860355fa6c665    (stops where it breaks)
```

**`pk test`** runs the same tests without a fuzzer, on every input in
`corpus/<the test's file name>/`, an empty one and 256 random ones. That takes no
time and any compiler, so what broke once stays fixed on every system. Put files of
your own there too: a good example of each kind of input is the best start for
libFuzzer. Commit the folder; `.gitattributes`, `pk format` and pre-commit leave
its files as they are.

There is nothing to add in CMake: in a library's tests, a file with `fuzz` in its
name (`fuzz_parse.cpp`, `parse_fuzz.cpp`, `.c` too) that has the function
`LLVMFuzzerTestOneInput` is a program of its own, `<library>_<file name>`, and not
part of the unit tests. The label is `fuzz`: `pk test -L unit` leaves them out,
`pk test -L fuzz` runs only them. AFL++ takes them too:

```bash
CC=afl-clang-fast CXX=afl-clang-fast++ pk build --tests --variant=afl -O FUZZER=afl
afl-fuzz -i tests/rocket/corpus/fuzz_parse -o findings -- build/native-debug-afl/bin/rocket_fuzz_parse @@
```

## Benchmarks

A benchmark says how long a piece of code takes. It is a file with `bench` in its
name among a library's tests:

```bash
pk add bench parse               # tests/<library>/bench_parse.cpp
pk bench                         # builds them in Release, and runs one after the other
pk bench parse                   # only those with parse in their name
pk bench -- --benchmark_filter=short    # what is after -- goes to the benchmarks
```

```cpp
#include <benchmark/benchmark.h>

static void parse_short(benchmark::State& state) {
    for (auto _ : state) {
        benchmark::DoNotOptimize(rocket::parse("a=1"));
    }
}
BENCHMARK(parse_short);
```

There is nothing to add in CMake. `bench_parse.cpp` and `parse_bench.cpp` are each a
program of their own, `<library>_bench_parse`, with the label `bench`. Only
`pk bench` builds them: no other tree has them, so they are never part of `pk test`,
`pk verify`, `pk coverage` or `pk sanitize`. (`pk build --tests -O BUILD_BENCHMARKS=ON`
builds them in another tree too, for an IDE.)

What measures them follows from what the file includes, or else from what the
project has:

| | When | In the file |
| :-- | :-- | :-- |
| Google Benchmark | the project has the package: `pk dep add benchmark` adds it, for every [manager](PK_DEP.md#package-managers) | `BENCHMARK(function);` |
| Catch2 | it is the tests' framework | `BENCHMARK("name") { ... };` in a `TEST_CASE` |
| nothing | the file has a `main()` of its own | anything: the whole program is timed |

`pk add bench` starts a file for what is there. In a project with neither it adds
Google Benchmark; one that takes its packages from the system, or has none, gets it as
source (`"manager": "fetch"`; `pk dep set benchmark --manager system` takes the
system's).

**In C.** Google Benchmark and Catch2 are C++, and measure C from a C++ file:
`bench_parse.cpp` in a C project, which includes the library's header. That needs the
`extern "C"` pk puts into a C library's headers. `bench_parse.c` works without a package:
a program with a `main()`, of which pk takes the time. It has to do a fixed amount of
work, enough for some milliseconds, because starting the program is in that time too.
`pk add bench` makes this one in a C project that has no Google Benchmark.

**Before and after.** `--save=FILE` writes what was measured, `--compare=FILE` shows
what changed since:

```text
$ pk bench --save=before.json
$ git switch faster-parser
$ pk bench --compare=before.json
BENCHMARK                             BEFORE        NOW   CHANGE
rocket_bench_parse/parse_short       36.3 ns    29.8 ns   -17.9%
rocket_bench_parse/parse_long        5.52 us    5.61 us    +1.6%   within the spread
```

With either, each benchmark is measured more than once. Google Benchmark and a
program with its own `main()` measure five times, and the file has the middle
one. Catch2 measures a hundred times, and the file has its mean. Both have the
standard deviation too. `-- --benchmark_repetitions=N` changes how many for
Google Benchmark, and `-- --benchmark-samples=N` for Catch2. A change no bigger
than that is "within the spread": it says nothing. `--limit=10` fails when one
got slower by more than 10 percent (PK705), for a CI:

```bash
pk bench --compare=before.json --limit=10 --save=now.json
```

The file is the same for all three, a line for each benchmark:

```json
{
  "schema": 1,
  "pk": "0.8.0",
  "date": "2026-12-26T06:31:17Z",
  "project": "rocket",
  "version": "1.4.0",
  "type": "Release",
  "compiler": "GNU 13.3.0",
  "cpu": "AMD Ryzen 7 5800X 8-Core Processor",
  "system": "linux-x86_64",
  "benchmarks": [
    {"name": "rocket_bench_parse/parse_short", "ns": 36.305, "spread": 1.545}
  ]
}
```

`ns` is the time of one iteration: the processor's time for Google Benchmark, as it
counts itself (the clock's for one with `UseRealTime()` or `UseManualTime()`), the
clock's for the others. Two files compare when they are from the same computer and
compiler; pk says so when they aren't. A CI's machines differ from run to run, so there
measure both versions in one job, and leave room in `--limit`.

## Shared libraries

A program that links a shared library runs with a newer one without being built again,
as long as the newer one still has what the program uses: every function by its name,
and every type with the size and the members it had. That is the library's ABI, and
nothing says so when it breaks. The program doesn't start, or reads the wrong memory.

```bash
pk abi                           # against the newest vX.Y.Z tag that isn't this version
pk abi v1.2.0                    # against that tag; a branch or a commit works too
pk abi --report=abi.txt          # every change, into a file
```

```text
rocket 1.3.0 compared with v1.2.0
librocket.so  incompatible
  - int rocket::half(int)

  'struct rocket::Point at core.hpp:7:1' changed:
    type size changed from 64 to 96 (in bits)
    1 data member insertion:
      'int c', at offset 64 (in bits) at core.hpp:7:1
error[PK706]: programs built against v1.2.0 can't use this version: librocket.so
   why  1.2.0 -> 1.3.0 says that they can
   fix  pk bump major    (2.0.0 says that they have to be built again)
    or  keep what they use: the function that is gone, the type's size and members
```

Each library has `nothing changed`, `only additions`, or is `incompatible`. That is an
error (PK706) when the version doesn't say it: with another major version, and below 1.0
another minor one, programs have to be built again anyway, and pk only says so. Run it
before you tag a release; no other command does.

pk builds both versions as shared libraries in RelWithDebInfo with the same compiler and
flags (`--toolchain=`, `-O`, `-D` count for both), this one in
`build/<preset>-abi`. The older one comes from git as a worktree in `build/abi/`, is built by
the pk it has (or by CMake alone when it has none) and removed again, also after
Ctrl-C. What it installed stays in `build/abi/`, so the next `pk abi` with that version
only builds yours; `--update` builds it anew. What isn't committed is compared too.

**[abidiff](https://sourceware.org/libabigail/)** compares them where it is installed
(`pk doctor` names the package). It reads the types in the debug information, and leaves out
those that no public header has. Without it, and on macOS and Windows, whose libraries it
can't read, pk compares the names the libraries export (`nm`, `dumpbin`, `llvm-readobj` or
`objdump`). That sees a function that is gone, or has other parameters in C++, but not a
type that changed, and pk says that it sees less.

A project that is only headers, or whose libraries are static (`LOCKED_STATIC`), has
nothing to compare: a program has their code inside. In a CI the tags have to be there:
`git fetch --tags`, or `fetch-depth: 0` for GitHub's checkout.

## Adding code

A new file in a library's folder is built with the next `pk build`: CMake
collects them. `pk add` makes what needs more than a file, in the place the
project's tree has for it ([`TREE.md`](TREE.md)):

```bash
pk add lib engine                 # a library, its tests, pk_create_library()
pk add lib math --header-only     # only headers
pk add app viewer --link=engine   # an application that links it
pk add test engine                # tests for a library that has none
pk add fuzz engine/scene          # a fuzz test of it (above)
pk add bench engine/scene         # a benchmark of it (above)
pk add class engine/HttpServer    # http_server.hpp and http_server.cpp
pk add module engine/scene        # a C++ module: scene.cppm and scene.cpp
pk add file parser --private      # a header that isn't installed, and a source
```

| Flag | For | Meaning |
| :-- | :-- | :-- |
| `--link=LIB,...` | lib, app | libraries of this project to link. An app links the project's own one without it; `--link=none` links none |
| `--header-only`, `--sources` | lib | only headers, or compiled in a project that is headers so far |
| `--modules` | lib | a C++ module instead of a header ([what that needs](CMAKE.md#modules)) |
| `--private` | class, file | the header goes next to the sources and is not installed |
| `--namespace=a::b` | lib, class | the C++ namespace; without it the library's name |
| `--lang=c`, `--lang=c++` | lib, app, file | without it the language the project has |
| `--no-tests` | lib | no tests for it |
| `-n`, `--dry-run` | all | what would be written |

A class or file of the project's own library needs no `LIBRARY/` in front. Names
follow what is there: `HttpServer.hpp` beside files with capitals, else
`http_server.hpp`, with the endings the library's other files have. `pk add` also
changes what has to know: the `pk_create_...()` call, the parts of the tree that
were left out until now, the recipe, the test step of the presets.

A tree can have a part without a folder per library (`src/.`). It has room for
one, and `pk add` says how to make room (PK910):

```text
error[PK910]: src/ has room for one library, and that is rocket
   why  this project's headers and sources have no folder of their own
   fix  pk tree apply --yes --place=headers=include --place=sources=src    gives each one a folder
```

A package from elsewhere is `pk dep add NAME` ([`PK_DEP.md`](PK_DEP.md)).

## Names

A project's name has 2 to 101 letters, digits and `_`, `-`, `.` or `+`: `rocket`,
`my-lib`, `Notepad++`, `2048`. It is spelled the way each place can take it:

| Where | `my-lib` | `Notepad++` | `2048` |
| :-- | :-- | :-- | :-- |
| folders, files, `#include <...>`, CMake targets, the package | `my-lib` | `Notepad++` | `2048` |
| C functions, the C++ namespace | `my_lib` | `Notepadpp` | `n2048` |
| macros, CMake options | `MY_LIB_...` | `NOTEPADPP_...` | `N2048_...` |
| Conan's package | `my-lib` | `notepad++` | `2048` |

A namespace can't be a word of C++, C or a system's headers (`class`, `time`,
`linux`): it gets a `_` at the end, or the one you choose. A name is refused only
when something breaks: names CMake and CTest keep for their own targets (`test`,
`install`), Windows' devices (`con`, `aux`), folders git ignores (`build`), two
signs in a row other than `++`, and the names of C and C++'s own libraries
(`pthread`, `stdc++`), which the linker would take for them.

```bash
pk new rocket --namespace=acme::rocket
pk rename comet                    # everywhere: files, folders, code, options
pk rename comet --namespace=acme   # and the namespace
pk rename --namespace=acme::comet  # only the namespace
pk rename comet --dry-run          # what would change
```

`pk rename` changes every place the project writes its name, in the form that place
has, and says what it left alone. A name that is an ordinary word too (`time`,
`test_tool`) is only replaced in code and settings: `--allow-ambiguous` goes on
where pk can't tell the two apart.

## Workspaces

Projects that belong together, an application and the libraries it uses for
example, can stay projects of their own, each with its repository and releases,
and be worked on as one. The folder above them is the workspace:

```bash
cd ~/work                        # has core/, libs/my-lib/ and rocket/
pk workspace init                # .pk/workspace.conf, with the projects it finds
pk workspace add 'libs/*'        # every project in libs, those that come later too
pk workspace                     # which there are, and which one uses which
pk workspace test                # 'pk test' in each of them, what is needed first
```

```text
PROJECT  VERSION  KIT    USES          FOLDER
core     1.0.0    0.8.0  -             core
my-lib   1.1.0    0.8.0  core          libs/my-lib
rocket   0.3.0    0.8.0  core, my-lib  rocket
```

`pk workspace` is a command of the installed pk, because the folder is no project
itself. Every command of a project works in all of them: `pk workspace build
release`, `format --check`, `clean`, `status`, with the same flags. Each project
runs its own pk, so they can have different kit versions. The run stops at the
first that fails, and a table at the end has the result and the seconds of each.
`--keep-going` goes on with those that don't need the failed one, and
`--only=core,rocket` takes only these.

**A project takes what it needs from its neighbours.** `deps.json` says that it
uses `core`, as for any other package (`pk dep add core` knows what is in the
workspace). While `core` is in the workspace, `pk build` in the project, or in all
of them, takes it from that folder and not a released one:

```text
$ cd rocket && pk build
rocket  build  Debug  native  tree build/native-debug
  workspace work: core 1.0.0 is ../core    (--no-workspace: released ones)
==> core 1.0.0 (../core)
==> build build/native-debug
```

So a change in `core` is in the next `pk run` of `rocket`, and no file that git
has changes for it: a clone of `rocket` alone gets the release, as before.
[`PK_DEP.md`](PK_DEP.md#packages-of-a-workspace) has what happens for each package
manager. A few rules:

- The version has to fit. With `core/[>=1 <2]` in `deps.json` and a `core` 2.0.0
  in the workspace, pk says so and takes the release.
- `--no-workspace` leaves the neighbours out once, `PK_WORKSPACE=off` (in
  `pk.conf`, or the environment) always.
- `pk verify`, `pk package` and `pk release` take released packages: they show
  what others will get.
- A project whose kit is older than 0.8 only takes releases. `pk workspace sync`
  brings every project's kit to the installed pk's version, as a commit of its own
  in each repository; `-n` shows what would change. What you changed in a kit stays.

`.pk/workspace.conf` can be edited by hand. A folder is written from the
workspace's own one down, with `/` on every system, and can have spaces:

```bash
name = work
member = core
member = libs/*             # ** is any depth
exclude = libs/old          # one that a pattern has, left out
```

Commit it when that folder is a repository itself (one repository with several
projects). `pk new` and `pk adopt` below it add the project. `pk workspace remove`
takes one out and leaves its folder alone. Two projects of one name, a member that
isn't there and projects that need each other in a ring are errors (PK218).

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

A tree that can't be used as it is gets configured from scratch by itself, and
its line says why. Either the project was moved or copied (a tree only works in
the folder it was made in), or the CMake, Ninja or compiler it was made with is
gone (an upgrade, a deleted virtual environment). It can also be that its cache
or its build files are broken (a crash or a full disk while they were written).

**Options are remembered per tree.** `pk build --werror` followed by `pk run`
keeps `-Werror` without rebuilding, and so does a tree configured from
scratch, by `pk rebuild`, another compiler or one of the reasons above
(`pk-options.json` in the tree has them). `--reset` forgets them, but not the
compiler, the generator and whether the tests are on. Tests start off; `test`,
`memcheck`, `sanitize`, `coverage`, `fuzz` and `bench` turn them on, and they stay on
until `--no-tests`.

**One pk per tree.** A second pk in the same build tree (an IDE's build task
while a test runs in a terminal) waits for the first and says so. In another
tree it only waits while the dependencies are installed, which all trees share;
the program `pk run` started holds nothing up. An IDE that runs CMake itself
doesn't wait: when both configure a new tree at the same moment, one of them
fails, and pk says that this was it.

**Cross builds.** `-x NAME` uses `profiles/NAME` and the `NAME-<type>` preset.
pk first builds the host tools natively in the same build type (the
`host-tools` preset), then installs the cross dependencies and builds. The
toolchain is Conan's, also in a project whose packages come from elsewhere or
that has none; only packages vcpkg, conda, Spack or xrepo built for this machine
can't go in a cross build (PK301). Binaries cannot be run: `run`, `test`,
`memcheck`, `sanitize`, `coverage`, `fuzz` and `bench` refuse `-x`.

**Variants.** `--variant=NAME` builds in `build/<preset>-NAME`, a separate tree
with its own remembered options. `analyze`, `memcheck`, `sanitize`, `coverage`,
`fuzz` and `bench` use one automatically so your normal tree keeps compiling quick.

## What pk writes, and what stays yours

Your code, your `CMakeLists.txt` files and everything else you put in the
project are yours. These are the files pk writes into:

| File | Who writes it | An edit of yours |
| :-- | :-- | :-- |
| `deps.json` | you, or `pk dep` | stays; it's the one list of packages |
| `vcpkg.json` | pk, from `deps.json` | never written over: pk stops and says what only the file has ([PK413](PK_DEP.md#vcpkg)) |
| `conan.lock` | `pk dep lock` and `update` | made again by the next one |
| `CMakePresets.json` | you; `pk generator` and `pk dep switch` change their lines in it | stays |
| `profiles/standards` | `pk std` changes the two standards in it | stays |
| `pk_project_setup(...)` in `CMakeLists.txt` | `pk std` changes the two standards in it | stays |
| `.vscode/`, `.vs/` | `pk ide`, its own entries only | stays ([IDEs](#ides)) |
| `.github/workflows/`, `.gitlab-ci.yml`, `azure-pipelines.yml` | `pk new`, `pk ci add` | stays; `--force` writes over it ([`CI.md`](CI.md)) |
| `project(VERSION)` in `CMakeLists.txt` | you, or `pk bump` | stays |
| `.pk/tree.conf`, `.pk/kit.conf` | you, or `pk tree` and `pk kit` | read again by the next command |
| `.pk/kit.cmake` | `pk kit`, for a shared kit | written over; it only finds the kit |
| `.pk/workspace.conf`, above your projects | you, or `pk workspace` and `pk new` | stays ([workspaces](#workspaces)) |
| `cmake/projectkit/`, `scripts/*.py` | `pk sync` | merged: your changes to the kit are kept, and a conflict is yours to decide |
| `build/`, `stage/` | every build, `pk stage` | gone with `pk full-clean` |
| `build/pk-workspace/` | a build in a [workspace](#workspaces) | what the project installs for its neighbours, and the Conan home of its own builds there |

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

A `cmake` older than the project needs (3.25, or what its `CMakeLists.txt` and
`CMakePresets.json` ask for), a `conan` older than 2.4 or a `clang-format`
older than 16 (when `.clang-format` has settings of 16) is passed over for the
next one in that order that is new enough: Ubuntu 22.04's own CMake 3.22 in
front of the one `qcdx[tools]` brought is no problem. With no CMake, pk stops
before it runs anything (PK502) and `pk fix` installs one, the way this
Python allows it (pip, pipx or uv).

The folders of tools found in 1 and 4 go on `PATH` for everything pk runs
(an override's first, a found folder's last), so Conan and CMake use the same
tools. `PK_TOOLS_PATH=0` leaves `PATH` alone. `pk doctor` shows where each tool
came from when it was not `PATH`.

A tree made with the Ninja generator is built by running its ninja (the
`CMAKE_MAKE_PROGRAM` in its cache) directly, which is what `cmake --build`
does after starting CMake; `PK_CMAKE_BUILD=1` builds through `cmake --build`.

## The machine it runs on

pk expects a Python 3.9, CMake 3.25, a build tool and a compiler, and copes
with the rest being different from one machine to the next:

- **An older `python3`** (3.6 to 3.8, or Python 2): `scripts/pk.py` runs in a
  newer `python3.X` when `PATH` has one, and says what it needs when it doesn't.
- **Files another program saved.** PowerShell 5.1's `>` writes UTF-16, Notepad
  can start a file with a byte order mark, git's autocrlf changes line ends. pk
  reads its settings, trees and config in any of them, and saves those CMake
  and Conan read too (`deps.json`, `CMakePresets.json`, `conan.lock`, the
  profiles) as UTF-8 again, with a note. PowerShell 5.1 also pipes that mark
  ahead of a text when its console is on UTF-8 (`chcp 65001`): pk leaves it out
  of an answer (`'y' | pk ...`), and your program gets it (`'text' | pk run`),
  as every program does there.
- **Another language.** The tools pk runs speak English (`LANGUAGE=en`), so a
  German GCC's errors are explained too; your own program (`pk run`) keeps
  your settings.
- **No home folder**, or one that can't be written (`docker run --user 1234`,
  a service account): the tools get one in the temporary folder, and still
  your git identity.
- **git's hooks and other users.** pk works from a commit hook, whose
  `GIT_DIR` would send every git command to the hook's repository. A folder
  another user owns (a container's volume, `/mnt/c` in WSL) is a repository git
  refuses to use: pk builds in it, and says how to trust it where it needs git.
- **A compiler cache that can't work** (no folder it can write to, `CXX`
  already being `ccache g++`) is left out with a note.
- **Files dated in the future.** A zip made in another time zone, or a clock that
  was ahead, gives a project files newer than anything built from them, and Ninja
  starts over until it gives up. pk dates them now, with a note, and makes a build
  tree of the future again. A clock that is behind is named (PK603).
- **Little memory** (a Raspberry Pi, a container with a limit). A compiler the
  system stopped is PK607, and `pk fix` builds again with half the jobs. One that
  crashes by itself is PK609: `pk fix` tries with one job, and when it crashes
  again it is a bug in that compiler.
- **A program that still runs** can't be replaced on Windows: PK608 says which one
  to close. One Smart App Control or a virus scanner blocks is PK216.
- **A network drive** builds by its letter. `\\server\share` has none, and
  Windows' cmd can't work there: PK214 has the `net use` that gives it one.
- **Files of another user**, mostly root's after `sudo pk`: whose they are, and the
  `chown` that gives them back. pk never needs sudo.
- **A drive nothing runs from** (`noexec`: some USB drives, Android's `/sdcard`), a
  deleted current folder, a full disk, a file that may not be written: an error
  like every other, with its reason and fix.
- **A program that crashes** under `pk run` says so, as a shell would (PK703:
  `segmentation fault`, or on Windows which DLL is missing), and pk ends with the
  same exit code.

CMake itself can't build in a folder whose path has a `;`, `"`, `<`, `>`, `|`,
a line break or, off Windows, a `\`. pk says so before anything is made (PK904
from `pk new`, PK214 in a project that is there already). Spaces, accents, brackets, quotes and every other sign are fine. Other
alphabets need a Ninja that works in UTF-8 on Windows, which the one that comes
with WinLibs' GCC doesn't (PK214 says so; `pip install ninja` has one). One limit
is MinGW's: its linker opens no library in a folder with letters that Windows'
code page doesn't have, such as Conan's packages in the home of a user with a
Japanese name on an English Windows. The project's own folder may have such a
name; `CONAN_HOME` moves the packages. In MSYS2's shells it opens none with an
accent either (`cannot find C:/Users/...`), because they set a UTF-8 locale. pk
takes care of that. For a `cmake --build` of your own there, `export LC_CTYPE=C`
and leave `LC_ALL` unset.

`python dev/stress.py` in a QCDX clone tries all of this on your machine
([how](https://github.com/cooldood155/QCDX/blob/main/docs/STRESS.md)).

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
`pk config set build.toolchain clang` yours (every project). The flag wins, then
the tree's remembered one, the project's, yours; with none of them, detection
decides: `CC`/`CXX`, the MSYS2 environment, Visual Studio's `cl` in a Developer
Prompt, and in PowerShell or cmd the gcc (else clang) on `PATH`, which pk names
for CMake and Conan both (Conan's own detection would take Visual Studio's MSVC
there). When there is neither, it's the Visual Studio that is installed, as with
`--toolchain=msvc`, and then Conan's default. A `-DCMAKE_CXX_COMPILER=` of your
own is left to CMake. The tree remembers `auto` for a detected compiler.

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
Windows, icx's C++ is `icpx`). They need Visual Studio's environment (`INCLUDE`,
`LIB`, the tools on `PATH`), which pk loads itself outside a Developer Command
Prompt. It finds Visual Studio (or its Build Tools) with the C++ workload
through `vswhere`, and `PK_VS_PATH` names another installation. Then it runs its
`vcvarsall.bat` for this machine (x64 or arm64), and keeps what it set in
`build/pk-msvc-env.json` until `vcvarsall.bat` changes. It works from an MSYS2
shell too; NMake Makefiles get the same environment.

Conan builds the dependencies for that compiler's ABI: the template's native
profile gives MSVC-style compilers Windows settings of their own (MSVC's
dynamic runtime, `compiler.runtime_version` from the toolset for clang-cl),
not the default profile's, which in MSYS2 is gcc's. Conan's `msvc` takes
C++14 to C++23 and C11 or C17 only. A C23 (or C++26) project is built with it
all the same: as C23 when CMake has a flag for that (CMake 4.2 and Visual Studio
2022 17.9, or newer), as C17 when it hasn't, and pk says which. `pk std 23 17`
keeps a project to what every Visual Studio has. Conan's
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

A multi-config generator (Ninja Multi-Config, Visual Studio, Xcode) still gets
one tree per build type. pk sets `CMAKE_CONFIGURATION_TYPES` to that one type
and passes `--config` to the build and install and `-C` to ctest, and the kit
builds into `bin/` and `lib/` with no `<config>/` folder. So `run`, `test`,
`install` and `stage` work the same with every generator.

`pk generator` writes the same into `CMakePresets.json` when the project's
default is a multi-config one: `CMAKE_CONFIGURATION_TYPES` in the configure
presets and `"configuration"` in the build and test presets. Without them
`cmake --build --preset native-release` builds Debug, and so does an IDE. A
project made before QCDX wrote them gets them from `pk generator NAME`, and
`pk verify` asks for that.

Conan builds the dependencies with the project's generator when it's
single-config, and with Ninja otherwise, so its output stays one folder per
build type where the presets look for it (`pk generator` sets every
profile's `tools.cmake.cmaketoolchain:generator`).

Built and tested: Ninja, Unix Makefiles, Ninja Multi-Config, and (in CI's
`toolchains` job) Visual Studio 17 2022 with MSVC and with clang-cl, NMake
Makefiles with MSVC, and Xcode. MinGW and MSYS Makefiles go through the same
code as Unix Makefiles, Visual Studio 18 2026 (CMake 4.2 or newer) as 2022.
`pk verify` uses the project's default generator.

## Cross targets

`pk build -x NAME` builds for another system than this one. A new project has
nine targets for that, `pk list` shows them and `pk cross` what is missing here
to build each. A target is three things, and `pk cross` writes and deletes them:

```bash
pk cross add arm-linux-gnueabihf      # 32-bit Arm: a Raspberry Pi with a 32-bit system
pk cross remove arm64-apple-ios       # one you never build
pk cross list --all                   # every name it knows
```

| File                          | What is in it                                          |
|-------------------------------|--------------------------------------------------------|
| `profiles/NAME`               | the system, the processor and the compiler, for Conan  |
| `cmake/toolchains/NAME.cmake` | the compiler, for CMake                                |
| `CMakePresets.json`           | a preset for each build type, `NAME-debug`, ...        |

They are the project's: change them as you like. `remove` leaves one you changed
alone unless git has it (or with `--force`), and takes the target's line out of
the CI files.

Names are the compiler's own prefix where there is one: any GNU triple that ends
in `-linux-gnu` or `-linux-musl` (`riscv64-linux-gnu`, `arm-linux-gnueabihf`,
`i686-linux-musl`), `x86_64-mingw-w64`, `i686-mingw-w64`, the `-mingw-llvm-w64`
ones for llvm-mingw, `wasm32-emscripten`, Android's (`aarch64-linux-android`,
`x86_64-linux-android`, ...) and `arm64-apple-ios`, `arm64-apple-ios-simulator`.
For anything else, `pk cross add my-board --like=arm-linux-gnueabihf` makes one of
your own: a copy of that target, with a build folder of its own, for you to
change (the compiler in `profiles/my-board`, say).

A new project gets the ones you name: `pk new rocket --cross=x86_64-mingw-w64`,
`--cross=none`, or `pk config set new.cross ...` for every new one.

### Running what was cross-built

`pk test -x NAME` and `pk run -x NAME` run the programs where something on this
machine can. Without that, `pk test -x` stops and says what to install; `pk build
-x` never needs it.

| Programs for                    | Run with                                          |
|---------------------------------|---------------------------------------------------|
| Linux, another processor        | QEMU (`qemu-aarch64`, `qemu-arm`, `qemu-riscv64`, ...: the package `qemu-user`, on Linux) |
| Linux, this machine's processor | nothing: they start by themselves, 32-bit x86 on `x86_64` too |
| Windows                         | Wine, on Linux and macOS                          |
| WebAssembly                     | Node.js                                           |
| Android, iOS                    | nothing here: `adb push`, or Xcode                |

pk passes it to CMake as `CMAKE_CROSSCOMPILING_EMULATOR`, which CTest and
`add_custom_command()` start programs of the target with. Another one, or none:
`PK_EMULATOR="qemu-aarch64 -L /opt/sysroot"` or `PK_EMULATOR=none`, in `pk.conf`
or the environment. `pk debug -x` isn't there: start the debugger on the machine
the program is for.

## Preset names

The presets of a new project are `native-debug`, `native-release`, ... and
`NAME-debug`, ... for a cross target. `pk presets names` calls them something
else, in `CMakePresets.json` and everywhere pk uses them:

```bash
pk presets names '[{target}-]{type}'                # debug, release, aarch64-linux-gnu-debug
pk presets names '{os}-{arch}-{compiler}-{type}'    # linux-x86_64-gcc-debug
pk presets                                          # what they are called now
```

| In a pattern   | Becomes                                                               |
|----------------|-----------------------------------------------------------------------|
| `{target}`     | `native`, or the cross target's name                                  |
| `{type}`       | `debug`, `release`, `relwithdebinfo` or `minsizerel`                  |
| `{os}`         | `linux`, `macos`, `windows`, `android`, ...                           |
| `{arch}`       | `x86_64`, `arm64`, ...                                                |
| `{compiler}`   | `gcc`, `clang`, `msvc`, ...; a cross target's is `mingw`, `musl`, `emcc`, ... |
| `{project}`    | the project's name                                                    |
| `[...]`        | only for a cross target                                               |

Every pattern needs `{type}`, and `{target}` or both `{os}` and `{arch}`. With
the system or the compiler in the names there are presets for the common
machines, each shown only where it can be used (`cmake --list-presets` on
Windows has no `linux-...`). On any other machine, `pk presets add` writes the
ones for it. `pk presets add --toolchain=clang-20` writes the ones for a
compiler.

A build folder has its preset's name (`build/debug`), or `build/cmake-debug` when
Conan has a folder of that name. So after a rename the next build starts in a new
one, and `pk clean` or `pk full-clean` deletes the old. Your own presets
(`CMakeUserPresets.json`, or ones you wrote into `CMakePresets.json`) keep their
names; an `inherits` in them follows. `pk new --presets='{...}'` starts a project
with a pattern, `pk config set new.presets '{...}'` every new one.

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

The files are the project's: `add` swaps `.gitignore`'s `.vscode/` (or `.vs/`)
line for lines that let pk's files into git and keep the rest of the folder out.
pk owns only what it put in them, its `pk: ...` tasks and configurations, its
settings and the extensions it recommends. Everything else in the files is yours
and stays where it is. `pk ide update` writes them again after an application is
added or removed, and `pk tree apply` runs it when the scripts move.
`pk ide remove vscode` takes out only what pk wrote. A file with comments or
trailing commas (VS Code allows them) is left alone, with a message: pk rewrites
only plain JSON.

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
again, in every tree there is. Without Conan a tree can have a standard of its
own (`-O CXX_STANDARD=20`) and keeps it; with Conan the profile's always wins.

Dependencies are built with the default profile's standard (Conan's
`profile detect` picks the compiler's own, e.g. `gnu17`), not the project's.
Conan Center has prebuilt binaries for those, and Conan only checks plain
`compiler.cstd` against the compiler, so GCC 13 builds a C23 project
(CMake passes `-std=c2x`).

When no package is on Conan there is no Conan toolchain, and
`pk_project_setup()`'s standards are the ones CMake uses (vcpkg, CPM, xrepo,
conda and Spack build their packages with their own settings).

A project `pk adopt` made calls no `pk_project_setup()`: its standard is the
`set(CMAKE_CXX_STANDARD 17)` in its own `CMakeLists.txt`, which `pk std` shows
and changes there. With none for the whole project, pk says so and leaves it to
the targets.

A project made with QCDX 0.3.x or older has no `profiles/standards`: its
profiles set the standards themselves, for the dependencies too. `pk std` shows
them, and `pk std CXX C` creates `profiles/standards` and makes every profile include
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
GitHub Actions, GitLab CI and Azure Pipelines a failed step also prints its whole
output, folded in a group.
A line of more than 4096 characters is cut on the terminal: GCC prints all of a
source line with an error, also when it has a whole picture as numbers in it.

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

A compile error in a header that isn't yours (the standard library's, a
package's) names your own line, the one that uses or includes it, and after it
the place in the header:

```text
   why  src/demo/core.cpp:12: no match for 'operator-' (...), in /usr/include/c++/13/bits/stl_algo.h:1948
   fix  start at core.cpp line 12; later errors often follow from the first
```

**pk fix.** The last error is kept in `build/pk-last-error.json`. `pk fix`
shows what it will do, asks, does it (runs the command, or edits the file),
then runs the command that failed again. Typos are fixed the same way:
`pk biuld` and `pk build --wererror` record the command they most likely
meant. Errors only you can fix, like a compile error, are shown again
instead. `pk fix -n` only shows the plan, `pk fix --yes` does not ask. Any
later command of the project replaces the error with its own, or forgets it
when it works, so `pk fix` never acts on an older one.

**A bug in pk** (PK999) is reported like any other error, with its traceback in
`build/pk-logs/pk-crash.log` to attach to an issue; `PK_DEBUG=1` prints it.

**pk explain.** Every error has a code; `pk explain PK401` (or `401`) says what
it means, the usual causes and links to read more, online ones included.
Without a code it explains the last error; `pk explain --list` lists them.
The global `pk` explains codes outside a project too.

**Exit status.** 0 when it worked, 1 when a step failed, 2 when the command
line was wrong or there is no project, 130 after Ctrl-C (or Ctrl+Break) and 141
when nobody reads the output any more (`pk ... | head`). `pk run` ends with your
program's own, `pk format --check` with 1 when a file isn't formatted.

**Readers.** pk's core knows steps (deps, configure, build, test, install),
not tools. What a tool prints is read by one module per tool in
`scripts/pklib/readers/`: `cmake.py`, `ninja.py`, `make.py`, `compilers.py`
(GCC, Clang, MSVC and their linkers, under any build tool), `ctest.py` and
`conan.py`; `machine.py` reads what any of them says when the machine is in the
way (no memory, a full disk, a program that still runs). A reader explains an error (code, why, fix), picks what a quiet step prints and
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

@reader("configure", order=0)  # lower runs first; the kit's run at 1 to 70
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
| `PK9xx` | the other tools: `tree`, `rename`, `release`, `verify`, `new`, `add`, `ci` |

## stage: a checked install you can parse

`stage` builds the tree you work in (remembered options untouched), then runs
the same checks as `verify.py`'s install and consumer stages:

1. `stage/` is emptied and the tree is installed into it; every file is listed.
2. The package files (Config, ConfigVersion, Targets, `.pc`) must exist, and `pkg-config` must read the `.pc` when it is
   installed and runs (Strawberry Perl's doesn't in Git Bash). Skipped when `<PREFIX>_LIBRARY_TYPE=NONE` or
   `<PREFIX>_INSTALL=OFF`.
3. verify's consumer project is built against `stage/` with `find_package` and
   run, with the tree's own compiler, generator and sanitizers. Its code is
   `scripts/helpers/verify/consumer.cpp`: change it with the headers and
   functions it uses. Skipped for cross builds and with `--no-consumer`.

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

When a check fails, `stage` ends with PK702 and the first failed check.
`pk status` shows the last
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
- other CMake build directories: `build-*` and `cmake-build-*` with a
  `CMakeCache.txt` in them
- sanitizer logs in the project root: `asan.log.*`, `ubsan.log.*`

It only takes what pk or CMake made. A `PK_STAGE_DIR` that isn't in the project,
or that has a part of it or files of git in it, stays, and so does a
`PK_SCRATCH_DIR` or `PK_CONSUMER_DIR` with files of yours. `pk clean` and
`pk rebuild` stop (PK202) when a preset builds in the project's own folder.

`--keep-deps` deletes all of that except the installed dependencies:
`build/conda`, `build/spack`, every folder in `build/` that has Conan's
toolchain (`build/Debug/`, `build/Release/`, a cross target's...) and the
presets Conan wrote (`CMakeUserPresets.json`, `ConanPresets.json`). The next
build only configures and compiles, nothing is reinstalled.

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
   in the synced paths (`cmake/projectkit`, the five scripts in `scripts/`
   and `.github/actions/pk-setup`), are applied with `git apply --3way`.
   Changes made to the kit in this project are kept.
   In a project whose tree puts the kit or the scripts elsewhere (see
   `TREE.md`), each QCDX path is mapped to where it lives here, and a left
   out `pk-setup` action is skipped. The CI files are yours and stay as they
   are; `pk ci` shows which ones the new kit would write differently.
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
or from `--from`, which takes a QCDX folder (a clone, an unpacked release) or a
release's `.tar.gz` or `.zip`. Without git, `--from` takes no URL.

```bash
pk sync -n                          # A, M, D or C (conflict) per kit file, nothing touched
pk sync                             # from the QCDX running pk
pk sync --from qcdx-0.7.0.tar.gz    # from a release archive
```

A file only QCDX changed takes QCDX's lines, one only the project changed
keeps them, and lines both changed get conflict markers as git's do: fix them,
and the next sync starts from the new QCDX. `upstream.conf` records its version
(`commit=v0.7.0`). A project with no `.pk/sync-base.zip` (made with `--no-git`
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
| `-x`, `--cross=NAME`                | [cross target](#cross-targets) from `profiles/` |
| `--variant=NAME`                    | separate build tree                             |
| `--tests`, `--no-tests`             | build the test suite                            |
| `--apps`, `--no-apps`               | build `apps/`                                   |
| `--lib=static\|shared\|both\|none`  | library artifacts (a `LOCKED_*` library stays what it is) |
| `--werror`, `--lto`, `--coverage`   | project options (each has `--no-...`)           |
| `--sanitize=LIST`, `--no-sanitize`  | e.g. `address,undefined`                        |
| `--analyze`, `--no-analyze`         | clang-tidy + cppcheck in this tree              |
| `-O`, `--option NAME=VALUE`         | sets `<PREFIX>_NAME`, e.g. `-O LTO=ON`          |
| `-D NAME=VALUE`                     | any CMake cache variable                        |
| `--reset`                           | reconfigure from scratch                        |
| `--update`                          | reinstall dependencies                          |
| `--no-workspace`                    | released packages, not the [workspace](#workspaces)'s |
| `-j`, `--jobs=N`                    | parallel jobs for build and ctest               |
| `--target=NAME`                     | build one target, repeatable                    |
| `-R`, `--filter` / `-L`, `--label`  | ctest selection                                 |
| `--with=PROGRAM`                    | `run`, `debug`: start PROGRAM with the app      |
| `--min=PERCENT`                     | `coverage` fails when the tests run less        |
| `--time=SECONDS`                    | how long `fuzz` looks in each test; `5m`, `2h`  |
| `--save=FILE`                       | `bench` writes its results into FILE            |
| `--compare=FILE`                    | `bench` shows what changed since the run in FILE |
| `--limit=PERCENT`                   | `bench --compare` fails when one got slower by more |
| `--report=FILE`                     | `abi` writes every change into FILE             |
| `--output=FILE`, `--licenses=FILE`  | where `sbom` writes the SBOM, and the licenses  |
| `--shipped=DIR`                     | `sbom` also lists the toolchain's libraries in this installed tree |
| `--prefix=DIR`                      | install location; a relative one or `~/x` as in the shell |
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
PK_STAGE_DIR=stage                       # install's default prefix, emptied by 'pk stage'
PK_NATIVE_PROFILE=native                 # profiles/<name> for native builds
PK_FORMAT_EXCLUDE="cmake/projectkit/ build/ stage/ _install/"
PK_UPSTREAM_URL=https://github.com/cooldood155/QCDX.git # sync's template
PK_UPSTREAM_BRANCH=main
PK_SYNC_PATHS="cmake/projectkit scripts/pk.py scripts/verify.py scripts/package.py scripts/release.py scripts/bootstrap.py .github/actions/pk-setup"
PK_VERBOSE=1                             # --verbose by default
PK_WORKSPACE=off                         # --no-workspace by default
PK_EMULATOR="qemu-aarch64 -L /opt/root"  # runs cross-built programs, or none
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
- `tools.graph:skip_test` is marked experimental by Conan, and older than 2.9 it
  doesn't know it: there the packages only tests need are installed for a build
  without tests too.
- CMake can't build in a folder with a `;`, `"`, `<`, `>`, `|` or, off Windows,
  a `\` in its path, nor in a `\\server\share` without a drive letter (PK214).
- PowerShell cuts an argument like `-DSIZE=1.5` at its dot. pk puts its own
  together again; one after `--` needs quotes: `pk build -- '-DSIZE=1.5'`.

The shell functions work in bash 3.2 (macOS `/bin/bash`) and newer, zsh, fish
3 and newer, nushell, and PowerShell 5.1 and newer.
