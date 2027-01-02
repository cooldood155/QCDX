# pk dep: Dependencies

Every third-party package the project uses is declared in one file,
`deps.json`, at the repo root. Nothing else declares them; everything that
needs to know about them (the readers) reads it:

| Reader | Uses it for |
| :-- | :-- |
| `conanfile.py` | installing packages: `requires`, `test_requires`, `tool_requires`, options, traits |
| ProjectKit CMake | which `find_package()` to call and which imported targets `DEPS_*` links |
| `pk_install_package` | the `find_dependency()` calls in the installed package config |
| `pk dep` | editing, locking, checking and reporting |

Versions are pinned in `conan.lock` (also at the root), and both files get
committed. Conan picks up a `conan.lock` sitting next to the conanfile on its
own, which means `pk build`, `scripts/package.py`, `scripts/verify.py` and CI
all build the pinned versions **exactly**. An install whose graph doesn't
match the lock just fails.

"deps.json" and "the manifest" mean the same thing here, and in `deps.py`
anything that touches it has "manifest" in its name.

## Why it's made like this

Without a manifest, one dependency ends up written in (up to) four places: the
conanfile, a `find_package()` call, the target names on `LINK_*`, and the
`DEPENDENCIES` of the installed config. Nothing keeps those four agreeing with
each other or keeps versions pinned, and sooner or later they drift.

- **One file, easy to read and easy to parse.** JSON is the one format both
  Python and CMake (3.19+) can read with nothing extra. `conandata.yml` would
  be more Conan-like, but CMake can't read YAML natively.
- **Usage lives in CMake.** Which target uses which package is written right
  where the target is created, as an argument to the creator call. Keeping a
  second list in `deps.json` would just be one more thing that can drift (the
  exact thing the manifest exists to get rid of btw). The *who uses what*
  report is generated during configuration from the link graph.
- **CMake names are discovered.** A package has three names: its Conan name
  (`sqlite3`), the name `find_package()` takes (`SQLite3`), and the imported
  target you link (`SQLite::SQLite3`). The recipe picks the last two and
  nothing derives them from the Conan name. `pk dep add` installs the package
  once, reads both from the files CMakeDeps actually generated, and records
  them in `deps.json`. The Conan name is the only one you ever have to write!
- **Only *you* change versions.** The lock pins every package (transitive ones
  too) by version and recipe revision. Commands that aren't about versions keep
  the pins; see [What can change a version](#what-can-change-a-version).
- **Python.** `pk dep` has to edit JSON transactionally, and since Conan
  already needs Python it adds nothing new to install (standard library only,
  Python 3.9+). The rest of `pk` is Python for the same reason.

## deps.json

```json
{
  "schema": 1,
  "packages": {
    "catch2": {
      "ref": "catch2/[>=3.7.1 <4]",
      "kind": "test",
      "cmake": {
        "package": "Catch2",
        "version": "3",
        "targets": ["Catch2::Catch2WithMain"],
        "extra_targets": ["Catch2::Catch2"]
      },
      "notes": "Unit tests; linked by pk_create_test automatically."
    },
    "cmake": {
      "ref": "cmake/[>=3.30 <5]",
      "kind": "tool"
    },
    "sqlite3": {
      "ref": "sqlite3/[>=3.45 <4]",
      "kind": "requires",
      "options": {"shared": false},
      "traits": {"transitive_headers": true},
      "cmake": {"package": "SQLite3", "targets": ["SQLite::SQLite3"]}
    }
  }
}
```

| Key | Required | Meaning |
| :-- | :-- | :-- |
| `schema` | yes | always `1` |
| `manager` | no | where the packages come from by default: `conan` (when it's missing), `vcpkg`, `fetch`, `cpm`, `xrepo`, `system`, `conda` or `spack` ([Package managers](#package-managers)) |
| `vcpkg` | no | `{"baseline": "<commit>"}`: the vcpkg registry commit versions come from ([vcpkg](#vcpkg)) |
| `conda` | no | `{"channels": [...]}`: the channels, `["conda-forge"]` when it's missing ([conda](#conda)) |
| `packages.<name>` | | the key is the Conan package name, lowercase |
| `ref` | yes | `<name>/<version>` or `<name>/[<range>]`; has to start with the key |
| `kind` | no | `requires` (default), `test` or `tool` |
| `manager` | no | this package's manager, when it isn't deps.json's default ([Mixing managers](#mixing-managers)) |
| `fetch`, `cpm`, `vcpkg`, `conda`, `spack`, `xrepo` | no | the package's entry for that manager: where its source is, or its name and version there |
| `options` | no | Conan options for this package, applied in `configure()` (Conan only) |
| `traits` | no | requirement traits, `requires` only: `headers`, `libs`, `run`, `visible`, `transitive_headers`, `transitive_libs`, `force`, `override` |
| `cmake` | yes, except tools | the object below, or `false` for a package not used through `find_package()` |
| `cmake.package` | yes | the name given to `find_package()` |
| `cmake.version` | no | version passed to `find_package()` |
| `cmake.components` | no | `COMPONENTS` passed to `find_package()` |
| `cmake.targets` | yes | imported targets that `DEPS_*` links |
| `cmake.extra_targets` | no | other targets the package creates; only used to attribute hand-written `LINK_*` usage |
| `notes` | no | free text, shown by `pk dep why` |

A target can only belong to one package; listing the same target under two
entries is a validation error.

| Kind | Conan | CMake |
| :-- | :-- | :-- |
| `requires` | `self.requires()` | any target can use it |
| `test` | `self.test_requires()` | only `pk_create_test` targets (and `pk_deps_find`) |
| `tool` | `self.tool_requires()` | never; it runs during Conan builds |

`pk dep` writes the file with sorted package names, keys in a fixed order,
two-space indent and ASCII only to keep diffs small. Editing it by hand is
fine too: configuration and `pk dep check` both validate it, and Conan refuses
an install the lock doesn't cover.

## Commands

Every command takes `-n`/`--dry-run` (prints what would change and the Conan
commands it would run, changes nothing) and `--profile NAME` (repeatable; a
file under `profiles/` or a named Conan profile, default `native`). Read-only
Conan queries, like the `graph info` behind `check`, `why` and `tree`, still
run under `--dry-run` since they don't change anything.

Commands that edit are transactions: if any step fails, `deps.json` and
`conan.lock` are both put back exactly how they were.

`pk dep help` lists everything and `pk dep <command> --help` shows a command's
flags. `ls`/`list`, `rm`/`remove` and `update`/`up` are aliases.

### Finding

```bash
pk dep search json      # every package with json in its name, and its newest version
pk dep search fmt/*     # all versions of one
```

It asks Conan's remotes (`conan remote list`).

### Adding

```bash
pk dep add fmt                        # the newest: fmt/[>=12.1.0 <13]
pk dep add "sqlite3/[>=3.45 <4]"
pk dep add "catch2/[>=3.7 <4]" --kind test
pk dep add benchmark                  # Google Benchmark, for pk bench, from any manager
pk dep add "ninja/[>=1.12 <2]" --kind tool
pk dep add "fmt/11.0.2" --option header_only=True --notes "Formatting"
```

Without a version `add` looks up the newest one that isn't a preview and takes a
range from it: up to the next major version, or the next minor one of a `0.x`. A
version that isn't numbers (`cci.20240501`), or is a year, is taken as it is.

`add` writes the entry, extends `conan.lock` (existing pins stay put), then
installs the package once with the CMakeDeps generator into
`build/.pk-dep/discover/<name>/` and records the `find_package()` name and
targets that actually got generated. If there's no binary yet that install
builds one, which the next `pk build` would've done anyway.

To skip discovery, give the names yourself: `--cmake-package NAME --target T
[--target T2] [--component C] [--cmake-version V]`. `--no-discover` without
them is an error. `--no-cmake` is for a package that isn't used through CMake
at all.

Discovery stops on a recipe that sets `cmake_find_mode` to `none`, since it
generates no CMake config to read. Use `--no-cmake` for those, or give the
names by hand if you know them.

Once it's added, `add` prints how to link it:

```cmake
pk_create_library(NAME mylib ... DEPS_PRIVATE sqlite3)
pk_create_app(NAME mylib ... DEPS sqlite3)
```

### Changing

```bash
pk dep set sqlite3 --range "[>=3.46 <4]"
pk dep set sqlite3 --option shared=True
pk dep set sqlite3 --unset-option shared
pk dep set sqlite3 --trait transitive_headers=true
pk dep set sqlite3 --kind test
pk dep set sqlite3 --discover
pk dep set sqlite3 --notes "Storage backend"
```

`--range` takes just the version part and `--ref` a whole reference, which has
to keep the same name (renaming is `pk dep rm` + `pk dep add`). `--discover`
refreshes the CMake names from what Conan generates, e.g. after a recipe
changed them. Switching to `--kind tool` drops the `cmake` section, since
tools don't have one.

### Removing

```bash
pk dep rm sqlite3
```

`rm` refuses while any CMake file still uses the package (`DEPS_*`,
`pk_deps_find`, `pk_deps_link`, or one of its target names written by hand)
and lists each `file:line`. After it's removed `conan.lock` is pruned, and
transitive packages only it needed go with it. `--force` removes it anyway,
but then the next configuration fails until those uses are gone.

Pruning reads the graph of *every* profile in `profiles/` (plus any
`--profile`), not just `native`: an entry stays if any of them uses it (gtk is
only on Linux, for example). If one of the graphs can't be read, nothing is
pruned and the profile is named.

### Versions

```bash
pk dep update sqlite3 # newest version in its range
pk dep update         # everything, as a fresh lock
pk dep lock           # add missing entries, keep every pin
pk dep lock --profile x86_64-mingw-w64 --profile aarch64-linux-gnu
pk dep lock --clean   # also drop entries no profile in profiles/ uses
```

Every change prints old and new versions with short recipe revisions; a
revision change on the same version still shows up:

```text
  catch2               3.7.1 (rev 283819d) -> 3.7.1 (rev 634074b)
```

Build and test after an update (`pk test`), then commit `conan.lock`.

### What can change a version

| Action | Versions |
| :-- | :-- |
| `pk build`, `pk test`, `package.py`, CI | never; the lock is enforced |
| `pk dep lock` | adds entries for packages not locked yet; existing pins stay |
| `pk dep add` | resolves the new package (newest in range); other pins stay |
| `pk dep set --option/--trait/--notes` | never; a relock only adds what an option newly pulls in |
| `pk dep set --kind` | never; the exact pinned ref moves to its new lock section |
| `pk dep set --range/--ref` | that package re-resolves to the newest in the new range |
| `pk dep update <name>` | that package re-resolves; others stay |
| `pk dep update` | everything re-resolves |

Heads up: if a lock ever holds two versions of the same package (after a
hand-merge, say), Conan uses the highest one the range allows. `pk dep check`
reports the unused one and `pk dep lock --clean` drops it.

### Reports

```bash
pk dep ls               # packages, locked versions, users
pk dep ls --all         # plus transitive packages from the lock
pk dep ls --json
pk dep why zlib         # who pulls it in and which targets rely on it
pk dep tree             # per target: packages and their Conan trees
pk dep tree mylib_app
pk dep tree --packages  # the Conan graph alone; --build adds tools
```

```text
NAME     KIND      RANGE         LOCKED  CMAKE    USED BY
-------  --------  ------------  ------  -------  ------------------------------
catch2   test      [>=3.7.1 <4]  3.7.1   Catch2   mylib_tests (private)
cmake    tool      [>=3.30 <5]   3.31.0  -        (build tool)
sqlite3  requires  [>=3.45 <4]   3.46.1  SQLite3  mylib (private), mylib_app (via)
```

```text
zlib
  locked: 1.3.1
  pulled in by Conan:
    conanfile.py (mylib/0.1.0) -> sqlite3/3.46.1 -> zlib/1.3.1
  targets (through sqlite3):
    mylib                        library private (links it directly)
    mylib_app                    application via mylib_app -> mylib
```

`USED BY` and the target sections come from the usage report of the most
recently configured build tree (`--tree DIR` picks a specific one). If
`deps.json` or a CMake file is newer than that report `pk dep` tells you, and
`pk configure` refreshes it.

The Conan graph is cached in `build/.pk-dep/`, keyed on the contents of
`conanfile.py`, `deps.json`, `conan.lock` and the profiles. Everything in
`build/.pk-dep/` is scratch and safe to delete.

### Checking

```bash
pk dep check          # exit 1 on any problem
pk dep check --strict # unused packages are problems too
pk dep check --profile ci-linux-x86_64
```

`check` doesn't build anything. It makes sure that:

1. `deps.json` is valid.
2. Every name used by `DEPS_*`, `pk_deps_find` or `pk_deps_link` in the CMake
   sources is declared, and its kind fits the target (no `test` package on a
   library or app, no `tool` package anywhere).
3. Every declared package is in `conan.lock`, and `conan graph info` loads the
   whole graph strictly from the lock for each profile. That's the same
   strictness as `conan install`. `conan lock create` isn't used for this
   because it would resolve past the lock.
4. Notes (not failures): a hand-written `find_package()` of a declared
   package, lock entries no profile uses, and packages nothing uses (those
   become problems with `--strict`).

CI runs `pk dep check` on the Linux x86_64 job.

## CMake

`deps.json` is loaded and validated by `pk_project_setup`. A broken manifest
stops configuration before any target exists, and editing it re-runs
configuration.

### On the creators

```cmake
pk_create_library(
  NAME mylib
  DEPS_PUBLIC    fmt        # in mylib's public headers
  DEPS_PRIVATE   sqlite3    # implementation only
  DEPS_INTERFACE range-v3)  # consumers only
pk_create_app(NAME mylib DEFAULT_DIRS LINK_PRIVATE mylib::mylib DEPS cli11)
pk_create_test(NAME mylib DEPS trompeloeil)
```

`DEPS_*` finds each package in the calling directory, links its
`cmake.targets`, and checks the kind against the target's role. `INTERFACE`
libraries get every entry as `INTERFACE`, same as `LINK_*`. `LINK_*` still
works for project targets and anything that isn't from Conan.

A `DEPS_PUBLIC` or `DEPS_INTERFACE` package on a library whose entry doesn't
have the `transitive_headers` trait gives a warning, because consumers of the
Conan package wouldn't see its headers. `pk dep set <name> --trait
transitive_headers=true` fixes it.

### Directly

```cmake
pk_deps_find(catch2)  # find_package() exactly how deps.json says
include(Catch)

pk_deps_link(TARGETS my_target ROLE APPLICATION PRIVATE sqlite3)
```

`pk_deps_find` acts like the caller ran `find_package()` itself: it hands back
`CMAKE_MODULE_PATH`, `CMAKE_PREFIX_PATH` and the package's `<Pkg>_*`
variables (Catch2's `include(Catch)` needs the module path). It fails if a
target listed in `cmake.targets` wasn't created, and names the ones that were.

`DEPS_*` on a creator only links. When a directory needs a package's CMake
modules or variables, call `pk_deps_find` there.

### Installed packages

`pk_install_package` writes `<package>Dependencies.cmake` next to the config
file, with one `find_dependency()` per declared package that reaches an
installed target's interface. That includes a static library's private
dependencies, since they show up as `$<LINK_ONLY:...>` and consumers have to
link them. Extra `DEPENDENCIES` given by hand get appended. Both config
templates include the file:

```cmake
include("${CMAKE_CURRENT_LIST_DIR}/@PK_PACKAGE_NAME@Dependencies.cmake")
```

A custom template that doesn't include it fails configuration as soon as
there's a dependency to pass on, instead of quietly producing a package
consumers can't use.

### The usage report

Every configuration writes `<build tree>/pk-deps-usage.json`:

```json
{
  "schema": 1,
  "project": "mylib",
  "build_type": "Debug",
  "targets": {
    "mylib":     {"role": "LIBRARY", "direct": {"sqlite3": "PRIVATE"},
                  "effective": {"sqlite3": "mylib"}, "unmanaged": []},
    "mylib_app": {"role": "APPLICATION", "direct": {},
                  "effective": {"sqlite3": "mylib_app -> mylib"}, "unmanaged": []}
  },
  "packages": {"sqlite3": {"ref": "sqlite3/[>=3.45 <4]", "kind": "requires",
                           "package": "SQLite3", "manager": "conan",
                           "found_version": "3.45.3", "folder": "..."}},
  "shipped_packages": ["sqlite3"],
  "shipped_sources": [],
  "shipped_folders": ["/home/me/mylib/include", "/home/me/mylib/src/mylib"]
}
```

- `direct`: packages a target links itself, with the visibility from its link
  lists (a static library's `$<LINK_ONLY:x>` counts as `PRIVATE`).
- `effective`: everything it relies on through other project targets, with
  the shortest chain. Every link list counts, since a package a dependency
  links privately is still needed at link or run time.
- `unmanaged`: imported `X::Y` targets that no `deps.json` entry lists, like
  `Threads::Threads` or something from a hand-written `find_package()`.

- `shipped_packages`: the packages behind the libraries and apps, not those only
  tests or tools use. `shipped_sources` are the other CMake projects behind them
  (`NAME|VERSION|FOLDER`), and `shipped_folders` where the project's own code is.
  [`pk sbom`](RELEASE.md#licenses-and-sbom) looks for licenses there.

Attribution goes by target name. Packages linked by hand through `LINK_*` get
reported too, as long as `deps.json` lists the target.

## Package managers

`deps.json`'s `"manager"` says where the packages come from. Without it, it's
Conan. A package's own `"manager"` overrides it for that package
([Mixing managers](#mixing-managers)).

| Manager | Where packages come from | Pin | Needs |
| :-- | :-- | :-- | :-- |
| `conan` | Conan installs them before CMake configures | `conan.lock` (a package it doesn't pin yet is locked by the next `pk build`) | Conan |
| `vcpkg` | vcpkg's toolchain installs them while CMake configures, from the `vcpkg.json` pk writes | deps.json's `"vcpkg": {"baseline": ...}`, else vcpkg's own checkout | vcpkg |
| `fetch` | CMake downloads each one's source while configuring (FetchContent) | the git tag, or the archive's `sha256` | git, for git sources |
| `cpm` | CPM.cmake downloads each one's source while configuring | the version or tag in its `"cpm"` entry, or the archive's `sha256` | git |
| `xrepo` | xmake's xrepo installs each one while CMake configures (xrepo.cmake) | the version in the ref | xmake |
| `system` | CMake finds what the system has (`find_package`) | whatever the system has | the packages, installed by the system's package manager |
| `conda` | pk makes a conda environment with them, `build/conda`, before CMake configures | the versions in the refs | micromamba, mamba or conda |
| `spack` | pk installs them with Spack into an environment, `build/spack`, before CMake configures | the versions in the refs | Spack |

```bash
pk new rocket --deps=vcpkg     # a new project on another manager
pk dep switch cpm              # move this one's default (-n shows what would change)
pk dep switch conan            # and back
pk dep switch                  # no manager: presets and vcpkg.json follow deps.json again
pk config set new.deps conda   # every new project
```

`pk dep switch` writes `"manager"`, fills in the entries QCDX knows (Catch2,
GoogleTest, doctest and Google Benchmark for fetch and cpm, GoogleTest's Spack
name), and gives the native presets the toolchain the managers need: Conan's, vcpkg's
(`$env{VCPKG_ROOT}/scripts/buildsystems/vcpkg.cmake`) or none. The next build
configures from scratch. `pk doctor` shows each manager and checks what it
needs; Conan is only a required tool when a package is on Conan.

Every manager reads the same `"cmake"` section: package, targets and
components are what `pk_deps_find()` and the `DEPS_*` arguments find and
link, so `CMakeLists.txt` doesn't change when the manager does. Versions come
from the refs in each manager's own words: `catch2/[>=3 <4]` is
`catch2>=3,<4` for conda, `catch2@3:3` for Spack and `catch2 >=3 <4` for
xrepo. When a range has no such words (`||`, or an upper bound Spack can't
say), the package's entry gives them ([PK413](#limits)).

The `pk dep` commands work on every manager. `add` and `set` take
`--manager M` and `--entry KEY=VALUE` (the package's entry for its manager,
`--entry` again for each key, `KEY=` clears one). A package that isn't on
Conan needs its CMake names given (`--cmake-package`, `--target`), since
discovery reads Conan's package. `lock` and `update` pin Conan's packages
only; `why` and `tree` read Conan's graph, so they answer for Conan's
packages.

```bash
pk dep add fmt/11.0.2 --manager cpm --entry source=gh:fmtlib/fmt@11.0.2 \
    --cmake-package fmt --target fmt::fmt
pk dep set zlib --manager conda          # one package somewhere else
pk dep set zlib --manager default        # back on deps.json's default
```

### vcpkg

pk writes `vcpkg.json` (manifest mode) from `deps.json`'s packages on vcpkg,
before every configure that needs it: commit it, but change `deps.json`, not
it. When there is an edit of yours in it (`vcpkg add port zlib`, a port taken
out, a new key), pk doesn't write over it. It stops with PK413, names what
only the file has, and gives both ways on: `pk dep add` puts the port into
`deps.json`, `pk dep switch` writes the file again without it.

A package's port is its name, unless its entry says otherwise:

```json
"vcpkg": { "port": "sqlite3", "features": ["fts5"], "default_features": false, "platform": "!windows" }
```

Test packages go in the manifest's `tests` feature, which pk asks for
(`-DVCPKG_MANIFEST_FEATURES=tests`) when the tests are on. vcpkg itself is found
from `PK_VCPKG_ROOT`, `VCPKG_ROOT`, the `vcpkg` program on PATH,
`VCPKG_INSTALLATION_ROOT` (GitHub's runners), then `~/vcpkg`, `C:/vcpkg`,
`C:/src/vcpkg` and the one Visual Studio carries. pk puts it in `VCPKG_ROOT` for
the presets. To get one:

```bash
git clone https://github.com/microsoft/vcpkg.git ~/vcpkg
~/vcpkg/bootstrap-vcpkg.sh          # bootstrap-vcpkg.bat on Windows
```

Versions: vcpkg knows minimums, picked from a registry commit, the baseline:
`"vcpkg": {"baseline": "<40-hex commit>"}` in `deps.json`. `vcpkg.json` gets it
as `builtin-baseline`, and each exact version or lower bound of a ref as
`"version>="` (a package's `"vcpkg": {"version": ...}` gives its own). The first
package on vcpkg (`pk dep switch vcpkg`, `pk dep add` or `set --manager vcpkg`,
or `pk dep switch` after a hand edit) gets one written. It's the commit of your
vcpkg clone, or else the registry's newest (`git ls-remote`).
`PK_VCPKG_BASELINE` gives one of your own, or `none` for none. Like
`conan.lock`, it only moves when you change it. Without one, a vcpkg clone uses
its own ports as they are; Visual Studio's vcpkg (and the one-line installer's)
has no ports of its own, so pk stops with PK413 and the fix instead of letting
vcpkg fail. A `vcpkg-configuration.json` next to `vcpkg.json` (registries,
overlays) is yours: pk doesn't touch it.

Under MSYS2 (MinGW's gcc or clang), pk asks for the `x64-mingw-dynamic`
triplet (`arm64-mingw-dynamic` on CLANGARM64), since vcpkg's Windows default
is MSVC's; `VCPKG_DEFAULT_TRIPLET` or `-DVCPKG_TARGET_TRIPLET=...` choose
another. A changed triplet configures from scratch. The packages are
installed into each build tree (`vcpkg_installed/`), from vcpkg's binary
cache after the first time.

### fetch

Each package (but `kind: tool`, which only Conan uses) needs a `"fetch"`
entry, one of:

```json
"fetch": { "git": "https://github.com/catchorg/Catch2.git", "tag": "v3.8.1", "module_path": "extras" }
"fetch": { "url": "https://example.com/zlib-1.3.1.tar.gz", "sha256": "9a93b2b7..." }
```

- `tag` is a tag or a commit: the pin. A branch name would follow the
  branch, so don't.
- `sha256` pins an archive: a different file at the url stops the configure
  (PK507) instead of building something else.
- `url` can also be a local path (`C:/archives/zlib-1.3.1.tar.gz`); prefer the
  plain path over `file://`, which CMake reads wrongly on Windows (`/C:/...`,
  `%20` left in).
- `module_path` (optional) is added to `CMAKE_MODULE_PATH`, for a package's
  own CMake modules (Catch2's `include(Catch)`).

`-D FETCHCONTENT_SOURCE_DIR_<PACKAGE>=FOLDER` takes a folder of yours instead of a
download (`CPM_<package>_SOURCE` for `cpm`).

A library that links a fetched package can be installed when that package exports
its targets: pk turns `<PACKAGE>_INSTALL` on for it, the option most have for that.
Only your own project's files are installed, so whoever uses your library needs the
package too.

The package is added to the build with `SYSTEM` (its headers don't get the
project's warnings), `EXCLUDE_FROM_ALL` (only what the project links is
built) and `OVERRIDE_FIND_PACKAGE` (the `find_package()` after it finds the
fetched targets). Its source is downloaded once per pin, into the fetch cache
(`~/.pk/fetch/<name>_<tag>`, or `$PK_HOME/fetch`), and every tree and project
after that uses it from there: only the first build downloads. With
`ccache` installed, the package's compiled files are reused too, since every
tree compiles the same source path. `PK_FETCH_CACHE` (environment or `-D`)
moves the cache; `PK_FETCH_CACHE=OFF` keeps each tree's own copy in
`build/<preset>/_deps/`. A tag that moves, like a branch, is never fetched
again once cached: pin tags or commits. The package must build with CMake and define the
targets the `"cmake"` section names (most do, under the same `pkg::name`
aliases).

### cpm

[CPM.cmake](https://github.com/cpm-cmake/CPM.cmake) adds each package with
`CPMAddPackage()`, named after its CMake package, so the `find_package()`
after it finds what CPM added. Each package needs a `"cpm"` entry:

```json
"cpm": { "source": "gh:catchorg/Catch2@3.8.1", "module_path": "extras" }
"cpm": { "git": "https://example.com/hello.git", "tag": "v1.2", "options": ["HELLO_TESTS OFF"] }
"cpm": { "url": "https://example.com/zlib-1.3.1.tar.gz", "sha256": "9a93b2b7..." }
```

- `source` is CPM's own shorthand (`gh:`, `gl:`, `bb:`), with `@VERSION` (the
  tag is `vVERSION`) or `#TAG`: one of them pins it.
- `options` are CPM's `OPTIONS` (`"NAME VALUE"`), `version` its `VERSION`,
  `source_subdir` its `SOURCE_SUBDIR`; `module_path` is as for fetch.

CPM.cmake itself (tag `v0.43.2`) is fetched with git once, into the fetch
cache, and so are the packages' sources (`CPM_SOURCE_CACHE`, unless you set
it). `PK_CPM_FILE` (environment or `-D`) uses another `CPM.cmake`; a project
that already included one keeps it.

### xrepo

[xrepo.cmake](https://github.com/xmake-io/xrepo-cmake) runs xmake's xrepo for
each package: `xrepo_package("<name> <version>" DEPS MODE debug|release)`
installs it (and what it needs) and puts it on `CMAKE_PREFIX_PATH`, then
`find_package()` finds it. The version is the ref's (`fmt/11.0.2` is
`fmt 11.0.2`, `catch2/[>=3 <4]` is `catch2 >=3 <4`); the package's entry can
give xrepo's own name, version and configs:

```json
"xrepo": { "package": "libsdl2", "version": "2.30.x", "configs": "shared=true" }
```

xmake has to be installed (https://xmake.io); xrepo.cmake (a pinned commit)
is fetched with git once, into the fetch cache, and is never left to
download xmake by itself (`XREPO_BOOTSTRAP_XMAKE` stays `OFF` unless you turn
it on). `PK_XREPO_CMAKE_FILE` uses another `xrepo.cmake`. A package only
`find_package()` can use needs CMake config files; most of xrepo's that
build with CMake have them.

### system

Nothing is downloaded: `find_package()` searches the system, so each
package has to be installed there, with its development files (headers,
CMake config). When one is missing, the error says to install it, or to
switch to `fetch`. Build without the tests when Catch2 isn't installed:
`pk build --no-tests`.

### conda

pk makes a conda environment in `build/conda` with every package on conda,
before CMake configures, and makes it again when they change (it's under
`build/`, so `pk full-clean` removes it; `--keep-deps` keeps it). CMake finds
the packages there (`PK_CONDA_PREFIX`, which pk passes; with CMake alone, the
active environment, `CONDA_PREFIX`). The tool is `PK_CONDA`, else
micromamba, mamba or conda, on PATH or where their installers put them.

```json
"conda": { "channels": ["conda-forge"] }
```

at the top of `deps.json` names the channels (that one when it's missing);
with mamba and conda, no other channel is used. A package's entry gives its
conda name and spec when they differ: `"conda": {"package": "libsqlite",
"spec": ">=3.45,<4"}`. To get micromamba:

```bash
"${SHELL}" <(curl -L micro.mamba.pm/install.sh)     # brew install micromamba on macOS
```

On Windows, conda-forge's packages are built with MSVC: their C++ libraries
don't link with MinGW's g++ (C libraries do), and `pk doctor` says so. pk
puts the environment's `Library/bin` on PATH for the tests and programs it
runs.

### spack

pk writes `build/spack/spack.yaml` with every package on spack (the ref's
version as a Spack spec: `fmt@11.0.2`, `catch2@3:3`), then runs `spack -D
build/spack concretize --force` and `spack -D build/spack install` when they
change; CMake finds them in the environment's view, `build/spack/view`
(`PK_SPACK_VIEW`). Spack builds the packages from source the first time, so
that takes a while; the CMake, Ninja and GNU make pk uses go into `spack.yaml`
as externals (`packages:`), so Spack takes them as they are instead of
building its own first. A package's entry gives the whole spec, Spack's name
included: `"spack": {"spec": "googletest@1.17 +gmock"}`. Spack is `PK_SPACK`,
else `spack` on PATH, in `$SPACK_ROOT/bin` or `~/spack/bin`:

```bash
git clone --depth=2 https://github.com/spack/spack.git ~/spack
```

### Mixing managers

A package's own `"manager"` takes it from somewhere else than deps.json's
default:

```json
{
  "schema": 1,
  "packages": {
    "catch2": { "ref": "catch2/[>=3 <4]", "kind": "test", "manager": "fetch",
                "fetch": { "git": "https://github.com/catchorg/Catch2.git", "tag": "v3.8.1", "module_path": "extras" },
                "cmake": { "package": "Catch2", "version": "3", "targets": ["Catch2::Catch2WithMain"] } },
    "zlib": { "ref": "zlib/[>=1.3 <2]",
              "cmake": { "package": "ZLIB", "targets": ["ZLIB::ZLIB"] } }
  }
}
```

Conan installs zlib, CMake fetches Catch2. Any managers mix, but one: Conan
and vcpkg each need their own CMake toolchain, and a build has one, so a
project takes packages from one of them at most (PK412 says which packages
are on which). `pk dep ls` shows where each package comes from.

The template's `conanfile.py` installs the packages on Conan only (its
`_pk_deps()` reads each package's `"manager"`). An older one installs all of
them with Conan; `pk build` and `pk doctor` warn about it until `_pk_deps()`
is the template's:

```python
default = data.get("manager", "conan")
return {name: dep for name, dep in data.get("packages", {}).items()
        if dep.get("manager", default) == "conan"}
```

### Packages of a workspace

In a [workspace](PK.md#workspaces) a package that one of its projects makes comes
from that project's folder, when its version is one `deps.json` asks for. The name
in `deps.json` is the project's (in lower case), or its recipe's. Nothing in
`deps.json` or `conan.lock` says so: only what the build is given is different.

| Manager | How the build gets it |
| :-- | :-- |
| `conan` | the other project is built and installed into its `build/pk-workspace/`, and that is an editable package for this build. It is one in a Conan home of the build's own, `build/pk-workspace/<tree>/conan`, which has your settings, profiles and remotes and uses the packages of yours where they are. Your own Conan home stays as it is. |
| `system` | built and installed the same way, and found with `<package>_DIR` |
| `fetch` | `FETCHCONTENT_SOURCE_DIR_<PACKAGE>` is its folder: compiled along, as the release would be |
| `cpm` | `CPM_<package>_SOURCE` is its folder |
| `vcpkg`, `xrepo`, `conda`, `spack` | not at all: they only have released packages, and pk says that this one is taken |

What a neighbour needs itself comes along: its packages on Conan as its own
`conan.lock` pins them, and other projects of the workspace. For `conan` and `system`
it is built in the tree you work with there, with its options, unless that one is
instrumented, has another compiler or the other kind of library; then there is a
second tree, `build/<preset>-workspace`.

```bash
pk dep add core                 # core is in the workspace: its version, its CMake names
pk dep ls                       # LOCKED says 1.0.0 in ../core
pk dep add core --manager fetch # and its git remote, with the tag v<version>
```

A package on Conan that nobody released yet isn't in `conan.lock`; `pk dep check`
says so, and `pk dep lock` pins it once it is released.

### What still needs Conan

Cross builds take Conan's cross toolchain, and `pk verify`, `pk package` and
`pk release` build the project inside Conan. All of them work with no package on
Conan, or none at all. What can't go in them is a package vcpkg, conda, spack or
xrepo built for this machine: they stop with PK301 and say which ones those are.
The Conan files (`conanfile.py`, `conan.lock`, `profiles/`) stay in the project on
every manager, and switching back is one command.

### Which one to take

One manager per project is the easy way to stay out of trouble. Two managers
don't know about each other, so when both bring a zlib along, nothing makes it
the same zlib, and mixing managers is how that happens. Start with Conan (or
vcpkg, when that's what you use already) and take a single package from `fetch`
or `cpm` when the first one doesn't have it.

## Behind a proxy, offline, or with a mirror

pk passes your environment on as it is, so each tool reads the proxy settings
it always reads. When a server can't be reached, pk says which one (PK402).

| Who downloads | Proxy | A proxy with a certificate of its own | A mirror |
| :-- | :-- | :-- | :-- |
| Conan | `HTTPS_PROXY`, or `core.net.http:proxies` in Conan's `global.conf` | `core.net.http:cacert_path=FILE.pem` in `global.conf` | `conan remote add NAME URL`, and `conan remote disable conancenter` |
| `fetch` and `cpm`, git sources | `HTTPS_PROXY`, or `git config --global http.proxy URL` | `git config --global http.sslCAInfo FILE.pem` | `git config --global url."https://git.example.com/".insteadOf "https://github.com/"` |
| `fetch`, archives | `HTTPS_PROXY` | `SSL_CERT_FILE=FILE.pem` | the `"url"` in `deps.json` (its `sha256` stays the same) |
| CMake, a shared kit | `HTTPS_PROXY` | `SSL_CERT_FILE=FILE.pem` | `PK_KIT_URL` ([`KIT.md`](KIT.md#where-a-shared-kit-comes-from)) |
| `pk kit install` | `HTTPS_PROXY` | `SSL_CERT_FILE=FILE.pem` | `PK_KIT_INDEX` ([`KIT.md`](KIT.md#the-kits-on-this-machine)) |
| vcpkg, xrepo, conda, Spack | their own settings | their own settings | their own settings |

`global.conf` is in the folder `conan config home` prints.

With no network at all, a machine needs what another one downloaded before:

- **pk**: `pk.pyz` from a release is all of QCDX in one file.
- **Conan**: `conan cache save "*:*" --file=packages.tgz` on one machine,
  `conan cache restore packages.tgz` on the other, then
  `pk deps -- --no-remote`. A build doesn't ask Conan again until `deps.json`,
  the lock or a profile changes.
- **`fetch` and `cpm`**: copy `~/.pk/fetch`, or point `PK_FETCH_CACHE` at a
  shared folder. What is in there is never downloaded again.

## Moving an existing project over

`pk sync` brings over the kit parts (`cmake/projectkit/`, the scripts). Four
files the project owns need a one-time change:

1. **`deps.json`**: create it from the current conanfile's requirements. For
   each `self.requires(...)` / `test_requires` / `tool_requires`, run
   `pk dep add <ref> --kind ...` *after* step 2, or write the entries by hand
   and run `pk dep set <name> --discover` for each `requires`/`test` entry.
2. **`conanfile.py`**: replace the hand-written `requirements()` and
   `build_requirements()` with the manifest-reading block from the QCDX
   template (`_pk_deps`, `requirements`, `build_requirements`, and the loop at
   the end of `configure`), then add `exports = "deps.json"` and put
   `"deps.json"` in `exports_sources`.
3. **CMake**: replace `find_package(X)` + `LINK_PRIVATE X::X` pairs with
   `DEPS_PRIVATE <name>` on the creator, and `find_package(Catch2 3
   REQUIRED)` in `tests/` with `pk_deps_find(catch2)`.
4. **`cmake/<project>Config.cmake.in`** (if the project has its own): add the
   `include(... <project>Dependencies.cmake)` line before the targets file is
   included.

Then:

```bash
pk dep lock
pk dep check
pk test
git add deps.json conan.lock
```

## Environment

| Variable | Default | Meaning |
| :-- | :-- | :-- |
| `PK_REPO_ROOT` | the first directory at or above the current one with both `conanfile.py` and `CMakeLists.txt` | the repository root |
| `PK_CONAN` | `conan` | the Conan executable to run |
| `PK_VCPKG_ROOT` | `VCPKG_ROOT`, then where vcpkg is found | the vcpkg to use |
| `PK_VCPKG_BASELINE` | your clone's commit, else the registry's newest | the baseline written for the first package on vcpkg (`none`: none) |
| `PK_CONDA` | micromamba, mamba or conda | the conda tool to make `build/conda` with |
| `PK_SPACK` | `spack` | the Spack program |
| `PK_CPM_FILE`, `PK_XREPO_CMAKE_FILE` | the pinned ones, from the fetch cache | another CPM.cmake or xrepo.cmake |
| `PK_NATIVE_PROFILE` | `native` | the build machine's profile, and the default `--profile` |
| `PK_WORKSPACE` | on | `off`: no package from the projects next to this one ([workspaces](#packages-of-a-workspace)) |
| `NO_COLOR` | unset | any value turns colored output off (it's only on for a terminal anyway) |

## Limits

- `pk_create_tool` has no `DEPS`. Tools are built for the build machine, and
  in a cross build the host packages are a different architecture.
- Discovery uses the first `--profile`. CMake names almost never differ
  between platforms, but if one does, give the names explicitly.
- The source scan behind `rm` and `check` reads `DEPS_*`, `pk_deps_find` and
  `pk_deps_link` calls and target names. Names built from variables during
  configuration are invisible to it; the checks that run during configuration
  still catch those.
- `pkgconfig` `Requires` aren't derived from `deps.json`; pass
  `PKGCONFIG_REQUIRES` to `pk_install_package` by hand when you need them.
- Conan ranges become each manager's versions where they can (PK413 when not):
  vcpkg takes the lower bound only, Spack an upper bound only when it's a
  whole major version (`<4`), and none of them takes `||`.
- conda's, Spack's and xrepo's packages are found through `find_package()`,
  so they need CMake config files (or a find module CMake has).
