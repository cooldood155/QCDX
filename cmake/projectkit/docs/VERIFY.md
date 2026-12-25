# verify.py

Build verification for a ProjectKit project. It drives one or more *targets*
(native or cross) through a fixed pipeline of *stages*, once per requested
CMake build type, and reports a table of results.

The script knows nothing about any particular project. The project name comes
from the top-level `project()` call; everything else is derived from it or set
in a config file.

A run starts from nothing: it removes `build/` and `stage/` first, your own
build trees too, and at the end what it built (`--keep` leaves that).

```text
scripts/verify.py                                    the command (or 'pk verify')
scripts/helpers/verify/verify.conf                   the project's settings
scripts/helpers/verify/consumer.cpp                  the program built against the installed library
cmake/projectkit/scripts/pklib/verify.py             the kit: commands and flags
cmake/projectkit/scripts/pklib/verify_base.py        stages and defaults
cmake/projectkit/scripts/pklib/targets.py            the target registry
```

`consumer.cpp` uses your library as another project would, so change it with
the headers and functions it uses (or delete it, and its line in
`verify.conf`: the program is then an empty `main()`). `pk stage` builds it
too.

## 1. Commands

```bash
./scripts/verify.py list
./scripts/verify.py list-possible
./scripts/verify.py run
./scripts/verify.py run-possible
./scripts/verify.py deps
./scripts/verify.py clean
./scripts/verify.py help
```

| command | what it does |
| --------------- | ------------------------------------------------------------------- |
| `list` | Targets that can run in this shell right now. |
| `list-possible` | Targets this machine could host, ignoring the active MSYS2 environment and missing toolchains. |
| `run` | Verify every runnable target. This is the default when no command is given. |
| `run-possible` | Queue every possible target. Each still re-checks its environment strictly before building. |
| `deps` | Run only the `conan install` commands the selected targets stages run, once per build type, and build nothing of the project. It fills the Conan cache before `run` for CI to use to save the cache before verifying. |
| `clean` | Remove generated output only. Verifies nothing. |
| `help` | Usage text. |

The `-possible` variants widen what is *listed and queued*, never what is
*built*. A CLANG64 target queued from a UCRT64 shell stops at the environment
stage rather than compiling against the wrong toolchain, because `MSYSTEM` is
fixed by whichever MSYS2 launcher started the shell and cannot be changed by
assigning to the variable.

## 2. Flags

Flags apply to `run`, `run-possible` and `deps` (`--keep` doesn't do anything
to `deps`).

| flag | meaning |
| --------------------- | ------------------------------------------------------------ |
| `--native` | Only native targets. |
| `--cross` | Only cross targets. |
| `--all` | Both. This is the default. |
| `--keep` | Leave generated output in place instead of running the reset stage. |
| `--build_type=T[,T]` | Build types to verify, separated by `,` or `;`. Default `Debug,Release`, or what `PK_BUILD_TYPES` names. Valid values: `Debug`, `Release`, `RelWithDebInfo`, `MinSizeRel`. |

Only one of `--native`, `--cross` and `--all` may be given.

A `;` list must be quoted, because an unquoted `;` ends the command in bash and
the shell tries to run the second build type as a program. Commas avoid that:

```bash
./scripts/verify.py run --build_type=Debug,RelWithDebInfo
./scripts/verify.py run --build_type='Debug;RelWithDebInfo'
```

Naming one or more targets selects exactly those, ignores the kind filters, and
runs them even when they are unavailable. The script prints a warning first:

```bash
./scripts/verify.py run windows-ucrt64
./scripts/verify.py run --build_type=MinSizeRel windows-ucrt64 cross-x86_64-mingw-w64
```

## 3. Exit codes

| code | meaning |
| ---- | --------------------------------------------------------- |
| `0` | Every selected target passed every stage. |
| `1` | At least one stage failed. |
| `2` | Usage error: unknown command, unknown target, bad build type, no target selected. |

## 4. The pipeline

Setup stages run once, type stages run once per build type as a self-contained
pipeline, final stages run once at the end.

```text
PK_SETUP_STAGES environment, clean_slate
PK_TYPE_STAGES workflow, library_matrix, auto_discovery, install,
 consumer, cpack, host_tools
PK_FINAL_STAGES reset
```

Cross targets replace the type stages with a shorter list, because they cannot
execute what they build:

```text
PK_TYPE_STAGES host_tools_for_cross, cross_build, library_matrix
```

| stage | what it proves |
| --------------------- | -------------------------------------------------------------------- |
| `environment` | Required tools are on PATH and the target is actually available here. A failure here stops everything; later failures would be noise. |
| `clean_slate` | Removes `build/`, `stage/`, `_install/`, `compile_commands.json`, the scratch directory and the consumer directory. |
| `workflow` | `conan install` for the build type, then `cmake --workflow --preset <prefix>-<type>`, which configures, builds and tests. Also checks that `<PREFIX>_BUILD_TESTS` is not off. |
| `library_matrix` | Configures, builds and runs ctest once per entry in `PK_LIBRARY_TYPES`, so `STATIC`, `SHARED` and `STATIC+SHARED` are all exercised. |
| `auto_discovery` | Writes a probe source (`pk_probe.cpp`) into the scratch directory, rebuilds, and checks the file was picked up. This is what proves `CONFIGURE_DEPENDS` globbing works. A library of headers has nothing to compile and skips it. |
| `install` | Builds the tree again from scratch only when `library_matrix` ran before it, then installs to `stage/`, checks that the package's files are there (Config, ConfigVersion, Targets, `.pc`), prints the `.pc` file and runs `pkg-config` on it when there is one that works. |
| `consumer` | Generates a throwaway project that sees only installed files and the Conan dependency configs, calls `find_package`, links the imported target and runs the result. |
| `cpack` | Builds the binary and source packages. |
| `host_tools` | Configures the `host-tools` preset with the current build type and its matching toolchain, which also proves `<PREFIX>_LIBRARY_TYPE=NONE` is guarded. |
| `host_tools_for_cross` | Same, but with the native profile, since host tools run on the build machine. |
| `cross_build` | `conan install`, configure and build with the cross preset. No tests. |
| `reset` | Removes generated output unless `--keep` was given. |

A stage that later stages depend on stops the rest of its list when it
fails. `environment` stops the whole target; `workflow`, `cross_build` and
`host_tools_for_cross` stop the remaining stages for that build type, which
is recorded as a single skip, and the next build type still runs. Any other
stage reports its failure and continues on with the other stages.

Each target has settings and pass/fail counters of its own, which cannot leak
into the next target.

## 5. Output

Stage headers carry the build type, so a multi-type run is readable:

```text
================ linux-x86_64 [Debug Release] ================

---- 3. [Debug] Workflow ----
OK conan install (Debug)
OK WIDGET_BUILD_TESTS is ON
OK workflow native-debug
```

Failures are recorded with their build type and summarised per target, then
once more as a table across all targets:

```text
---- Linux x86_64, native toolchain ----
passed: 36 skipped: 0
 Debug passed
 Release failed (1)
 - [Release] configure SHARED

======== Overall ========
TARGET BUILD TYPE RESULT
linux-x86_64 Debug passed
linux-x86_64 Release failed (1)
```

After the run the script prints `git status --short` and `git clean -nd` so you
can see whether anything was left behind. Nothing is deleted by those two.

## 6. Configuration

The settings are in `scripts/helpers/verify/verify.conf`, one `NAME=value` per
line (`pk tree` shows where the project's tree has the helpers). A value can use
other settings and environment variables (`"${PK_REPO_ROOT}/..."`), and a
setting the file doesn't have can come from the environment:

```bash
PK_BUILD_TYPES="Debug" ./scripts/verify.py run linux-x86_64
```

### 6.1 Identity

| variable | default | purpose |
| ------------------- | ----------------------------------------- | ------- |
| `PK_REPO_ROOT` | set by the project wrapper | Project root. Without it the entry point walks up from the working directory looking for `CMakeLists.txt`. |
| `PK_PROJECT` | the name in `project()` | Project name. Used for the scratch path and the consumer directory. |
| `PK_PACKAGE` | `$PK_PROJECT` | Package name for `find_package`, the installed config files and the `.pc` file. |
| `PK_PREFIX` | `PK_PROJECT` uppercased | Cache variable prefix, as in `ETESCA_LIBRARY_TYPE` and `ETESCA_BUILD_TESTS`. Derived, do not set. |
| `PK_LINK_TARGET` | `$PK_PACKAGE::$PK_PACKAGE` | Imported target the consumer project links. |

### 6.2 Layout

| variable | default | purpose |
| ------------------- | ---------------------------------------------- | ------- |
| `PK_SCRATCH_DIR` | a `scratch/` where the tree has the library's sources, or the app's without a library: `$PK_REPO_ROOT/src/$PK_PROJECT/scratch` | Where the auto-discovery stage drops its probe source, and deletes that one again. Point this at a directory that the library globs. |
| `PK_CONSUMER_DIR` | `$TMPDIR/$PK_PROJECT-consumer-<8 hex digits of the project folder>` | Throwaway consumer project location; one per project folder, so two projects of the same name never share one. Verify deletes it, and refuses a folder with other files in it. |
| `PK_CONSUMER_SOURCE` | empty (a new project's `verify.conf` names `consumer.cpp`) | Path to a real smoke test. Empty means the consumer is `int main() { return 0; }`, which still proves the package resolves and links. |
| `PK_BUILD_PROFILE` | `$PK_REPO_ROOT/profiles/native` | Conan build profile. |
| `PK_HOST_PROFILE` | empty, or the triple's profile for cross targets | Conan host profile. Each target's own, do not set. |

### 6.3 Pipeline

What you set here counts for every target. Only a cross target can't take all of
it: it keeps stages (`PK_TYPE_STAGES`) and preset names of its own, and leaves
`STATIC+SHARED` out.

| variable | default | purpose |
| --------------------- | -------------------------------------------- | ------- |
| `PK_BUILD_TYPES` | `Debug Release` | Space separated. `--build_type` overwrites it. |
| `PK_PRESET_PREFIX` | `native`, or the triple for cross targets | Preset names are `<prefix>-<lowercase type>`. |
| `PK_HOST_TOOLS_PRESET` | `host-tools` | Preset used by the host tools stages. |
| `PK_LIBRARY_TYPES` | `STATIC SHARED STATIC+SHARED` | Matrix entries. |
| `PK_REQUIRED_TOOLS` | `conan cmake ctest ninja`, and `git` in a repository | Checked in the environment stage. |
| `PK_SETUP_STAGES` | see section 4 | Stage list, whitespace separated. |
| `PK_TYPE_STAGES` | see section 4 | Stage list run once per build type. |
| `PK_FINAL_STAGES` | `reset` | Stage list run once at the end. |
| `PK_SKIP_STAGES` | empty | Stages left out of every list, for every target. `library_matrix` when every library is locked to one type: each entry would build the same thing again. |
| `PK_KEEP` | `0` | `1` is the same as `--keep`. |

A minimal project config:

```bash
PK_CONSUMER_SOURCE="${PK_REPO_ROOT}/scripts/helpers/verify/consumer.cpp"
```

A config that verifies one build type, without the packaging, the host tools and
a library that is both static and shared:

```bash
PK_BUILD_TYPES="Release"
PK_LIBRARY_TYPES="STATIC SHARED"
PK_TYPE_STAGES="workflow library_matrix auto_discovery install consumer"
```

## 7. The target registry

`pklib/targets.py` holds one record per target, in `RECORDS`:

```python
(name, kind, os, arch, env, probe, description)
```

| field | meaning |
| ------------- | ------------------------------------------------------------ |
| `name` | Target name, as typed on the command line. Cross targets must be named `cross-<triple>`. |
| `kind` | `native` or `cross`, which the `--native` and `--cross` filters select on. |
| `os` | Required host OS family: `linux`, `macos`, `windows`, `any`. |
| `arch` | Required host architecture: `x86_64`, `armv8`, `any`. |
| `env` | Required `MSYSTEM` value, or `-`. |
| `probe` | Executable that must be on PATH, or `-`. A cross target's C++ compiler has to be there with it, Android's NDK in `ANDROID_NDK_HOME`, iOS's SDK in Xcode. |
| `description` | Shown in the listing and used as the target label. |

Availability is decided in two modes. In `strict` mode every field must be
satisfied. In `possible` mode only `os` and `arch` are checked, because those
are properties of the machine, while an environment or a toolchain is something
you could install or a terminal you could open.

A cross target additionally requires `profiles/<triple>` to exist, and its
preset names come from the same triple, so adding a cross target means three
things: a record here, a Conan profile at `profiles/<triple>`, and configure
presets named `<triple>-debug`, `<triple>-release` and so on.

```python
("cross-riscv64-linux-gnu", "cross", "any", "any", "-", "riscv64-linux-gnu-gcc", "Cross to Linux riscv64"),
```

## 8. Typical sessions

```bash
./scripts/verify.py list
./scripts/verify.py run --build_type=Debug windows-ucrt64
./scripts/verify.py run --build_type=Debug,Release,RelWithDebInfo,MinSizeRel
./scripts/verify.py run --cross
./scripts/verify.py run --keep --build_type=Debug windows-ucrt64
./scripts/verify.py clean
```

`--keep` is the one to use while debugging a failure, since the reset stage
would otherwise delete the build tree you want to inspect.

On a CI's machine, `pk ci run TARGET` installs what the target needs and then
runs `verify.py run TARGET` ([`CI.md`](CI.md)).

## 9. Troubleshooting

| symptom | cause |
| --------------------------------------------------------- | ----- |
| `no targets selected` | No target matched the filters in this shell. Run `list` to see why each one was rejected, or `run-possible`. |
| `missing conan` in a project without packages | Verify builds inside Conan, whoever has the packages (`PK_DEP.md`, "What still needs Conan"). The line below it installs Conan. |
| `needs CLANG64's clang first on PATH, this shell is UCRT64` | Expected. Open the CLANG64 shell; `MSYSTEM` cannot be reassigned, because PATH was set by the launcher. |
| `Conan has not generated dependencies for X yet` | The build type was never installed. Run `./scripts/package.py install --build_type=X`. |
| `<PREFIX>_BUILD_TESTS=OFF` | `tools.build:skip_test` is set in your Conan profile, so the test stage would silently do nothing. |
| `pk_probe.cpp was not picked up` | `CONFIGURE_DEPENDS` is not working, or `PK_SCRATCH_DIR` points outside the globbed source directory. |
| `CMakeLists.txt has no project() call` | Set `PK_PROJECT` in the config file. |
| `build consumer` failed after the library changed | `scripts/helpers/verify/consumer.cpp` still uses what the library had: change it. |
| Everything fails right after `clean_slate` | Usually a stale `CMakeUserPresets.json` or a toolchain and build type mismatch. Configure once by hand to see the real error. |
