# The kit: in the project, or shared

*Where a project's kit (ProjectKit: the CMake modules, `pklib/`, the docs)
comes from, and the `pk kit` commands that move it.*

A project made with `pk new` has its own copy of the kit, in
`cmake/projectkit/` (or wherever its tree puts it): about 1 MB in every
project, kept up to date with `pk sync`. That is a **vendored** kit, and
still the default.

A project can instead be on a **shared** kit: the kit is installed once per
machine, in `~/.pk/kits/`, and every project on it uses that one copy. The
project then holds no kit at all, only `.pk/kit.conf` naming the kit, and
the few kit files you pulled in to change.

```bash
pk kit share            # this project: vendored -> shared
pk new demo --kit=shared
pk config set new.kit shared    # every new project
```

Everything pk does works the same on both. The difference is what is in the
repository: a shared project's history holds no kit, and moving every project
to a newer kit is `pk kit use VERSION` in each, not a `pk sync` merge.

- [The kits on this machine](#the-kits-on-this-machine)
- [Where a shared kit comes from](#where-a-shared-kit-comes-from)
- [Changing a shared kit](#changing-a-shared-kit)
- [Saved kits](#saved-kits)
- [CI and other machines](#ci-and-other-machines)
- [Adopting and ejecting](#adopting-and-ejecting)
- [Files](#files)

## The kits on this machine

```text
~/.pk/kits/                  PK_KITS moves it (default: $PK_HOME/kits)
  stock/0.5.0/               the kit of a QCDX release, exactly as it ships
  saved/mykit/               a kit you saved ('pk kit save mykit')
    kit.json                 kind, version, what it was made from, a hash of its files
    cmake/projectkit/        the kit itself
    cmake/QCDXConfig.cmake   the CMake package files
    scripts/pk.py ...        the launchers a project on it gets
    .github/actions/pk-setup/
```

| Command | What it does |
| :-- | :-- |
| `pk kit list [--check]` | every kit here, its size, how many known projects use it (`--check`: still as installed) |
| `pk kit install` | the kit the project you are in names, else this QCDX's own, as `stock/<its version>` |
| `pk kit install VERSION` | another release's, downloaded from PyPI and checked against PyPI's sha256 (`PK_KIT_INDEX` names a mirror) |
| `pk kit install --from=PATH [--as=NAME]` | from a QCDX checkout, a QCDX wheel or sdist, or a `pk kit export` archive |
| `pk kit remove KIT... [--force] [--yes]` | deletes kits; refuses one a known project uses unless `--force` |
| `pk kit prune [--dry-run] [--yes]` | deletes the stock kits no known project uses (this QCDX's own stays) |
| `pk kit check [KIT...]` | compares each kit with the hash it was installed with |
| `pk kit path KIT` | prints where it is (`-DPK_KIT=$(pk kit path 0.5.0)`) |
| `pk kit export KIT [FILE.zip]` / `pk kit import FILE [--as=NAME]` | a kit to another machine |

KIT is a version (`0.5.0`, a stock kit) or the name of a saved kit. "Known
projects" are the ones `pk list` shows. Kits in the store are never edited:
`pk kit check` notices when one was (error PK212), and `pk kit install
--force VERSION` writes a stock kit again.

Only kits that know about sharing can be shared: the kits of QCDX releases
after 0.4.0. A project with an older kit runs `pk sync` first.

## Where a shared kit comes from

`.pk/kit.conf` names the kit:

```text
kit = 0.5.0
```

pk (the launchers in `scripts/`) and CMake (`.pk/kit.cmake`) both look for it
in this order:

1. `-DPK_KIT=DIR` (CMake only): a kit anywhere, as it is
2. `$PK_KITS`, else `$PK_HOME/kits`, else `~/.pk/kits` (`%USERPROFILE%\.pk\kits`
   on Windows)

When it is not there, pk stops with error PK206 and the command that installs
it. The global `pk` installs its own version's kit by itself the first time a
project on it runs.

CMake can do without: for a release's kit it downloads that release from
GitHub into the build tree, once (`build/native-debug/pk-kit-0.5.0/`), so
`cmake --preset native-debug` works on a machine that has never had pk. These
change that, as `-D` options or environment variables:

| Variable | Does |
| :-- | :-- |
| `PK_KIT_URL` | downloads from somewhere else: the folder `v0.5.0.tar.gz` is in, or an archive itself (`.tar.gz`, `.tgz`, `.zip`). `file://` works too |
| `PK_KIT_DOWNLOAD=OFF` | never downloads: PK206 again |

A kit you saved yourself (`kit = mykit`) is on no server. Give it to others
with `pk kit export`, or move its changes into the project with
`pk kit pull --changes`.

## Changing a shared kit

The kit in the store is shared, so it is never changed in place. Instead, pull
the files to change into the project. They sit where a vendored kit would be
(`cmake/projectkit/` in the classic tree), and are laid over the shared kit
wherever it is used. pk and the launchers compose the kit into `build/pk-kit/`,
and CMake into each build tree's `pk-kit/`. That's only done again when a pulled
file or the kit under it changed.

| Command | What it does |
| :-- | :-- |
| `pk kit` | the kit, and the pulled files (changed or not) |
| `pk kit pull PATH...` | copies files or folders of the kit into the project: `pk kit pull Dependencies.cmake scripts/pklib/readers` |
| `pk kit pull --all` | the whole kit (it stays shared: only the files differing matter) |
| `pk kit diff [PATH...]` | what the pulled files change, as a diff against the kit |
| `pk kit drop [PATH...]` | removes pulled files again (all without PATH) |
| `pk kit use KIT` | moves the project to another kit; pulled files stay, and the ones the new kit has different are listed |
| `pk kit vendor` | the whole kit back into the tree (with the pulled files' changes), shared no more |

Whenever a command would lose changes (dropping changed files, sharing a
vendored kit someone changed), it asks what to do with them, or without a
terminal stops with error PK207 and the choices:

- `--save=NAME` saves the kit with the changes as a kit of your own and moves
  the project onto it
- `--keep` (`pk kit share`) keeps the changed files in the project, pulled
  over the shared kit
- `--discard` drops them

## Saved kits

`pk kit save NAME` saves the kit the project runs, changes included, as
`~/.pk/kits/saved/NAME`, for other projects to use instead of forking QCDX:

```bash
pk kit save mykit --use            # this project moves onto it too
pk new other --kit=mykit
pk kit use mykit                   # in another project
pk kit pull --changes              # back: its changes into the project, on the stock kit
```

A saved kit remembers the stock kit it was made from (`pk kit list` shows
it). `--force` saves over one; `--description=TEXT` says what it is for.

## CI and other machines

A stock kit installs anywhere QCDX does. On another machine that is

```bash
pip install qcdx              # in a virtual environment, or pipx install qcdx
python -m qcdx kit install    # in the project: the kit .pk/kit.conf names
```

The CI files `pk new` and `pk ci` write do it for a project with `.pk/kit.conf`
([`CI.md`](CI.md)). On GitHub the `pk-setup` action has it; jobs of your own that
only run the kit's scripts use it as

```yaml
- if: hashFiles('.pk/kit.conf') != ''
  uses: ./.github/actions/pk-setup
  with:
    kit-only: 'true'
```

(the release workflow of a new project does). `pk kit share` notes jobs
that run the kit's scripts and don't install the kit first.

A saved kit only exists where it was saved. For CI, or anyone else, either
`pk kit export` it and `pk kit import` it there, or run `pk kit pull --changes`.
That puts the saved kit's changes into the project as pulled files, and moves
the project onto the stock kit they were made on, which installs anywhere.

## Adopting and ejecting

`pk adopt [DIR]` makes an existing CMake project a QCDX project. It leaves the
project's code and CMake files as they are, and adds what pk needs next to them:
`CMakePresets.json`, `deps.json`, `scripts/` with pk's settings, `profiles/`,
`cmake/toolchains/`, the kit, and the format and editor files the project has
none of. It also adds two lines after `project()` that load the kit, which is
what lets new code use the `pk_*` functions. Dependencies stay the project's own
(`--deps=system`); `--deps=conan`, `vcpkg`, `fetch`, `cpm`, `xrepo`, `conda` or
`spack` moves them to deps.json. It refuses where a file of the project's own is
where pk's goes (a `CMakePresets.json`: rename yours to
`CMakeUserPresets.json`), and records what it added in `.pk/adopted.json`.

`pk eject` makes a QCDX project a plain CMake project: no pk, no pk scripts,
no kit to keep in sync. The kit's CMake modules (the `pk_*` functions; none of
pk's Python) move to `cmake/modules/` (`--into=DIR`) and are the project's own
from then on; `scripts/`, pk's settings, `.pk/`, `pk-setup`, the CI files that
run pk's scripts and `AGENTS.md` go. CMakeLists.txt, the presets, the recipe,
deps.json and the profiles stay, and `README.md` gets the commands that build
without pk in the place of pk's. Commit first: git is how to undo it.

On a project made with `pk adopt`, eject leaves no trace of pk. The project is
byte for byte what it was before adopt, line endings included. What pk's
commands made since (build trees, `stage/`, the presets Conan writes, clangd's
cache) goes too. Folders and files the project had before stay. `CMakeLists.txt`
and `.gitignore` go back exactly as they were unless you changed them since;
then only adopt's lines come out. Once the project's own CMake calls `pk_*`
functions, those calls need them: eject then keeps only the kit's CMake modules,
in `cmake/modules/`, and points adopt's lines at them.

## Files

| File | Written by | What it is |
| :-- | :-- | :-- |
| `.pk/kit.conf` | `pk kit` | the shared kit the project is on; commit it |
| `.pk/kit.cmake` | `pk kit` | finds that kit for CMake (`PK_KIT_DIR`); commit it |
| `build/pk-kit/` | pk, the launchers | the shared kit with the pulled files laid over it |
| `build/<tree>/pk-kit/` | `.pk/kit.cmake` | the same, for CMake |
| `.pk/adopted.json` | `pk adopt` | what adopt added, for `pk eject` |
| `~/.pk/kits/` | `pk kit` | the kits of this machine |

The root `CMakeLists.txt` of a shared project includes `.pk/kit.cmake` and puts
`${PK_KIT_DIR}` on `CMAKE_MODULE_PATH` where a vendored one names its kit
folder. `pk kit share` and `pk kit vendor` switch between the two. The recipe
exports `.pk/kit.conf` and `.pk/kit.cmake` while it is shared.
