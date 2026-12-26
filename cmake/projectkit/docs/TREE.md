# The project tree (`pk tree`)

Every part of a QCDX project has a place: the kit, the scripts, the settings,
the Conan profiles, your headers and sources, the apps, the tests. Where each
part lives is the project's *tree*. A project without `.pk/tree.conf` has the
**classic** tree, the one every QCDX project had before trees existed. A
project with one reads every part's folder from it, and everything (CMake, pk,
the scripts, CI, `pk sync`) follows it.

A tree can also leave optional parts out entirely, such as the build-time tool
sample, `.clangd` or the pre-commit hooks.

```bash
pk new rocket --layout=libs             # libs/rocket/ has all of a library
pk new rocket --place=sources=src/.     # the sources right in src/
pk new rocket --tree=minimal            # kit, scripts, settings, profiles in .pk/
pk new rocket --omit=tools,pre-commit   # classic places, two parts left out
pk tree                                 # this project's tree, drawn
pk tree list                            # the trees and layouts there are
pk tree layout merged                   # headers next to their sources, from now on
pk tree move tests test                 # one part somewhere else
pk tree apply minimal                   # move an existing project to a tree
pk tree draw                            # write .pk/tree.txt to edit
pk tree apply .pk/tree.txt              # move the project to the edited drawing
pk tree reset                           # go back to the last tree that worked
```

Contents:

- [Where your code goes](#where-your-code-goes): layouts, and paths of your own
- [Parts](#parts)
- [Trees by name](#trees-by-name)
- [Writing a tree](#writing-a-tree)
- [pk tree apply](#pk-tree-apply)
- [When a tree breaks](#when-a-tree-breaks)
- [How the rest of the kit reads the tree](#how-the-rest-of-the-kit-reads-the-tree)

## Where your code goes

Four parts hold your code: `headers`, `sources`, `apps` and `tests`. A *layout* is
a place for each of them:

| Layout    | headers                    | sources          | apps         | tests              | For |
|-----------|----------------------------|------------------|--------------|--------------------|-----|
| `classic` | `include/NAME/`            | `src/NAME/`      | `apps/NAME/` | `tests/NAME/`      | any number of libraries (the default) |
| `merged`  | `src/NAME/`                | `src/NAME/`      | `apps/NAME/` | `tests/NAME/`      | headers next to their sources |
| `libs`    | `libs/NAME/include/NAME/`  | `libs/NAME/src/` | `apps/NAME/` | `libs/NAME/tests/` | a folder for all of a library |
| `single`  | `include/NAME/`            | `src/`           | `app/`       | `tests/`           | one library, one app |
| `flat`    | `include/`                 | `src/`           | `src/`       | `tests/`           | the same without `NAME` in a path |
| `tiny`    | `./`                       | `./`             | `./`         | `tests/`           | a few files |

`pk new --layout=NAME` starts with one, `pk tree layout NAME` moves a project to
it. Files move, `#include` lines, `CMakeLists.txt` files and everything that names
a path follow, and the project is built the same way as before.

Any other place is as good. `--place=PART=PATH` puts one part somewhere, with `pk
new`, `pk tree apply` and `pk tree layout`:

| `PATH`          | A library `engine` has its files in | |
|-----------------|-------------------------------------|---|
| `code`          | `code/engine/`        | a folder for each library below the path |
| `lib/{name}/api`| `lib/engine/api/`     | `{name}` stands for the library's or app's name, anywhere in the path |
| `src/{name}`    | `src/engine/`         | the same as `src`; `headers` and `sources` can share it |
| `src/.`         | `src/`                | right in the folder, which has room for one library |
| `.`             | the project's own folder | only the files in it, not those in its folders |

```bash
pk new rocket --place=headers=lib/{name}/api,sources=lib/{name}/code,tests=lib/{name}/test
```

How a header is included follows from its place. Below a folder called like the
library it is `<engine/core.hpp>`. In a folder without the name it is what comes
after that folder: `include/core.hpp` is `<core.hpp>`.

**Parts can share a folder.** pk and CMake then tell whose a file is by its name:

- `core_test.cpp`, `test_core.cpp`, `tests_core.cpp`, `CoreTest.cpp`,
  `fuzz_core.cpp`, `core_fuzz.cpp`, `bench_core.cpp` and `core_bench.cpp` are tests
  (when the tests share the folder)
- `main.cpp` and `rocket_main.cpp` are the app's (when the apps do)
- everything else is the library's

A header next to its sources is public and gets installed. One in a folder called
`private/` isn't.

**Headers or sources can be left out.** A library of headers has no `sources`, and
an application alone has neither: `pk new --kind=header-only` and `--kind=app` make
those ([`PK.md`](PK.md#adding-code) for what brings a part back).

Your own layouts go in `~/.pk/layouts/NAME.conf`, four lines like the ones above:

```ini
headers = lib/{name}/api
sources = lib/{name}/code
apps    = programs
tests   = lib/{name}/test
```

## Parts

| Part           | Classic place                  | What it holds                                   | Optional |
|----------------|--------------------------------|-------------------------------------------------|----------|
| `kit`          | `cmake/projectkit`             | ProjectKit, the CMake kit (`pk sync` updates it) |          |
| `scripts`      | `scripts`                      | `pk.py`, `verify.py`, `package.py`, `release.py`, `bootstrap.py` | |
| `helpers`      | `scripts/helpers`              | settings: pk, release, verify and package       |          |
| `profiles`     | `profiles`                     | Conan profiles: native, cross targets, CI       |          |
| `toolchains`   | `cmake/toolchains`             | CMake toolchain files of the cross profiles     |          |
| `cmake`        | `cmake`                        | package config templates (`<name>Config.cmake.in`) |       |
| `headers`      | `include`                      | public headers, one folder per library          | without a library |
| `sources`      | `src`                          | library sources, one folder per library         | for a library of headers |
| `apps`         | `apps`                         | applications, one folder per app                | yes      |
| `tests`        | `tests`                        | tests, one folder per library                   | yes      |
| `tools`        | `tools`                        | build-time tools (code generators)              | yes      |
| `deps`         | `deps.json`                    | the packages the project uses (`pk dep`)        |          |
| `lock`         | `conan.lock`                   | the versions Conan takes (`pk dep lock`)        |          |
| `recipe`       | `conanfile.py`                 | the project's own Conan recipe                  |          |
| `clang-format` | `.clang-format`                | clang-format style (`pk format`)                | yes      |
| `clang-tidy`   | `.clang-tidy`                  | clang-tidy checks (`pk analyze`)                | yes      |
| `clangd`       | `.clangd`                      | clangd editor settings                          | yes      |
| `pre-commit`   | `.pre-commit-config.yaml`      | pre-commit hooks                                | yes      |
| `verify-ci`    | `.github/workflows/verify.yml` | GitHub's CI: verify every push                  | yes      |
| `release-ci`   | `.github/workflows/release.yml`| GitHub's CI: release on a `v*.*.*` tag          | yes      |

The folder parts can live anywhere inside the project. `deps.json`, `conan.lock`
and `conanfile.py` keep their names and can be in any folder: `--place=deps=conan`
is `conan/deps.json`. The other single files stay where their tools look for them;
they can only be kept or left out. Leaving out both GitHub workflows also leaves
out `.github/actions/pk-setup`; `pk ci` has the other CIs' files
([`CI.md`](CI.md)).

These always stay at the root, since CMake and git only look for them there:
`CMakeLists.txt`, `CMakePresets.json`, `README.md`, `.gitignore`,
`.gitattributes`.

A recipe that moves is changed for it: Conan runs it in its new folder, and it
finds the project above it (`self.folders.root = ".."`). Conan by hand gets the
folder, `conan install conan`, and the lockfile when it isn't next to the recipe.

### Parts of your own

A tree can name folders of the project's own, with a name of your choosing:

```ini
# a .conf tree: one line each
notes   = docs/notes
samples = examples
```

```plaintext
|-- docs/
|   `-- notes/                          <notes>
```

(in a drawing: a folder line ending in `<name>`; `pk tree draw` marks them
`yours`). `pk tree apply` records them in `.pk/tree.conf` and moves their files
with the rest of the tree, in the same commit; CMake gets their folder from
`pk_tree_dir(<var> <name>)`, as for pk's parts:

```cmake
pk_tree_dir(notes_dir notes)    # <root>/docs/notes
install(DIRECTORY "${notes_dir}/" DESTINATION share/doc/${PROJECT_NAME})
```

Nothing of pk needs them, so a missing folder is fine, and taking one out of
the tree leaves its files where they are. A name close to one of pk's parts
(`header`) is taken for a typo of it, not for a part of your own.

## Trees by name

| Name      | What it does                                                          |
|-----------|-----------------------------------------------------------------------|
| `classic` | everything at the root, nothing left out (the default)                |
| `minimal` | kit, scripts, settings, profiles, toolchains and cmake files in `.pk/`; `tools`, `clangd` and `pre-commit` left out |

A project made with `--tree=minimal` has this root:

```plaintext
rocket/
|-- .github/        CI
|-- .pk/            the kit, scripts, settings, profiles (and tree.conf)
|-- apps/
|-- include/
|-- src/
|-- tests/
|-- .clang-format
|-- .clang-tidy
|-- CMakeLists.txt
|-- CMakePresets.json
|-- conan.lock
|-- conanfile.py
|-- deps.json
`-- README.md
```

Your own trees go in `~/.pk/trees/NAME.conf` (or a drawing, `NAME.tree`);
`PK_HOME` moves `~/.pk`. `pk new rocket --tree=NAME` and `pk tree apply NAME`
find them. `pk tree list` (in a project) or `pk tree` (outside one) lists
every name.

## Writing a tree

### As a .conf file

One `part = path` line per part that is not in its classic place, plus
`omit = part ...` for the parts to leave out. Paths are relative to the
project root and use `/`. `#` starts a comment.

```ini
# ~/.pk/trees/mine.conf
kit      = .pk/projectkit
scripts  = .pk/scripts
helpers  = .pk/settings
profiles = conan/profiles
recipe   = conan
deps     = conan
lock     = conan
headers  = lib/{name}/include/{name}
sources  = lib/{name}/src
omit     = tools clangd
```

`PK_TREE_PROFILES=conan/profiles`, the spelling of the other settings files,
works too. A part in `omit` can be named by its key (`clangd`) or its classic
path (`.clangd`, `tools/`).

### As a drawing

A drawing is a picture of the tree. `pk tree draw` writes the current one to
`.pk/tree.txt`; `pk tree minimal > my.tree` prints another to start from, in a
project and outside one.

```plaintext
rocket/
|-- .pk/
|   |-- projectkit/                      <kit>
|   |-- scripts/                         <scripts>
|   `-- settings/                        <helpers>
|-- code/
|   |-- include/                         <headers>
|   `-- src/                             <sources>
|-- profiles/                            <profiles>
|-- tests/                               <tests> optional
...
```

- A line ending in `<part>` places that part where the line is. Every other
  line is only a picture: renaming or moving it changes nothing.
- To move a part, put its line under another folder, or rename its folder.
- To leave an optional part out, delete its line. A required part with no
  line is an error.
- Indentation decides nesting. `|--`, `` `-- ``, `+--` and the box drawing
  characters of `tree` are all read; spacer lines with only `|` are fine.

## pk tree apply

`pk tree apply FILE|NAME` moves an existing project to another tree:

1. The new tree is checked first. A tree that cannot be used (an unknown
   part, a missing required part, two parts in one folder, a part inside the
   kit, a path outside the project) stops here with every problem listed and
   **nothing changed**.
2. The plan is shown: which folders move and what is left out.
3. Every file of every moved part is moved (a part inside another part, such
   as the kit inside `cmake/`, moves on its own). Left-out parts are deleted.
4. Files that name those paths are updated: the `CMakeLists.txt` files (module
   path, `add_subdirectory`, the `pk_create_...()` calls, which move along with
   their part), the `#include` lines, `CMakePresets.json`, the recipe's
   `exports_sources`, the CI files, the profiles (the path to the toolchain
   files), the settings files, `.gitignore`, `.clang-tidy`, the pre-commit config,
   `README.md` and `AGENTS.md`.
5. `.pk/tree.conf` is written (or removed, for the plain classic tree), and
   checked against the files.
6. In a git repository the change is one commit, `pk tree: <tree>`
   (`--no-commit` only stages it).

Going back to the tree a project had gives the same files again, byte for byte.
If anything fails on the way, every file is put back where it was. Other
files that still name an old path (your own scripts, docs) are left alone and
listed with their line numbers. Build trees remember the old paths: run
`pk rebuild` (or `pk full-clean`) before the next build.

Flags: `--layout=NAME` and `--place=PART=PATH` change the new tree, also without a
FILE or NAME, `--omit=PART,...` leaves more parts out, `--dry-run` shows the plan
only, `--yes` skips the question, `--no-commit` stages without committing.
Applying needs no uncommitted changes in the files that move. `pk tree move PART
PATH` and `pk tree layout NAME` are short for it.

A part that was left out comes back with what needs it:

| Part | What brings it back |
|------|---------------------|
| `headers`, `sources`, `apps`, `tests` | `pk add` ([`PK.md`](PK.md#adding-code)) |
| `verify-ci`, `release-ci` | `pk ci add github` |
| the others | their files, from a scratch project that has them (`pk new NAME tmp`), then `pk tree apply` with a tree that names the part |

`apply` says which parts' files are missing, and which `--omit=` works without
them.

## When a tree breaks

`.pk/tree.conf` is written by pk only, and it is always a tree that matched
the files. Two things can still go wrong, and both have one answer:

- An edited drawing does not apply: nothing changed, and the error says which
  line is wrong. `pk tree reset` redraws `.pk/tree.txt` as the tree that
  works now.
- `.pk/tree.conf` was edited by hand, or a part's folder was moved without pk:
  every pk command stops with a message instead of failing halfway.
  `pk tree check` lists what does not match; `pk tree reset` restores the last
  tree that matches the files (`.pk/tree.conf` itself, else the committed one,
  else the classic tree, else any tree `pk tree list` names). It works with
  `.pk/tree.conf` deleted or full of garbage too.

`.pk/tree.txt` is a scratch file: the template's `.gitignore` ignores it.

## How the rest of the kit reads the tree

| Reader                         | Reads                                          |
|--------------------------------|------------------------------------------------|
| CMake (`Layout.cmake`)         | `pk_tree_dir(<var> <part>)` for the creators' default folders, `deps.json`, and yours |
| `pk.py`, `verify.py`, `release.py`, `package.py`, `pk dep` | profiles, settings, apps, tests, `deps.json`, `conan.lock`, the recipe |
| `pk add`                       | where a new library, app, test or class goes   |
| the wrappers in `scripts/`     | where the kit is                               |
| the global `pk`                | where the project's `pk.py` is                 |
| `pk shell-init`'s `pk` function| where the project's `pk.py` is                 |
| `pk-setup` (GitHub)            | where the profiles, `deps.json`, `conan.lock` and the recipe are, for the Conan cache key |
| `pk sync`                      | where the kit and the scripts are             |

`pk sync` maps QCDX's paths (always the classic tree) to this project's: an
upstream change to `cmake/projectkit/X` lands in `.pk/projectkit/X`. The kit's
own docs keep naming the classic paths.
