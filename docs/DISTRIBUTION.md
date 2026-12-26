# Versions and what they promise

*What a major, minor or patch version means, for QCDX itself and for a
project made with `pk new`.*

Both follow [Semantic Versioning 2.0.0](https://semver.org/spec/v2.0.0.html):
`MAJOR.MINOR.PATCH`, with an optional pre-release suffix (`1.2.0-rc.1`).

## QCDX

One version covers everything QCDX ships: the `qcdx` Python package and `pk`,
the kit every project vendors (`cmake/projectkit/`, `scripts/*.py`, the
`pk-setup` action, the files `pk ci` writes), the template `pk new` copies, the CMake package
(`find_package(QCDX)`) and the Conan package. It lives in one file,
`cmake/projectkit/VERSION`, which everything else reads.

What QCDX promises is about **your project**, not QCDX's own files: a
project, its `CMakeLists.txt` files, its settings files and the commands in
its scripts and CI.

### From 1.0.0

| Bump | Means |
| :-- | :-- |
| patch (`1.2.3` to `1.2.4`) | fixes only. A project that worked keeps working, unchanged, and `pk sync` merges without conflicts on an untouched kit |
| minor (`1.2.4` to `1.3.0`) | new commands, flags, CMake functions, arguments, variables, trees, targets and files. Nothing a project uses goes away or changes what it does; things that will go are marked deprecated and keep working |
| major (`1.3.0` to `2.0.0`) | something a project may use was removed or now behaves differently. The changelog says what, and how to move over |

### Before 1.0.0 (now)

QCDX is still settling, so the rules shift down one place:

| Bump | Means |
| :-- | :-- |
| patch (`0.3.0` to `0.3.1`) | fixes, and small additions that change nothing a project already uses |
| minor (`0.3.1` to `0.4.0`) | anything, breaking changes included. The changelog's **Changed** and **Removed** sections say what to do |

`find_package(QCDX 0.3)` follows this: before 1.0 it only accepts `0.3.x`;
from 1.0, `find_package(QCDX 1.2)` accepts any `1.y` with `y >= 2`
(`cmake/QCDXConfigVersion.cmake`).

### What counts as using it

- every `pk` command and flag, its exit status, and the files it reads and
  writes (`pk.conf`, `verify.conf`, `release.conf`, `package.conf`,
  `.pk/tree.conf`, `.pk/kit.conf`, `~/.pk/config`, `deps.json`)
- the layout of the kit store (`~/.pk/kits/stock/VERSION`,
  `~/.pk/kits/saved/NAME`, their `kit.json`), so every QCDX version finds the
  kits another one installed
- the `pk_*` CMake functions in [`CMAKE.md`](../cmake/projectkit/docs/CMAKE.md) and
  their arguments, and every `<PREFIX>_*` cache variable
  ([`QCDX_CMAKE_VARIABLES.md`](QCDX_CMAKE_VARIABLES.md))
- the names the kit gives what it makes: targets, macros, namespaces, files in the
  package ([names](../cmake/projectkit/docs/PK.md#names))
- error codes (`PK401` keeps meaning the same thing; a code is never reused)
- the layout of trees, presets and profiles that `pk new` writes, and the
  paths `pk sync` updates

Not covered: the kit's other CMake functions and variables, which those use;
the wording of messages, the text of `--verbose` output, files
under `build/` and `stage/` other than the documented reports
(`pk-stage.txt`), the internals of `scripts/pklib/`, and anything QCDX's own
tests and CI use.

### Supported versions

Only the newest release gets fixes. A project keeps working on the QCDX
version it vendors for as long as its tools (Conan, CMake, the compiler) do;
`pk sync` moves it to a newer one when you choose to.

## A `pk new` project

The project's version is `project(VERSION)` in its root `CMakeLists.txt`. The
Conan recipe reads it from there, and a release tag must match it. What a
bump promises is up to you, but the kit is built for this policy, and every
default follows it:

| Bump | Public headers | Shared libraries | Users |
| :-- | :-- | :-- | :-- |
| patch | unchanged, or only comments | ABI unchanged | drop in the new binaries, nothing to rebuild |
| minor | additions only | ABI only extended (new functions, new types) | rebuild to use what's new; old binaries keep working |
| major | anything | ABI may break | rebuild, and maybe change code |

`pk abi` compares the shared libraries with the last version's, and says when the
bump is too small ([`PK.md`](../cmake/projectkit/docs/PK.md#shared-libraries)).

What the kit does with the version:

- **SOVERSION** is the major version. A shared library `libmyproject.so.1.4.2`
  links as `libmyproject.so.1`, so a program built against 1.x loads any later
  1.x and refuses 2.0 (`LibraryCreator.cmake`). Windows DLLs have no
  SOVERSION; their users rebuild on a major bump.
- **`find_package(myproject 1.2)`** accepts any `1.y` with `y >= 2`: the
  generated `myprojectConfigVersion.cmake` uses `SameMajorVersion`.
  `pk_install_package(COMPATIBILITY ...)` changes that, for example to
  `SameMinorVersion` while a project is below 1.0.
- **pkg-config** files carry the full version.
- **Conan** package IDs follow Conan's own rules; a consumer's version range
  (`myproject/[>=1.2 <2]`) is how it states the same promise.

### Keeping the ABI

The export header and hidden visibility (`C_VISIBILITY_PRESET hidden`) mean
only what is marked `MYPROJECT_EXPORT` is part of the ABI. Within one major
version:

- don't remove or rename an exported function, or change its parameters or
  return type; add a new one instead
- don't change the size or layout of an exported class or struct (no new data
  members, no reordering), or add virtual functions to it
- don't change inline functions or templates in public headers in a way that
  changes their behavior for code already compiled against them
- a C interface (`LANGUAGE C`) is the easiest to keep stable: opaque handles
  and functions only

Static libraries have no ABI to keep between versions: their users always
relink. The same goes for applications.

### Pre-releases

`1.0.0-rc.1` tags are releases too: the release workflow marks them as
pre-releases on GitHub. CMake and Conan compare only the numeric part, so a
pre-release is installed and found like the final version it leads to.

## See also

- [`RELEASING.md`](RELEASING.md): how a QCDX release is made
- [`RELEASE.md`](../cmake/projectkit/docs/RELEASE.md): how a project's release
  is made
- [`CHANGELOG.md`](../CHANGELOG.md)
