# Changelog

All notable changes to this project, directly impacting users, are recorded
here.

The format is [Keep a Changelog 1.1.0](https://keepachangelog.com/en/1.1.0/) and
the version numbers follow
[Semantic Versioning 2.0.0](https://semver.org/spec/v2.0.0.html).

What a major, minor or patch bump *means* for this project's ABI is in
[`docs/DISTRIBUTION.md`](docs/DISTRIBUTION.md); the release procedure is in
[`docs/RELEASING.md`](docs/RELEASING.md).

Add your entry under `## [Unreleased]` in the same pull request that changes
the behaviour. Your pull request will be rejected if you implement features
and/or fixes that directly impact users and is not logged in this document.

<!-- Example of section headings:

## [Unreleased]

### Added

### Changed

### Deprecated

### Removed

### Fixed

### Security -->

## [Unreleased]

## [0.8.0] - 2026-12-26

### Added

- **Cross targets of your choice.** `pk cross` shows what a project can be built for
  and what is missing here to do it, `pk cross add NAME` writes one more (32-bit
  ARM, x86 and Windows, RISC-V, POWER, s390x, LoongArch, more Android and musl
  ones, the iOS simulator), `pk cross add my-board --like=NAME` one of your own, and
  `pk cross remove NAME` takes one out, its CI jobs too. `pk new --cross=NAME,...` or
  `--cross=none` starts a project with the ones you want
  ([`PK.md`](cmake/projectkit/docs/PK.md#cross-targets)).
- **`pk test -x` and `pk run -x`** run what was cross-built: Linux programs for
  another processor in QEMU, Windows programs in Wine, WebAssembly in Node.js.
  `PK_EMULATOR` names another program. `pk verify` runs the tests of a cross
  target too, where it can.
- **Preset names of your own**: `pk presets names '[{target}-]{type}'` calls
  `native-debug` `debug`, and `'{os}-{arch}-{compiler}-{type}'` makes
  `linux-x86_64-gcc-debug` of it, with presets for each system and compiler. pk,
  the IDE files and the README follow; `pk new --presets=` starts with them
  ([`PK.md`](cmake/projectkit/docs/PK.md#preset-names)).
- **C++ modules.** A `.cppm` file (or `.ixx`, `.mpp`, ...) in a library's, an app's or
  a test's folder is built as one, and a package installs the public ones.
  `pk new --modules` starts a project with one, `pk add module NAME` and `pk add lib
  NAME --modules` add more. They need CMake 3.28, Ninja and GCC 14, Clang 16 or
  Visual Studio 2022 17.4, and PK508 says what is missing
  ([`CMAKE.md`](cmake/projectkit/docs/CMAKE.md#modules)).
- **`pk bench`.** A file `bench_NAME.cpp` in a library's tests is a program of its own
  that only `pk bench` builds, in Release and in a tree of its own, and runs. It is
  written with Google Benchmark, with Catch2's `BENCHMARK` when the tests use
  Catch2, or has a `main()` of its own, in C too, and is timed as a whole.
  `pk add bench NAME` starts one. `--save=FILE` keeps the results, `--compare=FILE`
  shows what changed since, and `--limit=PERCENT` fails (PK705) when something got
  slower by more ([`PK.md`](cmake/projectkit/docs/PK.md#benchmarks)).
- **`pk abi [TAG]`** builds the shared libraries of this checkout and of an older
  version and says for each: nothing changed, only additions, or incompatible,
  with the functions that are gone and the types that changed. Incompatible is an
  error (PK706) unless the version number says so. abidiff (libabigail) compares
  them where it is installed, otherwise the exported names are compared
  ([`PK.md`](cmake/projectkit/docs/PK.md#shared-libraries)).
- **Licenses and an SBOM.** `pk sbom` lists every library of others in what a project
  builds, with its version, its license and where it is from: as
  `THIRD_PARTY_LICENSES.txt`, with the whole text of each license, and as an SBOM
  (CycloneDX 1.6). `pk release` puts the first into every archive and installer and
  the second beside each archive; `PK_RELEASE_THIRD_PARTY="OFF"` in `release.conf`
  leaves them out. The Conan package gets a `licenses/` folder
  ([`RELEASE.md`](cmake/projectkit/docs/RELEASE.md)).
- **`pk workspace`**: projects side by side, worked on as one. `pk workspace init` in
  the folder above them writes `.pk/workspace.conf`, and `pk workspace build`,
  `test`, `format`, `status` or any other command of a project runs in each of
  them, what is needed first, with a table of the results at the end. A project
  takes what its neighbours make from their folders instead of a released package,
  with a plain `pk build` too and without a change to any file git has (Conan,
  fetch, cpm and the system's packages). `pk workspace sync` brings every kit to the
  installed pk's version, and `pk new` in a workspace joins it
  ([`PK.md`](cmake/projectkit/docs/PK.md#workspaces)).
- `pk status` shows the kit's version, and a newer one when there is one.
- `new.cross`, `new.presets` and `new.modules` in `pk config`.

### Changed

- A file with `bench` or `benchmark` in its name (`bench_parse.cpp`, `parse_bench.cpp`)
  and a `BENCHMARK` or a `main()` in it is no longer built into the unit tests.
- A release has one more file for each target, the SBOM.
- A C23 or C++26 project builds with Visual Studio instead of stopping with PK401:
  as C23 when CMake has a flag for it (CMake 4.2, Visual Studio 2022 17.9), and
  otherwise as the newest standard there is, which pk says.
- Without Conan, a build tree can hold several configurations (`cmake -G "Ninja
  Multi-Config"`, a Visual Studio or Xcode project): it no longer needs a
  `CMAKE_BUILD_TYPE`.
- The conf that keeps musl packages apart is `user.pk:libc`: the `user.<project>:libc`
  of before made every project build its own.

### Fixed

- `pk build` and `pk dep` work with Conan 2.4 to 2.8 again, which stopped at a setting
  that only 2.9 has.
- A library that links a package from fetch or cpm no longer stops the configure with
  "requires target ... that is not in any export set", when the package has a
  `<NAME>_INSTALL` option (fmt, spdlog, every project of pk).
- `-D FETCHCONTENT_SOURCE_DIR_<NAME>=FOLDER` was ignored once the package was in the
  fetch cache.
- `app_paths()` finds the right `root` in a build tree with several
  configurations (`bin/Debug/`), where it was one folder off until installed.
- The `x86_64-linux-gnu` profile looked for an ARM machine when it had to fall back
  to the system's own GCC.

## [0.7.0] - 2026-12-26

In short:

- A project is arranged and named the way you like it. Sources, headers, apps
  and tests go in any folder, together or apart, and `my-lib`, `Notepad++` and
  `2048` are names, with a C++ namespace of your own if you want one.
- It can be only an application, only a library or only headers, in C++ or C,
  and `pk add` puts the next library, app, test, class or file in it.
- `pk watch`, `pk debug`, `pk coverage`, `pk fuzz` and `pk bump`.
- GitLab CI and Azure Pipelines next to GitHub Actions, releases included.
- A shared library's Conan package can be linked, and a project without tests can
  be verified. Neither ever worked.

Moving a project over from 0.6.0: upgrade QCDX and run `pk sync` in it. Nothing
else has to change. What you can take over when you want it:

| Change | Gives you |
| :-- | :-- |
| `pk tree layout NAME`, or `pk tree move` | your code in other folders |
| `pk ci add gitlab` (or `azure`) | the files of another CI |
| the `corpus` lines of a new project's `.gitattributes` and `.pre-commit-config.yaml` | inputs of fuzz tests that nothing reformats |
| `set(CPACK_DEBIAN_PACKAGE_NAME my_app)` before `pk_enable_cpack()` | a `.deb` that keeps the name it had, when that has a `_` or capitals (see Changed) |

### Added

- **Layouts.** `pk new --layout=flat`, `single`, `merged`, `libs`, `tiny` or one of
  your own (`~/.pk/layouts/NAME.conf`) says where the code goes, and
  `--place=sources=lib/{name}/code` one part of it. `{name}` can be anywhere in
  the path, `src/.` is right in `src/`, `.` the project's own folder, and parts can
  share a folder: tests and `main.cpp` are told apart by their names, headers
  next to their sources are installed (not those in `private/`). `pk tree layout`,
  `pk tree move` and `pk tree apply` move a project that is there, its
  `#include`s, `CMakeLists.txt` files and settings with it, and back again
  (#21, [`TREE.md`](cmake/projectkit/docs/TREE.md#where-your-code-goes)).
- `deps.json`, `conan.lock` and `conanfile.py` can be in any folder too:
  `--place=deps=conan,lock=conan,recipe=conan` (#21).
- **Names.** A project, library or app can be called `my-lib`, `my.lib`,
  `Notepad++`, `2048` or `class`: up to 101 letters, digits and `_ - . +`. Each
  place gets the form it can take, `my_lib::` and `MY_LIB_EXPORT` in code, and a
  namespace C or C++ already has a word for ends with a `_` (`time_`). Fewer names
  are refused: `time`, `random`, `string` and many others work now
  ([`PK.md`](cmake/projectkit/docs/PK.md#names)).
- `pk new --namespace=acme::rocket` and `pk rename --namespace=...`: a C++ namespace
  that isn't the name. `pk_create_app` and `pk_add_app_paths` take `NAMESPACE`.
- **Kinds of project.** `pk new --kind=app` is an application in `src/` and nothing
  else, `library` has no application, `header-only` no sources. `--lang=c` writes
  the sample in C, and `--ext=hxx/cxx` picks what the files end with. A tree can
  leave out `headers` and `sources` as well (#21).
- **`pk add`** `lib`, `app`, `test`, `fuzz`, `class` or `file`: the files, in this
  project's folders, language and style, and the `pk_create_...()` call that builds
  them. A part that was left out comes back with the first thing that needs it.
- **`pk watch [COMMAND]`** builds, tests or runs again every time a file changes.
  `pk watch run` stops the program and starts the new one.
- **`pk debug`** runs an app in gdb or lldb, and `pk run --with='valgrind -q'` in
  whatever you name.
- **`pk coverage`** runs the tests and lists, file by file, the lines they never
  ran. `--min=80` fails below that (PK704), and `lcov.info` is for editors and
  Codecov. GCC and Clang.
- **Fuzz tests.** A file `fuzz_NAME.cpp` with libFuzzer's entry point in a library's
  tests is a program of its own. `pk fuzz` looks for inputs that break it, keeps
  each one in the source tree, and `pk test` runs those with every compiler from
  then on. `<PREFIX>_FUZZER=afl` builds them for AFL++
  ([`PK.md`](cmake/projectkit/docs/PK.md#fuzz-tests)).
- **`pk bump`** shows or raises the project's version: `major`, `minor`, `patch` or
  a number.
- **`pk dep search WORD`**, and `pk dep add NAME` without a version: the newest
  finished one, with a range up to its next major version.
- **GitLab CI and Azure Pipelines**: `pk new --ci=github,gitlab,azure` (or `none`),
  `pk ci add` and `pk ci remove`, `pk adopt --ci`. They build and test the same targets
  as the GitHub workflow, and on a tag they make a release: GitLab a real one you
  start with a click, Azure an artifact. `pk ci run TARGET` is what each job does, tools
  included, so any other CI needs three lines
  ([`CI.md`](cmake/projectkit/docs/CI.md), #27).
- `pk new` asks what kind of project it is, its language and its CI, and `pk config set`
  knows `new.kind`, `new.lang`, `new.ext`, `new.layout`, `new.place` and `new.ci`.
- `pk_create_library(... VERSION_HEADER)` writes `<name/version.hpp>` with the
  project's version, for a library that has nothing compiled to ask.
- Two or more QCDX projects can be part of one CMake build (`add_subdirectory`,
  FetchContent, CPM), on one shared kit or each with its own, also inside a project
  that has never heard of Conan.
- Cross builds in a project whose packages aren't Conan's, or that has none:
  `pk build -x aarch64-linux-gnu` takes Conan's toolchain there too. Packages from
  vcpkg, conda, Spack and xrepo are for this machine only, and pk says so (PK301).
- `pk kit install` without a version installs the kit of the project it is in.
- [`CMAKE.md`](cmake/projectkit/docs/CMAKE.md): every CMake function a project calls
  and each of its arguments. Until now most of them were only in the code.
- Error codes PK704 (too few lines tested), PK910 (`pk add`) and PK911 (`pk ci`).

### Changed

- A `.deb` is called what Debian allows: `my_app` is `my-app`, `Rocket` is `rocket`.
  apt takes a package with the new name for another one.
  `set(CPACK_DEBIAN_PACKAGE_NAME my_app)` before `pk_enable_cpack()` keeps the old
  name.
- `pk rename` is careful with a name that is a word too (`time`, `test`): it changes
  it in code and settings, says what it left alone, and stops where it can't tell
  (`--allow-ambiguous` goes on).
- In a project with several libraries, built both static and shared, the package's
  targets are `rocket::static` and `rocket::shared` for the project's own library and
  `rocket::engine_static`, `rocket::engine_shared` for every other one (they were all
  `rocket::static`, see Fixed). In a new project `find_package(rocket)` also gives
  `rocket::engine`, the one `BUILD_SHARED_LIBS` asks for, and without a library of the
  project's name `rocket::rocket` is all of them.
- `pk_create_tool` stops at an argument it doesn't know, like the other functions.
- `pk fix` after failed tests runs them again in the tree they failed in: `pk test
  release -- --rerun-failed`, not always in the Debug one.
- `pk format` formats `.ipp`, `.tpp`, `.txx`, `.inl`, `.h++` and `.c++` files as well.
- The setup macros leave no variables of their own in your `CMakeLists.txt`'s scope,
  only `PK_PREFIX`. A new project has no `CONAN_BUILD_DIR` and `<PREFIX>_BUILD_TYPE`
  in it: nothing read them. `pk_require_conan_build_dir(OUT_DIR ... OUT_BUILD_TYPE
  ...)` still gives them to you.
- `<PREFIX>_FUZZER` and `<PREFIX>_FUZZ_SECONDS` do something: see the fuzz tests above.

### Fixed

- The Conan package of a shared library couldn't be linked: its recipe called the
  library `NAME-shared`, and there is none. `pk package create -- -o shared=True`
  never got further than the consumer. `pk new` writes the right name, and `pk
  package` says which line of an older recipe to change.
- `pk verify` failed for a project without tests (`--omit=tests`), as did its CI.
- A package with two libraries built both static and shared (`--lib=both`) stopped
  every `find_package()`: "another target with the same name already exists".
- Two QCDX projects on one shared kit in the same build stopped the configure of the
  second one.
- An application in C didn't build with Clang and `--werror`: the kit's own
  `app_paths.c` had a warning.
- The `.pc` file of a header-only library linked `-lNAME`, which isn't there.
- `.h++`, `.ipp`, `.tpp`, `.txx` and `.inl` headers were never installed.
- `project( "name" ...)`, `PROJECT(name)` and other ways to write it: pk didn't find
  the project's name or version.
- The address sanitizer with Visual Studio's compiler: every configure with it stopped
  at a check. `pk sanitize --toolchain=msvc` takes it by itself, for that compiler has
  no other.
- `pk sanitize` with MSYS2's GCC said to install its Clang, which has no sanitizers
  either. It names the ones that do.
- `pk package` on a machine without a Conan default profile makes one, as `pk build`
  does.
- `pk tree apply` and back: the paths in `.pre-commit-config.yaml` and the rows of
  left-out parts in `AGENTS.md` came back wrong.
- `RELEASE.md`'s sections about targets, the notes template and the hook were empty.

## [0.6.0] - 2026-12-24

In short:

- pk runs in more places: CMake from 3.25 on, every common shell, MSVC and
  clang-cl without a Developer Prompt, Alpine, FreeBSD, and the hundreds of odd
  setups `dev/stress.py` tries.
- Packages can come from vcpkg, CPM, xrepo, conda and Spack too, also from
  several of them in one project.
- Cross builds for musl, WebAssembly, Android and iOS, and installers for
  releases.
- `pk ide`, `pk new --vcs=none`, folders of your own in a tree, and an error
  code with a fix for far more of what can go wrong.
- Projects build without pk: the presets build the right type with every
  generator, and CMake downloads a shared kit it doesn't find.

Moving a project over from 0.5.0: upgrade QCDX and run `pk sync` in it, which
updates the kit and the scripts. The rest is the project's own. Change it when
you want what it gives you (`pk new NAME ../new` makes a fresh project to copy
from):

| Change | Gives you |
| :-- | :-- |
| `cmake_minimum_required(VERSION 3.25...3.30)`, and minor 25 in `CMakePresets.json` | CMake 3.25 to 3.29 |
| a new project's `profiles/native` | MSVC, clang-cl, icx, FreeBSD, Alpine |
| the end of `_pk_deps()` in `conanfile.py` | packages from several managers (pk warns when it matters) |
| the new profiles, `cmake/toolchains/` files and presets | the new cross targets |
| no `LOCKED_STATIC` in `src/CMakeLists.txt` | `pk build --lib=shared` |
| `pk generator NAME` once more | plain CMake and `pk verify` with Visual Studio, Xcode or Ninja Multi-Config |

A script that expects exit code 8 from `pk test` when a test fails gets 1 now.

### Added

- CMake downloads a release's kit by itself, for a project on a shared kit that
  isn't on the machine: `cmake --preset native-debug` works where pk never was.
  `PK_KIT_URL` names a mirror and `PK_KIT_DOWNLOAD=OFF` turns it off.
- A new project's `README.md` has the commands that build it without pk, and the
  docs say which files pk writes and what happens to your edits in them
  (`PK.md`), and what to set behind a proxy, with a mirror or offline
  (`PK_DEP.md`).
- `pk shell-init` for zsh, fish, nushell and plain `sh` (dash, ksh, mksh,
  BusyBox), next to bash and PowerShell. Without a name it takes the shell it
  is started from, and `--install` saves the script in `~/.pk/shell` and adds
  the one line that loads it to the shell's own file. The `pk` it defines runs
  the installed pk when there is one and a project's `scripts/pk.py` when there
  isn't, so it is completion for both. It works outside a project too.
- CMake 3.25 is enough for a new project (it was 3.30), and an older `cmake` or
  `conan` in front of one that is new enough is passed over, so Ubuntu 22.04's
  own CMake can stay installed. With only an old one pk says so before it runs
  anything (PK502), and `pk fix` installs CMake, Ninja or Conan the way this
  Python allows it: pip, pipx or uv.
- `dev/stress.py` stress-tests pk on the machine it runs on: more than 500 cases
  of real projects in odd folders, with odd names, environments, homes, shells,
  Pythons, compilers and broken files, held to a few rules (no traceback, no
  hang, an error code and a fix for every failure). A `stress` workflow runs it
  on every runner and in seven distributions, once a week and by hand
  ([`docs/STRESS.md`](docs/STRESS.md)).
- Install hints for Gentoo, Void, NixOS, Solus, Termux, OpenBSD, NetBSD,
  DragonFly, MacPorts, winget, Scoop and Chocolatey, with each one's own package
  names, and none that don't exist (Debian has no `conan` package).
- Error codes for what used to be a traceback or a tool's own message: a deleted
  current folder (PK213), a folder CMake can't build in (PK214), a file the
  system refuses (PK215), a `deps.json` that isn't JSON (PK414), a failed check
  of `pk stage` (PK702) and a bug in pk itself (PK999, with a log to attach).
- And for a machine that is in the way: a compiler that got no more memory
  (PK607, `pk fix` builds with half the jobs), a full disk or a drive nothing may
  run from (PK215), a program that still runs, which Windows doesn't replace
  (PK608), and one Smart App Control or a virus scanner blocks (PK216).
- `pk run` says when the program crashed, as a shell would (`segmentation fault`,
  or on Windows which DLL is missing: PK703), how to find the line, and ends with
  the same exit code as the shell: it said nothing before.

- `pk ide add vscode|vs` (and `pk new --ide=vscode,vs`) writes the files an IDE
  needs to build the project with pk and debug each application: VS Code's
  settings, tasks, launch configurations and recommended extensions, and Visual
  Studio's `launch.vs.json`, let past `.gitignore`. `pk ide` says how CLion and
  Xcode open the project (they need no files), `pk ide update` follows new
  apps and `pk tree apply` runs it; only pk's own entries are touched (#26).
- Version control is a choice: `pk new --vcs=none` (and `pk config set new.vcs
  none`) makes no repository, and `pk sync` works without git: a 3-way merge
  file by file against `.pk/sync-base.zip`, the kit as it came, from the QCDX
  running pk or `--from` a QCDX folder or release archive, with git's conflict
  markers. `pk format` finds the files itself and `pk doctor` and `pk verify`
  don't ask for git outside a repository; rename, tree apply and release
  already worked without it (#20).
- A tree can name parts of the project's own (`notes = docs/notes` in a `.conf`
  tree, or a `<notes>` folder line in a drawing): `pk tree apply` moves them with
  the tree and CMake's `pk_tree_dir()` returns them. A name close to one of pk's
  parts is reported as a typo of it (part of #21).
- Five more package managers: `vcpkg` (pk writes `vcpkg.json` from
  `deps.json`, test packages in its `tests` feature, the presets get vcpkg's
  toolchain from `VCPKG_ROOT`, MinGW builds get the `x64-mingw-dynamic`
  triplet, and the first package on vcpkg gets a registry baseline written
  into `deps.json`, which Visual Studio's vcpkg needs), `cpm` (CPM.cmake, from each package's `"cpm"` entry), `xrepo`
  (xmake's xrepo through xrepo.cmake), `conda` (pk makes `build/conda` with
  micromamba, mamba or conda) and `spack` (pk installs into a Spack
  environment, `build/spack`). `pk new --deps=`, `pk adopt --deps=`,
  `pk dep switch` and `new.deps` take every one; `pk doctor` checks what each
  needs. Details: `PK_DEP.md`, "Package managers".
- One project can take packages from several managers: a package's own
  `"manager"` in `deps.json` overrides the default (Conan and vcpkg, which
  each need their own toolchain, don't go together: PK412).
  `pk dep add --manager M` and `pk dep set NAME --manager M` move a package,
  `--entry KEY=VALUE` writes its entry for its manager, and `pk dep ls` shows
  where each package comes from.
- `pk dep switch` without a manager gives the presets the toolchain
  `deps.json` needs and writes `vcpkg.json`, after a hand edit. An edit in
  `vcpkg.json` itself (`vcpkg add port zlib`) is never written over: pk stops,
  names what only that file has, and says how to keep it (PK413).
- A CI job builds a project with fmt from each of vcpkg, cpm, conda, xrepo and
  Spack (`tests/test_managers_real.py`, `QCDX_REAL_MANAGERS`).
- MSVC, clang-cl and Intel's icx: `--toolchain=msvc` (or `cl`), `clang-cl`,
  `icx`. On Windows pk loads Visual Studio's environment itself (vswhere and
  `vcvarsall.bat`, kept in `build/pk-msvc-env.json`; `PK_VS_PATH`), also from
  an MSYS2 shell, and the template's native profile gives Conan their
  settings (MSVC's runtime, clang-cl's toolset, icx's `intel-cc`).
- The Visual Studio (17 2022, and 18 2026 with CMake 4.2+: `-G vs2026`),
  NMake and Xcode generators are built and tested in CI (a `toolchains` job):
  Visual Studio with MSVC or with clang-cl (the `ClangCL` toolset, set by pk),
  NMake with MSVC, Xcode with its clang. A `--toolchain` a generator can't use
  stops with PK300.

- Cross targets for musl (`x86_64-linux-musl`, `aarch64-linux-musl`: musl-cross-make's
  gcc, or Alpine's own), WebAssembly (`wasm32-emscripten`, Emscripten's emcc), Android
  (`aarch64-linux-android`, the NDK) and iOS (`arm64-apple-ios`, Xcode's iphoneos SDK), in
  the template and in `targets.py` for verify and release; `pk-setup` installs the
  Emscripten SDK and finds the runner's NDK for them.
- FreeBSD and Alpine (musl) as build machines: `pk doctor`'s install hints use
  `pkg`, `apk`, `dnf`, `pacman` or `zypper` as the system has them, and the native
  profile keeps ConanCenter's glibc binaries out on a musl system (`user.qcdx:libc`
  in the package ID).
- Installers: `PK_RELEASE_INSTALLERS` makes `release.py pack` add CPack's DEB, RPM,
  WiX (MSI), NSIS, DMG or productbuild installers for the targets of their OS, and
  `pk_enable_cpack()` gives them their maintainer, target architecture, a stable WiX
  upgrade GUID, the license and the DMG's name. `release.py manifests` writes a Homebrew
  formula and winget manifests for a release's archives.

### Changed

- A build tree keeps the options given to it when it has to be made again: by
  `pk rebuild`, another compiler or generator, or because the project moved.
  `--reset` forgets them, as before.
- `pk new` refuses more names that can't work: those of the C library (`time`,
  `random`, `index`) and of its libraries (`dl`, `pthread`, `util`: Alpine never
  loads another `libdl.so`), `main`, CMake's own words (`off`, `debug`,
  `general`), the kit's targets (`options`, `warnings`), `windows.h`'s macros
  (`small`, `near`) and folders `.gitignore` leaves out (`build`, `release`).
  `pk adopt` calls a project with such a name (`project(time)`) `time_project`;
  `--name=NAME` picks another.
- `pk new --force` keeps a file of yours that is in the project's way as
  `NAME.old`; it was replaced without a word. The questions of `pk new` check
  the folder with the name, not after the last one.
- A new project's `README.md` says what the project has: its test framework,
  package manager and parts (`--tests`, `--deps`, `--omit`), and with
  `--kit=shared` its links lead to the docs on GitHub. After `pk eject` nothing
  in it is about pk any more.
- A new project's library isn't locked to static any more. `pk build --lib=shared`
  or `--lib=both` decides, and `-DBUILD_SHARED_LIBS=ON` with plain CMake. An older
  project has a `LOCKED_STATIC` in `src/CMakeLists.txt` to delete for that.
- A Windows whose only compiler is an installed Visual Studio builds with it
  without `--toolchain=msvc`.
- The first build makes Conan's default profile when there is none. A missing
  Conan is PK300 with the command that installs it, not a failed install.
- `pk verify`, `pk package` and `pk release` work in a project without a package
  on Conan.
- `pk std` and `pk doctor` read an adopted project's own
  `set(CMAKE_CXX_STANDARD ...)`, and `pk std 20` changes that line: they showed
  and changed settings such a project doesn't use. `pk run` there runs the only
  program without its name.
- `pk config set` refuses a tree, kit, part, generator or IDE there is none of;
  `pk new` stopped on it later and blamed a flag nobody typed.
- `pk_create_test()` without a `FRAMEWORK` takes the one of the project's first
  test. It took Catch2, which a GoogleTest project doesn't have.
- `pk list` and `pk verify` call a cross target ready when all of its toolchain is
  here: the C++ compiler too, Android's NDK, iOS's SDK.
- `pk verify` says that it removes `build/` and `stage/` first.
- `pk rename` refuses to rename away from a word only when the project's own
  files can have it with another meaning. `server` or `engine` aren't such
  words any more, `client` and `author` are. A project's own `scripts/pk.py`,
  without an installed pk, still refuses them.
- `pk stage` builds its consumer with the tree's own compiler, generator and
  sanitizers.
- `pk test` ends with exit code 1 when a test failed, like every other step; it
  passed on ctest's own 8.
- `--prefix`, `sync --from`, `--toolchain` and `pk new`'s folder and `--tree`
  take a path as the shell means it: `~/apps`, or relative to the folder pk is
  started in.
- A second pk in the same build tree waits for the first, so an IDE's build task
  and a test run in a terminal no longer write the same files.
- `--lib=shared` on a library that is `LOCKED_STATIC` says that it changes
  nothing.
- `pk tree NAME` draws that tree inside a project too, and `pk tree reset` finds
  the minimal tree again without git.
- `pk dep`, `pk tree`, `pk rename` and `pk ide` report every wrong argument and
  every problem like the rest of pk, with a code and a fix.

- Spack no longer builds CMake, Ninja and GNU make before a project's first
  package: pk puts the ones it uses into `build/spack/spack.yaml` as externals.
- Every `pk dep` command works on every manager, not only Conan: `lock` and
  `update` pin Conan's packages, `why` and `tree` read Conan's graph, and
  `check` also checks each manager's entries, `vcpkg.json` and the presets'
  toolchain.
- The template's `conanfile.py` installs the packages on Conan only; pk warns
  when a project's older one would install the other managers' packages too.
- Cross builds, `pk verify`, `pk package` and `pk release` work with packages
  on Conan, fetch, cpm or the system, and say which packages are in the way
  when one comes from vcpkg, conda, spack or xrepo (PK301).
- `pk full-clean --keep-deps` keeps `build/conda` and `build/spack` too, and
  `pk eject` removes the `vcpkg.json` pk wrote.
- clang-cl and icx on Windows get MSVC's warning, error and hardening options
  (by their frontend), not GCC's.
- A project on C23 or C++26 with MSVC (or C++26 with icx) stops with PK401 and
  the `pk std` that fits before Conan rejects it; `pk doctor` says so too.
- `FROM_ZERO_TO_PROJECT.md` starts where most people do, `pipx install
  "qcdx[tools]"` and `pk new`, with every other way to install pk and to start
  a project (the GitHub template, `pk adopt`, no pk at all) after it, and pk's
  commands instead of the scripts throughout. `REQUIREMENTS.md` and
  `BUILDING.md` list MSVC and clang-cl as the supported compilers they are now,
  and the install docs say to leave the `tools` extra out on MSYS2, whose
  Python PyPI has no CMake or Ninja for.

### Fixed

- With Ninja Multi-Config, Visual Studio or Xcode as the project's generator,
  `cmake --build --preset native-release` built Debug, `ctest --preset` failed
  and so did `pk verify`. `pk generator` writes the build type into the
  presets now; in an older project, run it once more.
- Without a network, or behind a proxy that isn't set, a package from fetch or
  cpm was blamed on `deps.json` (PK500). It is PK402 now, with the name of the
  server, and it says when a proxy's own certificate is what is in the way.
- `pk std` threw away what you had added to `profiles/standards`.
- On Windows `pk sync` could fail at its commit now and then: newer versions of
  git pack a repository in the background after a fetch or a commit, and the
  next command ran into it. pk's own no longer start that.
- `pk format --check` found fault with a new project whose name comes before
  `cstdio` in the alphabet (`api`) or is long, and with every file where
  clang-format can't read `.clang-format`: Ubuntu 22.04's and Debian 12's
  clang-format 14 is too old for it. pk takes a newer `clang-format-NN` that is
  there too, or says what to install.
- A project whose files are dated in the future (a zip made in another time zone,
  a clock that was ahead) never finished building: Ninja ran CMake 100 times and
  gave up. pk dates them now. A build tree of the future is made again: what was
  changed after it wasn't built.
- On Windows a project on a network drive or one of `subst` was built in what is
  behind the drive, where cmd can't work (`\\server\share`) or which is too long.
  It is built by its letter now, and a network folder without one says how to
  give it one (PK214).
- `pk full-clean` deleted the folder `PK_STAGE_DIR` names wherever it was:
  `/usr/local`, `src`, or the whole project with `PK_STAGE_DIR=.`. `pk clean` and
  `rebuild` did so when a preset builds in `${sourceDir}`, `pk verify` with a
  `PK_SCRATCH_DIR` that has sources in it, and `pk kit remove ..` took every saved
  kit. pk only deletes what it made now, and says what stays or stops (PK202). On
  Windows with Python 3.13 and newer `pk stage` counted `/stage` as a folder in
  the project.
- `pk clean`, `rebuild` and `full-clean` said "removed" and ended with 0 when a
  file couldn't be deleted. That is an error now, which says who has the file:
  a program that runs, or root after `sudo pk`, with the `chown` to undo it.
- `pk shell-init`'s PowerShell function: `pk run -- --help` printed pk's help,
  because PowerShell keeps a `--` to itself, `-DSIZE=1.5` lost what is behind the
  dot, input piped into `pk run` didn't arrive, and on Linux and macOS `pk` outside
  a project never ended. An alias named `pk` or zsh's `ksh_arrays` broke the
  other shells' function, and so did a `'` in the project's path in Git Bash and
  MSYS2.
- `pk std` had no effect on a build tree that was configured before, in a
  project without Conan: CMake's cache kept the first standard and the compiler
  went on getting it. It reaches every tree now, and so does a changed
  `LIBRARY_TYPE` in `pk_project_setup()`.
- A first configure that failed left what it failed on in CMake's cache, so it
  failed again after the cause was gone (a wrong `CMAKE_TOOLCHAIN_FILE`, a
  library installed since).
- A project that was moved or copied after a build failed, or built the
  original's sources, until `--reset`; so did one whose CMake, Ninja or compiler
  was gone after an upgrade, and a tree whose files a crash left half written,
  Ninja Multi-Config's too. pk makes the tree again and says why.
- Folders with `[`, `?` or `*` in their path (no sources were found), with a
  space (`pk stage`'s pkg-config check) or a `:` in it, and on Windows with a `%`
  or with letters its code page doesn't have (`pk stage`'s consumer didn't link).
- In MSYS2's shells a build failed when a library's path had an accent in it, such
  as Conan's packages in the home folder of a user with one: `ld.exe: cannot find
  C:/Users/...`. Those shells set a UTF-8 locale, which MinGW's linker can't read
  Windows' paths in.
- A library the linker can't find (`cannot find -lssl`, `LNK1104`) was reported
  with the linker's line alone (PK604). It is PK601 now, with what to do, and so
  is a function or `main()` defined twice, with both files; lld's and mold's
  undefined symbols, musl's messages and samurai's (Alpine's ninja) are read too.
- An option the compiler doesn't have ended in "build failed" (PK604), and so did
  a compiler, linker or tool that crashes. The first is PK600 with the option and
  where to look for it, the second PK609, which is new.
- A compile error in a header that isn't yours (`std::sort` on a list, a type
  `fmt` can't print) came with that header's line as the place to start. It is
  your own line now, the one that uses or includes it.
- clang-cl's compile errors came without a file and line (PK604). They are PK600
  like the other compilers', and a Clang too old for Visual Studio's library
  says so (PK401). A program without a `main()` is PK606 with its linker too.
- Linker errors named a file that isn't there when the project's folder has a
  space in its name: `projects/demo/apps/demo/main.cpp` in `my projects/demo`. It
  is `apps/demo/main.cpp` now with every linker, Apple's, gold and mold too, also
  where the linker only names the object, and without the `Debug/` of Ninja
  Multi-Config. What nothing defines comes with the file that uses it on macOS and
  with `link.exe` as well.
- An error in a very long source line, such as a picture as numbers, kept pk busy
  for minutes after the compiler had finished (150 KB in one line: three), because
  GCC prints all of that line. It takes no time now, and the terminal gets a line of
  more than 4096 characters cut. The log has all of it.
- With make, and with Visual Studio's and Xcode's own builds, an error was printed
  twice, the second time without its beginning.
- In such a folder a toolchain file that is missing was named up to the space, and
  a `find_package()` that found nothing without its line.
- With GCC 13 or 14 on an Intel Mac with macOS 26 a new project didn't build:
  `app_paths` included a header of Apple's that those can't compile. It doesn't
  need that one any more, and when your own code includes one pk names the line
  (PK600).
- A mistake in a `CMakeLists.txt` (a missing `)`, an unknown command, merge
  conflict markers) came with `pk configure --reset` as its fix. It names the file
  and the line to correct.
- `pk fix` could act on an older error: many commands didn't record theirs. Every
  one does now. A mistyped word is only corrected to one that is close (`pk build
  --release` offered `--reset`, and is `pk build release` now).
- Ctrl+Break on Windows ended pk before the CMake it had started. A build right
  after it met that one in the build tree and failed: `This should not have
  happened`. pk waits for it now, as it does with Ctrl-C, and says what CMake
  means when it is an IDE that configures the same tree at that moment.
- `pk test -R nosuch` ended with 0 without running a test (PK701 now), and
  `pk clean` of a tree that isn't there said "removed". A test that hangs is the
  one on the status line and the one Ctrl-C names.
- `pk stage` and `pk verify` failed where libraries go to `lib64/` (Fedora, RHEL,
  openSUSE) in a project without Conan, with a temporary folder nothing runs
  from, on Windows with a shared library (its DLL wasn't found) or with
  Strawberry Perl's `pkg-config` first on `PATH` (it takes a package's name, not
  a file, finds nothing in a folder with letters Windows' code page doesn't have,
  and doesn't run in Git Bash), and for a project called like one of CMake's own
  modules (`threads`).
  When the library no longer has what the sample program uses, they name that
  program: `scripts/helpers/verify/consumer.cpp`.
- `pk verify` and `pk package` only named a tool that isn't there (`missing
  conan`). They say how to get it on this machine now.
- `PK_BUILD_TYPES`, `PK_LIBRARY_TYPES`, `PK_REQUIRED_TOOLS`, `PK_KEEP` and the
  stage lists did nothing in `verify.conf` or the environment, though `VERIFY.md`
  explains them: every target went back to its defaults. They work now.
- A `y` piped into pk (`'y' | pk kit remove NAME`) counted as a no in Windows
  PowerShell 5.1 with a console on UTF-8, which puts a byte order mark first.
- With CMake 3.25 to 3.27 the fetch manager built all of a package, and
  `pk install` installed it with the project. CMake before 3.29 listed the
  preset's variables in every configure.
- `-O CXX_STANDARD=23` in a new tree of a C++17 project without Conan built C++17.
- `--werror` failed every build with a GCC older than 13 (Ubuntu 22.04, Debian 12,
  RHEL 9), every optimized one on Alpine and Gentoo, whose GCC defines
  `_FORTIFY_SOURCE` by itself, and an optimized one with `--coverage` on Fedora,
  Arch and openSUSE. The flags the kit adds were to blame.
- A package from fetch that comes from git failed to configure with CMake 3.25.0
  and 3.25.1 (Debian 12's).
- A tab in the project's path stopped the configure with the CMake of Arch and
  openSUSE.
- On Windows: a drive whose clock is ahead (a NAS) left edits unbuilt, `.EXE` in
  `PATHEXT` made CMake throw its cache away with every `--toolchain`, a tool Scoop
  had updated counted as the old one, what pip installs for the Microsoft Store's
  Python wasn't found, and Git Bash got MSYS2's `pacman` commands.
- GitHub's workflows failed in a project on a shared kit: `pk-setup` couldn't
  read the kit's version in `.pk/kit.conf` and took it for a saved kit. They failed
  too when one of the runner's extra package sources did (Microsoft's), which
  nothing there needs. `pk sync` brings the new one.
- `pk shell-init --install` reaches the shells it missed: login shells on macOS
  and Git Bash (`~/.bash_profile`), macOS' ksh, both PowerShells side by side, and
  a PowerShell 5.1 whose user has an accent in the name. Where pk is installed
  PowerShell runs it directly, without a function in between.
- A new project made by a QCDX that is read-only itself (Nix, a cluster's module)
  had read-only files. A dead `python3.12` of pyenv's in `PATH` stopped an old
  Python's `scripts/pk.py`.
- `pk new x | head` and the like ended with an error of Python's when nobody read
  the rest.
- Install hints that named packages which don't exist or need a repository first
  on RHEL (CRB, EPEL), the BSDs, NixOS and MSYS2.
- A compiler that can't build an empty program (Apple's after a macOS update, a
  flag in `LDFLAGS`, a gcc without the C library's files) was reported with
  CMake's whole output in one paragraph. PK501 now has the compiler's own words
  and what usually causes them; it also says when `CC` alone gives C and C++ two
  compilers that don't go together on Windows.
- Settings saved as UTF-16 (PowerShell 5.1's `>`), with a byte order mark
  (Notepad) or in the system's code page: `~/.pk/config`, tree drawings,
  `deps.json`, `.pk/*.conf` and the profiles are read, and saved as UTF-8 where
  CMake and Conan read them too.
- Empty, broken or half-written files of pk's own (its registry, caches, logs,
  `build/pk-*.json`) stopped commands with a traceback. The registry survives
  many pk's at once, and a broken one is kept as `projects.json.broken`.
- No home folder, or one that can't be written (`docker run --user`), stopped
  pk, Conan and ccache. A compiler cache that can't compile fails no build.
- `pk new` from a git hook committed into the hook's repository. A repository
  another user owns (a container's volume) counted as no version control at
  all; pk builds in it and says how to trust it.
- GCC's messages in another language weren't recognized, so an error in a German
  shell had no explanation.
- A compiler too old for the project's standard, or for the C++ library it finds
  (Clang 14 next to GCC 14), stopped with CMake's words or 700 lines of
  templates: PK401 says so and `pk fix` sets a standard that works. A missing
  runtime library for `--coverage` or `--sanitize` is named, with its package (or
  the part of Visual Studio that has it), and so are the Windows SDK that LLVM's
  clang needs on a Windows without Visual Studio, and the linker plugin of `--lto`.
- A damaged `.pk/tree.conf` in a minimal tree made pk say that there is no
  project, and a deleted kit ended in a traceback.
- Two pk's installing the same shared kit at once: one of them failed, or
  replaced the kit another project was just building with.
- Ctrl-D stops `pk new`'s questions (it answered each with its default), and a
  double quote in the description no longer throws all the answers away.
- pk works with stdin, stdout or stderr closed (cron, daemons).
- `scripts/pk.py` on Python 3.8 and older ended in a syntax error or traceback;
  it runs in a newer Python that is there too, or says what it needs.
- `pk new` that fails leaves no half-made project behind.
- `pk sync` in a project whose QCDX commit isn't in QCDX's history (a kit from an
  unpushed one) ran git three times for each commit and path to find the nearest
  one, which took minutes on Windows. It takes seconds.

- A build from PowerShell or cmd (outside MSYS2, no `--toolchain`) failed with
  `Invalid setting '23' is not a valid 'settings.compiler.cstd' value` where
  Visual Studio is installed: Conan's detection took Visual Studio's MSVC while
  CMake took the gcc on `PATH`. pk now names the gcc (or clang) on `PATH` for
  both, as it does for `--toolchain`; a Developer Prompt (`cl` on `PATH`), `CC`
  or MSYS2 still decide as before.
- `pk new`'s first commit failed when the user's commit hooks fixed files, as
  pre-commit's formatters do when git's template directory installs them in
  every new repository: pk commits again with the hooks' fixes. The template's
  code generator no longer puts the project's name in lines that a longer name
  pushes past clang-format's column limit. `pk -version` is `pk --version`.
- FreeBSD builds failed installing Conan's `cmake` tool, which has no FreeBSD
  build on ConanCenter: there `profiles/native` gives Conan the CMake pk uses as
  a `[platform_tool_requires]`, for the template's pin and recipes' own (Catch2's),
  and the template's `conanfile.py` leaves its pin out.
- `release.py pack` failed now and then for a DMG (`hdiutil: create failed -
  Resource busy`, when macOS scans the files). It gets three tries now.
- iOS builds failed to configure: an app's bundle (CMake makes every iOS program
  one) installs to `bin/` too.
- MSYS2 builds failed with `'settings.compiler.runtime' doesn't exist for 'gcc'`
  when Conan's default profile was Visual Studio's (`conan profile detect` finds
  it first on Windows). On Windows the native profile no longer includes the
  default profile, it sets the whole compiler itself.

## [0.5.0] - 2026-12-19

### Added

- Shared kits: a kit installed once per machine, in `~/.pk/kits` (`PK_KITS`
  moves it), and used by every project on it instead of a copy in each one.
  `pk new --kit=shared` (or `--kit=VERSION|NAME`, `new.kit` in `pk config`)
  makes such a project, `pk kit share` moves one over and `pk kit vendor`
  back. The project keeps only `.pk/kit.conf` (which kit) and `.pk/kit.cmake`
  (finds it for CMake); its launchers in `scripts/`, CMake, the recipe and
  `pk-setup` all find the kit there, and pk installs its own version's kit by
  itself the first time a project needs it. Details: `cmake/projectkit/docs/KIT.md`.
- `pk kit`: `list` (size, projects using each, `--check`), `install` (this
  QCDX's kit, a release's from PyPI checked against its sha256, or one from a
  checkout, wheel, sdist or archive), `remove`, `prune`, `check`, `path`,
  `export` and `import`; and in a project `status`, `share`, `use`, `vendor`,
  `diff`, `pull` (kit files into the project, to change them), `drop` and
  `save` (the project's kit with its changes, as a kit of your own that other
  projects use). Pulled files are laid over the shared kit for pk
  (`build/pk-kit/`) and CMake (each build tree's `pk-kit/`), composed again
  only when one changed. Commands that would lose changes ask (or take
  `--save=NAME`, `--keep`, `--discard`); `pk kit pull --changes` turns a saved
  kit back into pulled files on the stock kit, for CI.
- `pk adopt [DIR]`: an existing CMake project becomes a QCDX project. pk's
  files go next to the project's own (presets, `deps.json`, `scripts/`,
  profiles, toolchains, the kit, the format files it has none of), two lines
  after `project()` load the kit, and `.pk/adopted.json` records it all.
- `pk eject`: a QCDX project becomes a plain CMake project. The kit's CMake
  modules move to `cmake/modules/` (`--into=DIR`) as the project's own; pk's
  scripts, settings, `.pk/`, `pk-setup`, the workflows that run pk's scripts
  and `AGENTS.md` go, and `README.md` gets the commands that build without pk.
  On an adopted project it leaves the project byte for byte as it was before
  `pk adopt` (line endings included), and takes away what pk's commands made
  since (build trees, `stage/`, the presets Conan writes, clangd's cache).
  Only when the project's own CMake calls `pk_*` functions by then do the
  kit's CMake modules stay, in `cmake/modules/`, for those calls.
- Tools: `PK_<TOOL>` (`PK_CMAKE`, `PK_CTEST`, `PK_NINJA`, `PK_CONAN`, `PK_GIT`,
  `PK_CLANG_FORMAT`, ...) names the program pk runs; `ctest` and `cpack` come
  from the folder `cmake` came from; versioned names (`clang-format-19`) count;
  and tools installers leave off `PATH` are found where they put them (the
  Python running pk, `~/.local/bin`, Homebrew's keg-only `llvm`, MacPorts,
  `CMake.app`, `/snap/bin`, `/usr/lib/llvm-*/bin`, Program Files, Visual
  Studio's CMake and Ninja, Scoop, Chocolatey, WinGet). Their folders go on
  `PATH` for Conan and CMake too (`PK_TOOLS_PATH=0` leaves it alone). `pk
  doctor` says where each tool came from, and reports an override that names
  nothing (PK303).
- `pk doctor` has a kit section: vendored or shared, installed, unchanged.
- Error codes PK206 to PK212 (kits), PK303 (tool override), PK908 (`pk
  adopt`) and PK909 (`pk eject`), each with its fix and docs.
- Every error code has a usual fix (`DEFAULT_FIX` in `pklib/problems.py`): an
  error that comes with no fix line of its own prints that one, and `pk
  explain CODE` shows it.
- `pk-setup` installs a project's shared kit; `kit-only: 'true'` does only
  that (and Python), for jobs that run the kit's scripts but build nothing.
  The release workflow of new projects uses it in its plan and publish jobs.
- The kit carries QCDX's license (`cmake/projectkit/LICENSE`).

### Changed

- Inside a project, the global `pk` runs the project's `pk.py` in its own
  Python instead of starting a second one, and imports only what each command
  needs: `pk help` and `pk tree` take about half the time, `pk status` a third
  less.
  `PK_SUBPROCESS=1` runs the project's pk in a process of its own again.
- pk reads each build tree's `CMakeCache.txt` once per command, not once per
  value, and keeps CMake's answers about the presets in `build/pk-presets.json`
  until a presets file changes: a command no longer starts CMake to ask.
- A Ninja tree is built by running its ninja directly (what `cmake --build`
  runs anyway), without starting CMake first; `PK_CMAKE_BUILD=1` goes through
  `cmake --build` again. An up-to-date `pk build`, `pk run` or `pk clean -n`
  takes a third of the time it did.
- `pk doctor` asks every tool for its version at once, and each only once:
  it takes about half the time.
- `pk rename` leaves the files `pk sync` and `pk kit` own alone: the
  `scripts/*.py` launchers, `pk-setup` and `.pk/kit.*`.
- `pk run NAME` finds the executable anywhere in the build tree when it is not
  in `bin/` (a project with its own output folders, an adopted one).
- `pk-setup`'s `target` input is optional (`kit-only` needs none).
- Errors of the global `pk` link the error code's page first.

### Fixed

- `pk stage` and `pk verify` built their consumer project in
  `$TMPDIR/<project>-consumer`, shared by every project of that name: two of
  them staging at once (or one's `pk full-clean`) broke the other's. The folder
  now ends in a hash of the project's folder.
- The README of a new project said `pipx install <project>` (the rename
  changed QCDX's name in it too); it says `pipx install qcdx` again.

## [0.4.0] - 2026-12-17

### Added

- Fetch cache: the fetch manager downloads each package once per pin into
  `~/.pk/fetch/` and every tree and project reuses it (with ccache, its
  compiled files too). `PK_FETCH_CACHE` moves it, `PK_FETCH_CACHE=OFF` keeps
  each tree's own copy.
- QCDX's tests run in parallel (`python -m pytest -n auto`, pytest-xdist, in
  CI too); the ones that build projects are marked `slow`.
- `pk new` with no name, on a terminal, asks for the name and every choice
  (tree, package manager, test framework, generator, standards, license,
  description), numbered, with your `pk config` defaults as what Enter keeps.
  Without a terminal a missing name is still an error, so scripts and CI
  never wait for an answer.
- `AGENTS.md` in every new project: the rules, commands, error workflow and
  conventions an AI agent (or a new contributor) needs to work on it through
  `pk`. QCDX has its own for work on QCDX.
- Toolchains: `pk build --toolchain=NAME` (gcc, clang, gcc-14, a path, or
  auto) builds a tree with that compiler instead of the one `PATH`, `CC` or
  the MSYS2 environment would give, and the tree remembers it.
  `PK_TOOLCHAIN` in pk.conf is the project's default, `build.toolchain` in
  `pk config` yours. Conan follows it through the native profile (`PK_CC`,
  `PK_CXX`), and the dependencies reinstall when it changes. `pk status`
  shows each tree's compiler.
- Test frameworks: `pk_create_test(... FRAMEWORK catch2|gtest|doctest|boost|none)`
  and `pk new --tests=FRAMEWORK` (`new.tests` in `pk config`). pk_create_test
  finds the framework's package and includes its CMake module itself; each
  framework discovers its test cases its own way (Boost.Test and `none`, plain
  executables passing when `main()` returns 0, are one CTest test each). `pk
  new` writes the framework's deps.json entry and a sample test. Tested with
  every framework on the system and fetch managers.
- `pk new --deps=none`: no package at all (the system manager, no CMake pin,
  plain tests unless `--tests` says otherwise); builds, tests and stages with
  only CMake, Ninja, Python and a compiler.
- `pk build` locks a deps.json package `conan.lock` doesn't pin yet (`pk dep
  lock`) before installing, instead of failing on the lock.
- `pk_create_test(... PRIVATE_INCLUDES <dir-or-file>...)`: tests can include
  the library's private headers. Each path is a directory, or a file meaning
  its directory, relative to the calling `CMakeLists.txt` or the project
  root; one that doesn't exist stops the configure and says where it looked.
- Generators: `pk build -G NAME` (`--generator`) builds a tree with another
  CMake generator, remembered per tree; `pk generator NAME` changes the
  project's default (the base preset, and the generator Conan builds the
  dependencies with); `pk new --generator=NAME` and `new.generator` in
  `pk config`. Aliases: make, mingw, msys, nmake, multi, xcode, vs.
  Multi-config generators get one build type per tree
  (`CMAKE_CONFIGURATION_TYPES`, `--config`, `ctest -C`) and build into `bin/`
  and `lib/` like the others, so `run`, `test`, `install` and `stage` don't
  change. Tested: Ninja, Unix Makefiles, Ninja Multi-Config. `pk status`, the
  banner and `pk doctor` know a tree's generator; make's progress lines stay
  quiet like ninja's.
- Package managers: `deps.json`'s `"manager"` is `conan` (the default),
  `fetch` or `system`. `fetch` has CMake download each package's source while
  configuring (FetchContent), pinned by the git tag or the archive's sha256 in
  its new `"fetch"` entry; `system` finds what the system has. The same
  `"cmake"` section is found and linked either way, so `CMakeLists.txt` doesn't
  change. `pk new --deps=MANAGER`, `pk config set new.deps MANAGER`, and
  `pk dep switch MANAGER` to move a project (it fills in the `"fetch"` entries
  QCDX knows and adds or drops the native presets' Conan toolchain). Neither
  needs Conan installed. Cross builds, `verify`, `package`, `release` and the
  other `pk dep` commands still need Conan and say so (PK301). A fetched
  archive that doesn't match its sha256 stops the configure (PK507).
- `pk std`: shows the project's C and C++ standards and changes them
  (`pk std 20 17`, `pk std --c=11`, `-n` to see what would change). They now
  live in `profiles/standards`, a Conan profile every other profile includes,
  and `pk std` keeps `pk_project_setup()` in `CMakeLists.txt` the same. On a
  project made with 0.3.x or older, the first `pk std CXX C` creates
  `profiles/standards` and makes every profile include it.
- `pk new --cxx-std=N --c-std=N`: a project's standards from the start.
- `pk config` (`list`, `get`, `set`, `unset`, `path`): per-user defaults for
  `pk new` in `~/.pk/config` (`PK_HOME` moves it): tree, parts to leave out,
  author, license, url (`{name}` becomes the project's name), first version,
  git, and the standards. Flags given to `pk new` win. A wrong line is skipped
  with a warning, never stopping `pk new`. `pk new --git` undoes
  `new.git=off`.
- `pk_dev`: `pipx install -e . --suffix=_dev` in a QCDX clone installs it as
  `pk_dev` next to the released `pk`. Messages, fixes and help name the
  command that was run, and `pk --version` says when QCDX runs from a source
  checkout.
- `pk doctor` checks versions, not only that tools exist: Python 3.9+, CMake
  3.30+, Conan 2.4 or newer below 3, the compiler against the project's
  standards, and the MSYS2 environment (MINGW64 and MSYS aren't supported).
  Every problem prints the command that fixes it, and it says when
  `profiles/standards` and `pk_project_setup()` disagree.
- `docs/DISTRIBUTION.md`: what a major, minor and patch version mean, for
  QCDX and for a `pk new` project's ABI. `docs/RELEASING.md`: every step of a
  QCDX release.
- `pk full-clean --keep-deps`: deletes everything `full-clean` does except
  Conan's output (every folder in `build/` with Conan's toolchain, and the
  presets Conan wrote). The next build only configures and compiles, it
  doesn't reinstall the dependencies.
- Error codes: every error pk reports has one (`error[PK401]`) and the same
  shape: `why` (the cause pk read from Conan's, CMake's or the compiler's
  output), `fix` (what to do, or a change pk can make), `log` and `docs`
  (this kit's documents, CMake's and Conan's). Conan's `ERROR` lines, CMake's
  `CMake Error` block or the first failed compile come first, without the
  rest of the output. Typos in commands, flags and build types name what
  they most likely meant. An error the kit's CMake raises points at the line
  of your `CMakeLists.txt` that called it, and says which files the build
  noticed were removed. Errors are read by one module per tool
  (`scripts/pklib/readers/`: CMake, ninja, GCC/Clang/MSVC, ctest, Conan), so
  another tool is one more module, and a project can add its own in
  `scripts/helpers/pk/readers/`. Known package bugs are recognized too, like
  Conan Center's wxwidgets on MinGW looking for libraries under names the
  build didn't use (`pk fix` sets the option that fixes it).
- `pk fix`: applies the last error's fix after asking (runs the command, or
  edits the file, e.g. a profile's `compiler.cstd` the compiler doesn't
  take), then runs the command that failed again. `-n` shows the plan,
  `--yes` doesn't ask.
- `pk explain CODE`: what an error code means, its usual causes and where to
  read more. Without a code it explains the last error; `--list` lists every
  code. Works outside a project too.
- clang-tidy cache: set `PK_TIDY_CACHE_DIR` (or `<PREFIX>_SA_CACHE_DIR`) and
  `scripts/tidy_cache.py` skips a source that passed before with the same
  code, comments, `.clang-tidy` files and command, so only what a change
  touches is checked again. A source with a finding is always checked again.
  Meant for CI, with the folder kept between runs like ccache's.
- `PK_SKIP_STAGES` in `verify.conf`: stages left out for every target, e.g.
  `library_matrix` when every library is locked to one type.

### Changed

- The native profile no longer sets `compiler.cppstd` and `compiler.cstd`
  for everything. The project's standards are set for the project only
  (`&:`), and dependencies build with the default profile's standard (what
  `conan profile detect` picked, e.g. `gnu17`), as the cross profiles already
  did. Conan Center has prebuilt binaries for that, so fewer packages build
  from source; the first build after upgrading reinstalls the dependencies.
- GCC 13 (Ubuntu 24.04's default) builds the default C++23 / C23 project
  natively: Conan's profile plugin only checks plain `compiler.cstd`, which
  the profiles no longer set. `CC=gcc-14` isn't needed any more.
- The README starts from installing QCDX and `pk new`, not from the GitHub
  template, and its requirements match `REQUIREMENTS.md` (Python 3.9+, Conan
  2.4+, no MSVC yet).
- `pk build`, `configure`, `deps`, `test`, `install` and the other build
  commands are quiet: one line per step (with what the tool is doing right
  now on a terminal, then its time), plus warnings, failing tests and errors.
  The whole output of each step is kept in `build/pk-logs/`. `-v`/`--verbose`
  shows every command and all of its output with Conan, CMake, the build tool
  and ctest at their most detailed (it only added `cmake --build -v` before).
  `PK_VERBOSE=1` makes verbose the default; `-n` still prints the commands.
- verify's `install` stage only builds the tree again from scratch when
  `library_matrix` ran before it; otherwise it installs the tree already built.
- `pk-setup` no longer frees disk space at the start of every Linux job (about
  2 minutes): the runner has plenty for a build from the caches.

### Fixed

- `pk_project_setup(CXX_STANDARD .. C_STANDARD ..)` was silently overruled
  by the native profile's standards, which Conan's toolchain hands to CMake
  first. `pk std` now writes both, and `pk doctor` says when they differ.
- A native build with GCC 13 failed with `compiler.cstd=23 is not supported by
  gcc 13` (PK401) on a fresh project.
- `README.md` and `BUILDING.md` listed MSVC as supported; it isn't yet.
  `DISTRIBUTION.md` and `RELEASING.md`, which this changelog points to, were
  placeholders. Typos and wrong paths in the docs (`PLATFORMS.md` named
  `scripts/helpers/releases/release/release.conf`, `REQUIREMENTS.md`
  misspelled `compiler.cppstd`); `tests/test_docs.py` now catches the known
  ones.
- `pk list` inside a project crashed with `KeyError` when listing libraries
  because it looked up a non-existent `libraries` layout key instead of
  `headers`.
- Error reporting and `pk explain` crashed on Windows (`ValueError: path is
  on mount ..., start on mount ...`) when formatting paths or doc links across
  different drive letters, and could fail on non-UTF-8 console streams.
- `pk dep check` and `pk dep rm` scanned the kit's CMake files as the project's
  when the kit isn't at `cmake/projectkit` (a minimal or `.pk/` tree). Now they
  skip the kit wherever the tree puts it.
- Cross builds failed to configure on Windows ("include could not find
  requested file"). The cross profiles built the toolchain path with
  backslashes, and Conan read `\t` and `\x86` in it as a tab and another
  character. The path now uses forward slashes.
- `pk dep rm` and `pk dep lock --clean`: pruning `conan.lock` only looked at
  one profile (`native` by default). This caused every package not for the
  platform running the command to be dropped (gtk, glib, wayland, etc. for
  Linux, dropped when `pk dep rm` ran from a Windows machine). The lock then
  failed on those platforms. Pruning now checks every profile in `profiles/`,
  keeps an entry if any of them uses it, and drops nothing if one of their
  graphs can't be read. With more than one `--profile`, `pk dep lock --clean`
  also re-resolved the other profiles' packages to their newest versions; their
  pins stay now.
- The clang-tidy and cppcheck versions always showed as `unknown`: CMake's
  regex has no `{m,n}`, so the version never matched.


## [0.3.1] - 2026-11-09

### Changed

- `bootstrap.py` (`pk rename`): renaming a project to a word the kit uses (like
  `core`) is now a warning instead of a note, and nothing changes until the
  full word `yes` is typed (case-insensitive). The warning says that renaming
  away from that word later will be refused. `--yes` alone no longer goes
  ahead: scripts and CI need `--allow-ambiguous`, and without a terminal the
  rename stops and prints why. `--dry-run` shows the warning and what would
  change, without asking.

### Fixed

- `release.py stage`: runs `pk.py` from wherever the project's tree keeps the
  scripts (e.g., `.pk/scripts/pk.py`), not always `scripts/pk.py`. Projects
  with a moved tree couldn't build or test a single release target.
- `pk-setup` (Windows): Conan builds with the runner's MSYS2 bash (now with
  `base-devel`: make, diffutils, autotools, etc.) and the environment's own
  compiler (`tools.microsoft.bash:path`, `tools.build:compiler_executables`). Autotools recipes (libjpeg, xz_utils,
  etc.) were built by the MSYS2 Conan installs itself, whose gcc targets
  `msys-2.0.dll` (undefined reference to `__getreent` when linking). Windows
  Conan caches start over (`conan-w2-` keys) to drop the broken packages.

## [0.3.0] - 2026-11-03

### Added

- `pk_create_app` generates `<name>/app_paths.hpp` and `.cpp` for C++
  applications, or `<name>/app_paths.h` and `.c` for C-only ones:
  `<name>::app_paths()` (C++) or `<name>_app_paths()` (C) returns the
  executable's location, the app root (build tree or install prefix), shipped
  resources, the per-user config, data, cache and log folders, home, temp and
  the starting directory, all absolute and found at run time, plus the app's
  name and version (`<name>::app_name` and `<name>::app_version` in C++,
  `<NAME>_APP_NAME` and `<NAME>_APP_VERSION` in C). The C version returns
  `NULL` on failure with the reason why gotten from `<name>_app_paths_error()`,
  and links `Threads::Threads` outside Windows. `NO_APP_PATHS` opts out, so no
  `app_paths.*` are generated or linked; `pk_add_app_paths` (`LANGUAGE C|CXX`)
  adds it to any executable. `docs/GENERATED_FILES.md` explains it and how
  to generate custom headers and sources.
- `verify.py deps`: runs only the `conan install` commands the selected
  targets stages run, once per build type, and builds nothing of the project.
  `pk verify deps` does the same.
- `pk-setup`: `cache: manual` (restore only, the caller saves with the new
  outputs `conan-key` and `conan-hit`) and `compiler-cache: 'true'` (installs
  ccache, which the kit already uses when it finds one, and restores its
  cache).
- `pk_create_app` Windows options, all off by default: `GUI` builds a
  windowed app (`WIN32_EXECUTABLE`), with no console; `RC_FILE` adds a
  resource script (call `enable_language(RC)` first); and, for MinGW only,
  `OWN_MANIFEST` leaves out the toolchain's default manifest so the one in
  your resources is used, and `STATIC_RUNTIME` links the runtime statically
  (`-static`).

### Changed

- `verify.yml`: the dependencies are installed and the Conan cache saved
  before verifying, and only the packages are kept (`conan cache clean`). A
  run that fails or times out after that no longer loses the dependencies it
  built, and one interrupted while building them saves what it finished as a
  partial cache that the next run starts from. The verify itself is
  unchanged.
- `verify.yml`: builds go through ccache, and its cache is saved by every
  run, including failed ones.
- The `tools` extra (`pipx install "qcdx[tools]"`) now needs Conan 2.4 or
  newer, up from 2.0.

### Fixed

- `<PREFIX>_SA_OUTPUT=files` with clang-tidy won't fail configuration with "the
  launcher script is missing" anymore: `<PREFIX>_SA_LAUNCHER` is treated as
  the command it is (`<python>;<script>`), its last item is the script that
  must exist, and just a single `.sh` wrapper is run through `sh`.
- clang-tidy older than the version that added `--removed-arg` no longer
  fails every file with "cannot specify -o when generating multiple output
  files": the kit only passes `--removed-arg=-fno-keep-inline-dllexport` when
  `clang-tidy --help` lists it as available.
- clangd in new projects reads the `compile_commands.json` that pk links at
  the project root, instead of `build/native-release`, which only existed
  after a Release configuration. It also drops the GCC-only
  `-fno-keep-inline-dllexport` flag.
- `verify.yml` on Linux no longer fails with "No space left on device" while
  restoring the Conan cache: `pk-setup` frees runner disk first, and
  packages unused for a day are pruned before the cache is saved.
- C-only projects (`project(... LANGUAGES C)`) configure again:
  `pk_project_setup` failed with "requires a mainstream compiler" because it
  only looked at the C++ compiler, and the flag, linker and sanitizer checks
  needed C++ too. They now use C++ when it is enabled and C otherwise.

## [0.2.0] - 2026-10-14

### Added

- Project trees: where each part of a project lives (the kit, scripts,
  settings, profiles, headers, sources, apps, tests and the rest), kept in
  `.pk/tree.conf`. A project without one has the classic tree, the same as
  before. CMake, `pk`, the scripts, CI and `pk sync` all follow it. See
  [`TREE.md`](cmake/projectkit/docs/TREE.md).
- `pk new --tree=NAME|FILE`: `classic` (the default), `minimal` (the kit,
  scripts, settings and profiles in `.pk/`, with tools, clangd and pre-commit
  left out), a tree of your own in `~/.pk/trees/` or a drawing.
  `--omit=PART,...` leaves parts out of any tree.
- `pk tree` inside a project: shows the tree, and `check`, `draw`,
  `apply FILE|NAME` (moves the files and updates every file naming them, as
  one commit) and `reset` (back to the last tree that worked). Outside a
  project `pk tree` lists the trees `pk new` takes.
- `pk_tree_dir()`, `pk_tree_has()` and `pk_tree_base_dir()` in
  `Layout.cmake`. The creators' default folders come from the tree.
- `pk list` outside a project: every project the global `pk` knows, with its
  name, kit version, last use and path. `pk new` remembers a project, and so
  does every `pk` command run inside one. Moved or deleted projects show as
  missing; `pk list --prune` forgets them. The registry is
  `~/.pk/projects.json` (`PK_HOME` moves it).
- `pre-commit-config.yaml`: every commit is linted before being staged. The
  template gets its own pre-commit-config as well, which is optional and can be
  deleted by users in their new projects if wanted.
- `template-sync.yml`: after every successful release (or when run by hand),
  generates the project with `pk new qcdx` and pushes the difference to
  [QCDX-template](https://github.com/cooldood155/QCDX-template) as one commit,
  with the template repository's own README, plus LICENSE, CHANGELOG and docs.
  This requires the `TEMPLATE_REPO_TOKEN` secret.
- `PK_RELEASE_SYNC` release setting: repository files (e.g. `CHANGELOG.md`)
  kept in sync with the root of the releases repository under their own names,
  the same way `PK_RELEASE_README` keeps its `README.md` in sync.

### Changed

- `scripts/*.py`: the project root is the nearest folder with a
  `CMakePresets.json`, and the kit is found through `.pk/tree.conf`. The
  global `pk` and the `pk` function of `pk shell-init` find `pk.py` wherever
  the tree puts the scripts.
- Project names: `pk new` and `pk rename` both rely on the same rules
  (`pklib/names.py`). A name is 2 to 101 characters matching
  `[a-z][a-z0-9_]*`, without `__`, and cannot be a C++ keyword, `std`,
  `posix`, a target name CMake reserves (`test`, `install`, ...), a macro
  GCC/Clang predefine (`linux`, `unix`) or Windows device name (`con`, `nul`,
  ...). `pk new` will note if the kit uses the name as a word.
- `pk new`: a missing NAME and an option written with a space (`--tree
  minimal`) are now reported as such. An interrupted first commit is reported
  instead of just ending `pk new` silently (the files stay staged).

### Fixed

- `pk rename` replaced every occurrence of the old name (including substrings).
  Renaming a project named `test` (when pk didn't block it) would change
  the `tests/` directory and `skip_test` Conan profile setting. Now only whole
  parts of identifiers are renamed (`test_app`, `TEST_BUILD_TESTS`,
  `testConfig`). Setting a project's name to one the kit uses as a word of its
  own is stopped without changing anything (`--allow-ambiguous` renames it
  anyway).
- `pk sync` on Windows using MSYS2's git and native Python (UCRT64, MINGW64)
  would fail with "no commit in upstream touches". MSYS2 expands braces within
  arguments of an MSYS program (git) started from a native one (Python), and
  `^{commit}` reached git as `^commit`. Revisions are now written as `^0`,
  meaning the same thing.
- `pk new`: `--description` and `--version` were ignored when NAME was the
  template's own name (`qcdx`). Both are now always applied to `CMakeLists.txt`
  and the Conan recipe.
- `pk new`: file modes are copied from source. Inside `pk.pyz`, where modes
  cannot be read, files starting with `#!` are made executable.
- `pk_create_test`: on Windows with MinGW or MSYS2 Clang, `pk test` failed
  with `0xc0000139` (entry point not found) when the calling shell's `PATH`
  listed an older `libstdc++-6.dll` first, e.g. a MINGW64 shell after a GCC
  update. Test discovery and every test now run with the compiler's own
  folder first on `PATH` (Catch2 `DL_PATHS`).
- clang-tidy: a stray comma in `StaticAnalysis.cmake`, after
  `--extra-arg=-Wno-unused-command-line-argument`, reached clang-tidy as its
  own argument and caused a CMake dev warning on every configuration.
- README: release badge link.
- CHANGELOG: notable changes made, scoped to each release.

## [0.1.0] - 2026-10-10

The first release. QCDX is no longer only a GitHub template! It's a package
with a global `pk` command that creates projects and works inside them.

### Added

- **The `qcdx` package** on PyPI, for Python 3.9 and newer, with no
  dependencies. `pipx install qcdx` (or `uv tool install qcdx`, or pip)
  installs `pk` (and the same command as `qcdx`). The `tools` extra,
  `qcdx[tools]`, also installs Conan, CMake and Ninja.
- **`pk.pyz`**: all of QCDX inside of one file, only needing Python. It is
  attached to every GitHub release.
- **The global `pk`**:
  - `pk new NAME [DIR]` creates a project from `template/` plus the vendored
    kit, renames it, fills in the recipe's author, url and license, records
    the QCDX commit in `scripts/helpers/pk/upstream.conf` and makes the first
    commit.
  - `pk --version` prints the QCDX version, and inside a project the kit
    version too.
  - `pk cmake-dir` prints the QCDX CMake package directory.
  - When inside a project every command runs the project's own `scripts/pk.py`.
  The kit version the project vendors is the version dictating pk's
  functionality, never the installed QCDX version.
- **The CMake package**: `find_package(QCDX)` after `cmake --install`, through
  `pk cmake-dir` *or* with FetchContent from the sdist. `QCDXConfigVersion`
  only accepts 0.1.x for 0.1, as long as QCDX is before 1.0.
- **The Conan package** (`build-scripts`, for `tool_requires`).
- **The project `pk` CLI** (`scripts/pk.py`), in Python, running the same from
  PowerShell, cmd, MSYS2, macOS and Linux:
  - build and run: `configure`, `build`, `rebuild`, `run`, `test`
  - dependencies: `deps`, and `dep` (`ls`, `add`, `set`, `rm`, `update`,
    `lock`, `check`, `why`, `tree`) over `deps.json` and `conan.lock`
  - install and ship: `install`, `stage` (a checked install with a parseable
    report), `verify`, `package`, `release`
  - code quality: `analyze` (clang-tidy, cppcheck), `sanitize`, `memcheck`
    (Valgrind), `format` (clang-format)
  - cleanup: `clean`, `full-clean`
  - inspect: `status`, `list`, `doctor`
  - project and shell: `sync` (a 3-way merge of kit updates from QCDX),
    `rename`, `help`, `shell-init` (a `pk` function with tab completion for
    bash and PowerShell)
- **projectkit, the CMake kit**:
  - `pk_create_library`, `pk_create_app`, `pk_create_test` and
    `pk_create_tool`, with `DEPS_PUBLIC`, `DEPS_PRIVATE` and `DEPS_INTERFACE`
    for libraries and `DEPS` for apps and tests
  - **first-class C targets**: `export.h`, C flags, visibility and analysis
  - dependencies from `deps.json` (`pk_deps_find`, `pk_deps_link`), pinned in
    `conan.lock`
  - installed package configs call `find_dependency()` for what the link
    graph needs
- **Cross builds** with pinned toolchains and Conan profiles for
  `x86_64-linux-gnu`, `aarch64-linux-gnu`, `x86_64-mingw-w64` and
  `aarch64-mingw-llvm-w64`.
- **Project releases**: a `v*.*.*` tag builds, tests and archives every target
  in `scripts/helpers/release/release.conf` (also locally, `pk release`),
  checks the installed tree's portability (Windows DLL imports, Linux glibc
  and GLIBCXX versions, the macOS minimum version) and publishes a GitHub
  release with `SHA256SUMS`. Code signing and provenance attestations are
  optional.
- **QCDX's own CI**: `ci.yml` runs pytest (Python 3.9 and 3.13, on Linux,
  macOS and Windows), builds the sdist, wheel and `pk.pyz`, runs `pk.pyz` on
  Python 3.9, builds and tests a project made by `pk new` on Linux, macOS and
  Windows (UCRT64), and checks the CMake install, FetchContent and
  `conan create`.
- **QCDX's release**: `release.yml` requires the tag to match `VERSION`, runs
  `ci.yml`, then publishes the tested files to PyPI (trusted publishing) and
  GitHub Releases, with `SHA256SUMS` and provenance attestations.

[Unreleased]: https://github.com/cooldood155/QCDX/compare/v0.8.0...HEAD
[0.8.0]: https://github.com/cooldood155/QCDX/releases/tag/v0.8.0
[0.7.0]: https://github.com/cooldood155/QCDX/releases/tag/v0.7.0
[0.6.0]: https://github.com/cooldood155/QCDX/releases/tag/v0.6.0
[0.5.0]: https://github.com/cooldood155/QCDX/releases/tag/v0.5.0
[0.4.0]: https://github.com/cooldood155/QCDX/releases/tag/v0.4.0
[0.3.1]: https://github.com/cooldood155/QCDX/releases/tag/v0.3.1
[0.3.0]: https://github.com/cooldood155/QCDX/releases/tag/v0.3.0
[0.2.0]: https://github.com/cooldood155/QCDX/releases/tag/v0.2.0
[0.1.0]: https://github.com/cooldood155/QCDX/releases/tag/v0.1.0
