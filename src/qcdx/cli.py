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
from typing import List, Optional

# Only what every run needs; the commands import their modules when they run.
from . import errors, registry, resources
from .layout import project_script, tree_part
from .errors import _ensure_utf8

HELP = """\
pk - QCDX {version}: create and build C and C++ projects with CMake and Conan

usage:
  pk new NAME [DIR] [flag...]   create a project ('pk new --help')
  pk list [--prune]             every project pk knows, --prune refreshes it,
                                removing old projects
  pk tree [NAME|FILE]           the trees 'pk new --tree=' takes, or one of them
                                drawn (to copy and edit: pk tree minimal > my.tree)
  pk config [get|set|unset] ... per-user defaults for 'pk new' ('pk config --help')
  pk kit [COMMAND]              kits installed once and shared by projects: list,
                                install, share, pull, save, ... ('pk kit --help')
  pk adopt [DIR]                make an existing CMake project a QCDX project
  pk eject                      make this QCDX project a plain CMake project, without
                                pk, its scripts or the kit
  pk cmake-dir                  print the QCDX CMake package directory, for
                                -DQCDX_DIR=... or CMAKE_PREFIX_PATH
  pk explain [CODE]             what an error code (error[PK401]) means and how
                                to fix it; --list lists them all
  pk --version                  QCDX version, and the kit version of this project

Inside a project every other command (build, run, test, sync, ...) runs the
project's own scripts/pk.py; 'pk help' there lists them all.{where}"""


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


def delegate(project: Path, argv: List[str]) -> int:
    registry.remember(project)
    if (project / ".pk" / "kit.conf").is_file():
        # A project on this QCDX's own shared kit gets it installed the first time.
        kits = resources.kits()
        ref = kits.shared_ref(str(project))
        if ref == resources.version() and not kits.find(ref):
            from . import kit

            try:
                path = kit.install_own()
                sys.stderr.write(f"pk: installed kit {ref} in {kit.short(path)} (this project shares it)\n")
            except OSError as error:
                sys.stderr.write(f"pk: could not install kit {ref}: {error}\n")
    env = dict(os.environ, PK_SELF_NAME=self_name(), PK_QCDX_VERSION=resources.version())
    kit = str(resources.kit_root())
    if os.path.isdir(kit):
        env["PK_QCDX_KIT"] = kit  # what 'pk sync' takes the kit from without git
    tool_path(env)
    script = str(project_script(project))
    if os.environ.get("PK_SUBPROCESS") != "1" and "pklib" not in sys.modules:
        return run_here(script, argv, env)
    import subprocess

    try:
        return subprocess.call([sys.executable, script, *argv], env=env)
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


def tree_outside(argv: List[str]) -> int:
    """'pk tree' outside a project: the trees a new project can have."""
    kit_tree = resources.kit_tree()
    if argv and argv[0] in ("-h", "--help", "help"):
        print("usage: pk tree [NAME|FILE]\n\n"
              "Without NAME: the trees 'pk new NAME --tree=TREE' takes. With NAME (classic, minimal,\n"
              f"one of yours in {kit_tree.user_trees_dir()}) or a FILE: that tree, drawn. Save a\n"
              "drawing, edit it and pass it to 'pk new --tree=FILE'. Inside a project 'pk tree'\n"
              "shows and changes the project's own tree.")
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
        return 0
    try:
        tree = kit_tree.resolve(argv[0])
    except kit_tree.TreeError as error:
        errors.report("PK900", f"pk tree: {error}", fixes=["pk tree    (the trees there are)"])
        return 1
    print(tree.draw("NAME").replace("pk tree apply .pk/tree.txt", "pk new NAME --tree=THIS_FILE"), end="")
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    _ensure_utf8()
    try:
        return run(list(sys.argv[1:] if argv is None else argv))
    except BrokenPipeError:  # 'pk ... | head'
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return 141
    except KeyboardInterrupt:
        return 130


def run(argv: List[str]) -> int:
    project = find_project(Path.cwd())
    command = argv[0] if argv else ""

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
    if command == "explain" and project is None:
        return errors.explain(argv[1:])
    if command == "kit":
        from . import kit

        return kit.main(argv[1:], project)
    if command == "adopt":
        from . import adopt

        return adopt.adopt_main(argv[1:])
    if command == "eject":
        from . import adopt

        return adopt.eject_main(argv[1:], project)
    if project is not None:
        return delegate(project, argv)
    if command == "list":
        return list_projects(argv[1:])
    if command == "tree":
        return tree_outside(argv[1:])
    if command in ("", "help", "-h", "--help"):
        print(HELP.format(version=resources.version(), where="\n\n(no project here)"))
        return 0
    here = ("new", "list", "tree", "config", "kit", "adopt", "cmake-dir", "explain", "help", "--version")
    right = errors.closest(command, here)
    fixes = [f"pk {right}    ({right}, not {command}, works here)"] if right else []
    errors.report("PK200", f"'pk {command}' needs a project, and there is none in {Path.cwd()} or above",
                  fixes=[*fixes, "cd into a project, or 'pk new NAME' to create one"])
    return 2


if __name__ == "__main__":
    sys.exit(main())
