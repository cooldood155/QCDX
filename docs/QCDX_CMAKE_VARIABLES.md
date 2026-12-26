# QCDX / ProjectKit: every CMake variable

A reference for every CMake variable the QCDX kit (ProjectKit, `cmake/projectkit/`)
and the project template create, read or pass around, grouped by the file each
one comes from.

- **Part 1** lists what you may set, override or read in your own project.
- **Part 2** lists what belongs to the kit: values it computes for itself,
  scratch variables, template placeholders and its internal state.
- **Part 3** is the appendix: every function's own variables and parameters.

It is about the kit it comes with (`cmake/projectkit/VERSION`). Line numbers
are left out on purpose, because they drift; search for the variable's name in
the named file.

## Contents

- [Conventions](#conventions)
- [The pipeline](#the-pipeline)
- [Who wins when a value is set twice](#who-wins-when-a-value-is-set-twice)
- **[Part 1: Variables you can set or read](#part-1-variables-you-can-set-or-read)**
  - [How pk turns flags into variables](#how-pk-turns-flags-into-variables)
  - [ProjectSetup.cmake](#projectsetupcmake-pk_project_setup)
  - [ProjectOptions.cmake](#projectoptionscmake-pk_add_options_target)
  - [StaticAnalysis.cmake](#staticanalysiscmake-pk_setup_static_analysis)
  - [Tooling.cmake](#toolingcmake-pk_setup_tooling)
  - [Dependencies.cmake](#dependenciescmake)
  - [HostTools.cmake and cross builds](#hosttoolscmake-and-cross-builds)
  - [AppPaths.cmake](#apppathscmake)
  - [The template project](#the-template-project)
  - [A shared kit](#a-shared-kit-pkkitcmake)
  - [The QCDX package (find_package(QCDX))](#the-qcdx-package-find_packageqcdx)
  - [test_package](#test_package)
  - [Standard CMake variables the kit reacts to](#standard-cmake-variables-the-kit-reacts-to)
  - [Preprocessor definitions your code receives](#preprocessor-definitions-your-code-receives)
- **[Part 2: Kit-internal variables](#part-2-kit-internal-variables)**
  - [Kit-wide internals](#kit-wide-internals)
  - [Cached internals and check results](#cached-internals-and-check-results)
  - [What the setup macros leave in your top-level scope](#what-the-setup-macros-leave-in-your-top-level-scope)
  - [Standard CMake variables the kit sets](#standard-cmake-variables-the-kit-sets)
  - [Values passed between functions](#values-passed-between-functions)
  - [Template placeholders](#template-placeholders)
  - [Kit state in global properties](#kit-state-in-global-properties)
  - [presets.cmake (the pk query script)](#presetscmake-the-pk-query-script)
  - [QCDXConfigVersion.cmake](#qcdxconfigversioncmake)
- **[Part 3: Appendix](#part-3-appendix)**
  - [Function-local variables](#function-local-variables)
  - [Function parameters](#function-parameters)

---

## Conventions

| Written here         | Means                                                                 | In MinnesotaCardboard |
|----------------------|-----------------------------------------------------------------------|-----------------------|
| `<PREFIX>`           | `PROJECT_NAME` as an identifier, upper-cased (`pk_project_prefix`)    | `MNCB`                |
| `<project>`          | `PROJECT_NAME` as written in `project()`                              | `mncb`                |
| `<name>`             | the `NAME` given to a creator (`pk_create_library`, `pk_create_app`, ...) | `mncb`            |
| `<NAME>`             | `<name>` as an identifier, upper-cased                                | `MNCB`                |
| `QCDX_*` / `qcdx*`   | in `template/` only: `pk new` renames them to `<PREFIX>_*` / `<project>*` | `MNCB_*`, `mncb*` |

A name **as an identifier** is what C++ and CMake can use of it
(`pk_identifier`): `++` becomes `pp`, every other sign `_`, and a digit in
front gets an `n`, so `notepad++`, `my-lib` and `3d` are `notepadpp`, `my_lib`
and `n3d`. A C++ namespace is that too, with a `_` more when C or C++ has the
word already: `time_`, `class_` (`pk_namespace`).

**Kinds** used in the tables:

| Kind              | Lives in                         | Survives reconfigure | How you change it |
|-------------------|----------------------------------|----------------------|-------------------|
| cache BOOL        | `CMakeCache.txt` (from `option()`) | yes                | `-D<VAR>=ON/OFF`, preset `cacheVariables`, `pk -O`, ccmake/cmake-gui |
| cache STRING / PATH / FILEPATH | `CMakeCache.txt`    | yes                  | same as above |
| cache INTERNAL    | `CMakeCache.txt`, hidden from GUIs, rewritten every configure | yes | don't |
| normal            | the directory scope it was set in, and below | no         | `set()` before/after the kit call, depending on the variable |
| local             | one function call                | no                   | n/a |
| placeholder       | a variable read by `configure_file`/`configure_package_config_file` as `@VAR@` | no | n/a |
| global property   | `set_property(GLOBAL ...)`, the kit's state store | no (rebuilt each configure) | n/a |

A cache variable and a normal variable may share a name. The normal variable
then hides the cache value in that scope and below; the cache entry is
untouched. The kit relies on this in a few places, called out below.

---

## The pipeline

What runs, in order, during one `pk run` (or `cmake --preset ...`), and which
variables each step creates.

```
pk.py (Python)                    reads CMakePresets.json through presets.cmake
  | -D<PREFIX>_BUILD_TESTS=..     (PK_QUERY / PK_PRESET / PK_PRESETS_FILE)
  | -D<from -O/-D/--lib/...>      compares each -D with CMakeCache.txt to decide
  v                               whether to reconfigure
conan install (conanfile.py)      generators/conan_toolchain.cmake:
  |                                 BUILD_SHARED_LIBS (cache), CMAKE_POSITION_INDEPENDENT_CODE (cache)
  |                                 CMAKE_CXX_STANDARD / CMAKE_C_STANDARD (normal, from compiler.cppstd/cstd)
  |                                 <PREFIX>_BUILD_TESTS (cache, from tools.build:skip_test)
  |                               generators/<project>_intent.cmake:
  |                                 <PREFIX>_TOOLCHAIN_SHARED
  v
cmake --preset <preset>           preset cacheVariables: CMAKE_BUILD_TYPE, CMAKE_EXPORT_COMPILE_COMMANDS,
  |                                 (host-tools) <PREFIX>_BUILD_APPS/BUILD_TESTS/LIBRARY_TYPE/SA_ALL,
  |                                 (cross) <project>HostTools_DIR; toolchainFile -> CMAKE_TOOLCHAIN_FILE
  v
CMakeLists.txt, before project()  pk_require_conan_build_dir: Conan's output is there, for this
  |                                 build type
  v
project()                         loads the toolchain file(s): Conan's, then for cross profiles the
  |                                 user_toolchain (cmake/toolchains/*.cmake: <PREFIX>_TARGET_TRIPLE,
  |                                 CMAKE_SYSTEM_NAME, compilers, find-root modes)
  v
include(ProjectKit)               Constants.cmake -> PK_TREE_DEFAULTS, PK_DEPS_KINDS, ...;
  |                                 PK_MODULE_DIR (cache INTERNAL); GNUInstallDirs -> CMAKE_INSTALL_*DIR
  v
pk_project_setup() (macro)        <PREFIX>_BUILD_APPS/_BUILD_TESTS/_BUILD_BENCHMARKS/_INSTALL/_WERROR/_LIBRARY_TYPE,
  |                                 <PREFIX>_CXX_STANDARD/_C_STANDARD, CMAKE_*_STANDARD*, output dirs, RPATH
  |-- pk_add_warnings_target      target <project>_warnings
  |-- pk_add_options_target       <PREFIX>_SANITIZE/_HARDENING/_COVERAGE/_REPRODUCIBLE/_LTO/_CCACHE/
  |   (macro)                       _REDUCE_SIZE, compiler-family flags, probe results, launcher
  |-- pk_setup_static_analysis    <PREFIX>_SA_*, analyser paths -> state CLANG_TIDY_COMMAND/CPPCHECK_COMMAND
  |-- pk_setup_tooling (macro)    <PREFIX>_VALGRIND*, _FUZZER, _FUZZ_SECONDS -> state VALGRIND_COMMAND
  |-- pk_set_state(DEFAULT_LINKS) <project>::warnings, <project>::options
  '-- _pk_deps_load()             reads deps.json (or PK_DEPS_MANIFEST) -> state DEPS_*;
                                    defers the pk-deps-usage.json report to the end
pk_check_shared_intent()          compares BUILD_SHARED_LIBS with <PREFIX>_TOOLCHAIN_SHARED
pk_require_host_tools()           cross only: find_package(<project>HostTools) via <project>HostTools_DIR
if(<PREFIX>_LIBRARY_TYPE ...)     add_subdirectory(src)   -> pk_create_library (export header)
if(<PREFIX>_BUILD_APPS)           add_subdirectory(apps)  -> pk_create_app (app_paths)
if(<PREFIX>_BUILD_TESTS OR fuzz)  enable_testing(); add_subdirectory(tests) -> pk_create_test
if(<PREFIX>_INSTALL AND lib)      pk_install_package -> PK_PACKAGE_NAME, PK_EXPORT_FILE, PK_PC_*
pk_link_compile_commands()        reads CMAKE_EXPORT_COMPILE_COMMANDS
pk_enable_cpack() (macro)         CPACK_* then include(CPack)
end of top-level directory        deferred _pk_deps_write_report -> build/<tree>/pk-deps-usage.json
```

---

## Who wins when a value is set twice

From strongest to weakest, for the kit's cache variables (`<PREFIX>_*`):

1. **A normal variable of the same name** set in a scope that the kit reads
   from. It hides the cache. The kit does this itself for
   `<PREFIX>_CXX_STANDARD`, `<PREFIX>_C_STANDARD` and `<PREFIX>_LIBRARY_TYPE`.
2. **`-D` on the command line**, which includes everything `pk` passes. A `-D`
   beats the preset's `cacheVariables` and replaces what is in the cache.
3. **The preset's `cacheVariables`**, on a configure that doesn't pass `-D` for it.
4. **What is already in `CMakeCache.txt`.**
5. **Conan's toolchain.** It writes `set(<VAR> <value> CACHE ...)` without
   `FORCE`, so it only fills in a value that isn't cached yet
   (`<PREFIX>_BUILD_TESTS`, `BUILD_SHARED_LIBS`).
6. **The kit's own default** in `option()`/`set(... CACHE ...)`, used only when
   nothing above set it. The three that `pk_project_setup`'s arguments set
   (`_CXX_STANDARD`, `_C_STANDARD`, `_LIBRARY_TYPE`) follow the argument when it
   changes later (`pk std 20`), as long as the cache only has the earlier
   default and no `-D` of yours.

Two exceptions are worth knowing:

- **The C++ and C standards.** Conan's toolchain sets `CMAKE_CXX_STANDARD`
  (and `CMAKE_C_STANDARD`) as *normal* variables whenever the Conan profile
  has `compiler.cppstd` (`compiler.cstd`). `pk_project_setup` then copies it
  over `<PREFIX>_CXX_STANDARD`. So in a pk project the **profile decides the
  standard**; `-D<PREFIX>_CXX_STANDARD=20` changes nothing while the profile
  says 23. `pk std 20` changes both.
- **`<PREFIX>_LIBRARY_TYPE` empty.** It then follows `BUILD_SHARED_LIBS`,
  which in a pk project comes from Conan's `shared` option.

---

# Part 1: Variables you can set or read

## How pk turns flags into variables

`pk` builds a list of `-D` definitions and passes them to `cmake --preset`.
`-O NAME=VALUE` is shorthand for `-D<PREFIX>_NAME=VALUE`; `-D` passes anything
through as is. Before configuring, pk compares every definition with the
tree's `CMakeCache.txt` and reconfigures only when one differs.

| pk flag or command              | Becomes                                  |
|---------------------------------|------------------------------------------|
| (always)                        | `-D<PREFIX>_BUILD_TESTS=ON/OFF` (from `--tests`, the command's needs, the cached value, else `OFF`) |
| `--tests` / `--no-tests`        | `<PREFIX>_BUILD_TESTS=ON` / `OFF`        |
| `--apps` / `--no-apps`          | `<PREFIX>_BUILD_APPS=ON` / `OFF`         |
| `--werror` / `--no-werror`      | `<PREFIX>_WERROR=ON` / `OFF`             |
| `--lto` / `--no-lto`            | `<PREFIX>_LTO=ON` / `OFF`                |
| `--coverage` / `--no-coverage`  | `<PREFIX>_COVERAGE=ON` / `OFF`           |
| `--analyze` / `--no-analyze`    | `<PREFIX>_SA_ALL=ON` / `OFF`             |
| `--sanitize <list>` / `--no-sanitize` | `<PREFIX>_SANITIZE=<list>` / empty |
| `--lib static\|shared\|both\|none` | `<PREFIX>_LIBRARY_TYPE=STATIC\|SHARED\|STATIC+SHARED\|NONE` |
| `-O NAME=VALUE`                 | `<PREFIX>_NAME=VALUE`                    |
| `-D NAME=VALUE`                 | `NAME=VALUE`                             |
| `pk analyze`                    | `<PREFIX>_SA_ALL=ON` in tree `build/<preset>-analyze` |
| `pk memcheck`                   | `<PREFIX>_VALGRIND=ON` in tree `build/<preset>-memcheck` |
| `pk sanitize`                   | `<PREFIX>_SANITIZE=address,undefined` (unless given; `address` with Visual Studio's compiler, which has no other) in `build/<preset>-sanitize` |
| `pk coverage`                   | `<PREFIX>_COVERAGE=ON` in tree `build/<preset>-coverage` |
| `pk abi`                        | `<PREFIX>_LIBRARY_TYPE=SHARED`, `<PREFIX>_BUILD_APPS=OFF`, `CMAKE_EXPORT_COMPILE_COMMANDS=OFF` in tree `build/<preset>-abi`, a RelWithDebInfo one |
| `pk bench`                      | `<PREFIX>_BUILD_BENCHMARKS=ON` in tree `build/<preset>-bench`, a Release one unless told otherwise |
| `pk fuzz`                       | `<PREFIX>_FUZZER=libfuzzer`, `<PREFIX>_FUZZ_SECONDS=<--time>` and the sanitizers, in tree `build/<preset>-fuzz` |
| `--toolchain=NAME`              | `CMAKE_C_COMPILER`, `CMAKE_CXX_COMPILER`, and `PK_TOOLCHAIN=NAME`, which only makes the tree remember it |
| `pk package create`, `export-pkg` | `PK_INSTALL_LICENSES` in the environment of `cmake --install`: the command that writes the package's `licenses/` folder |
| host tools for a cross build    | `cmake --preset host-tools -DCMAKE_BUILD_TYPE=<type> -DCMAKE_TOOLCHAIN_FILE=<native Conan toolchain>` |

`pk status` shows these: `BUILD_TESTS`, `BUILD_APPS`, `LIBRARY_TYPE`, `WERROR`,
`SANITIZE`, `SA_ALL`, `LTO`, `COVERAGE`, `VALGRIND`.

`verify.py` passes `-D<PREFIX>_LIBRARY_TYPE=<type>` for each type of its
library matrix, the same host-tools pair as above, and
`CMAKE_BUILD_TYPE`/`CMAKE_TOOLCHAIN_FILE`/`CMAKE_PREFIX_PATH` for its consumer
test.

---

## ProjectSetup.cmake (`pk_project_setup`)

`pk_project_setup` is a **macro**, so everything it sets lands in the calling
scope, normally your top-level `CMakeLists.txt`. Its arguments set the
defaults of three of these cache variables:

```cmake
pk_project_setup(CXX_STANDARD 23 C_STANDARD 23 LIBRARY_TYPE STATIC)
```

### `<PREFIX>_BUILD_APPS`

- **Kind:** cache BOOL (`option`). **Default:** `PROJECT_IS_TOP_LEVEL` (ON for
  your project, OFF when it is pulled in with `add_subdirectory`/FetchContent).
- **Why:** lets a consumer, or the host-tools build, skip your applications.
- **Set by:** `pk --apps/--no-apps`, `-O BUILD_APPS=...`; the `host-tools`
  preset sets it OFF.
- **Read by:** the template's top-level `CMakeLists.txt`:
  `if(<PREFIX>_BUILD_APPS) add_subdirectory(apps)`. Nothing in the kit reads it.

### `<PREFIX>_BUILD_TESTS`

- **Kind:** cache BOOL. **Default:** `PROJECT_IS_TOP_LEVEL`, but in a pk
  project Conan's toolchain fills it first: ON, or OFF when the Conan profile
  or command has `tools.build:skip_test=True`.
- **Why:** tests need Catch2 and take build time; consumers and host tools
  don't want them.
- **Set by:** `conanfile.py` `generate()` (`tc.variables`), pk on every
  configure (`--tests`, or ON for `pk test`), the `host-tools` preset (OFF).
- **Read by:** the template's top-level `CMakeLists.txt` (`enable_testing()`
  and `add_subdirectory(tests)`); pk reads it back from the cache for its
  banner (`(tests ON)`) and to decide whether to install Catch2. `verify.py`
  fails its workflow stage when Conan reports it OFF.

### `<PREFIX>_BUILD_BENCHMARKS`

- **Kind:** cache BOOL. **Default:** OFF.
- **Why:** benchmarks take a package more to build, time to run, and say
  nothing in any build but a Release one.
- **Set by:** `pk bench`, in its own tree; `-O BUILD_BENCHMARKS=ON` in another.
- **Read by:** `pk_create_test`, for the
  [benchmarks](../cmake/projectkit/docs/PK.md#benchmarks) in the tests' folder:
  each is a program `<name>_<its file's name>` and a ctest test with the label
  `bench` (one at a time: `RUN_SERIAL`), whose `ENVIRONMENT` says what measures
  it (`PK_BENCHMARK=benchmark`, `catch2` or `none`). `<project>_benchmarks`
  builds all of them. Google Benchmark from source gets
  `BENCHMARK_ENABLE_TESTING`, `_WERROR` and `_INSTALL` OFF. When it is OFF, the
  files are left out of the tests all the same.

### `<PREFIX>_INSTALL`

- **Kind:** cache BOOL. **Default:** `PROJECT_IS_TOP_LEVEL`.
- **Why:** install rules from a subproject would install into its parent's
  prefix.
- **Read by:** `pk_create_library`, `pk_create_app` (skip `install()` when
  OFF), the template (`pk_install_package` only when ON and a library is
  built), pk's package stage (`verify`/`release` skip package checks when OFF).

### `<PREFIX>_WERROR`

- **Kind:** cache BOOL. **Default:** OFF.
- **Read by:** `pk_add_warnings_target` (`-Werror` / `/WX` on
  `<project>::warnings`), `pk_setup_static_analysis` (clang-tidy
  `--warnings-as-errors=*`, cppcheck `--error-exitcode=1`).
- **Not errors, with GCC:** the warnings its optimizer guesses at
  (`maybe-uninitialized`, `null-dereference`, `array-bounds`,
  `stringop-overflow`, and from GCC 13 on `dangling-reference`). They are
  still printed.
- **Set by:** `pk --werror`, CI.

### `<PREFIX>_LIBRARY_TYPE`

- **Kind:** cache STRING. **Values:** `STATIC`, `SHARED`, `STATIC+SHARED`,
  `NONE`, or empty. **Default:** the `LIBRARY_TYPE` argument of
  `pk_project_setup`, empty when not given.
- **Why:** one switch for which library artifacts to build.
- **Flow:** when empty, `pk_project_setup` sets a *normal* variable of the
  same name to `SHARED` or `STATIC` from `BUILD_SHARED_LIBS`, and sets
  `<PREFIX>_LIBRARY_TYPE_FOLLOWS_BUILD_SHARED_LIBS` (Part 2). The cache stays
  empty. `pk_create_library` uses it as the linkage of a COMPILED library that
  has no `LOCKED_*` flag; the template skips `add_subdirectory(src)` and
  `pk_install_package` for `NONE`. `STATIC+SHARED` makes
  `<name>_static` and `<name>_shared` targets.
- **Set by:** `pk --lib`, `verify.py`'s matrix, the `host-tools` preset (`NONE`).
- **Note:** `LOCKED_STATIC` / `LOCKED_SHARED` / `LOCKED_STATIC_SHARED` on a
  library ignore this variable, and the configure says so when it asks for
  another kind. Projects made before QCDX 0.6 have a `LOCKED_STATIC` in
  `src/CMakeLists.txt`: delete it for `--lib` to decide.

### `<PREFIX>_CXX_STANDARD` and `<PREFIX>_C_STANDARD`

- **Kind:** cache STRING. **Values:** C++ `17 20 23 26`; C `99 11 17 23`.
  **Default:** the `CXX_STANDARD` / `C_STANDARD` arguments of
  `pk_project_setup`, else `23`.
- **Flow:** if `CMAKE_CXX_STANDARD` already has a value (Conan's toolchain
  sets it from the profile's `compiler.cppstd`), a normal variable
  `<PREFIX>_CXX_STANDARD` is set to it and wins; otherwise
  `CMAKE_CXX_STANDARD` is set from the cache value. The result is validated,
  then used as `cxx_std_<N>` / `c_std_<N>` compile features by every creator
  (`pk_configure_libraries`, `pk_create_app`, `pk_create_test`).
- **In practice:** `pk std 20 17` sets both, in `pk_project_setup()` and in the
  profile (`profiles/standards`) at once.

---

## ProjectOptions.cmake (`pk_add_options_target`)

Called by `pk_project_setup`, also a **macro**. All of these add flags to the
`INTERFACE` target `<project>_options` (`<project>::options`), which every
creator links through the default links (unless `NO_DEFAULT_LINKS`).

| Variable                    | Kind         | Default | What it does |
|-----------------------------|--------------|---------|--------------|
| `<PREFIX>_SANITIZE`         | cache STRING | empty   | Comma list of `address`, `undefined`, `thread`, `leak`, `memory`. `-fsanitize=<list> -fno-omit-frame-pointer -g` (GNU-like) or `/fsanitize=address /Zi /Oy-` with `_DISABLE_VECTOR_ANNOTATION` and `_DISABLE_STRING_ANNOTATION` (MSVC: address only; packages are built without it, and don't link otherwise). `thread` can't combine with address/leak/memory. Checked with a test compile; MinGW GCC has no sanitizer runtimes and stops with a hint. Also turns off `_FORTIFY_SOURCE`/`_SECURE_SCL` from hardening. Set by `pk sanitize`, `--sanitize`. |
| `<PREFIX>_HARDENING`        | cache BOOL   | ON      | GNU-like: `-fstack-protector-strong`, `-fstack-clash-protection`, `-fcf-protection=full`, `-ftrivial-auto-var-init=zero`, `_GLIBCXX_ASSERTIONS`, linker `-z relro/now/noexecstack`; `-U_FORTIFY_SOURCE -D_FORTIFY_SOURCE=3` outside Debug (2 with a GCC before 12; Alpine's and Gentoo's GCC define it already). MSVC: `/GS /guard:cf /NXCOMPAT /DYNAMICBASE /initall /HIGHENTROPYVA`, `_SECURE_SCL=1` outside Debug. Each flag is probed first (the `*_has_*` cache entries, Part 2). On MinGW the three `-z` checks fail, which is the "Failed" you see in the configure log. |
| `<PREFIX>_COVERAGE`         | cache BOOL   | OFF     | `--coverage -g -O0` (GNU-like) or `/Zi /Od` + `/DEBUG` (MSVC). Also turns off `_FORTIFY_SOURCE`/`_SECURE_SCL` from hardening, which need an optimized build. `pk --coverage`. |
| `<PREFIX>_REPRODUCIBLE`     | cache BOOL   | OFF     | Maps `PROJECT_SOURCE_DIR` to `.` (`-ffile-prefix-map`, `/pathmap`), `-fno-ident`, `/experimental:deterministic`, `/PDBALTPATH:%_PDB%`. |
| `<PREFIX>_LTO`              | cache BOOL   | OFF     | Checks IPO support, then sets `CMAKE_INTERPROCEDURAL_OPTIMIZATION` TRUE in the top-level scope (so every target below gets it). Stops configure if unsupported. `pk --lto`. |
| `<PREFIX>_CCACHE`           | cache BOOL   | ON      | Looks for `ccache` or `sccache` and sets `CMAKE_C_COMPILER_LAUNCHER`/`CMAKE_CXX_COMPILER_LAUNCHER` to it, unless you already set a launcher or it can't compile here, which the configure says. Turn off with `CCACHE_DISABLE=1` in the environment for one build (ccache's own switch), or `-O CCACHE=OFF` for the tree. |
| `<PREFIX>_COMPILER_CACHE`   | cache FILEPATH (`find_program`) | found path | The ccache/sccache found. Preset it to choose a specific program; to stop using one, turn `<PREFIX>_CCACHE` off instead. |
| `<PREFIX>_REDUCE_SIZE`      | cache BOOL   | ON      | `-ffunction-sections -fdata-sections` + linker `--gc-sections` (GNU-like) or `/Gy /OPT:REF /OPT:ICF` (MSVC). This is where the `-Wl,--gc-sections` in your link line comes from. |

---

## StaticAnalysis.cmake (`pk_setup_static_analysis`)

Builds one clang-tidy command and one cppcheck command, stores them as kit
state, and `pk_enable_static_analysis` puts them on every library, app, test
and tool target as `C_/CXX_CLANG_TIDY` and `C_/CXX_CPPCHECK`. Generated files
(`app_paths`, `pk_add_generated_source` output) are skipped through `SKIP_LINTING`
(CMake 3.27 or newer; an older one lints them too).

| Variable                       | Kind | Default | What it does |
|--------------------------------|------|---------|--------------|
| `<PREFIX>_SA_ALL`              | cache BOOL | OFF | Both analysers. `pk analyze`, `--analyze`. The `host-tools` preset sets it OFF. |
| `<PREFIX>_SA_CLANG_TIDY`       | cache BOOL | OFF | clang-tidy only. |
| `<PREFIX>_SA_CPPCHECK`         | cache BOOL | OFF | cppcheck only. |
| `<PREFIX>_SA_OUTPUT`           | cache STRING | `console` | `console`, or `files` to also write per-source reports. |
| `<PREFIX>_SA_OUTPUT_DIR`       | cache PATH | `${PROJECT_BINARY_DIR}/analysis` | Report folder for `files` (`clang-tidy/` and `cppcheck/` below it). |
| `<PREFIX>_SA_MESSAGE_FORMAT`   | cache STRING | `default` | cppcheck `--template=`: `default`, `gcc`, `vs`. |
| `<PREFIX>_SA_LAUNCHER`         | cache STRING | `<python>;<kit>/scripts/analyser_launcher.py` | The wrapper used in `files` mode. A list, not a path. |
| `<PREFIX>_CLANG_TIDY_FOR_MODULES` | cache FILEPATH (`find_program`) | found | `clang-tidy-N` of the Clang that compiles, for targets with C++ modules: another version can't read them. |
| `<PREFIX>_CLANG_TIDY_PATH`     | cache FILEPATH (`find_program`) | found | `clang-tidy`, `clang-tidy-22` ... `-18`. Preset it to pick a version. |
| `<PREFIX>_CPPCHECK_PATH`       | cache FILEPATH | found | `cppcheck`. |
| `<PREFIX>_SH_PATH`             | cache FILEPATH | found | `sh`, only looked up for clang-tidy in `files` mode. |

`find_program` results are cached, so a path found once is reused; delete the
entry (or the tree) after installing a different version.

---

## Tooling.cmake (`pk_setup_tooling`)

Also a **macro** called by `pk_project_setup`.

| Variable                   | Kind | Default | What it does |
|----------------------------|------|---------|--------------|
| `<PREFIX>_VALGRIND`        | cache BOOL | OFF | Adds a `<test>: valgrind` test (label `valgrind`, 900 s timeout) next to every test executable, through `pk_add_valgrind_test` in `pk_create_test` (unless `NO_VALGRIND`). Not on Windows, not for cross builds. `pk memcheck`. |
| `<PREFIX>_VALGRIND_TOOL`   | cache STRING | `memcheck` | `memcheck` (adds `--leak-check=full --errors-for-leak-kinds=definite,possible --track-origins=yes`), `helgrind`, `drd`. `tests/valgrind.supp` is used when it exists (tests folder from the tree). |
| `<PREFIX>_VALGRIND_PATH`   | cache FILEPATH | found | The valgrind binary. |
| `<PREFIX>_FUZZER`          | cache STRING | `off` | What runs the [fuzz tests](../cmake/projectkit/docs/PK.md#fuzz-tests). `off`: the kit's own `main()` (`templates/fuzz_main.c`) runs them on the inputs in their `corpus/` folder, an empty one and some random ones, with any compiler. `libfuzzer`: they link `<project>_fuzzing` (`<project>::fuzzing`), libFuzzer with its `main()`, and every target of the project is compiled with `-fsanitize=fuzzer-no-link` (MSVC: `/fsanitize-coverage=...`); the configure stops when the compiler can't. `afl`: built like `off`, with AFL++'s compiler (`CC=afl-clang-fast CXX=afl-clang-fast++`), for `afl-fuzz ... -- <program> @@`. |
| `<PREFIX>_FUZZ_SECONDS`    | cache STRING | `45` | How long libFuzzer runs each fuzz test under ctest. `pk fuzz --time`. |

A fuzz test is a program `<name>_<its file's name>`, a ctest test with the
label `fuzz`. `<project>_fuzz_tests` builds all of them.

---

## Dependencies.cmake

| Variable             | Kind | Default | What it does |
|----------------------|------|---------|--------------|
| `PK_DEPS_MANIFEST`   | normal or cache, set by you | `${PROJECT_SOURCE_DIR}/deps.json` | Read once by `_pk_deps_load` (`if(DEFINED PK_DEPS_MANIFEST)`). Points CMake at another manifest. Conan's `conanfile.py` always reads the project's own, so this is for a project whose packages come from somewhere else (`"manager": "system"`, `fetch`, ...). |
| `PK_FETCH_CACHE`     | `-D`, else environment | `$PK_HOME/fetch`, else `~/.pk/fetch` | Where `fetch`, `cpm` and `xrepo` keep what they download, for every project. `OFF`: each build tree keeps its own. |
| `PK_CPM_FILE`, `PK_XREPO_CMAKE_FILE` | `-D`, else environment | the kit's own versions | Another `CPM.cmake` or `xrepo.cmake` to use, a file. |
| `PK_CONDA_PREFIX`    | `-D` | `build/conda`, which pk makes, else the active environment (`CONDA_PREFIX`) | The environment `"manager": "conda"` finds its packages in. |
| `PK_SPACK_VIEW`      | `-D` | `build/spack/view`, which pk makes | The view `"manager": "spack"` finds its packages in. |

Everything else in this file is state (Part 2). What you control is
`deps.json` itself and the `DEPS`, `DEPS_PUBLIC`, `DEPS_PRIVATE`,
`DEPS_INTERFACE` arguments of the creators; `pk_deps_find(<name>)` and
`pk_deps_link` turn them into `find_package` calls and links.

`pk_deps_find` copies the variables a `find_package` defines back to the
caller, so after `pk_deps_find(sqlite3)` you see `SQLite3_FOUND`,
`SQLite3_VERSION` and the like, plus the updated `CMAKE_MODULE_PATH` and
`CMAKE_PREFIX_PATH`, exactly as if you had called `find_package` yourself.

---

## HostTools.cmake and cross builds

| Variable                      | Kind | Set by | What it does |
|-------------------------------|------|--------|--------------|
| `<project>HostTools_DIR`      | cache PATH | the `cross-base` preset: `${sourceDir}/build/host-tools` | Where `find_package(<project>HostTools)` (in `pk_require_host_tools`, cross builds only) finds `<project>HostToolsConfig.cmake`, which `pk_create_tool(... EXPORT_FILE ...)` wrote in the native `host-tools` tree. That file defines the imported `<project>::codegen` used by `pk_add_generated_source`. |
| `<PREFIX>_TARGET_TRIPLE`      | normal, in `cmake/toolchains/<target>.cmake` | you, per cross target | The compiler prefix (`x86_64-w64-mingw32`, `aarch64-linux-gnu`, ...) the toolchain file uses to find `-gcc`, `-g++`, `-ar`, `-ranlib`, `-strip`, `-objcopy` (and `-windres` as `CMAKE_RC_COMPILER` for the LLVM MinGW one). Edit it when adding a cross target. |
| `CMAKE_SYSROOT`               | standard | the Conan profile / you | When set, appended to `CMAKE_FIND_ROOT_PATH` by the toolchain files. |

Each cross toolchain file (`cmake/toolchains/<target>.cmake`, loaded through the Conan profile's `user_toolchain`) also sets, from `<PREFIX>_TARGET_TRIPLE`:

| Variable | Value |
|----------|-------|
| `CMAKE_SYSTEM_NAME`, `CMAKE_SYSTEM_PROCESSOR` | the target (`Windows`/`Linux`, `x86_64`/`aarch64`) |
| `CMAKE_C_COMPILER`, `CMAKE_CXX_COMPILER` | `<triple>-gcc`, `<triple>-g++` (or the LLVM MinGW clang drivers), required |
| `CMAKE_AR`, `CMAKE_RANLIB`, `CMAKE_STRIP`, `CMAKE_OBJCOPY` | GCC targets: `<triple>-gcc-ar`, `-gcc-ranlib`, `-strip`, `-objcopy`. LLVM MinGW: `<triple>-ar` and `-ranlib` (required, it has no `-gcc-ar`), `-strip`, no `objcopy` |
| `CMAKE_RC_COMPILER` | `<triple>-windres` (LLVM MinGW only) |
| `CMAKE_FIND_ROOT_PATH` | gets `CMAKE_SYSROOT` appended (GCC targets) or `/usr/<triple>` when it exists (LLVM MinGW) |
| `CMAKE_FIND_ROOT_PATH_MODE_PROGRAM` | `NEVER`: build tools come from the host |
| `CMAKE_FIND_ROOT_PATH_MODE_LIBRARY`, `CMAKE_FIND_ROOT_PATH_MODE_INCLUDE`, `CMAKE_FIND_ROOT_PATH_MODE_PACKAGE` | `BOTH`: Conan's packages live outside the sysroot |

`pk_require_host_tools(PACKAGE <name>)` takes the package name as an argument;
the default is `<project>HostTools`.

---

## AppPaths.cmake

Nothing to set: the layout comes from `CMAKE_INSTALL_BINDIR` and
`CMAKE_INSTALL_DATADIR` (below), the name from the app's `NAME`, the version
from `PROJECT_VERSION`. Opt out with `pk_create_app(... NO_APP_PATHS)`. The
values it computes are in [Template placeholders](#template-placeholders).

---

## The template project

These live in your project's own files (created by `pk new`), so they are
yours to change.

| Variable                        | Where                         | What it does |
|---------------------------------|-------------------------------|--------------|
| `CMAKE_BUILD_TYPE`              | presets `debug-base` ... `minsizerel-base`; pk `-t` | Required: `pk_require_conan_build_dir` stops without it, accepts any case, and picks the matching Conan output. |
| `CMAKE_CONFIGURATION_TYPES`     | the same presets, written by `pk generator` for a multi-config generator; pk itself | The one type a Ninja Multi-Config, Visual Studio or Xcode tree builds. The build and test presets have it as `"configuration"`. |
| `CMAKE_EXPORT_COMPILE_COMMANDS` | preset `base`: ON             | `compile_commands.json`, linked into the source root by `pk_link_compile_commands` for clangd. |
| `CMAKE_TOOLCHAIN_FILE`          | preset `toolchainFile`        | Conan's `build/<Type>/generators/conan_toolchain.cmake` (cross presets: `build/<os>-<arch>-<type>/...`). Its folder also locates `<project>_intent.cmake` and the Conan output. |
| yours to name                   | `pk_require_conan_build_dir(OUT_BUILD_TYPE type OUT_DIR dir OUT_TOOLCHAIN file)` | The build type as CMake spells it (`Debug`), Conan's output folder for it (`build/Debug`) and its toolchain file, for code of yours that needs them. The kit doesn't: a project made before 0.7 has the first two in `<PREFIX>_BUILD_TYPE` and `CONAN_BUILD_DIR`, which can go. |
| host-tools preset values        | preset `host-tools`           | `<PREFIX>_BUILD_APPS=OFF`, `<PREFIX>_BUILD_TESTS=OFF`, `<PREFIX>_LIBRARY_TYPE=NONE`, `<PREFIX>_SA_ALL=OFF`: a tools-only native build. |

`conanfile.py` options `shared` and `fPIC` become `BUILD_SHARED_LIBS` and
`CMAKE_POSITION_INDEPENDENT_CODE` through Conan's toolchain; `shared` is also
written to `<project>_intent.cmake` (see `<PREFIX>_TOOLCHAIN_SHARED`).

---

## A shared kit (`.pk/kit.cmake`)

Read before the kit itself is there, in a project on a shared kit
(`pk new --kit=shared`). The full story: [`KIT.md`](../cmake/projectkit/docs/KIT.md#where-a-shared-kit-comes-from).

| Variable          | Kind | What it does |
|-------------------|------|--------------|
| `PK_KIT`          | `-D` | A folder with a kit, used as it is. |
| `PK_KITS`, `PK_HOME` | environment | Where installed kits are (`$PK_KITS`, else `$PK_HOME/kits`, else `~/.pk/kits`). |
| `PK_KIT_DOWNLOAD` | `-D`, else environment; ON | OFF stops CMake from downloading a release's kit that isn't installed. |
| `PK_KIT_URL`      | `-D`, else environment | Where to download it from instead of GitHub: a folder with `v<version>.tar.gz` in it, or an archive. |
| `PK_KIT_DIR`      | normal, output | The kit's folder, put on `CMAKE_MODULE_PATH` by the top-level `CMakeLists.txt`. |

---

## The QCDX package (`find_package(QCDX)`)

For using the kit in a project that wasn't made by `pk new`.

| Variable                 | Kind | Where | What it does |
|--------------------------|------|-------|--------------|
| `QCDX_INSTALL_CMAKEDIR`  | cache STRING, default `share/qcdx/cmake` | root `CMakeLists.txt` | Where `cmake --install` puts `QCDXConfig.cmake` and `projectkit/`. |
| `QCDX_DIR`               | standard `find_package` cache PATH | you, or root `CMakeLists.txt` (FORCE) when QCDX is a subproject | Where `QCDXConfig.cmake` is. |
| `QCDX_FOUND`             | normal, output | `QCDXConfig.cmake` | TRUE once loaded. |
| `QCDX_VERSION`           | normal, output | `QCDXConfig.cmake` | The kit version, from `projectkit/VERSION`. |
| `QCDX_MODULE_DIR`        | normal, output | `QCDXConfig.cmake` | Absolute `projectkit/` folder; appended to `CMAKE_MODULE_PATH` so `include(ProjectKit)` works. |
| `CMAKE_FIND_PACKAGE_REDIRECTS_DIR` | standard, read | root `CMakeLists.txt` | When set (FetchContent), the kit writes `qcdx-extra.cmake` redirect files there. |

---

## test_package

Used by `conan create` (`package.py`, `pk package`) to check the packaged
library from a consumer's point of view.

| Variable              | Kind | Set by | What it does |
|-----------------------|------|--------|--------------|
| `PK_TEST_SOURCE`      | cache (Conan `cache_variables`) | the `PK_TEST_SOURCE` **environment variable**, if set | A `.cpp` to compile instead of `test_package/src/example.cpp`. This is how you test with your own consumer code. |
| `PK_TESTED_PACKAGE`   | cache | `test_package/conanfile.py`, from the reference under test | Package name to `find_package` and link (`<pkg>::<pkg>`). Internal; the build stops when it is missing. |

---

## Standard CMake variables the kit reacts to

Set these the usual way; the kit reads them.

| Variable | Read by | Effect |
|----------|---------|--------|
| `BUILD_SHARED_LIBS` | `pk_project_setup`, `pk_check_shared_intent`, the template's `<project>Config.cmake.in` | Decides `<PREFIX>_LIBRARY_TYPE` when that is empty; must match Conan's `shared` (checked); picks `<project>::shared` vs `::static` for consumers. |
| `CMAKE_CXX_STANDARD`, `CMAKE_C_STANDARD` | `pk_project_setup` | Override `<PREFIX>_CXX_STANDARD`/`_C_STANDARD` when set before it (Conan does). Except for MSVC and icx: Conan has no C23 or C++26 for them and says C17 or C++23, so there the project's own counts when CMake has a flag for it (`PK_STANDARDS_NOTE`, which pk shows, says when it hasn't). |
| `CMAKE_BUILD_TYPE` | `pk_require_conan_build_dir`, the deps report | Required, see above. |
| `CMAKE_TOOLCHAIN_FILE` | `pk_require_conan_build_dir`, `pk_check_shared_intent` | Locates Conan's output and the intent file. |
| `CMAKE_INSTALL_PREFIX` | `pk_add_app_paths` (as an anchor only), `pk_write_pkgconfig` | Relative layout and `.pc` paths. |
| `CMAKE_INSTALL_BINDIR`, `CMAKE_INSTALL_LIBDIR`, `CMAKE_INSTALL_INCLUDEDIR`, `CMAKE_INSTALL_DATADIR` | install rules of every creator, `pk_install_package`, `pk_write_pkgconfig`, RPATH in `pk_project_setup`, `pk_add_app_paths` | Where things install. Keep them relative; `app_paths` and `.pc` files depend on it. |
| `CMAKE_EXPORT_COMPILE_COMMANDS` | `pk_link_compile_commands` | Links `compile_commands.json` into the source root (top-level project only). |
| `CMAKE_C_COMPILER_LAUNCHER`, `CMAKE_CXX_COMPILER_LAUNCHER` | `pk_add_options_target` | If you set one, the kit leaves it alone instead of adding ccache. |
| `CMAKE_CROSSCOMPILING_EMULATOR` | `pk_create_test` | Without one, cross-built tests are registered but disabled. |
| `CMAKE_CROSSCOMPILING` | `pk_project_setup` (RPATH), `pk_require_host_tools`, `pk_setup_tooling`, `pk_create_test`, template | Cross-build behaviour. Set by the toolchain. |
| `CMAKE_CXX_COMPILER_ID`, `CMAKE_CXX_COMPILER_FRONTEND_VARIANT`, `CMAKE_CXX_COMPILER`, `CMAKE_C_COMPILER` | `pk_project_setup`, `pk_add_options_target`, `pk_setup_tooling`, `pk_toolchain_dll_dirs` | Compiler family (GNU-like or MSVC), AFL wrapper check, MinGW DLL folder for test discovery. |
| `CMAKE_RUNTIME_OUTPUT_DIRECTORY` | `pk_add_app_paths` | Checked against the install layout. The kit sets it (Part 2). |
| `CMAKE_CXX_COMPILER_LOADED` | `pk_add_app_paths` | Whether the generated code is C++. In a project with C only it is C. |
| `Python3_EXECUTABLE` | `pk_setup_static_analysis` (after `find_package(Python3 3.8)`) | First item of `<PREFIX>_SA_LAUNCHER`. Python 3.8+ is required to configure. |
| `CMAKE_GENERATOR` | `pk_add_app_paths` (warning text) | Multi-config generators get a warning. |
| `CMAKE_SYSTEM_NAME`, `CMAKE_SYSTEM_PROCESSOR` | `pk_enable_cpack` | Default package file name. |
| `PROJECT_NAME`, `PROJECT_VERSION`, `PROJECT_VERSION_MAJOR`, `PROJECT_DESCRIPTION` | everywhere | Prefix, target names, `<PREFIX>_VERSION_STRING`, library `VERSION`/`SOVERSION`, package metadata, `app_version`. |
| `PROJECT_SOURCE_DIR`, `PROJECT_BINARY_DIR`, `CMAKE_BINARY_DIR`, `CMAKE_CURRENT_SOURCE_DIR` | everywhere | Tree lookups, generated files, relative paths in creator arguments. |
| `PROJECT_IS_TOP_LEVEL` | `pk_project_setup`, `pk_link_compile_commands`, `pk_enable_cpack` | Defaults of `BUILD_APPS/TESTS/INSTALL`; only the top project links compile commands and sets up CPack. |
| `WIN32`, `APPLE`, `MINGW`, `MSVC`, `CMAKE_HOST_WIN32`, `CMAKE_HOST_APPLE`, `CMAKE_HOST_UNIX` | various | Platform branches (RPATH style, sanitizer errors, Valgrind, Windows libs for `app_paths`, MinGW test DLL paths, toolchain hints). |

---

## Preprocessor definitions your code receives

Not CMake variables, but made from them, and the way their values reach C++.

| Definition | On | From |
|------------|----|------|
| `<PREFIX>_VERSION_STRING="<PROJECT_VERSION>"` | every compiled library (PRIVATE) and app (PRIVATE) | `pk_configure_libraries`, `pk_create_app` |
| `<NAME>_STATIC_DEFINE` | static libraries, PUBLIC (consumers get it too) | `pk_configure_libraries`; also in the `.pc` file's `Cflags` and Conan's `package_info` |
| `<NAME>_SHARED_DEFINE` | shared libraries, PUBLIC | `pk_configure_libraries` |
| `<name>_EXPORTS` | the `<name>_shared` target while it builds (`DEFINE_SYMBOL`) | `pk_add_library_targets`; a single SHARED target gets CMake's default `<name>_EXPORTS` |
| `_GLIBCXX_ASSERTIONS`, `_FORTIFY_SOURCE=3`, `_SECURE_SCL=1` | everything linking `<project>::options` | `<PREFIX>_HARDENING` |
| `<NAME>_EXPORT`, `<NAME>_NO_EXPORT`, `<NAME>_DEPRECATED`, ... | code including `<name>/export.hpp` | `generate_export_header` in `pk_create_library` |
| `<NAME>_VERSION_MAJOR`, `_MINOR`, `_PATCH`, `_STRING` | code including `<name>/version.hpp` (`.h` in C) | `pk_create_library(... VERSION_HEADER)`: a library that is only headers has nothing compiled to ask for its version |
| `<name>::app_name`, `<name>::app_version` (C++ constants) | code including `<name>/app_paths.hpp` | `pk_add_app_paths`; in the namespace of its `NAMESPACE`, else the app's name as one |

---

# Part 2: Kit-internal variables

These are set and read by the kit for its own use. Changing them breaks
assumptions the kit makes; reading them from your code ties you to kit
internals that may change between releases.

## Kit-wide internals

| Variable | Kind | Origin | Purpose and flow |
|----------|------|--------|------------------|
| `PK_MODULE_DIR` | cache INTERNAL | `ProjectKit.cmake` (`CMAKE_CURRENT_LIST_DIR`) | The kit folder. Read by `pk_write_pkgconfig` and `pk_install_package` (default templates), `pk_setup_static_analysis` (launcher path), `pk_add_app_paths` (app_paths templates). Cache so it is right from any function, whatever directory calls it. |
| `PK_PREFIX` | normal | `pk_project_setup`, `pk_add_options_target`, `pk_setup_tooling` (macros) | `<PREFIX>` for the macros, which can't use a local. Left in your top-level scope afterwards. Functions use a local `prefix` from `pk_project_prefix` instead. |
| `PK_TREE_DEFAULTS` | normal | `Constants.cmake` | `part=path` pairs of the classic tree (`kit=cmake/projectkit`, `headers=include`, `sources=src`, `apps=apps`, `tests=tests`, `deps=deps.json`, ...). `_pk_tree_load` starts from them, then applies `.pk/tree.conf`. `scripts/pklib/tree.py` keeps the same list; a test checks they agree. |
| `PK_TREE_OMITTED` | normal | `Constants.cmake` | The parts the classic tree leaves out: none. |
| `PK_SOURCE_EXTENSIONS`, `PK_HEADER_EXTENSIONS`, `PK_SOURCE_REGEX`, `PK_HEADER_REGEX`, `PK_CXX_HEADER_REGEX` | normal | `Constants.cmake` | What counts as code when the kit looks through a folder, and in `SOURCES` and the header lists. |
| `PK_DEPS_KINDS`, `PK_DEPS_MANAGERS` | normal | `Constants.cmake` | The valid `kind` and `manager` values in `deps.json`. |
| `PK_CPM_TAG`, `PK_XREPO_CMAKE_COMMIT` | normal | `Constants.cmake` | The `CPM.cmake` and `xrepo.cmake` the kit downloads. |
| `PK_TEST_FRAMEWORKS`, `_PK_TEST_<framework>_*` | normal | `Constants.cmake` | What `pk_create_test(FRAMEWORK ...)` knows: each one's package, CMake module, command that finds its tests, and target. |

`Constants.cmake` is read by every `include(ProjectKit)`, the other modules
once per build: a build can have several projects made with the kit in it
(`add_subdirectory`, FetchContent), and each needs these in its own scope.

## Cached internals and check results

| Variable | Kind | Origin | Purpose and flow |
|----------|------|--------|------------------|
| `<PREFIX>_COMPILER_LIKE_GNU` | cache INTERNAL | `pk_add_options_target` | ON when `CMAKE_CXX_COMPILER_FRONTEND_VARIANT` is `GNU` (GCC, Clang, AppleClang, IntelLLVM). Chooses GNU or MSVC flags in options, sanitizers, coverage, reproducibility, size reduction; read by `pk_setup_tooling`. |
| `<PREFIX>_COMPILER_IS_MSVC` | cache INTERNAL | same | ON for the MSVC front end (cl, clang-cl). Restricts sanitizers to `address`, picks MSVC fuzz flags, refuses Valgrind/AFL. |
| `<project>_has_c_<flag>` | cache INTERNAL (`check_cxx_compiler_flag`) | `pk_try_compile_option` | One per probed compile flag, for example `mncb_has_c__fstack_protector_strong`. Cached, so each flag is tested once per tree. |
| `<project>_has_l_<flag>` | cache INTERNAL (`check_linker_flag`) | `pk_try_link_option` | Same for link flags, for example `mncb_has_l_LINKER__z_relro` (fails on MinGW). |
| `<PREFIX>_HAS_SANITIZE_<list>` | cache INTERNAL | `pk_add_options_target` | Whether the toolchain can build and link with the requested sanitizers. |
| `<PREFIX>_HAS_COVERAGE` | cache INTERNAL | `pk_add_options_target` | Whether the toolchain can build and link with `--coverage`. |
| `<PREFIX>_HAS_LIBFUZZER` | cache INTERNAL | `pk_setup_tooling` | Whether a libFuzzer program links. |
| `PK_COMPILER_CACHE_CHECKED`, `PK_COMPILER_CACHE_WORKS` | cache INTERNAL | `pk_compiler_cache_works` | The cache and compiler tried, and whether that cache can compile here. |
| `<PREFIX>_CXX_STANDARD_DEFAULT`, `<PREFIX>_C_STANDARD_DEFAULT`, `<PREFIX>_LIBRARY_TYPE_DEFAULT` | cache INTERNAL | `pk_cached_setting` | What `pk_project_setup` asked for last time, to tell an earlier default from a `-D` of yours. |
| `<PREFIX>_LIBRARY_TYPE_FOLLOWS_BUILD_SHARED_LIBS` | normal (top-level scope) | `pk_project_setup` | TRUE when `<PREFIX>_LIBRARY_TYPE` was empty and derived from `BUILD_SHARED_LIBS`. `pk_check_shared_intent` only checks the Conan intent in that case. |
| `<PREFIX>_TOOLCHAIN_SHARED` | normal | `include()` of `<generators>/<project>_intent.cmake`, written by `conanfile.py` `generate()` | Conan's `shared` option (`ON`/`OFF`) at the last `conan install`. `pk_check_shared_intent` stops configure when it differs from the cached `BUILD_SHARED_LIBS`, because CMake never overwrites a cached `BUILD_SHARED_LIBS` and the tree would link the wrong binaries. |

## What the setup macros leave in your top-level scope

`pk_project_setup` and `pk_enable_cpack` are macros, because what they set has
to stay. Their own scratch variables don't: `_pk_forget()`, the last command
of each, unsets every `_pk_*` and `_PK_*` one. Only `PK_PREFIX` stays.

## Standard CMake variables the kit sets

Normal variables set in your top-level scope (so they apply to every target
created afterwards). You *can* change them after `pk_project_setup`, but the
kit's other parts assume these values.

| Variable | Value | Set in | Why |
|----------|-------|--------|-----|
| `CMAKE_CXX_STANDARD`, `CMAKE_C_STANDARD` | `<PREFIX>_CXX_STANDARD`/`_C_STANDARD`, if not already set | `pk_project_setup` | One standard for the whole project. |
| `CMAKE_CXX_STANDARD_REQUIRED`, `CMAKE_C_STANDARD_REQUIRED` | ON | `pk_project_setup` | No silent fallback to an older standard. |
| `CMAKE_CXX_EXTENSIONS`, `CMAKE_C_EXTENSIONS` | OFF | `pk_project_setup` | `-std=c++23`, not `gnu++23`. |
| `CMAKE_CXX_SCAN_FOR_MODULES` | OFF | `pk_project_setup` | No module scanning step in a project without modules. Targets that have or import one get `CXX_SCAN_FOR_MODULES` from the kit. |
| `CMAKE_RUNTIME_OUTPUT_DIRECTORY` | `${PROJECT_BINARY_DIR}/bin` | `pk_project_setup` | Executables and DLLs in one folder, mirroring the install `bin/` (what `app_paths` relies on). |
| `CMAKE_LIBRARY_OUTPUT_DIRECTORY`, `CMAKE_ARCHIVE_OUTPUT_DIRECTORY` | `${PROJECT_BINARY_DIR}/lib` | `pk_project_setup` | Mirrors the install `lib/`. Also why your exe's import library lands in `lib/`. |
| `CMAKE_INSTALL_RPATH` | `$ORIGIN/../<libdir>` (`@loader_path/...` on macOS) | `pk_project_setup` | Installed programs find their shared libraries relative to themselves. |
| `CMAKE_INSTALL_RPATH_USE_LINK_PATH` | TRUE native, FALSE cross | `pk_project_setup` | Native installs keep paths to dependencies outside the prefix. |
| `CMAKE_BUILD_WITH_INSTALL_RPATH` | TRUE (cross only) | `pk_project_setup` | Cross binaries use the install RPATH from the start. |
| `CMAKE_INTERPROCEDURAL_OPTIMIZATION` | TRUE | `pk_add_options_target`, when `<PREFIX>_LTO` | LTO for every target below. |
| `CMAKE_C_COMPILER_LAUNCHER`, `CMAKE_CXX_COMPILER_LAUNCHER` | `<PREFIX>_COMPILER_CACHE` | `pk_add_options_target`, when `<PREFIX>_CCACHE` and none set | ccache/sccache. |
| `CMAKE_<LANG>_FLAGS_<CONFIG>` (`RELEASE`, `RELWITHDEBINFO`, `MINSIZEREL`) | `/O2` -> `/O2 /Oy-`, `/O1` -> `/O1 /Oy-` | `pk_add_options_target`, MSVC + sanitizers | Keeps frame pointers for ASan stack traces. |
| `CMAKE_<LANG>_FLAGS_DEBUG`, `CMAKE_MSVC_RUNTIME_CHECKS` | without `/RTC1`; empty | `pk_add_options_target`, MSVC + sanitizers | cl refuses `/fsanitize=address` with its runtime checks. |
| `CMAKE_REQUIRED_LINK_OPTIONS`, `CMAKE_REQUIRED_FLAGS` | the flag under test, then `unset` | `pk_add_options_target`, `pk_setup_tooling` | Inputs to `check_cxx_compiler_flag`/`check_cxx_source_compiles`. |
| `CMAKE_MODULE_PATH`, `CMAKE_PREFIX_PATH` | whatever `find_package` changed | `pk_deps_find` (`PARENT_SCOPE`) | Behave as if you called `find_package`. |
| `<Pkg>_*`, `<PKG>_*`, `<pkg>_*` | `find_package` results | `pk_deps_find` (`PARENT_SCOPE`) | Same. |
| `CPACK_PACKAGE_NAME`, `CPACK_PACKAGE_VERSION`, `CPACK_PACKAGE_DESCRIPTION_SUMMARY`, `CPACK_VERBATIM_VARIABLES` | from `PROJECT_*`, ON | `pk_enable_cpack` (top-level project only) | Package metadata. |
| `CPACK_PACKAGE_VENDOR` | `VENDOR` argument | `pk_enable_cpack` | Only when given. |
| `CPACK_PACKAGE_FILE_NAME` | `PACKAGE_FILE_NAME` argument, else `<project>-<version>-<system>-<processor>` | `pk_enable_cpack` | Archive name. |
| `CPACK_GENERATOR`, `CPACK_SOURCE_GENERATOR` | `GENERATORS` / `SOURCE_GENERATORS` arguments, else `TGZ;ZIP` / `TGZ` | `pk_enable_cpack` | |
| `CPACK_SOURCE_IGNORE_FILES` | `.git`, `build`, `stage`, `_install`, `.conan-cache`, `.vscode` + `SOURCE_IGNORE_FILES` | `pk_enable_cpack` | Keeps generated output out of source packages. |

Control the `CPACK_*` values through `pk_enable_cpack`'s arguments: they are
set right before `include(CPack)`, so a `set()` after the call is too late.

## Values passed between functions

| Variable | Kind | Set by | Read by | Purpose |
|----------|------|--------|---------|---------|
| `<NAME>_LIBRARY_TARGETS` | local of the caller (`PARENT_SCOPE`) | `pk_add_library_targets` | `pk_create_library` | The real targets: `<name>`, or `<name>_static` + `<name>_shared`. |
| `<NAME>_EXPORT_HEADER_TARGET` | same | `pk_add_library_targets` | `pk_create_library` | Target `generate_export_header` runs on (the shared one for `STATIC+SHARED`); empty for header-only/interface. |
| `PROJECT_NAME` (shadowed) | local | `_pk_deps_write_report` | the same function | The deferred report runs after the project's scope is gone, so it sets `PROJECT_NAME` from its argument to make `pk_get_state` find the project's state. |
| `ARG_*` | local | `cmake_parse_arguments(ARG ...)` in each function | the same function | One per keyword of the function's signature. |
| `OUT_VAR`-style outputs | caller's variable | helpers such as `pk_tree_dir`, `pk_resolve_files`, `pk_get_state` | the caller | The kit's way of returning values. |

## Template placeholders

Variables set only so that `configure_file` / `configure_package_config_file`
can substitute them as `@VAR@`.

### `templates/app_paths/*.in` (`pk_add_app_paths`)

| Placeholder | Value | Example |
|-------------|-------|---------|
| `PK_APP_NAMESPACE` | `NAMESPACE`, else `NAME` as a C++ namespace | `mncb` |
| `PK_APP_C_PREFIX`, `PK_APP_C_MACRO_PREFIX` | `NAME` as an identifier, and that upper-cased: the C version's names | `mncb`, `MNCB` |
| `PK_APP_NAME` | `NAME`; per-user folder name and `app_name` | `mncb` |
| `PK_APP_VERSION` | `PROJECT_VERSION` | `0.1.0` |
| `PK_APP_BIN_TO_ROOT` | `bin` dir -> root, relative, from `CMAKE_INSTALL_BINDIR` | `..` |
| `PK_APP_DATADIR` | `CMAKE_INSTALL_DATADIR` (or `share` if absolute) | `share` |

### `templates/version.h.in` (`pk_create_library(... VERSION_HEADER)`)

| Placeholder | Value | Example |
|-------------|-------|---------|
| `PK_VERSION_PREFIX` | `<NAME>` | `MNCB` |
| `PK_VERSION_MAJOR`, `PK_VERSION_MINOR`, `PK_VERSION_PATCH` | `PROJECT_VERSION_*`, 0 for one that isn't given | `0`, `1`, `0` |
| `PROJECT_VERSION` | from `project()` | `0.1.0` |

### `templates/pkgconfig.pc.in` (`pk_write_pkgconfig`)

| Placeholder | Value |
|-------------|-------|
| `PK_PC_PREFIX` | `${pcfiledir}/<relative path to the prefix>`, or the absolute prefix when `CMAKE_INSTALL_LIBDIR` is absolute |
| `PK_PC_EXEC_PREFIX` | `${prefix}` |
| `PK_PC_LIBDIR`, `PK_PC_INCLUDEDIR` | `${prefix}/<libdir>`, `${prefix}/<includedir>` (or absolute) |
| `PK_PC_NAME`, `PK_PC_DESCRIPTION`, `PK_PC_VERSION` | package name, description, `PROJECT_VERSION` |
| `PK_PC_REQUIRES` | `PKGCONFIG_REQUIRES` joined with `, ` |
| `PK_PC_LIBS` | ` -L${libdir} -l<library>`, or nothing for a library that is only headers |
| `PK_PC_LIBRARY_NAME` | the target's `OUTPUT_NAME`, else the package name; in `PK_PC_LIBS`, and for a template of your own |
| `PK_PC_CFLAGS` | ` -D<NAME>_STATIC_DEFINE` for a static library |

### `templates/PackageConfig.cmake.in` (`pk_install_package`)

| Placeholder | Value |
|-------------|-------|
| `PACKAGE_INIT` | from `configure_package_config_file` (CMake) |
| `PK_PACKAGE_NAME` | the package name (`<project>`) |
| `PK_EXPORT_FILE` | `<export set>.cmake` (`<project>Targets.cmake`) |
| `PK_PACKAGE_LIBRARIES` | the names of the libraries in it, a space between them |

The packages it depends on are in `<package>Dependencies.cmake`, which this
file includes.

A project's own `cmake/<package>Config.cmake.in` or `cmake/<package>.pc.in`
replaces the kit's template and sees the same variables.

## Kit state in global properties

The kit keeps per-project state in global properties instead of variables, so
any function in any directory can reach it. `pk_set_state(KEY ...)` writes
`PK_<project>_<KEY>`; `pk_get_state(KEY out)` reads it.

| Property | Written by | Read by | Holds |
|----------|-----------|---------|-------|
| `PK_<project>_DEFAULT_LINKS` | `pk_project_setup` | `pk_link_targets` | `<project>::warnings;<project>::options`, linked into every created target unless `NO_DEFAULT_LINKS` |
| `PK_<project>_CLANG_TIDY_COMMAND` | `pk_setup_static_analysis` | `pk_enable_static_analysis` | the full clang-tidy command, or empty |
| `PK_<project>_CPPCHECK_COMMAND` | same | same | the full cppcheck command, or empty |
| `PK_<project>_VALGRIND_COMMAND` | `pk_setup_tooling` | `pk_add_valgrind_test` | the valgrind command, or empty |
| `PK_<project>_LIBRARY_TARGETS` | `pk_register_targets(LIBRARY ...)` (`pk_create_library`) | `pk_create_test`, `pk_pkgconfig_target`, deps report | library targets |
| `PK_<project>_INSTALLED_LIBRARY_TARGETS` | `pk_create_library` when installing | `pk_install_package` | targets whose dependencies go into `<package>Dependencies.cmake` |
| `PK_<project>_APPLICATION_TARGETS`, `PK_<project>_TEST_TARGETS`, `PK_<project>_TOOL_TARGETS` | the creators | deps report | targets per role |
| `PK_<project>_DEPS_LOADED` | `_pk_deps_load` | `_pk_deps_load` | load-once guard |
| `PK_<project>_DEPS_MANIFEST` | `_pk_deps_load` | error messages, report | manifest path |
| `PK_<project>_DEPS_HAVE_MANIFEST` | `_pk_deps_load` | `_pk_deps_require` | whether it exists |
| `PK_<project>_DEPS_NAMES` | `_pk_deps_load` | everything in `Dependencies.cmake` | package names |
| `PK_<project>_DEPS_<pkg>_REF`, `_KIND`, `_PACKAGE`, `_VERSION`, `_COMPONENTS`, `_TARGETS`, `_TRANSITIVE_HEADERS` | `_pk_deps_load` | `pk_deps_find`, `pk_deps_link`, `pk_deps_export_find_calls`, report | one `deps.json` entry |
| `PK_<project>_DEPS_TARGET_OWNER_<target>` | `_pk_deps_load` | link-graph walk, export, report | which package owns an imported target |
| `PK_TREE_LOADED:<root>` | `_pk_tree_load` | `_pk_tree_load` | load-once guard per project root |
| `PK_TREE:<root>:<part>` | `_pk_tree_load` | `pk_tree_dir`, `pk_tree_base_dir` | a part's folder, relative to `<root>` |
| `PK_TREE_OMIT:<root>` | `_pk_tree_load` | `pk_tree_has` | parts the tree leaves out |
| `PK_TREE_OWNER:<folder>:<part>` | `_pk_tree_claim` | the creators | whose files a folder without `{name}` in its path has, so that a second library there is an error and not both |

`CMAKE_CONFIGURE_DEPENDS` gets `.pk/tree.conf`, `deps.json` and the files of fuzz
tests and benchmarks, so editing one runs CMake again.

## presets.cmake (the pk query script)

`scripts/helpers/pk/presets.cmake`, run by pk with `cmake -P` so Python never
parses `CMakePresets.json` itself.

| Variable | Kind | Purpose |
|----------|------|---------|
| `PK_QUERY` | `-D` from pk | `dirs` (binary dir and toolchain file of a preset), `configure-presets`, `test-presets` |
| `PK_PRESET` | `-D` from pk | the preset name for `dirs` |
| `PK_PRESETS_FILE` | `-D` from pk, default `CMakePresets.json` | the file to read |
| `pk_json` | normal | the file's text |

The script's own scope also holds `index`, `binary_dir` and `toolchain` for the `dirs` query. Results are printed as `-- pk|<value>` lines, which pk picks out.

## QCDXConfigVersion.cmake

Implements `find_package(QCDX <version>)` compatibility: before 1.0 the
minor version must match, from 1.0 the major version.

| Variable | Kind | Purpose |
|----------|------|---------|
| `PACKAGE_VERSION` | standard output | from `projectkit/VERSION` |
| `PACKAGE_VERSION_COMPATIBLE`, `PACKAGE_VERSION_EXACT` | standard outputs | the answer |
| `PACKAGE_FIND_VERSION`, `PACKAGE_FIND_VERSION_MAJOR`, `PACKAGE_FIND_VERSION_MINOR`, `PACKAGE_FIND_VERSION_RANGE`, `PACKAGE_FIND_VERSION_MIN`, `PACKAGE_FIND_VERSION_MAX`, `PACKAGE_FIND_VERSION_RANGE_MAX` | standard inputs | what the caller asked for |
| `_qcdx_ok`, `_qcdx_major`, `_qcdx_minor`, `_qcdx_have`, `_qcdx_want` | scratch, unset at the end | |

The root `CMakeLists.txt` also uses a scratch `_qcdx_version` (the version
read for `project()`).

The toolchain file `aarch64-linux-gnu.cmake` has one scratch variable,
`helpful_hint`, the install hint shown when the cross compiler isn't found.

---

# Part 3: Appendix

## Function-local variables

Every variable that exists only inside one function call, read from the kit's
code by `dev/cmake_variables.py --write`. `ARG_*` stands for
the `cmake_parse_arguments` results, one per keyword of the function (plus
`ARG_UNPARSED_ARGUMENTS`); the `ARG_` names listed separately are keywords the
function *rewrites* (fills in defaults or resolves to absolute paths) before
using them.

| File | Function | Locals |
|------|----------|--------|
| Layout.cmake | `_pk_tree_load` | `loaded`, `entry`, `pair`, `part`, `path`, `file`, `lines`, `line`, `value` |
| Layout.cmake | `_pk_tree_pattern` | `known`, `path` |
| Layout.cmake | `pk_tree_dir` | `ARG_*`, `ARG_ROOT`, `path` |
| Layout.cmake | `pk_tree_has` | `ARG_*`, `ARG_ROOT`, `omit` |
| Layout.cmake | `pk_tree_base_dir` | `ARG_*`, `pattern`, `item_dir`, `part_dir` |
| Layout.cmake | `_pk_tree_own_files` | `files`, `fuzz`, `bench`, `tests`, `main`, `pattern`, `depth`, `root`, `beside`, `other`, `here`, `other_pattern`, `other_depth`, `folder` |
| Layout.cmake | `_pk_tree_depth` | `depth`, `slashes` |
| Layout.cmake | `_pk_tree_claim` | `pattern`, `property`, `owner`, `shown` |
| FileCollection.cmake | `pk_glob_path` | `escaped` |
| FileCollection.cmake | `_pk_glob_code` | `in`, `patterns`, `extension`, `found` |
| FileCollection.cmake | `pk_collect_components` | `ARG_*`, `options`, `one_value_args`, `sources`, `private_headers`, `public_headers`, `modules`, `public_modules`, `folder` |
| FileCollection.cmake | `pk_resolve_files` | `resolved`, `path`, `path_lower` |
| FileCollection.cmake | `pk_resolve_language` | `source_languages`, `path`, `language` |
| ConanBuildDir.cmake | `pk_deps_manager` | `manifest`, `manager`, `json`, `value`, `err` |
| ConanBuildDir.cmake | `pk_require_conan_build_dir` | `ARG_*`, `one_value_args`, `manager`, `multi_config`, `given_type`, `given_type_lower`, `known_types`, `build_type`, `candidate`, `candidate_lower`, `build_type_lower`, `toolchain`, `conan_dir`, `generators_dir`, `generators_glob`, `dependency_data`, `matching`, `data_file` |
| ProjectSetup.cmake | `pk_identifier` | `word` |
| ProjectSetup.cmake | `pk_namespace` | `word`, `lines`, `words`, `stem` |
| ProjectSetup.cmake | `pk_library_targets` | `libraries`, `found`, `library` |
| ProjectSetup.cmake | `pk_project_prefix` | `prefix` |
| ProjectSetup.cmake | `pk_main_language` | `languages` |
| ProjectSetup.cmake | `pk_frontend_variant` | `variant` |
| ProjectSetup.cmake | `pk_register_targets` | `ARG_*` |
| ProjectSetup.cmake | `pk_get_targets` | `found` |
| ProjectSetup.cmake | `pk_get_state` | `found` |
| ProjectSetup.cmake | `pk_compiler_ids` | `gnu`, `msvc`, `id` |
| ProjectSetup.cmake | `pk_link_targets` | `ARG_*`, `options`, `multi_value_args`, `default_links`, `t`, `target_type`, `pub`, `priv` |
| ProjectSetup.cmake | `pk_cached_setting` | `before`, `given`, `help` |
| ProjectSetup.cmake | `_pk_forget` | `names`, `name` |
| ProjectSetup.cmake | `_pk_only_here` | `property`, `flags` |
| ProjectSetup.cmake | `_pk_late_standard` | `variable`, `name`, `compiler`, `note` |
| ProjectSetup.cmake | `pk_check_shared_intent` | `prefix`, `intent`, `cached_shared` |
| CompilerWarnings.cmake | `pk_add_warnings_target` | `prefix`, `target`, `gnu_c_ids`, `msvc_c_ids`, `gnu_cxx_ids`, `msvc_cxx_ids`, `gnu_common`, `gnu_c`, `gnu_cxx`, `msvc_c`, `msvc_cxx`, `gnu_noisy`, `gnu_noisy_cxx` |
| ProjectOptions.cmake | `pk_try_compile_option` | `language`, `probe`, `variant`, `CMAKE_REQUIRED_FLAGS` |
| ProjectOptions.cmake | `pk_try_link_option` | `language`, `probe` |
| ProjectOptions.cmake | `pk_compiler_cache_works` | `lang`, `compiler`, `real`, `key`, `dir`, `source`, `unique`, `variant`, `args`, `status`, `said`, `works` |
| StaticAnalysis.cmake | `pk_analyser_version` | `version_banner` |
| StaticAnalysis.cmake | `pk_setup_static_analysis` | `prefix`, `clang_tidy_command`, `cppcheck_command`, `tidy_help`, `launcher_command`, `launcher_script`, `launcher_length`, `tidy_version`, `cppcheck_version` |
| StaticAnalysis.cmake | `pk_enable_static_analysis` | `clang_tidy_command`, `cppcheck_command`, `modules` |
| Tooling.cmake | `pk_add_valgrind_test` | `valgrind_command` |
| HostTools.cmake | `pk_require_host_tools` | `ARG_*`, `one_value_args`, `ARG_PACKAGE` |
| HostTools.cmake | `pk_add_generated_source` | `ARG_*`, `one_value_args`, `multi_value_args`, `ARG_TOOL`, `out`, `target`, `target_type` |
| Dependencies.cmake | `_pk_json_quote` | `first`, `last`, `code`, `character`, `hex` |
| Dependencies.cmake | `_pk_json_get` | `value`, `err` |
| Dependencies.cmake | `_pk_json_array` | `items`, `type`, `err`, `where`, `count`, `last`, `i`, `item` |
| Dependencies.cmake | `_pk_deps_fail` | `manifest` |
| Dependencies.cmake | `_pk_deps_load` | `loaded`, `manifest`, `json`, `schema`, `err`, `manager`, `managers`, `count`, `names`, `all_targets`, `last`, `i`, `name`, `ref`, `at`, `kind`, `kinds`, `pkg_manager`, `cmake_type`, `pkg`, `version`, `components`, `targets`, `extra_targets`, `t`, `flag`, `transitive_headers`, `fetch_git`, `fetch_tag`, `fetch_url`, `fetch_sha256`, `fetch_module_path`, `cpm_fields`, `field`, `cpm_<field>`, `cpm_options`, `upper`, `xrepo_package`, `xrepo_version`, `xrepo_configs`, `skip`, `xrepo_spec` |
| Dependencies.cmake | `_pk_deps_require` | `names`, `have`, `manifest`, `known` |
| Dependencies.cmake | `_pk_fetch_cache` | `root` |
| Dependencies.cmake | `_pk_deps_fetch` | `git`, `tag`, `url`, `sha256`, `module_path`, `content`, `source`, `cache_root`, `content_upper`, `pin`, `key`, `cache`, `FETCHCONTENT_SOURCE_DIR_<content_upper>`, `CMAKE_MODULE_PATH` |
| Dependencies.cmake | `_pk_git_cached` | `cache_root`, `folder`, `step`, `failed`, `said` |
| Dependencies.cmake | `_pk_file_override` | `file` |
| Dependencies.cmake | `_pk_cpm_include` | `file`, `folder`, `EXTRACTED_CPM_VERSION`, `cache_root` |
| Dependencies.cmake | `_pk_deps_cpm` | `field`, `args`, `CPM_<pkg>_SOURCE`, `VERSION`, `CMAKE_MODULE_PATH` |
| Dependencies.cmake | `_pk_xrepo_include` | `file`, `short`, `folder`, `cmd`, `toolchain` |
| Dependencies.cmake | `_pk_deps_xrepo` | `spec`, `configs`, `args` |
| Dependencies.cmake | `_pk_deps_vcpkg_check` | `kind` |
| Dependencies.cmake | `_pk_deps_prefix` | `manifest`, `root`, `prefix`, `dirs` |
| Dependencies.cmake | `_pk_deps_found` | `word`, `folder` |
| Dependencies.cmake | `pk_deps_find` | `name`, `kind`, `pkg`, `version`, `components`, `targets`, `missing`, `t`, `manager`, `prefix_dirs`, `CMAKE_PREFIX_PATH`, `find_args`, `pkg_upper`, `pkg_lower`, `pkg_re`, `pkg_upper_re`, `pkg_lower_re`, `vars_after`, `var`, `seen` |
| Dependencies.cmake | `pk_deps_link` | `ARG_*`, `all`, `name`, `kind`, `where`, `t`, `type`, `scope`, `dep_targets`, `keyword`, `th` |
| Dependencies.cmake | `_pk_deps_clean_items` | `out`, `item` |
| Dependencies.cmake | `_pk_deps_project_target` | `result`, `aliased`, `imported` |
| Dependencies.cmake | `_pk_deps_link_items` | `items`, `type`, `raw` |
| Dependencies.cmake | `pk_deps_export_find_calls` | `queue`, `seen`, `packages`, `items`, `item`, `owner`, `project_target`, `lines`, `name`, `kind`, `pkg`, `version`, `components`, `line`, `joined` |
| Dependencies.cmake | `_pk_deps_shipped_targets` | `shipped`, `applications`, `tests`, `tools`, `tests_dir`, `queue`, `targets`, `target`, `type`, `folders`, `folder`, `root` |
| Dependencies.cmake | `_pk_deps_shipped` | `queue`, `visited`, `packages`, `sources`, `folders`, `folder`, `root`, `project`, `version`, `property`, `found`, `files`, `file`, `private_items`, `interface_items`, `item`, `owner`, `target`, `list` |
| Dependencies.cmake | `_pk_json_strings` | `items`, `item` |
| Dependencies.cmake | `_pk_deps_write_report` | `PROJECT_NAME`, `names`, `manifest`, `json`, `q`, `name`, `pkg_json`, `field`, `value`, `key`, `used`, `role`, `role_targets`, `root`, `type`, `t_json`, `private_items`, `interface_items`, `raw_interface`, `raw`, `cleaned`, `direct_seen`, `unmanaged`, `item`, `owner`, `vis`, `project_target`, `index`, `queue`, `chains`, `visited`, `a`, `b`, `existing`, `err`, `via`, `packages`, `sources`, `folders`, `list`, `items`, `kind` |
| LibraryCreator.cmake | `pk_add_library_targets` | `ARG_*`, `one_value_args`, `multi_value_args`, `word`, `local_library_targets`, `local_export_target`, `export_prefix` |
| LibraryCreator.cmake | `pk_configure_libraries` | `ARG_*`, `one_value_args`, `multi_value_args`, `prefix`, `std_C`, `std_CXX`, `ARG_LANGUAGE`, `ARG_PUBLIC_BASE_DIR`, `ARG_PRIVATE_BASE_DIR`, `BASE_NAME`, `word`, `BASE_NAME_UPPER`, `file_set`, `target`, `target_type`, `pub`, `source_language` |
| LibraryCreator.cmake | `pk_create_library` | `ARG_*`, `options`, `one_value_args`, `multi_value_args`, `prefix`, `ARG_EXPORT_SET`, `ARG_KIND`, `flags_selected`, `linkage`, `asked`, `lock`, `require_sources`, `require_public_headers`, `require_private_headers`, `ARG_SOURCES`, `ARG_PUBLIC_HEADERS`, `ARG_PRIVATE_HEADERS`, `ARG_MODULES`, `ARG_PRIVATE_MODULES`, `header`, `source_dir_given`, `include_dir_given`, `source_part`, `include_part`, `has_sources`, `has_headers`, `ARG_SOURCE_DIR`, `ARG_INCLUDE_DIR`, `explicit_files`, `globbed`, `module`, `folder`, `shown`, `language`, `source_languages`, `word`, `file_set`, `ARG_NAME_UPPER`, `target_list_var`, `export_target_var`, `generated_headers`, `header_ext`, `generated_dir`, `PK_VERSION_PREFIX`, `field`, `PK_VERSION_<field>`, `public_base_dir`, `private_base_dir`, `default_links`, `public_modules`, `source_modules`, `install_file_sets` |
| AppPaths.cmake | `pk_add_app_paths` | `ARG_*`, `one_value_args`, `multi_value_args`, `ARG_LANGUAGE`, `header_ext`, `source_ext`, `PK_APP_NAMESPACE`, `PK_APP_NAME`, `PK_APP_VERSION`, `PK_APP_C_PREFIX`, `PK_APP_C_MACRO_PREFIX`, `file_set`, `PK_APP_BIN_TO_ROOT`, `multi_config`, `config_count`, `runtime_dir`, `build_bin_to_root`, `PK_APP_DATADIR`, `template_dir`, `generated_root`, `out_dir`, `header`, `source`, `target`, `target_type` |
| ApplicationCreator.cmake | `pk_create_app` | `ARG_*`, `options`, `one_value_args`, `multi_value_args`, `prefix`, `ARG_TARGET_NAME`, `target_count`, `ARG_OUTPUT_NAME`, `output_count`, `unique_targets`, `unique_outputs`, `unique_target_count`, `unique_output_count`, `enabled_languages`, `stub_compiler`, `no_manifest_dir`, `ARG_SOURCES`, `ARG_PUBLIC_HEADERS`, `ARG_PRIVATE_HEADERS`, `ARG_MODULES`, `header`, `source_dir_given`, `include_dir_given`, `source_part`, `ARG_SOURCE_DIR`, `ARG_INCLUDE_DIR`, `source_where`, `include_where`, `modules`, `module`, `explicit_files`, `globbed`, `language`, `source_languages`, `app_languages`, `std_C`, `std_CXX`, `public_base_dir`, `private_base_dir`, `file_set`, `target`, `app_language`, `default_links`, `target_list` |
| TestCreator.cmake | `pk_toolchain_dll_dirs` | `dirs`, `compiler`, `compiler_dir` |
| TestCreator.cmake | `_pk_test_private_includes` | `dirs`, `item`, `found`, `candidates`, `candidate` |
| TestCreator.cmake | `_pk_test_register` | `path_fix`, `dir`, `dl_paths` |
| TestCreator.cmake | `_pk_test_split` | `tests`, `found`, `path`, `stem`, `entry` |
| TestCreator.cmake | `_pk_test_fuzz_main` | `target`, `initialize`, `main`, `languages` |
| TestCreator.cmake | `_pk_test_links` | `prefix` |
| TestCreator.cmake | `_pk_test_create_fuzz` | `prefix`, `source`, `target`, `out_dir`, `corpus`, `inputs`, `command`, `timeout`, `main`, `lines`, `dir` |
| TestCreator.cmake | `_pk_test_bench_kind` | `lines`, `kind`, `shown` |
| TestCreator.cmake | `_pk_test_create_bench` | `google`, `name`, `owner`, `source`, `kind`, `link`, `BENCHMARK_ENABLE_TESTING`, `BENCHMARK_ENABLE_WERROR`, `BENCHMARK_ENABLE_INSTALL`, `target`, `dir` |
| TestCreator.cmake | `pk_create_test` | `ARG_*`, `options`, `one_value_args`, `multi_value_args`, `prefix`, `project_framework`, `ARG_FRAMEWORK`, `ARG_LABEL`, `source_part`, `ARG_SOURCE_DIR`, `ARG_BASE_DIR`, `ARG_SOURCES`, `module`, `globbed_sources`, `fuzz_sources`, `source`, `corpus`, `bench_sources`, `library_variants`, `private_includes`, `default_links`, `dll_dirs`, `library`, `test_target`, `file_set` |
| ToolCreator.cmake | `pk_create_tool` | `ARG_*`, `options`, `one_value_args`, `multi_value_args`, `ARG_NAME_SEPARATORS`, `escaped_separators`, `separator`, `escaped`, `separator_regex`, `name_pieces`, `rest`, `length`, `start`, `after`, `ARG_SOURCES`, `source_files`, `globbed`, `export_name_piece`, `pieces_length`, `namespace_length`, `namespace_pieces`, `ARG_ALIAS`, `ARG_ROUT_DIR`, `ARG_EXPORT_NAME`, `namespace_string`, `ARG_EXPORT_NAMESPACE`, `file_prefix`, `ARG_EXPORT_FILE` |
| Packaging.cmake | `pk_pkgconfig_target` | `libraries`, `chosen`, `library`, `library_type` |
| Packaging.cmake | `pk_write_pkgconfig` | `ARG_*`, `one_value_args`, `multi_value_args`, `ARG_PACKAGE`, `ARG_DESCRIPTION`, `cmake_dir`, `ARG_TEMPLATE`, `ARG_TARGET`, `package_upper`, `PK_PC_LIBRARY_NAME`, `target_type`, `PK_PC_LIBS`, `PK_PC_CFLAGS`, `PK_PC_NAME`, `PK_PC_DESCRIPTION`, `PK_PC_VERSION`, `PK_PC_REQUIRES`, `PK_PC_EXEC_PREFIX`, `PK_PC_PREFIX`, `PK_PC_LIBDIR`, `PK_PC_INCLUDEDIR` |
| Packaging.cmake | `pk_install_package` | `ARG_*`, `options`, `one_value_args`, `multi_value_args`, `ARG_PACKAGE`, `ARG_NAMESPACE`, `ARG_EXPORT_SET`, `ARG_COMPATIBILITY`, `ARG_DESCRIPTION`, `cmake_dir`, `ARG_CONFIG_TEMPLATE`, `modules`, `modules_dir`, `PK_PACKAGE_MODULES`, `PK_PACKAGE_NAME`, `PK_EXPORT_FILE`, `PK_PACKAGE_LIBRARIES`, `exported_targets`, `find_calls`, `dependency`, `dependencies_file`, `dependencies_text`, `call`, `config_template_text`, `includes_dependencies`, `call_count`, `any_architecture`, `libraries`, `library`, `library_type` |
| Packaging.cmake | `_pk_install_licenses` | `write_licenses` |
| Packaging.cmake | `pk_link_compile_commands` | `link_result` |
| presets.cmake | `pk_length` | `length`, `error` |
| presets.cmake | `pk_find` | `length`, `last`, `index`, `candidate` |
| presets.cmake | `pk_resolve` | `index`, `value`, `error`, `kind`, `parents`, `count`, `last`, `position`, `parent`, `inherited` |
| presets.cmake | `pk_list_names` | `length`, `last`, `index`, `hidden`, `error`, `name` |

## Function parameters

Named parameters are variables inside their function too. `ARGN` (the
arguments after the named ones) is used by the functions that take variable
lists, and `cmake_parse_arguments` reads from it.

| File | Function | Parameters |
|------|----------|------------|
| Layout.cmake | `_pk_tree_load` | `ROOT` |
| Layout.cmake | `_pk_tree_pattern` | `OUT_VAR`, `PART`, `ROOT` |
| Layout.cmake | `pk_tree_dir` | `OUT_VAR`, `PART` (and `ARGN`) |
| Layout.cmake | `pk_tree_has` | `OUT_VAR`, `PART` (and `ARGN`) |
| Layout.cmake | `pk_tree_base_dir` | `OUT_VAR`, `PART`, `DIR` (and `ARGN`) |
| Layout.cmake | `_pk_tree_own_files` | `LIST_VAR`, `PART` |
| Layout.cmake | `_pk_tree_depth` | `OUT_VAR`, `PATTERN` |
| Layout.cmake | `_pk_regex_escape` | `OUT_VAR`, `TEXT` |
| Layout.cmake | `_pk_tree_claim` | `PART`, `NAME`, `DIR`, `ARGUMENT` |
| FileCollection.cmake | `pk_glob_path` | `OUT_VAR`, `DIR` |
| FileCollection.cmake | `_pk_glob_code` | `OUT_VAR`, `DIR` (and `ARGN`) |
| FileCollection.cmake | `pk_collect_components` | `NAME` (and `ARGN`) |
| FileCollection.cmake | `pk_resolve_files` | `OUT_VAR`, `LABEL`, `PATTERN` (and `ARGN`) |
| FileCollection.cmake | `pk_resolve_language` | `OUT_LANGUAGE`, `OUT_SOURCE_LANGUAGES`, `LABEL`, `REQUESTED` (and `ARGN`) |
| ConanBuildDir.cmake | `pk_deps_manager` | `OUT_VAR` |
| ProjectSetup.cmake | `pk_identifier` | `OUT_VAR`, `NAME` |
| ProjectSetup.cmake | `pk_namespace` | `OUT_VAR`, `NAME` |
| ProjectSetup.cmake | `pk_library_targets` | `OUT_VAR`, `NAME` |
| ProjectSetup.cmake | `pk_project_prefix` | `OUT_VAR` |
| ProjectSetup.cmake | `pk_main_language` | `OUT_VAR` |
| ProjectSetup.cmake | `pk_frontend_variant` | `LANG`, `OUT_VAR` |
| ProjectSetup.cmake | `pk_register_targets` | `KIND` (and `ARGN`) |
| ProjectSetup.cmake | `pk_get_targets` | `KIND`, `OUT_VAR` |
| ProjectSetup.cmake | `pk_set_state` | `KEY` (and `ARGN`) |
| ProjectSetup.cmake | `pk_get_state` | `KEY`, `OUT_VAR` |
| ProjectSetup.cmake | `pk_compiler_ids` | `lang`, `GNU_OUT`, `MSVC_OUT` |
| ProjectSetup.cmake | `pk_cached_setting` | `NAME`, `DEFAULT`, `EARLIER`, `HELP` |
| ProjectSetup.cmake | `_pk_only_here` | `TARGET` |
| ProjectSetup.cmake | `_pk_late_standard` | `LANGUAGE`, `NEW`, `BEFORE` |
| ProjectOptions.cmake | `pk_try_compile_option` | `target`, `condition`, `flag` |
| ProjectOptions.cmake | `pk_try_link_option` | `target`, `condition`, `flag` |
| ProjectOptions.cmake | `pk_compiler_cache_works` | `PROGRAM`, `OUT_VAR` |
| StaticAnalysis.cmake | `pk_analyser_version` | `OUT_VAR`, `program` |
| StaticAnalysis.cmake | `pk_enable_static_analysis` | `target` |
| Tooling.cmake | `pk_add_valgrind_test` | `target` |
| Dependencies.cmake | `_pk_json_quote` | `OUT_VAR`, `value` |
| Dependencies.cmake | `_pk_json_get` | `OUT_VAR`, `json`, `default` (and `ARGN`) |
| Dependencies.cmake | `_pk_json_array` | `OUT_VAR`, `json` (and `ARGN`) |
| Dependencies.cmake | `_pk_deps_fail` | `name`, `message_text` |
| Dependencies.cmake | `_pk_deps_require` | `name` |
| Dependencies.cmake | `_pk_fetch_cache` | `OUT_VAR` |
| Dependencies.cmake | `_pk_deps_fetch` | `name`, `pkg` |
| Dependencies.cmake | `_pk_deps_export` | `pkg` |
| Dependencies.cmake | `_pk_git_cached` | `OUT_VAR`, `key`, `url`, `ref` |
| Dependencies.cmake | `_pk_file_override` | `OUT_VAR`, `variable` |
| Dependencies.cmake | `_pk_deps_cpm` | `name`, `pkg` |
| Dependencies.cmake | `_pk_deps_xrepo` | `name` |
| Dependencies.cmake | `_pk_deps_vcpkg_check` | `name` |
| Dependencies.cmake | `_pk_deps_prefix` | `name`, `manager`, `OUT_VAR` |
| Dependencies.cmake | `_pk_deps_found` | `name`, `pkg`, `pkg_upper` |
| Dependencies.cmake | `_pk_deps_clean_items` | `OUT_VAR` (and `ARGN`) |
| Dependencies.cmake | `_pk_deps_project_target` | `OUT_VAR`, `item` |
| Dependencies.cmake | `_pk_deps_link_items` | `OUT_VAR`, `target`, `property` |
| Dependencies.cmake | `pk_deps_export_find_calls` | `OUT_VAR` (and `ARGN`) |
| Dependencies.cmake | `_pk_deps_shipped_targets` | `OUT_VAR` |
| Dependencies.cmake | `_pk_deps_shipped` | `PACKAGES_VAR`, `SOURCES_VAR`, `FOLDERS_VAR` |
| Dependencies.cmake | `_pk_json_strings` | `OUT_VAR` (and `ARGN`) |
| Dependencies.cmake | `_pk_deps_write_report` | `project` |
| LibraryCreator.cmake | `pk_add_library_targets` | `NAME` (and `ARGN`) |
| TestCreator.cmake | `pk_toolchain_dll_dirs` | `out_var` |
| TestCreator.cmake | `_pk_test_framework_setup` | `name`, `framework` |
| TestCreator.cmake | `_pk_test_private_includes` | `OUT_VAR`, `name` (and `ARGN`) |
| TestCreator.cmake | `_pk_test_register` | `target`, `framework`, `label`, `dll_dirs` |
| TestCreator.cmake | `_pk_test_split` | `LIST_VAR`, `OUT_VAR`, `word`, `line` |
| TestCreator.cmake | `_pk_test_fuzz_main` | `OUT_VAR`, `source` |
| TestCreator.cmake | `_pk_test_links` | `target`, `library` (and `ARGN`) |
| TestCreator.cmake | `_pk_test_create_fuzz` | `NAME`, `library`, `dll_dirs` (and `ARGN`) |
| TestCreator.cmake | `_pk_test_bench_kind` | `OUT_VAR`, `source`, `framework`, `google` |
| TestCreator.cmake | `_pk_test_create_bench` | `NAME`, `library`, `dll_dirs`, `framework` (and `ARGN`) |
| Packaging.cmake | `pk_pkgconfig_target` | `OUT_VAR`, `PACKAGE` |
| presets.cmake | `pk_status` | `text` |
| presets.cmake | `pk_length` | `out` (and `ARGN`) |
| presets.cmake | `pk_find` | `section`, `name`, `out` |
| presets.cmake | `pk_resolve` | `name`, `field`, `out` |
| presets.cmake | `pk_expand` | `text`, `preset`, `out` |
| presets.cmake | `pk_list_names` | `section` |

The functions a project calls (`pk_create_library`, `pk_install_package`, ...) take
keyword arguments, which arrive as the `ARG_<KEYWORD>` (or `_PK_<KEYWORD>` for the
macros) variables listed above. What each keyword means is in
[`CMAKE.md`](../cmake/projectkit/docs/CMAKE.md).
