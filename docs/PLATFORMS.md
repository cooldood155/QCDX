# Supported Platforms

*Every system the compiled code of a QCDX (`pk new`) project can be built for
and run on.*

Platforms are only listed if the project ships a target for it:

- record in `cmake/projectkit/scripts/pklib/targets.py`
- Conan profile(s) for cross targets (a new project's, or `pk cross add`'s).

Tools needed on the **development machine** are listed within the
[`REQUIREMENTS.md`](REQUIREMENTS.md) document.

## Overview

| OS            | Arch      | Natively built by                     | Built by cross-compiled with   | Released by default          |
| :--           | :--       | :--                                   | :--                            | :--                          |
| Linux (glibc) | `x86_64`  | `linux-x86_64`                        | `cross-x86_64-linux-gnu`       | yes                          |
| Linux (glibc) | `aarch64` | `linux-armv8`                         | `cross-aarch64-linux-gnu`      | yes                          |
| macOS         | `arm64`   | `macos-armv8`                         | -                              | yes                          |
| macOS         | `x86_64`  | `macos-x86_64`                        | -                              | no                           |
| Windows       | `x86_64`  | `windows-ucrt64`, `windows-clang64`   | `cross-x86_64-mingw-w64`       | yes (`windows-ucrt64`)       |
| Windows       | `arm64`   | `windows-clangarm64`                  | `cross-aarch64-mingw-llvm-w64` | yes (`windows-clangarm64`)   |
| Linux (glibc) | `armv7` (hard float), `x86` | a native build there (`pk build`) | `cross-arm-linux-gnueabihf`, `cross-i686-linux-gnu` (`pk cross add`) | no |
| Linux (glibc) | `riscv64`, `ppc64le`, `s390x`, `loongarch64` | a native build there | `cross-riscv64-linux-gnu`, `cross-powerpc64le-linux-gnu`, ... (`pk cross add`) | no |
| Windows       | `x86`     | -                                     | `cross-i686-mingw-w64` (`pk cross add`) | no                  |
| Linux (musl)  | `x86_64`  | `linux-x86_64` on Alpine              | `cross-x86_64-linux-musl`      | no                           |
| Linux (musl)  | `aarch64` | `linux-armv8` on Alpine               | `cross-aarch64-linux-musl`     | no                           |
| FreeBSD       | `x86_64`, `aarch64` | a native build on FreeBSD (`pk build`) | -                   | no                           |
| WebAssembly   | `wasm32`  | -                                     | `cross-wasm32-emscripten`      | no                           |
| Android       | `arm64-v8a` | -                                   | `cross-aarch64-linux-android`  | no                           |
| Android       | `x86_64`, `armeabi-v7a`, `x86` | -                | `cross-x86_64-linux-android`, ... (`pk cross add`) | no       |
| iOS           | `arm64`   | -                                     | `cross-arm64-apple-ios` (macOS) | no                          |
| iOS simulator | `arm64`   | -                                     | `cross-arm64-apple-ios-simulator` (macOS, `pk cross add`) | no |

"Released by default" corresponds to the variable `PK_RELEASE_TARGETS` in
`scripts/helpers/release/release.conf`

## Native Targets

Native targets build on the machine their binaries are meant to run on, and
run the tests on those binaries.

| Target | Build machine | Toolchain | ABI | C runtime | C++ runtime |
| :-- | :-- | :-- | :-- | :-- | :-- |
| `linux-x86_64` | Linux `x86_64` | GCC 13+ or Clang 18+ | Itanium | glibc | libstdc++ (GCC), libstdc++ or libc++ (Clang) |
| `linux-armv8` | Linux `aarch64` | GCC 13+ or Clang 18+ | Itanium | glibc | same as above |
| `macos-armv8` | macOS, Apple silicon | AppleClang | Itanium | libSystem | libc++ |
| `macos-x86_64` | macOS, Intel | AppleClang | Itanium | libSystem | libc++ |
| `windows-ucrt64` | Windows `x86_64`, MSYS2 UCRT64 | GCC 13+ | MinGW | UCRT | libstdc++ |
| `windows-clang64` | Windows `x86_64`, MSYS2 CLANG64 | Clang 18+ | MinGW | UCRT | libc++ |
| `windows-clangarm64` | Windows on Arm, MSYS2 CLANGARM64 | Clang 18+ | MinGW | UCRT | libc++ |

## The newer targets

- **musl** (`cross-x86_64-linux-musl`, `cross-aarch64-linux-musl`): GCC for
  musl (`x86_64-linux-musl-gcc` from musl-cross-make or musl.cc), or Alpine's
  own gcc, which the profiles and toolchain files take on a musl machine.
  Conan has no libc setting, so the profiles (and `profiles/native` on a musl
  system) put `user.pk:libc=musl` into every package ID: ConanCenter's
  glibc binaries are never taken, every package builds once for musl.
- **FreeBSD**: a native build, as on Linux (`pkg install cmake ninja git
  databases/py-sqlite3`, then pip's Conan: Python's sqlite3, which Conan needs,
  is a package of its own there); `pk doctor`'s install hints say `pkg install`.
  ConanCenter's `cmake` has no FreeBSD build, so there pk hands Conan the CMake
  it uses (`[platform_tool_requires]` in `profiles/native`) for every package
  that asks for `cmake`: the one `deps.json` pins and recipes' own (Catch2's).
  `conan install` then takes `--lockfile-partial`, the rest of `conan.lock`
  stays pinned.
- **WebAssembly** (`cross-wasm32-emscripten`): Emscripten's `emcc`, from an
  active Emscripten SDK (`source emsdk_env.sh`); programs are `<app>.js` +
  `<app>.wasm`, for Node.js or a browser.
- **Android** (`cross-aarch64-linux-android`): the NDK from
  `ANDROID_NDK_HOME` (or `ANDROID_NDK_ROOT`, `ANDROID_NDK_LATEST_HOME`), API
  level 24 and newer, `c++_shared` (change `os.api_level` in the profile).
- **iOS** (`cross-arm64-apple-ios`): Xcode's clang and the `iphoneos` SDK,
  iOS 15 and newer, macOS only; `cross-arm64-apple-ios-simulator` is the
  simulator's. Each app is a bundle, `bin/<app>.app` (CMake makes every iOS
  program one), and installs as one. Signing it for a device is Xcode's job.
- **32-bit and other processors**: any GNU triple that ends in `-linux-gnu` (or
  `-linux-gnueabihf` for 32-bit ARM) or `-linux-musl`, with the distribution's
  cross compiler (`g++-arm-linux-gnueabihf`, `g++-riscv64-linux-gnu`, ...), and
  `i686-mingw-w64` for 32-bit Windows. `pk cross add NAME` writes one
  ([`PK.md`](../cmake/projectkit/docs/PK.md#cross-targets)). Tested in QEMU:
  ARM, 64-bit ARM and RISC-V; `x86` Linux runs on `x86_64` itself. The `ppc64le`,
  `s390x`, `loongarch64` and 32-bit Windows ones are built the same way and
  tested by nobody yet.

## Checks per Native Target

| Target | Sanitizers | Valgrind | Fuzzing |
| :-- | :-- | :-- | :-- |
| `linux-x86_64` | address, undefined, thread, leak; memory with Clang only | yes | libFuzzer (Clang), AFL++ |
| `linux-armv8` | address, undefined, thread, leak | yes | libFuzzer (Clang), AFL++ |
| `macos-armv8`, `macos-x86_64` | address, undefined, thread | no | libFuzzer with Homebrew's `llvm` (AppleClang ships none), AFL++ |
| `windows-ucrt64` | none (MinGW GCC ships no sanitizer runtimes) | no | no |
| `windows-clang64` | address, undefined | no | not checked |
| `windows-clangarm64` | not checked | no | not checked |
| Windows with `--toolchain=msvc` | address | no | libFuzzer |

The table lists what the toolchains provide. The kit does not trust it.
Therefore, each sanitizer and libFuzzer is probed during configuration, and a
missing runtime stops the configuration **with a message**. "Not checked" means
no QCDX target has tried it yet.

"Fuzzing" is about looking for new inputs. The
[fuzz tests](../cmake/projectkit/docs/PK.md#fuzz-tests) themselves are part of
`pk test` on every target, with the inputs that are there.

clang-tidy, cppcheck, coverage, hardening and LTO are options on every target.
`thread` cannot be combined with `address`, `leak` or `memory` and MSVC only
accepts `address`, with "C++ AddressSanitizer" from Visual Studio's installer.

## What Binaries Require at Runtime

| Target | Runs on | Minimum set by | C runtime | C++ runtime | Toolchain DLLs shipped |
| :-- | :-- | :-- | :-- | :-- | :-- |
| `linux-x86_64`, `linux-armv8` | Linux with glibc and libstdc++ at least as new as the toolchain's | the build machine (`PK_RELEASE_RUNNERS`) | glibc (system) | libstdc++ (system), or static with `-static-libstdc++` | none |
| `macos-armv8` | the deployment target, and macOS 11 at the earliest | `PK_RELEASE_MACOS_MIN` | libSystem (system) | libc++ (system) | none |
| `macos-x86_64` | the deployment target | `PK_RELEASE_MACOS_MIN` | libSystem (system) | libc++ (system) | none |
| `windows-ucrt64` | Windows 10 and 11, `x86_64` | fixed | UCRT (system) | libstdc++ | `libstdc++-6.dll`, `libgcc_s_seh-1.dll`, `libwinpthread-1.dll` |
| `windows-clang64` | Windows 10 and 11, `x86_64` | fixed | UCRT (system) | libc++ | `libc++.dll`, `libunwind.dll` |
| `windows-clangarm64` | Windows 11 on Arm | fixed | UCRT (system) | libc++ | `libc++.dll`, `libunwind.dll` |

"(system)" means the library is part of the OS and isn't shipped. Any other
shared library a binary loads (like from a dependency) must be shipped next to
it on every OS.

Cross targets have the same requirements as the native target for their OS and
architecture, except that on Linux the glibc and libstdc++ versions come from
the cross toolchain and not the build machine.

### Linux

A binary needs the newest `GLIBC_x.y` and `GLIBCXX_3.4.x` symbol versions it
references. Those are dependent on the toolchain that built it, not on the
project, and must never be newer than that toolchain's glibc and libstdc++:

- A binary linked against glibc 2.34 or newer needs at least glibc 2.34, which
  rules out distributions older than Ubuntu 22.04, Debian 12 and RHEL 9.
- The default `ubuntu-24.04` runner has glibc 2.39. Building on `ubuntu-22.04`
  instead (`PK_RELEASE_RUNNERS`, e.g. `linux-x86_64=ubuntu-22.04`) lowers that
  to 2.35, but not below 2.34.
- libstdc++ can be a tight limit: GCC 14 builds can reference
  `GLIBCXX_3.4.33`, newer than the libstdc++ in Debian 12 or RHEL 9.
  `-static-libstdc++` removes dependency.

`release.py stage` prints the exact versions for every release and fails when a
binary loads a library from outside the system directories (not shipped next to
it).

### macOS

Unless `PK_RELEASE_MACOS_MIN` sets it (as `MACOSX_DEPLOYMENT_TARGET`), the
deployment target is usually the build machine's SDK version. C++23 library
features can need a newer macOS than the deployment target; the compiler
reports those as availability errors. `release.py stage` reads the `minos` of
every binary and reports the highest.

Apple's clang is the compiler to build with. GCC works too, but one made for an
older macOS can't compile all of Apple's own headers: Homebrew's GCC 13 and 14
on an Intel Mac with macOS 26, for example. QCDX's code does without those
headers. When yours includes one, pk says so (PK600).

### Windows

`PK_RELEASE_RUNTIME=bundle` (the default) copies the toolchain DLLs in the
table next to the binaries that load them. `forbid` fails the release instead,
for projects linked with `-static`. A binary that runs inside an MSYS2 shell
but not from Explorer is missing these DLLs.

MSVC and MinGW binaries are not interchangeable: object files, static
libraries and import libraries from one cannot be linked by the other!

## CI/CD Machines

These are GitHub's runners. The files for GitLab CI and Azure Pipelines
(`pk new --ci=gitlab`, `pk ci add azure`) build and test the same targets on
their machines: [`CI.md`](../cmake/projectkit/docs/CI.md).

### Verification (`.github/workflows/verify.yml`)

| Target                            | Runner                        |
| :--                               | :--                           |
| `linux-x86_64`                    | `ubuntu-24.04`                |
| `linux-armv8`                     | `ubuntu-24.04-arm`            |
| `macos-armv8`                     | `macos-15`                    |
| `windows-ucrt64`                  | `windows-2022` (MSYS2 UCRT64) |
| `cross-x86_64-mingw-w64`          | `ubuntu-24.04`                |
| `cross-aarch64-mingw-llvm-w64`    | `ubuntu-24.04`                |

GitHub often has no arm64 Mac free, at times for hours. A job that finds none in
15 minutes ends with `The job was not acquired by Runner of type hosted`. Your
project has nothing to do with it: *Re-run failed jobs* asks for a Mac again. An
Intel Mac is nearly always there. To test on that one instead, put this in the
place of the `macos-armv8` line in `verify.yml`:

```yaml
          - { target: macos-x86_64,                 os: macos-15-intel }
```

When you don't need macOS checked on every push, take the line out.

### Releases (`release.py`)

| Target                            | Runner                |
| :--                               | :--                   |
| `linux-x86_64`                    | `ubuntu-24.04`        |
| `linux-armv8`                     | `ubuntu-24.04-arm`    |
| `macos-x86_64`                    | `macos-15-intel`      |
| `macos-armv8`                     | `macos-15`            |
| `windows-ucrt64`                  | `windows-2022`        |
| `windows-clang64`                 | `windows-2022`        |
| `windows-clangarm64`              | `windows-11-arm`      |
| `cross-x86_64-linux-gnu`          | `ubuntu-24.04-arm`    |
| `cross-aarch64-linux-gnu`         | `ubuntu-24.04`        |
| `cross-x86_64-mingw-w64`          | `ubuntu-24.04`        |
| `cross-aarch64-mingw-llvm-w64`    | `ubuntu-24.04`        |

`PK_RELEASE_RUNNERS` in `release.conf` can replace any of these, and
`PK_RELEASE_RUNNERS_GITLAB` and `PK_RELEASE_RUNNERS_AZURE` name those two's. Windows signing needs a Windows runner, so the two
`mingw` cross targets cannot create signed releases.

## Unsupported

*Could change in the future.*

| Platform or toolchain             | Reasoning                                                                                          |
| :--                               | :--                                                                                                |
| MSVC as a release target          | builds with `--toolchain=msvc` (PK.md, "Compilers on Windows"), but no target in `targets.py` releases with it yet |
| MSYS2 MINGW64                     | links `msvcrt.dll`, with weak C99 conformance                                                      |
| MSYS2 MSYS                        | builds against `msys-2.0.dll`, not native Windows programs                                         |
| macOS universal binaries          | each architecture is a separate target                                                             |
| Windows 8.1 and older             | UCRT is not part of the OS, and nothing is tested there                                            |
| BSDs other than FreeBSD           | nothing tests them                                                                                 |
| Running Android and iOS builds    | `adb push`, or Xcode run them; [the others run here](../cmake/projectkit/docs/PK.md#running-what-was-cross-built) |

Dependencies could narrow this further. A GUI library such as wxWidgets, for
example, needs the system's GUI libraries on Linux at run time.
