# Stress-testing pk

`python -m pytest` tests QCDX's own code. `dev/stress.py` tests the machine it
runs on: it makes real projects, and builds, tests, runs and installs them in
the places and states people have them in. Run it from a clone:

```bash
python dev/stress.py --quick          # a few cases of most groups: a few minutes
python dev/stress.py                  # every case this machine can run: half an hour, on Windows more
python dev/stress.py shells git       # only these groups
python dev/stress.py -k "with space"  # only the cases with these words in their name
python dev/stress.py -k "full disk" -k accents  # with these or those
python dev/stress.py --list           # what there is
```

It needs Python 3.9, and tests what it finds: CMake, Ninja or make, every
compiler, shell and Python on `PATH`. A case that needs something this machine
lacks is skipped and says what. So is one marked `@new_on(...)` for a kind of system
it was never tried on, when it fails there: the lines that start with `new here|` at
the end of the output are its log, and something to look at.

Every case has a folder, a home, a `~/.pk` and a git configuration of its own
under one temporary folder, so your projects, settings and repositories are
never touched. Nothing is installed: during a run winget, brew, apt, pipx, pip
and the like only say that they don't. The PowerShell cases on Windows don't try `--install`: its
profile is yours wherever `HOME` points.

## What it tries

| Group | Cases |
| :-- | :-- |
| `paths` | project folders with spaces, accents, brackets, quotes, `&`, `%`, `$` ... in their path, very long ones, symlinks |
| `names` | projects called like a library, header, command, tool or word of a language: `string`, `cmake`, `windows`, `class`, and names with signs and digits: `my-lib`, `Notepad++`, `2048` |
| `layouts` | the code in every layout and in a dozen folders without a name for it: built, moved to the classic one, and back again to the same files |
| `code` | what `pk add` makes, in C and C++ and in every kind of project, C++ modules too; `pk watch`, `pk coverage`, `pk fuzz`, `pk bench`, `pk abi`, `pk sbom`, `pk workspace`; the tests of a cross build; two projects in one CMake build |
| `env` | variables that change what Python, CMake, Ninja or the compiler do, a missing `TMPDIR`, a bare `PATH`, a proxy that is off |
| `locale` | `C`, Turkish, Japanese and Latin-1 locales, a compiler that speaks German |
| `home` | no `HOME`, a user with no passwd entry (`docker run --user`), a home that can't be written |
| `git` | hooks that fail or run pk, signing with no key, autocrlf, worktrees, submodules, a repository another user owns |
| `files` | settings saved as UTF-16, with a byte order mark or CRLF, and every file pk reads being empty, garbage or a folder |
| `trees` | projects moved or copied after a build, half-deleted trees, tools that are gone |
| `crash` | builds stopped by Ctrl-C or killed at a random moment |
| `machine` | little memory, a full disk, a wrong clock, files dated tomorrow, a program that still runs or crashes, root's files |
| `tools` | every GCC and Clang, Visual Studio (also alone, and with its address sanitizer), generator, linker and launcher here, an old CMake, tools that are there and can't run |
| `plain` | no pk: a project's own presets with CMake and CTest alone, with three generators, a shared kit that isn't installed, and after `pk eject` |
| `mistakes` | a dozen errors in code and CMake files (a missing `)`, `std::sort` on a list, no `main()`), with each compiler, linker and build tool, in a folder with a space in its name: pk has to name each one |
| `shells` | `pk shell-init`, its completion and `--install` in every shell here |
| `terminal` | a real terminal (not on Windows): the wizard, questions, any window size, Ctrl-C and Ctrl-D, closed streams |
| `python` | every Python here, with its warnings as errors |
| `parallel` | many pk's at once: twelve new projects, four builds of one tree |
| `cwd` | a deleted current folder, the system's root, another drive |
| `matrix` | `pk new`'s choices (kind, language, layout, file endings, namespace, CI, tree, kit, generator, standards, IDE, parts left out, git) with each other |
| `flags` | `pk build`'s flags with each other: types, libraries, LTO, sanitizers, coverage, compilers |
| `commands` | every command in an empty folder, a plain CMake project and three kinds of QCDX project; a build of adopted and ejected ones |
| `conan` | with `--conan`: packages installed from ConanCenter (downloads) |
| `fuzz` | random command lines, 200 unless `--fuzz=N` says otherwise; `--seed=N` repeats a run |

## The rules

Whatever a case is about, every pk command it runs has to keep to these:

- no Python traceback or warning, and no hang;
- an exit code pk documents: 0, 1, 2, 130 (Ctrl-C) or 141 (a closed pipe);
- when it fails, an error code and a fix (`error[PK401]: ...`, `fix ...`).

## When something fails

The end of the run lists each failed case with the reason and its
`stress.log`: every command the case ran, where, and all of its output. Its
folder is kept, so the project it failed in is there to look at.

```bash
python dev/stress.py -k "br[ack]et" --keep    # that case again, and keep its folder
python dev/stress.py --report=stress.md       # the results as a file (.json: every case)
```

Ctrl-C stops the run at once and shows the results until then.

A failure is a bug in QCDX: an [issue](https://github.com/cooldood155/QCDX/issues)
with the log is welcome.

| Option | |
| :-- | :-- |
| `-j N` | cases at once (half the processors) |
| `--pk=pk_dev` | an installed pk instead of the clone's |
| `--dir=DIR` | where to work (`PK_STRESS_DIR`, else a new temporary folder) |
| `--minutes=N` | start no more cases after N minutes |
| `--timeout=N` | a command that runs for N seconds hangs, and the case fails (300) |
| `PK_STRESS_PYTHONS` | more Pythons to try, separated like `PATH` |

## On GitHub

`.github/workflows/stress.yml` runs it on Ubuntu, macOS 15 and 26 and Windows
(from PowerShell, cmd, Git Bash and MSYS2) and in containers of other
distributions. It starts by hand (Actions, stress, Run workflow) and once a
week, never on a pull request: it is there to notice what a new CMake, compiler,
shell or Python changes. When GitHub has no machine for one of its jobs (an
arm64 Mac, mostly), `retry.yml` runs that job again until there is one, every
second time on the other kind of Mac. A distribution whose packages don't
install gets a new container up to three times, and openSUSE takes them from the
server its mirrors copy then. When a job is red because of its packages, its
error says that pk wasn't tested; run it again later (Re-run failed jobs).

## Adding a case

A case is a function with a `Box`: a folder, home and environment of its own.
`box.pk()` runs pk and holds it to the rules, `box.new()` makes a project,
`box.copy()` copies one other cases use too, and `box.cycle()` builds, tests
and runs it, then builds again to see that nothing is left to do.

```python
@case("git", "a repository with no commits")
def git_empty(box: Box) -> None:
    needs("git")
    project = box.copy()
    git(box, "init", "-q", cwd=project)
    box.cycle(project)
    box.pk("sync", "-n", cwd=project, error="PK800")
```

`quick=True` puts it in `--quick`, `alone=True` runs it with nothing next to
it. A fixed bug also gets a unit test in `tests/`, which CI runs on every pull
request.
