# qcdx

Template project built on ProjectKit

## Build

Needs CMake 3.25+, Ninja, Conan 2.4+, Python 3.9+ and a C/C++ compiler (GCC 13+,
Clang 18+, AppleClang 15+ or Visual Studio 2022+). `pk std` shows the C and C++
standards and changes them (`pk std 20 17`).

```bash
pk doctor          # check the tools
pk build           # install dependencies, configure and build (Debug)
pk run             # run the qcdx application
pk test            # build and run the tests
pk watch test      # the tests again after every change
pk build release   # optimized build
```

`pk` is the global command from `pipx install qcdx`; without it, every command
also works as `./scripts/pk.py ...` (`python scripts\pk.py ...` in PowerShell).
`pk ide add vscode` (or `vs`) writes the files VS Code (or Visual Studio)
needs to build with pk and debug the application.
`pk help` lists them all, `pk help COMMAND` every flag of one.

CMake builds it without pk as well, from the presets in `CMakePresets.json`:

```bash
conan profile detect --exist-ok
conan install . -pr:a profiles/native -s build_type=Debug --build=missing
cmake --preset native-debug
cmake --build --preset native-debug
ctest --preset native-debug
```

## Layout

| Path | Contents |
| :-- | :-- |
| `include/qcdx/` | public headers |
| `src/qcdx/` | library sources and private headers |
| `apps/qcdx/` | the application |
| `tests/qcdx/` | Catch2 tests |
| `tools/` | build-time tools |
| `deps.json`, `conan.lock` | third-party dependencies (`pk dep add ...`) |
| `profiles/` | Conan profiles: native, standards, cross targets, CI |
| `cmake/projectkit/`, `scripts/*.py` | the kit, updated with `pk sync` |

## Releases

Push a tag that matches `project(VERSION)` in `CMakeLists.txt` and CI builds,
tests and archives every target, then creates a draft GitHub release. Set
the `project(VERSION)` to 0.1.0 before pushing tag 0.1.0:

```bash
git tag -s v0.1.0 -m "qcdx 0.1.0"
git push origin v0.1.0
```

Settings: `scripts/helpers/release/release.conf`, details in
[`RELEASE.md`](cmake/projectkit/docs/RELEASE.md).

## Documentation

| Document | Covers |
| :-- | :-- |
| [`PK.md`](cmake/projectkit/docs/PK.md) | every `pk` command, flag and setting |
| [`CMAKE.md`](cmake/projectkit/docs/CMAKE.md) | the functions in the `CMakeLists.txt` files, and their arguments |
| [`PK_DEP.md`](cmake/projectkit/docs/PK_DEP.md) | `deps.json`, `conan.lock`, `pk dep` |
| [`TREE.md`](cmake/projectkit/docs/TREE.md) | where each part of the project lives, and how to move it |
| [`VERIFY.md`](cmake/projectkit/docs/VERIFY.md) | the verification pipeline |
| [`CI.md`](cmake/projectkit/docs/CI.md) | the CI's files: GitHub, GitLab, Azure |
| [`RELEASE.md`](cmake/projectkit/docs/RELEASE.md) | tagged releases |
| [`PACKAGE.md`](cmake/projectkit/docs/PACKAGE.md) | Conan packaging |
