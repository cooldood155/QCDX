# Working on qcdx (for AI agents and new contributors)

qcdx is a C/C++ project built on ProjectKit (the kit; `pk tree` shows where it is):
CMake does the building, `pk` decides which steps are needed and runs them.
Use `pk` for everything below instead of calling CMake or Conan yourself;
it knows this project's tree, presets, package manager and remembered options.

## Rules

- Build and test with `pk`, never by hand-made `cmake -B ...` trees.
- Don't edit the kit or its scripts (`pk tree` names their folders):
  `pk sync` owns them. On a shared kit (`.pk/kit.conf`, `pk kit` shows it)
  the kit is not in the tree at all; a kit file is changed only after
  `pk kit pull FILE` brings it into the project.
- Third-party packages are declared in `deps.json` only, through `pk dep`,
  with every manager (a package that isn't on Conan needs `--cmake-package`
  and `--target`). Never add a `find_package()` or `target_link_libraries()`
  for one by hand; use the creators' `DEPS_*` arguments.
- Before saying a change is done: `pk test` passes, and `pk stage` reports
  `failed: 0` when the library, its headers or its install changed.

## Commands

| Goal | Command |
| :-- | :-- |
| where each part of the project lives | `pk tree` |
| where the kit comes from (in the tree, or shared) | `pk kit` |
| tools, versions, standards, package manager | `pk doctor` |
| build (Debug) / one build type | `pk build` / `pk build release` |
| run the app, with arguments | `pk run -- ARGS` |
| build and run the tests / some of them | `pk test` / `pk test -R REGEX` |
| install into `stage/` and check it (report: `stage/pk-stage.txt`) | `pk stage` |
| clang-format everything / only check | `pk format` / `pk format --check` |
| clang-tidy and cppcheck | `pk analyze` |
| sanitizers | `pk sanitize` |
| the lines no test runs | `pk coverage` |
| the libraries of others in it, and their licenses | `pk sbom` |
| a library, app, test, fuzz test, benchmark, class or file, with its CMake | `pk add` (`pk help add`) |
| look for inputs that break the fuzz tests | `pk fuzz` |
| do programs built with the last release run with this one's shared libraries | `pk abi` |
| how long the benchmarks take / what changed since a saved run | `pk bench --save=FILE` / `pk bench --compare=FILE` |
| add a package (Conan) | `pk dep add "zlib/[>=1.3 <2]"` |
| find a package by a word / which are used, and by whom | `pk dep search WORD` / `pk dep ls` |
| the C and C++ standards | `pk std`, `pk std 20 17` |
| the project's version | `pk bump`, `pk bump minor` |
| every build tree and its options | `pk status` |
| files for VS Code / Visual Studio (tasks, debugging) | `pk ide add vscode` / `pk ide add vs` |
| every command and flag | `pk help`, `pk help COMMAND` |

Every step prints one line; the whole output of each is in `build/pk-logs/`.
`-v` prints everything, `-n` only the commands.

## When something fails

Every failure prints `error[PKnnn]` with `why`, `fix` and `log` lines:

1. read `why` and do what `fix` says;
2. `pk explain PKnnn` says what the code means and its usual causes;
3. `pk fix` applies the suggested fix and runs the failed command again;
4. the full output is the file on the `log` line.

## Adding code

Each target lives in a folder named after it (`pk tree` shows them all):

| Target | Sources | Declared in |
| :-- | :-- | :-- |
| library | `src/<name>/`, public headers in `include/<name>/` | `src/CMakeLists.txt` |
| application | `apps/<name>/` | `apps/CMakeLists.txt` |
| tests | `tests/<name>/` | `tests/CMakeLists.txt` |
| build-time tool | `tools/` | `tools/CMakeLists.txt` |

```cmake
pk_create_library(NAME qcdx REQUIRE_SOURCES REQUIRE_PUBLIC_HEADERS DEPS_PRIVATE zlib)
pk_create_app(NAME qcdx DEFAULT_DIRS LINK_PRIVATE qcdx::qcdx DEPS fmt)
pk_create_test(NAME qcdx PRIVATE_INCLUDES src/qcdx)
```

Sources are found by convention: a new `.cpp` in `src/qcdx/` is built without
touching CMake. Public headers export with `QCDX_EXPORT` from
`<qcdx/export.hpp>`.

`pk stage` and `pk verify` build `scripts/helpers/verify/consumer.cpp` against
the installed library: change it with the headers and functions it uses.

## Docs

In the kit's `docs/` folder: `PK.md` (every command), `CMAKE.md` (the `pk_...`
functions and their arguments), `PK_DEP.md` (packages),
`TREE.md` (the tree), `VERIFY.md`, `CI.md`, `RELEASE.md`, `PACKAGE.md`.
