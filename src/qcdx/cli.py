"""The global 'pk' command.

Outside a project it creates one ('pk new'). Inside a project every command
runs that project's own scripts/pk.py, so the kit version the project
vendored decides what 'pk build' does, never the installed QCDX version.
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional

# Only what every run needs; the commands import their modules when they run.
from . import errors, registry, resources, system
from .layout import project_script, tree_part
from .errors import _ensure_utf8

HELP = """\
pk - QCDX {version}: create and build C and C++ projects with CMake and Conan

usage:
  pk new NAME [DIR] [flag...]   create a project ('pk new --help')
  pk list [--prune]             every project pk knows, --prune refreshes it,
                                removing old projects
  pk tree [NAME|FILE]           the trees and layouts 'pk new --tree=' and
                                '--layout=' take, or one of them drawn (to copy
                                and edit: pk tree minimal > my.tree)
  pk workspace [COMMAND]        projects side by side, worked on as one: init, add, list,
                                build, test, ... ('pk workspace --help')
  pk config [get|set|unset] ... per-user defaults for 'pk new' ('pk config --help')
  pk kit [COMMAND]              kits installed once and shared by projects: list,
                                install, share, pull, save, ... ('pk kit --help')
  pk adopt [DIR]                make an existing CMake project a QCDX project
  pk eject                      make this QCDX project a plain CMake project, without
                                pk, its scripts or the kit
  pk shell-init [SHELL] [--install]
                                completion for bash, zsh, fish, nushell and PowerShell
  pk cmake-dir                  print the QCDX CMake package directory, for
                                -DQCDX_DIR=... or CMAKE_PREFIX_PATH
  pk explain [CODE]             what an error code (error[PK401]) means and how
                                to fix it; --list lists them all
  pk --version                  QCDX version, and the kit version of this project

Inside a project every other command (build, run, test, sync, ...) runs the
project's own scripts/pk.py; 'pk help' there lists them all.{where}"""


# These need no folder to work in.
ANYWHERE = ("", "help", "-h", "--help", "--version", "-V", "-version", "version", "config", "cmake-dir", "explain",
            "list", "shell-init", "__words")


def self_name() -> str:
    """The name pk was run as: pk, or pk_dev for an editable install made
    with 'pipx install --suffix=_dev -e .', so messages name the right one."""
    name = os.path.splitext(re.split(r"[\\/]", sys.argv[0] or "")[-1])[0]
    return name if re.fullmatch(r"(pk|qcdx)(_\w+)?", name) else "pk"


def where_installed() -> str:
    root = resources.source_root()
    return f" (source: {root})" if root is not None else ""


def find_project(start: Path) -> Optional[Path]:
    for directory in (start, *start.parents):
        if (directory / "CMakePresets.json").is_file() and project_script(directory).is_file():
            return directory
    return None


def project_kit_version(project: Path) -> str:
    ref = resources.kits().shared_ref(str(project)) if (project / ".pk" / "kit.conf").is_file() else ""
    if ref:
        kits = resources.kits()
        found = kits.find(ref)
        if not found:
            return f"{ref} (shared, not installed)"
        version = kits.version_of(kits.body(found))
        return f"{version} (shared)" if version == ref else f"{ref} (shared, {version})"
    try:
        return (tree_part(project, "kit", "cmake/projectkit") / "VERSION").read_text(encoding="utf-8").strip()
    except OSError:
        return "unknown (older than 0.1.0)"


def tool_path(env: dict) -> None:
    """Append this Python's scripts folder to PATH, as a fallback.

    pipx and uv keep a package's dependencies in a private environment, so
    the conan, cmake and ninja of "qcdx[tools]" are only reachable this way.
    Appended, not prepended: tools the user installed always win.
    """
    folder = os.path.dirname(os.path.abspath(sys.executable))
    found = [name for name in ("conan", "cmake", "ninja")
             if any(os.path.isfile(os.path.join(folder, name + ext)) for ext in ("", ".exe"))]
    paths = env.get("PATH", "").split(os.pathsep)
    if found and folder not in paths:
        env["PATH"] = os.pathsep.join([*paths, folder])


def project_env(project: Path) -> Dict[str, str]:
    """What the project's own pk.py runs with; its shared kit is there afterwards."""
    if (project / ".pk" / "kit.conf").is_file():
        # A project on this QCDX's own shared kit gets it installed the first time.
        kits = resources.kits()
        ref = kits.shared_ref(str(project))
        if ref == resources.version() and not kits.find(ref):
            from . import kit

            try:
                path = kit.install_own()
                sys.stderr.write(f"pk: installed kit {ref} in {kit.short(path)} (this project shares it)\n")
            except (OSError, kits.KitError) as error:
                if not kits.find(ref):  # another pk may have installed it meanwhile
                    sys.stderr.write(f"pk: could not install kit {ref}: {error}\n")
    env = dict(os.environ, PK_SELF_NAME=self_name(), PK_QCDX_VERSION=resources.version())
    kit = str(resources.kit_root())
    if os.path.isdir(kit):
        env["PK_QCDX_KIT"] = kit  # what 'pk sync' takes the kit from without git
    tool_path(env)
    return env


def exit_code(status: int) -> int:
    if status < 0:
        return 128 - status  # stopped by a signal, as a shell says it
    return status - (1 << 32) if status >= 1 << 31 else status  # one of Windows' exception codes


def delegate(project: Path, argv: List[str]) -> int:
    if argv[:1] != ["__words"]:
        registry.remember(project)
    env = project_env(project)
    script = str(project_script(project))
    if os.environ.get("PK_SUBPROCESS") != "1" and "pklib" not in sys.modules:
        return run_here(script, argv, env)
    import subprocess

    try:
        return exit_code(subprocess.call([sys.executable, script, *argv], env=env))
    except KeyboardInterrupt:
        return 130


def run_here(script: str, argv: List[str], env: dict) -> int:
    """Runs the project's pk.py in this Python instead of a second one (a
    Python start saved on every command). It is the same as running it:
    its own sys.argv, environment and __main__; PK_SUBPROCESS=1 runs it in a
    process of its own instead."""
    import runpy

    os.environ.clear()
    os.environ.update(env)
    sys.argv = [script, *argv]
    try:
        runpy.run_path(script, run_name="__main__")
    except SystemExit as stop:
        code = stop.code
        if code is None:
            return 0
        if isinstance(code, int):
            return code
        sys.stderr.write(f"{code}\n")
        return 1
    except KeyboardInterrupt:
        return 130
    return 0


def list_projects(argv: List[str]) -> int:
    """'pk list' outside a project: every project known to QCDX pk, most
    recently used (by the global pk) listed first."""
    prune = False
    for arg in argv:
        if arg == "--prune":
            prune = True
        else:
            errors.report("PK102", f"pk list: unknown argument {arg}", fixes=["pk list [--prune]"])
            return 2
    try:
        projects = registry.load()
    except registry.RegistryError as error:
        errors.report("PK905", f"pk list: {error}", fixes=[f"delete {registry.registry_file()}; running pk "
                                                           "inside a project adds it again"])
        return 1

    missing = [entry["path"] for entry in projects if not registry.exists(Path(entry["path"]))]
    if prune and missing:
        registry.forget(missing)
        for path in missing:
            print(f"forgot {path}")
        projects = [entry for entry in projects if entry["path"] not in missing]
        missing = []
    if not projects:
        print(f"no projects yet: 'pk new NAME' creates one, running pk inside a project adds it\n"
              f"(registry: {registry.registry_file()})")
        return 0

    rows = []
    for entry in sorted(projects, key=lambda item: item.get("last_used", ""), reverse=True):
        path = Path(entry["path"])
        if entry["path"] in missing:
            rows.append(("(missing)", "", entry.get("last_used", "")[:10], entry["path"]))
        else:
            rows.append((registry.project_name(path) or "?", project_kit_version(path),
                         entry.get("last_used", "")[:10], entry["path"]))
    widths = [max(len(row[column]) for row in rows + [("NAME", "KIT", "LAST USED", "")]) for column in range(3)]
    for row in [("NAME", "KIT", "LAST USED", "PATH")] + rows:
        print("  ".join(cell.ljust(width) for cell, width in zip(row[:3], widths)) + "  " + row[3])
    if missing:
        print(f"\n{len(missing)} missing: moved or deleted, 'pk list --prune' forgets them")
    return 0


def words(argv: List[str], project: Optional[Path]) -> int:
    """'pk __words :COMMAND :WORD', which a shell asks to complete WORD: the
    global pk's own commands, then the project's pk.py for all the others."""
    command, word = (given[1:] if given.startswith(":") else given for given in (argv + [":", ":"])[:2])
    found = own_words(command, word)
    if project is None and not command:
        found += ["tree", "explain", "help", "shell-init"]
    elif project is None and command == "tree":
        found = resources.kit_tree().preset_names()
    if found:
        print("\n".join(found))
    if project is not None and (not command or not found):
        return delegate(project, ["__words", *argv])
    return 0


def own_words(command: str, word: str) -> List[str]:
    if command == "new" and word.startswith("--"):
        from . import new

        return [f"--{name}=" for name in new.OPTIONS] + ["--omit=", "--no-git", "--force", "--help"]
    if command == "config":
        from . import config

        return ["list", "get", "set", "unset", "path", *config.NAMES]
    if command == "kit":
        from . import kit

        return sorted(kit.COMMANDS)
    if command == "workspace":
        from . import workspace

        return workspace.words()
    if command in ("adopt", "eject"):
        return ["--dry-run", "--yes", "--help"]
    return ["new", "list", "workspace", "config", "kit", "adopt", "eject", "cmake-dir", "--version"] \
        if not command else []


def tree_outside(argv: List[str]) -> int:
    """'pk tree' outside a project: the trees a new project can have."""
    kit_tree = resources.kit_tree()
    if argv and argv[0] in ("-h", "--help", "help"):
        print("usage: pk tree [NAME|FILE]\n\n"
              "Without NAME: the trees 'pk new NAME --tree=TREE' takes, and the layouts for your code\n"
              "('--layout=LAYOUT'). With NAME (classic, minimal, single, libs, ... or one of yours in\n"
              f"{kit_tree.user_trees_dir()}) or a FILE: that tree, drawn. Save a drawing, edit it\n"
              "and pass it to 'pk new --tree=FILE'. Inside a project 'pk tree' shows and changes the\n"
              "project's own tree.")
        return 0
    if not argv or argv[0] == "list":
        print("trees for 'pk new NAME --tree=TREE':")
        for name in kit_tree.preset_names():
            tree = kit_tree.resolve(name)
            moved = ", ".join(f"{key}={path}" for key, path in sorted(tree.moved().items()))
            omitted = " ".join(sorted(tree.omit))
            print(f"  {name:<12} {moved or 'everything in its classic place'}"
                  + (f"; leaves out {omitted}" if omitted else ""))
        print(f"your own: {kit_tree.user_trees_dir()}/NAME.conf, or a drawing NAME.tree ('pk tree minimal' "
              "prints one to start from)")
        print("\nlayouts for 'pk new NAME --layout=LAYOUT' (headers, sources, apps, tests):")
        for name in kit_tree.layout_names():
            tree = kit_tree.arranged(kit_tree.Tree(), name)
            print(f"  {name:<12} {'  '.join(tree.shown(key) for key in kit_tree.ITEMS)}")
        print(f"your own: {kit_tree.user_layouts_dir()}/NAME.conf")
        return 0
    try:
        tree = kit_tree.arranged(kit_tree.Tree(), argv[0]) if argv[0] in kit_tree.layout_names() and \
            argv[0] not in kit_tree.preset_names() else kit_tree.resolve(argv[0])
    except kit_tree.TreeError as error:
        errors.report("PK900", f"pk tree: {error}", fixes=["pk tree    (the trees there are)"])
        return 1
    print(tree.draw("NAME").replace("pk tree apply .pk/tree.txt", "pk new NAME --tree=THIS_FILE"), end="")
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    system.open_streams()
    _ensure_utf8()
    system.ensure_home()
    given = list(sys.argv[1:] if argv is None else argv)
    try:
        return run(given)
    except BrokenPipeError:  # 'pk ... | head'
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return 141
    except KeyboardInterrupt:
        if sys.stdout.isatty():
            print()  # the shell's prompt on a line of its own
        return 130
    except Exception as error:  # noqa: BLE001
        return errors.crashed(error, given)


def run(argv: List[str]) -> int:
    here = system.cwd()
    project = find_project(here) if here else None
    command = argv[0] if argv else ""

    if here is None and command not in ANYWHERE:
        errors.report("PK213", "the current folder is not there any more",
                      "it was deleted, or replaced by another one of the same name, while this shell was in it",
                      ["cd ~    (or any folder that exists)", "cd \"$PWD\"    (when it was made again)"])
        return 2
    if command in ("new", "adopt", "eject", "kit", "workspace"):
        system.finish_unread()
    if project is not None and command in ("eject", "kit"):
        errors.begin(project, argv)
    if command == "new":
        from . import new

        return new.main(argv[1:])
    if command == "config":
        from . import config

        return config.main(argv[1:])
    if command in ("--version", "-V", "-version", "version"):
        print(f"QCDX {resources.version()}{where_installed()}")
        if project is not None:
            print(f"kit {project_kit_version(project)} in {project}")
        return 0
    if command == "cmake-dir":
        print(resources.cmake_dir())
        return 0
    if command == "help" and len(argv) > 1 and argv[1] in ("new", "workspace", "config", "kit", "adopt", "eject"):
        return run([argv[1], "--help"])  # the project's own pk doesn't know these
    if command == "explain" and project is None:
        return errors.explain(argv[1:])
    if command == "workspace":
        from . import workspace

        return workspace.main(argv[1:])
    if command == "kit":
        from . import kit

        return kit.main(argv[1:], project)
    if command == "adopt":
        from . import adopt

        return adopt.adopt_main(argv[1:])
    if command == "eject":
        from . import adopt

        return adopt.eject_main(argv[1:], project)
    if command == "__words":
        return words(argv[1:], project)
    if project is not None:
        return delegate(project, argv)
    if command == "shell-init":
        shells = errors.kit_module("shells")
        if shells is not None:
            return shells.main(argv[1:], self_name())
    if command == "list":
        return list_projects(argv[1:])
    if command == "tree":
        return tree_outside(argv[1:])
    if command in ("", "help", "-h", "--help"):
        print(HELP.format(version=resources.version(), where="\n\n(no project here)"))
        return 0
    right = errors.closest(command, ("new", "list", "tree", "workspace", "config", "kit", "adopt", "shell-init",
                                     "cmake-dir", "explain", "help", "--version"))
    fixes = [f"pk {right}    ({right}, not {command}, works here)"] if right else []
    errors.report("PK200", f"'pk {command}' needs a project, and there is none in {here} or above",
                  fixes=[*fixes, "cd into a project, or 'pk new NAME' to create one"])
    return 2


if __name__ == "__main__":
    sys.exit(main())
