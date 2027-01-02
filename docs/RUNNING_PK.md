# Running pk from anywhere

There are two different ways `pk` is run:

- **As a command** from the `qcdx` package. The installer puts a `pk`
  executable on the system's `PATH`, allowing it to work from every shell: bash,
  zsh, PowerShell, cmd, MSYS2, etc. The **same command** is also installed as
  `qcdx`; the two are identical, and `qcdx` is the name `uvx qcdx` and
  `pipx run qcdx` look for when running QCDX without installing it.
- **As a script** inside every QCDX kitted project, at `scripts/pk.py`. Nothing
  needs to be installed besides Python, and it only works inside that project.

The installed command knows where it runs:

| Where you run it | What `pk` does |
| --- | --- |
| Outside any project | `pk new`, `pk adopt`, `pk list`, `pk workspace`, `pk tree`, `pk config`, `pk kit`, `pk shell-init`, `pk explain`, `pk cmake-dir`, `pk --version` and `pk help` |
| Anywhere inside a project | runs that project's own `scripts/pk.py` (wherever its tree puts the scripts) with the same arguments |

Inside a QCDX project, the pk version the project vendors is the version
used (`pk new`, `workspace`, `config`, `kit`, `adopt`, `eject`, `cmake-dir` and `--version`
are the exceptions: they are always the installed QCDX's). Upgrading QCDX does
not change your existing projects: `pk sync` inside of that project does, when
asked for.

Pick the section that matches how you want to use/install QCDX:

| How you got QCDX | Section |
| --- | --- |
| `pk` command works everywhere | [1. Install from PyPI](#1-install-from-pypi) |
| Working on QCDX, from a clone | [2. Install from a clone](#2-install-from-a-clone) |
| Python Zip Application (`pk.pyz`) | [3. Run the single-file pk.pyz](#3-run-the-single-file-pkpyz) |
| No install / just testing | [4. Use the project's own script](#4-use-the-projects-own-script) |

Then [completion](#completion-and-pk-in-your-shell), for any of them.

*Every section requires Python 3.9 or newer.*

## 1. Install from PyPI

This is the recommended way. Use one of the three installers below and then
follow [Make sure your shell finds pk](#make-sure-shell-finds-pk).

### pipx (recommended)

pipx installs `pk` into its isolated environment, never conflicting with
packages of your other Python projects.

*On Windows, run `py -m pipx` instead of `pipx` until the `ensurepath` command
has been executed and has taken effect.*

```bash
pipx install qcdx
pipx ensurepath # Ensure directories necessary for pipx operation are in your
                # PATH environment variable.
```

If **you don't have pipx** yet:

| Platform (common shell) | Command |
| --- | --- |
| Windows (PowerShell) | `py -m pip install --user pipx` |
| MSYS2 (UCRT64) | `pacman -S mingw-w64-ucrt-x86_64-python-pipx` |
| macOS (zsh) | `brew install pipx` |
| Debian / Ubuntu (bash) | `sudo apt install pipx` |
| Fedora (bash) | `sudo dnf install pipx` |

QCDX needs Conan, CMake and Ninja to be able to build anything. On a machine
that has none of them yet, the `tools` extra installs them alongside `pk` (you
still need compiler(s)):

```bash
pipx install "qcdx[tools]"
```

*Tools* already on the system are used before the ones the extra brings, unless
they are too old (CMake before 3.25, Conan before 2.4). On MSYS2, install CMake
and Ninja with pacman and leave the extra out: PyPI has no CMake or Ninja built
for MSYS2's Python.

**Update or remove** it later:

```bash
pipx upgrade qcdx
pipx uninstall qcdx
```

### uv

```bash
uv tool install qcdx
uv tool update-shell
```

Update via `uv tool upgrade qcdx`.

### pip

Only use plain pip when you can't use pipx or uv. A user install will share its
environment with every package installed the same way on the system.

```bash
python -m pip install --user qcdx
```

pip will not add its scripts directory to `PATH`. Find it with:

```bash
python -m site --user-base
```

The `pk` executable is in the `Scripts` folder (Windows) or the `bin` folder
(macOS and Linux) under the printed path. Add that folder to `PATH` as shown
in [Make sure shell finds pk](#make-sure-shell-finds-pk).

## 2. Install from a clone

For working on QCDX. The editable install runs the code in your clone; all
changes take effect instantly.

### Next to the released pk: pk_dev (recommended)

Keep the released `pk` from PyPI for real work and install the clone as
`pk_dev`. pipx's `--suffix` renames the clone's commands, so both are
installed side by side:

```bash
git clone https://github.com/cooldood155/QCDX.git
cd QCDX
pipx install qcdx                      # the released pk
pipx install -e . --suffix=_dev        # this clone, as pk_dev and qcdx_dev
```

```bash
pk --version        # QCDX 0.4.0
pk_dev --version    # QCDX 0.4.0 (source: /path/to/QCDX)
pk_dev new probe    # a project from the clone's template and kit
```

Inside a project, `pk_dev build` runs the *project's* vendored kit like `pk
build` does; messages and fixes name `pk_dev`. To try the clone's kit on a
project, `pk_dev sync --from /path/to/QCDX` brings it in (see
[`PK.md`](../cmake/projectkit/docs/PK.md#sync-kit-updates-from-the-template)).

Remove it with `pipx uninstall qcdx_dev`.

### Instead of the released pk

```bash
git clone https://github.com/cooldood155/QCDX.git
cd QCDX
pipx install -e .
```

If `pk` is already installed from PyPI, pipx keeps the existing one and does
not install the clone. Replace it with:

```bash
pipx install -e . --force
```

Moving or deleting the clone will then break `pk` (or `pk_dev`) until you
install it again.

## 3. Run the single-file pk.pyz

Every [GitHub release](https://github.com/cooldood155/QCDX/releases) has
`pk.pyz`, which is all of QCDX in one file, needing nothing besides a Python
interpreter. It's the quickest way to create a project, just calling it like a
normal python script:

```bash
python pk.pyz new myproject
```

To run it as `pk` from anywhere on macOS and Linux, copy it into a folder on
(or added to) your `PATH`:

```bash
install -m 755 pk.pyz ~/.local/bin/pk
```

On Windows, Python does not run a `.pyz` file by its bare name from every
shell. Use [pipx](#pipx-recommended) there to get `pk` everywhere.

## 4. Use the project's own script

Every QCDX kitted project has `scripts/pk.py`. Without a project yet, one must
be created (shown how without installing QCDX below) in any of these ways:

```bash
gh repo create myproject --template cooldood155/QCDX-template --public --clone

# or

uvx qcdx new myproject       # uv: runs QCDX without an install

# or

pipx run qcdx new myproject  # pipx: the same as uvx
```

Without the GitHub CLI you can just press **Use this template** on the
[QCDX-template](https://github.com/cooldood155/QCDX-template) page and clone
the new repository.

Then run `scripts/pk.py` from the project root:

```bash
./scripts/pk.py build # bash, zsh, MSYS2
```

```powershell
python scripts\pk.py build  # PowerShell, cmd
```

To type `pk` instead of invoking the project's Python script directly, install
the [shell function](#completion-and-pk-in-your-shell). With no pk installed it
runs the nearest `scripts/pk.py` above the CWD, allowing `pk` to work anywhere
inside any QCDX project. Outside of a project it finds nothing to run and
reports an error.

## Completion, and pk in your shell

`pk shell-init --install`, once, in the shell you use:

```bash
pk shell-init --install                       # pk is installed
./scripts/pk.py shell-init --install          # it isn't: from inside any QCDX project
```

```powershell
python scripts\pk.py shell-init --install     # the same in PowerShell
```

It knows bash, zsh, fish, nushell, PowerShell (5.1 and 7) and the plain `sh` of
dash, ksh, mksh and BusyBox. Every new shell then has `pk` with tab completion
for commands, flags, build types and app names (`sh` has no completion). It
saves a script in `~/.pk/shell/` and adds the line that loads it to the
shell's own file; what goes where is in
[`PK.md`](../cmake/projectkit/docs/PK.md#in-your-shell). In a project made
before QCDX 0.6 that project's older pk answers, so run it from outside any
project.

It works next to the installed command: `pk` is the one on `PATH` when there is
one, and a project's `scripts/pk.py` when there is none. cmd, elvish, xonsh and
tcsh run the installed `pk` as it is, without completion.

If PowerShell refuses to load your profile, you may need to allow local scripts
for your user:

```powershell
Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
```

A `~/.pk.bash` or `$HOME\.pk.ps1` from an older QCDX's instructions keeps
working; to switch, delete it and its line in `~/.bashrc` or `$PROFILE`, then
run the above.

## Several projects at once

`pk workspace` runs a command in all the projects below a folder, what the others
need first, and lets them use each other without a release in between:

```bash
cd ~/work                        # the folder above your projects
pk workspace init                # once: finds the projects in it
pk workspace build               # any command of a project, in each of them
pk workspace list                # which uses which, and their kit versions
pk workspace sync                # their kits to this pk's version
```

It is always the installed pk's command, and `pk build` in one of the projects
takes the others from their folders with or without it:
[Workspaces](../cmake/projectkit/docs/PK.md#workspaces).

## Per-user defaults

`pk config` keeps defaults for `pk new` in `~/.pk/config` (`PK_HOME` moves
`~/.pk`). Flags given to `pk new` always win.

```bash
pk config set new.license MIT
pk config set new.author "Evan R. Reumann <evanrileyreumann@gmail.com>"
pk config set new.url "https://github.com/cooldood155/{name}"
pk config set new.tree minimal
pk config set new.cxx-std 20
pk config set new.layout merged        # headers next to their sources
pk config set new.ide vscode           # VS Code's files in every new project
pk config set new.ci gitlab            # GitLab's CI file instead of GitHub's
pk config set new.vcs none             # no git repository
pk config set new.presets "{os}-{arch}-{compiler}-{type}"   # linux-x86_64-gcc-debug
pk config                         # every setting, and the file's path
pk config get new.tree            # one value (exit 1 when unset)
pk config unset new.tree          # back to pk's own default
pk config --help                  # every key and the values it takes
```

| Key | Same as |
| --- | --- |
| `new.kind` | `pk new --kind=`: `full`, `library`, `header-only` or `app` |
| `new.lang` | `pk new --lang=`: `c++` or `c` |
| `new.ext` | `pk new --ext=`: `hpp/cpp`, `h/cpp`, `hh/cc`, ... |
| `new.namespace` | `pk new --namespace=`; `{name}` becomes the project's name: `acme::{name}` |
| `new.tree` | `pk new --tree=` |
| `new.layout` | `pk new --layout=`: `classic`, `single`, `flat`, `merged`, `libs`, `tiny` or yours |
| `new.place` | `pk new --place=` (a comma separated list: `tests=test,sources=src/.`) |
| `new.omit` | `pk new --omit=` (a comma separated list) |
| `new.author` | `pk new --author=` |
| `new.license` | `pk new --license=` |
| `new.url` | `pk new --url=`; `{name}` becomes the project's name |
| `new.version` | `pk new --version=` |
| `new.git` | `on` or `off`; `pk new --git` / `--no-git` |
| `new.vcs` | `pk new --vcs=`: `git` or `none` |
| `new.cxx-std` | `pk new --cxx-std=` |
| `new.modules` | `on` or `off`; `pk new --modules`: the sample library as a C++ module |
| `new.cross` | `pk new --cross=`: the cross targets (a comma separated list), or `none` |
| `new.presets` | `pk new --presets=`: what the CMake presets are called, `{os}-{arch}-{compiler}-{type}` for one |
| `new.c-std` | `pk new --c-std=` |
| `new.deps` | `pk new --deps=`: `conan`, `vcpkg`, `fetch`, `cpm`, `xrepo`, `system`, `conda`, `spack` or `none` |
| `new.generator` | `pk new --generator=` |
| `build.toolchain` | `pk build --toolchain=` for every project (a project's `PK_TOOLCHAIN` and the flag win) |
| `new.tests` | `pk new --tests=`: `catch2`, `gtest`, `doctest`, `boost` or `none` |
| `new.kit` | `pk new --kit=`: `vendored` (a copy in each project), `shared`, or a kit `pk kit list` shows |
| `new.ide` | `pk new --ide=`: `vscode`, `vs` or both, comma separated |
| `new.ci` | `pk new --ci=`: `github`, `gitlab`, `azure` (comma separated), or `none` |

`pk config set` refuses a value nothing can use (a tree, kit or generator there
is none of), and says when the compiler of `build.toolchain` isn't here.

The file is one `KEY=value` per line, with `#` comments, so it can be edited
by hand or shared by a team. A wrong line never stops `pk new`: it is skipped
with a warning, and `pk config` marks it.

## Make sure shell finds pk

`pipx ensurepath` and/or `uv tool update-shell` add the install folder to your
user `PATH`. Open a **new** terminal after this is done; an already opened
terminal will keep its old `PATH`.

### Windows PowerShell and cmd

Nothing else to do after a new terminal. To see the folder pipx uses:

```powershell
pipx environment --value PIPX_BIN_DIR
```

### MSYS2

MSYS2 does not read the Windows `PATH` by default, and it does not see the
directory `ensurepath` added. Add it to `~/.bashrc` if needed:

```bash
if [[ ":$PATH:" != *":$(cygpath -u "$USERPROFILE")/.local/bin:"* ]]; then
    export PATH="$(cygpath -u "$USERPROFILE")/.local/bin:$PATH"
fi
```

Then reload it:

```bash
source ~/.bashrc
```

This is the pipx default directory. If `pipx environment --value PIPX_BIN_DIR`
prints a different path use that one instead.

### macOS and Linux

Nothing else to do after a new terminal. pipx and uv install into
`~/.local/bin`, which `ensurepath` and `update-shell` already add to the
shell's startup file.

## Check it works

### Installed command (sections 1 to 3)

Run the check from a folder outside any project. `pk --version` should print
`QCDX` and it's version:

```bash
cd ~
type -a pk  # (bash, zsh, MSYS2) list every pk in order of 'execution'
pk --version
```

```powershell
Set-Location $HOME
Get-Command pk -All | Format-Table CommandType, Source
pk --version
```

```bat
cd /d %USERPROFILE%
where pk
pk --version
```

### Project script (section 4)

The project's `scripts/pk.py` has no `--version` option or `new` command. Check
it via `status` instead:

```bash
pk status               # anywhere within project
./scripts/pk.py status  # from the project root
/path/to/project/scripts/pk.py status  # from anywhere
```

```powershell
pk status                   # anywhere within project
python scripts\pk.py status # from the project root
python C:\path\to\project\scripts\pk.py status  # from anywhere
```

`scripts/pk.py` always works on the project it belongs to, no matter where it
is executed from. The shell function is **different**: without an installed pk
it searches upward from the current directory for `scripts/pk.py`, and then
only works within a project.

`status` prints the project name, its path and prefix, and its build trees.
With the shell function, `type -a pk` shows `pk is a function`. PowerShell gets
one only where no `pk` is installed (`Get-Command pk` then shows `Function`).

## Troubleshooting

**`pk: command not found` right after installing.** The terminal was open
before the install. Close it and open a new one. In MSYS2, follow the
[MSYS2](#msys2) steps above if it still fails.

**`type -a pk` says `pk is a function`, after installing the command.** That is
fine: `pk shell-init`'s function runs the installed pk, and a project's
`scripts/pk.py` only when there is none. A function from before QCDX 0.6 hides
the installed command, though. Remove the line that loads `~/.pk.bash` from
`~/.bashrc` (or the `.pk.ps1` line from your PowerShell `$PROFILE`), open a new
terminal and run `pk shell-init --install` once. Run it outside of any project,
because an older project's own pk has no `--install`.

**`Python was not found; run without arguments to install from the Microsoft
Store`.** Windows' `python` is a stub until a Python is installed: `winget install
Python.Python.3.13`, then open a new terminal. With the installer from python.org
`py` works as well: `py scripts\pk.py`.

**`pk run -- --help` prints pk's help in PowerShell.** The function is an older
one: `pk shell-init --install` once, outside of any project, and open a new
terminal.

**`Permission denied ... it belongs to root` (PK215).** pk ran with `sudo` once, or
in a container, so the build trees are root's. The error has the `chown` that
gives them back. pk never needs `sudo`.

**`pk` works in one shell but not another.** Each Python installs into its own
folders. `pk` installed with MSYS2's Python is not visible to PowerShell, and
the reverse. Install it with the Python of the shell you use most, and add its
folder to the other shells `PATH`.

**`pk` says a command needs a project.** You attempted to run a project command
outside of a project. `cd` into one, or create one via `pk new NAME`.

**`pk` broke after moving a clone.** An editable install points at the
clone's folder. Run `pipx install -e . --force` from its new location.

**`pk` cannot find CMake (or Ninja, Conan, clang-format) that is installed.**
pk looks on `PATH` and where installers usually put them; `pk doctor` shows
where it found each one. Point it at the program with `PK_CMAKE=/path/to/cmake`
(`PK_NINJA`, `PK_CONAN`, `PK_CLANG_FORMAT`, ...): see
[Tools](../cmake/projectkit/docs/PK.md#tools).

**error PK206 after cloning a project.** The project is on a shared kit
(`.pk/kit.conf`) this machine does not have yet: `pk kit install` in the project
installs that one ([`KIT.md`](../cmake/projectkit/docs/KIT.md)). Plain CMake
downloads it by itself and only stops when it can't.

**error PK402, nothing can be downloaded.** The message names the server. On a
network with a proxy, the proxy's address goes in `HTTPS_PROXY`; what else
each tool reads, and how to work without a network, is in
[`PK_DEP.md`](../cmake/projectkit/docs/PK_DEP.md#behind-a-proxy-offline-or-with-a-mirror).

**A shared kit project changed after editing a pk_dev clone.** A kit in
`~/.pk/kits` is a copy made when it was installed. `pk_dev kit install --force`
copies the clone's kit again.
