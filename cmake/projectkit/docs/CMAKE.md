# CMake functions

*What a project's `CMakeLists.txt` files call: every function of the kit that is
for them, and every argument.*

A project's CMake is short, because the functions look for the files themselves:

```cmake
include(ProjectKit)
pk_project_setup(CXX_STANDARD 23 C_STANDARD 23)

pk_create_library(NAME rocket REQUIRE_SOURCES REQUIRE_PUBLIC_HEADERS)
pk_create_app(NAME rocket DEFAULT_DIRS LINK_PRIVATE rocket::rocket)
enable_testing()
pk_create_test(NAME rocket)

pk_install_package(INTERFACE_TARGETS rocket_warnings rocket_options)
pk_enable_cpack()
```

`pk add` writes these calls ([`PK.md`](PK.md#adding-code)); the arguments below are
for when a target needs more. A misspelled argument stops the configure and is
named. A new file in one of the folders is found by the next build, without a
change here.

| | |
| :-- | :-- |
| The project | [`pk_project_setup`](#pk_project_setup), [before and after `project()`](#before-and-after-project) |
| What it builds | [`pk_create_library`](#pk_create_library), [`pk_create_app`](#pk_create_app), [`pk_create_test`](#pk_create_test), [`pk_create_tool`](#pk_create_tool) |
| Generated code | [`pk_add_generated_source`](#pk_add_generated_source), [`pk_add_app_paths`](#pk_add_app_paths) |
| Targets of your own | [`pk_link_targets`](#pk_link_targets), [`pk_deps_find`](#pk_deps_find), [`pk_deps_link`](#pk_deps_link), [`pk_enable_static_analysis`](#pk_enable_static_analysis) |
| Installing | [`pk_install_package`](#pk_install_package), [`pk_write_pkgconfig`](#pk_write_pkgconfig), [`pk_enable_cpack`](#pk_enable_cpack), [`pk_link_compile_commands`](#pk_link_compile_commands) |
| Folders and names | [`pk_tree_dir`](#pk_tree_dir), [`pk_tree_has`](#pk_tree_has), [`pk_identifier`](#pk_identifier), [`pk_namespace`](#pk_namespace) |

Words in **bold** have to be given. A relative path is one below the folder of the
`CMakeLists.txt` that has the call. The variables these functions read
(`<PREFIX>_WERROR`, `<PREFIX>_LIBRARY_TYPE`, ...) are in
[`QCDX_CMAKE_VARIABLES.md`](https://github.com/cooldood155/QCDX/blob/main/docs/QCDX_CMAKE_VARIABLES.md).

These are the functions a project can count on: from QCDX 1.0 they keep their
names, arguments and meaning until 2.0. The kit has more, which the functions here
use; those can change with every release.

## pk_project_setup

Once, right after `include(ProjectKit)`: the options every project has, the
standards, the output folders and the targets `<project>::warnings` and
`<project>::options`.

| Argument | |
| :-- | :-- |
| `CXX_STANDARD`, `C_STANDARD` | 17, 20, 23 or 26, and 99, 11, 17 or 23; 23 when not given. `pk std` changes them here and in the Conan profile |
| `LIBRARY_TYPE` | `STATIC`, `SHARED`, `STATIC+SHARED` or `NONE`: what the libraries are when neither `--lib` nor `BUILD_SHARED_LIBS` says so |

## pk_create_library

A library from its folders in the tree (`src/<name>/` and `include/<name>/`,
[elsewhere](TREE.md#where-your-code-goes) in a project that says so). It is
installed with its public headers, and has an export header,
`<name/export.hpp>`, when it is compiled.

```cmake
pk_create_library(
  NAME rocket
  REQUIRE_SOURCES
  REQUIRE_PUBLIC_HEADERS
  DEPS_PRIVATE sqlite3
  LINK_PRIVATE engine::engine)
```

Its targets are `rocket`, or `rocket_static` and `rocket_shared` when it is built
both ways; `rocket::rocket` is the one to link. In the installed package a library
is `<package>::<name>`, and with both ways `<package>::<name>_static` and
`_shared` (`<package>::static` and `::shared` for the project's own).

| Argument | |
| :-- | :-- |
| **`NAME`** | its name, target and folder |
| `LANGUAGE` | `CXX` or `C`, what its public headers are. `C` allows only `.h` ones there and makes `export.h`; the sources can be C++ all the same. Without it: C++ when one source is |
| `SOURCES`, `PUBLIC_HEADERS`, `PRIVATE_HEADERS` | files besides those in its folders |
| `MODULES`, `PRIVATE_MODULES` | C++ [modules](#modules) besides those in its folders |
| `SOURCE_DIR`, `INCLUDE_DIR` | other folders than the tree's |
| `REQUIRE_SOURCES`, `REQUIRE_PUBLIC_HEADERS`, `REQUIRE_PRIVATE_HEADERS` | stops when there are none, for a library that can't be without them |
| `KIND` | `COMPILED`, `HEADER_ONLY` or `INTERFACE`. Without it: what the files it finds make it |
| `LOCKED_STATIC`, `LOCKED_SHARED`, `LOCKED_STATIC_SHARED` | this library stays that, whatever `--lib` and `BUILD_SHARED_LIBS` say |
| `LINK_PUBLIC`, `LINK_PRIVATE`, `LINK_INTERFACE` | targets to link |
| `DEPS_PUBLIC`, `DEPS_PRIVATE`, `DEPS_INTERFACE` | packages of `deps.json` to find and link ([`PK_DEP.md`](PK_DEP.md)) |
| `VERSION_HEADER` | makes `<name/version.hpp>` with the project's version |
| `NO_DEFAULT_LINKS` | without the project's warnings and options (hardening, sanitizers, ...) |
| `NO_INSTALL` | not in the package, for a library only the project uses |
| `EXPORT_SET` | the export set it is installed in, `<project>Targets` when not given |
| `VERBATIM` | looks for nothing: `KIND`, for a compiled one a `LOCKED_...`, and every file or folder have to be given |

## pk_create_app

An application, with `<name/app_paths.hpp>`, which knows where the program and its
files are ([more](https://github.com/cooldood155/QCDX/blob/main/docs/GENERATED_FILES.md)).

```cmake
pk_create_app(
  NAME viewer
  DEFAULT_DIRS
  GUI
  LINK_PRIVATE rocket::rocket
  DEPS fmt)
```

| Argument | |
| :-- | :-- |
| **`NAME`** | its name: the folder, and the program that is installed |
| `DEFAULT_DIRS` | the sources are in its folder in the tree (`apps/<name>/`). This, `SOURCE_DIR` or `SOURCES` has to be given |
| `SOURCE_DIR`, `INCLUDE_DIR` | other folders |
| `SOURCES`, `PUBLIC_HEADERS`, `PRIVATE_HEADERS` | files besides those |
| `REQUIRE_SOURCES`, `REQUIRE_PUBLIC_HEADERS`, `REQUIRE_PRIVATE_HEADERS` | stops when there are none |
| `MODULES` | C++ [modules](#modules) of its own besides those in its folder |
| `TARGET_NAME` | the target, `<name>_app` when not given. More than one makes a program for each, from the same sources |
| `OUTPUT_NAME` | the file's name for each of them, `<name>` when not given |
| `NAMESPACE` | the C++ namespace of `app_paths.hpp`, `a::b` too, when it isn't the name's |
| `LANGUAGE` | `CXX` or `C`, when the sources don't say it |
| `LINK_PRIVATE`, `LINK_INTERFACE` | targets to link |
| `DEPS` | packages of `deps.json` to find and link |
| `GUI` | Windows opens no console for it |
| `RC_FILE` | a Windows resource file, compiled in there (`enable_language(RC)` first) |
| `OWN_MANIFEST` | MinGW: `RC_FILE` has a manifest, so leave the toolchain's out |
| `STATIC_RUNTIME` | MinGW: links the runtime statically, for a program without DLLs |
| `NO_APP_PATHS` | without `app_paths` |
| `NO_DEFAULT_LINKS` | without the project's warnings and options |
| `NO_INSTALL` | isn't installed |

## pk_create_test

The tests of a library: everything in its folder in the tree (`tests/<name>/`) is
one program for each way the library is built, and each of its
[fuzz tests](PK.md#fuzz-tests) one more. The targets are `<name>_tests` (`_static`,
`_shared`) and `<name>_fuzz_...`. With `<PREFIX>_BUILD_BENCHMARKS`, which `pk bench` turns
on, its [benchmarks](PK.md#benchmarks) are programs too, `<name>_bench_...`.

```cmake
pk_create_test(NAME rocket FRAMEWORK gtest PRIVATE_INCLUDES src/rocket)
```

| Argument | |
| :-- | :-- |
| **`NAME`** | the library, made before by `pk_create_library` |
| `FRAMEWORK` | `catch2`, `gtest`, `doctest`, `boost` or `none`. The first test that says one says it for all; `catch2` when none does |
| `SOURCE_DIR` | another folder |
| `SOURCES` | files besides those in it |
| `BASE_DIR` | the folder the tests include their own headers from, when it isn't the tree's |
| `PRIVATE_INCLUDES` | folders of the library's private headers, for tests of its insides |
| `LINK_PRIVATE` | more targets to link |
| `DEPS` | packages of `deps.json`, also those only tests may use |
| `LABEL` | the ctest label, `unit` when not given (`pk test -L LABEL`) |
| `NO_VALGRIND` | not in `pk memcheck` |
| `NO_DEFAULT_LINKS` | without the project's warnings and options |

## pk_create_tool

A program the build runs, a code generator for example. It is made for the machine
that builds, so a cross build takes it from a native one
([`pk build -x`](PK.md#what-pk-decides-for-you) makes that first).

```cmake
pk_create_tool(
  NAME rocket_codegen
  EXPORT_FILE "${PROJECT_BINARY_DIR}/rocketHostToolsConfig.cmake"
  SOURCES codegen.cpp)
```

| Argument | |
| :-- | :-- |
| **`NAME`** | the target. After the project's name, `_` and `-` are `::` in the name to use it by: `rocket_codegen` is `rocket::codegen` |
| `SOURCES`, `SOURCE_DIR` | its files, or a folder with them; one of the two has to be given |
| `EXPORT_FILE` | the file a cross build finds it with. `<project>HostToolsConfig.cmake` is what `pk_require_host_tools()` looks for |
| `ALIAS`, `EXPORT_NAME`, `EXPORT_NAMESPACE` | the names, when those from `NAME` aren't right |
| `NAME_SEPARATORS` | which signs are `::`, `_` and `-` when not given |
| `ROUT_DIR` | the folder of the program, `bin/` in the build tree when not given |
| `VERBATIM` | takes no name from another one: `EXPORT_NAME` and `EXPORT_FILE` have to be given |

It has no `DEPS`: a tool is built with the compiler and what is in its folder.

## pk_add_generated_source

A source a tool writes while the project is built, again whenever the tool or its
input changes. It runs `TOOL --input SPEC --output <the file>`, and the file is
compiled into the targets.

```cmake
pk_add_generated_source(
  NAME rocket SPEC "${CMAKE_CURRENT_SOURCE_DIR}/table.spec" OUTPUT table.cpp TARGETS rocket)
```

| Argument | |
| :-- | :-- |
| **`NAME`** | the folder below `generated/` in the build tree |
| **`SPEC`** | the input, an absolute path |
| **`OUTPUT`** | the file to write |
| **`TARGETS`** | who compiles it |
| `TOOL` | the program, `<project>::codegen` when not given |

## pk_add_app_paths

`app_paths` for a program made with `add_executable()`. `pk_create_app` does it by
itself.

| Argument | |
| :-- | :-- |
| **`NAME`** | the name, for the header's folder and the per-user folders |
| **`TARGETS`** | the programs |
| `LANGUAGE` | `CXX` (`app_paths.hpp`) or `C` (`app_paths.h`); C++ when the project has it |
| `NAMESPACE` | the C++ namespace, when it isn't the name's |

## pk_link_targets

Links targets the way the creators do, for one made with `add_executable()` or
`add_library()`: with the project's warnings and options.

```cmake
add_executable(probe probe.cpp)
pk_link_targets(TARGETS probe LINK_PRIVATE rocket::rocket)
```

| Argument | |
| :-- | :-- |
| **`TARGETS`** | the targets |
| `LINK_PUBLIC`, `LINK_PRIVATE`, `LINK_INTERFACE` | what they link |
| `NO_DEFAULT_LINKS` | without the project's warnings and options |

## pk_deps_find

`pk_deps_find(NAME...)` runs `find_package()` for packages of `deps.json`, the way
that file says it. The creators' `DEPS` arguments do it by themselves.

## pk_deps_link

Finds packages of `deps.json` and links them into targets of your own.

| Argument | |
| :-- | :-- |
| **`TARGETS`** | the targets |
| **`ROLE`** | `LIBRARY`, `APPLICATION` or `TEST`: only a test can link a package that is for tests |
| `PUBLIC`, `PRIVATE`, `INTERFACE` | the packages |

## pk_enable_static_analysis

`pk_enable_static_analysis(TARGET)` runs clang-tidy and cppcheck on a target of your
own too, when they are on (`pk analyze`). What clang-tidy does with modules is
[below](#modules).

## pk_install_package

What another project needs to use this one: `<package>Config.cmake` for
`find_package()`, with the packages it needs in turn, and a pkg-config file.

```cmake
pk_install_package(INTERFACE_TARGETS rocket_warnings rocket_options)
```

| Argument | |
| :-- | :-- |
| `INTERFACE_TARGETS` | targets the libraries link that have to be in the package: the project's warnings and options, and your own `INTERFACE` libraries |
| `PACKAGE` | the package's name, the project's when not given |
| `NAMESPACE` | what is in front of its targets, `<package>::` when not given |
| `EXPORT_SET` | the export set to install, `<package>Targets` when not given |
| `COMPATIBILITY` | which versions `find_package(rocket 1.2)` takes, `SameMajorVersion` when not given; CMake's words |
| `DEPENDENCIES` | packages to find besides those of `deps.json`, each as `find_dependency()` takes it |
| `DESCRIPTION` | for the pkg-config file, the project's when not given |
| `CONFIG_TEMPLATE` | the template of the config file. Without it `cmake/<package>Config.cmake.in`, else the kit's |
| `NO_PKGCONFIG` | without a pkg-config file |
| `PKGCONFIG_TARGET`, `PKGCONFIG_TEMPLATE`, `PKGCONFIG_REQUIRES` | `TARGET`, `TEMPLATE` and `REQUIRES` of `pk_write_pkgconfig`, below |

## pk_write_pkgconfig

A `.pc` file for one library. `pk_install_package` writes the one of the package; a
project with more libraries calls this for the others.

```cmake
pk_write_pkgconfig(PACKAGE engine DESCRIPTION "Moves the rocket")
```

| Argument | |
| :-- | :-- |
| `PACKAGE` | its name, the project's when not given |
| `TARGET` | the library, the one called `PACKAGE` when not given, shared before static |
| `DESCRIPTION` | the project's when not given |
| `REQUIRES` | the pkg-config packages it needs. They aren't read from `deps.json` |
| `TEMPLATE` | the template. Without it `cmake/<package>.pc.in`, else the kit's |

## pk_enable_cpack

`cpack` makes archives of the project, and installers for the generators you name.
The last call of the root `CMakeLists.txt`; `CPACK_...` variables you set before it
stay.

| Argument | |
| :-- | :-- |
| `GENERATORS` | `TGZ` and `ZIP` when not given; `DEB`, `RPM`, `WIX`, `NSIS`, `DragNDrop`, ... |
| `SOURCE_GENERATORS` | for `package_source`, `TGZ` when not given |
| `SOURCE_IGNORE_FILES` | patterns of files the source package leaves out, besides `.git`, `build` and the like |
| `PACKAGE_FILE_NAME` | the archive's name, `<project>-<version>-<system>-<processor>` when not given |
| `VENDOR` | who makes it |

## pk_link_compile_commands

`pk_link_compile_commands()` puts a link to the build tree's
`compile_commands.json` into the project's folder, where clangd looks for it.

## Modules

A file that ends in `.cppm` (or `.ixx`, `.mpp`, `.ccm`, `.cxxm`, `.c++m`) is the
interface of a C++ module, and is found like every other file. Beside a
library's public headers or its sources, it is a public module. In a folder
called `private/`, only the library itself can import it. Nothing has to be
switched on.

```cpp
export module rocket;                   // include/rocket/core.cppm

export namespace rocket { int stages(); }
```

```cpp
module rocket;                          // src/rocket/core.cpp

namespace rocket { int stages() { return 3; } }
```

`import rocket;` works in the library's tests, in what links `rocket::rocket`, and
in a program that found the installed package. `pk add module NAME` writes the two
files, `pk add lib NAME --modules` a library of one, and `pk new --modules` starts
a project with one. Headers and modules can live side by side in one library.

Building modules takes more than the rest of a project does (PK508 names what is
missing):

| | |
| :-- | :-- |
| CMake | 3.28 |
| Generator | Ninja 1.11, or Visual Studio 2022. Not make, not Xcode |
| Standard | C++20 |
| Compiler | GCC 14, Clang 16 with its `clang-scan-deps`, or Visual Studio 2022 17.4. Xcode's Clang can't, Homebrew's `llvm` can |

A package installs its modules as source, and each program that uses it compiles
them once more for itself. So the same goes for whoever uses the package, also
without the kit. With Clang a plain CMake project needs one line more, because Clang
takes a module only from a compile with the same language flags:

```cmake
set(CMAKE_CXX_EXTENSIONS OFF)
find_package(rocket CONFIG REQUIRED)
target_link_libraries(game PRIVATE rocket::rocket)    # directly: CMake looks no further
```

`import std;` is still an experiment in CMake, and the kit doesn't turn it on.
clang-tidy reads files with modules when it is the version of the Clang that
compiles them, and skips them otherwise.

## Before and after project()

The template calls these three. They have nothing to say in a build that isn't a
Conan one or a cross build.

| Function | |
| :-- | :-- |
| `pk_require_conan_build_dir()` | before `project()`: that the packages are installed for this build type, or how to do it. `OUT_BUILD_TYPE`, `OUT_DIR` and `OUT_TOOLCHAIN` name variables for the build type, Conan's folder and its toolchain file |
| `pk_check_shared_intent()` | that Conan's `shared` option and `BUILD_SHARED_LIBS` say the same |
| `pk_require_host_tools()` | in a cross build: finds the tools of the native one. `PACKAGE` is their name, `<project>HostTools` when not given |

## pk_tree_dir

`pk_tree_dir(VARIABLE PART)` is the folder a part of the project is in, as an
absolute path ([the parts](TREE.md#parts), and [your own](TREE.md#parts-of-your-own)).

| Argument | |
| :-- | :-- |
| `NAME` | the folder of one library or app: `pk_tree_dir(dir sources NAME engine)` |
| `ROOT` | another project's folder, instead of this one's |

## pk_tree_has

`pk_tree_has(VARIABLE PART)` is whether the project has that part.

| Argument | |
| :-- | :-- |
| `ROOT` | another project's folder, instead of this one's |

## pk_identifier

`pk_identifier(VARIABLE NAME)` is a name as C++ and CMake's variables can have it:
`my_lib` for `my-lib`, `notepadpp` for `notepad++`.

## pk_namespace

`pk_namespace(VARIABLE NAME)` is the C++ namespace `pk` gives a name: the same, and
`time_` for `time`, which C has already.
