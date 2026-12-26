"""pk ide: the files an IDE needs to open the project, build it with pk and
debug its applications.

  vscode   .vscode/settings.json, tasks.json, launch.json, extensions.json
  vs       .vs/launch.vs.json (Visual Studio reads CMakePresets.json itself)
  clion    nothing to write: CLion reads CMakePresets.json
  xcode    nothing to write: 'pk build -G xcode' makes the Xcode project

The files pk writes are the project's (git keeps them: 'add' lets them past
.gitignore). pk owns only what it put there: the 'pk: ...' tasks and launch
configurations, and the settings it lists in SETTINGS; everything else in the
files is yours and stays. 'pk ide update' writes them again after an app is
added or the tree moved the scripts, and 'pk tree apply' runs it.

Standard library only, Python 3.9+.
"""

from __future__ import annotations

import json
import os
import sys
from collections import OrderedDict
from typing import Dict, List, Optional, Tuple

IDES = ("vscode", "vs", "clion", "xcode")
ALIASES = {"code": "vscode", "vs-code": "vscode", "visualstudio": "vs", "visual-studio": "vs", "msvs": "vs"}
OWNED = "pk: "  # the names of the tasks and launch configurations pk writes

VSCODE = ".vscode"
VSCODE_FILES = ("settings.json", "tasks.json", "launch.json", "extensions.json")
VS_FILE = ".vs/launch.vs.json"

SETTINGS = OrderedDict((
    ("cmake.useCMakePresets", "always"),
    # pk installs the dependencies before CMake configures; CMake Tools would
    # configure without them
    ("cmake.configureOnOpen", False),
    ("cmake.automaticReconfigure", False),
    ("C_Cpp.default.compileCommands", "${workspaceFolder}/compile_commands.json"),
    ("clangd.arguments", ["--compile-commands-dir=${workspaceFolder}"]),
))
EXTENSIONS = ("ms-vscode.cmake-tools", "llvm-vs-code-extensions.vscode-clangd", "ms-vscode.cpptools")

GITIGNORE = {
    "vscode": (".vscode/", [".vscode/*", *[f"!.vscode/{name}" for name in VSCODE_FILES]]),
    "vs": (".vs/", [".vs/*", "!.vs/launch.vs.json"]),
}


class IdeError(Exception):
    """A file pk can't read or write; the message says which and why."""


def resolve(name: str) -> str:
    name = name.strip().lower()
    name = ALIASES.get(name, name)
    return name if name in IDES else ""


# -- reading and writing --------------------------------------------------------

def read_json(path: str) -> Optional[OrderedDict]:
    """The file's JSON, or None when there is no file. VS Code allows comments
    and trailing commas; pk doesn't rewrite such a file (it would lose them)."""
    if not os.path.isfile(path):
        return None
    with open(path, encoding="utf-8-sig", errors="surrogateescape") as file:
        text = file.read()
    try:
        data = json.loads(text, object_pairs_hook=OrderedDict)
    except ValueError as error:
        raise IdeError(f"{path}: not plain JSON ({error.msg}, line {error.lineno}); pk only rewrites plain "
                       "JSON, so it leaves this file alone: remove the comments or trailing commas, or "
                       "delete the file to have pk write it again")
    if not isinstance(data, dict):
        raise IdeError(f"{path}: not a JSON object")
    return data


def write_json(path: str, data: dict) -> bool:
    """Writes the file when its text changes; True when it did."""
    text = json.dumps(data, indent=2) + "\n"
    if os.path.isfile(path):
        with open(path, encoding="utf-8", errors="surrogateescape", newline="") as file:
            if file.read() == text:
                return False
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", errors="surrogateescape", newline="\n") as file:
        file.write(text)
    return True


def merged(items: List[dict], ours: List[dict], key: str) -> List[dict]:
    """Ours replace the entries pk wrote before ('pk: ...'), in place of the
    first one; the user's entries keep their order."""
    kept = [item for item in items if not str(item.get(key, "")).startswith(OWNED)]
    first = next((i for i, item in enumerate(items) if str(item.get(key, "")).startswith(OWNED)), None)
    if first is None:
        return kept + ours
    before = len([item for item in items[:first] if not str(item.get(key, "")).startswith(OWNED)])
    return kept[:before] + ours + kept[before:]


# -- what to write --------------------------------------------------------------

class Project:
    """What the files are made from: the script path, the apps, and whether
    the project's own toolchain (PK_TOOLCHAIN in pk.conf) is MSVC-style."""

    def __init__(self, root: str, script: str, apps: List[str], msvc: bool, folders: Optional[Dict[str, str]] = None):
        self.root = root
        self.script = script.replace("\\", "/")
        self.apps = apps
        self.msvc = msvc
        # where a Debug build is, "" and where that is something else on linux, osx or windows
        self.folders = folders or {"": "build/native-debug"}

    def folder(self, system: str = "") -> str:
        return "${workspaceFolder}/" + (self.folders.get(system) or self.folders[""]) + "/bin/"

    def path(self, *parts: str) -> str:
        return os.path.join(self.root, *parts)


def vscode_tasks(project: Project) -> List[dict]:
    script = "${workspaceFolder}/" + project.script
    matcher = ["$msCompile"] if project.msvc else ["$gcc"]

    def task(label: str, args: List[str], group: Optional[dict]) -> dict:
        entry = OrderedDict((("label", OWNED + label), ("type", "process"), ("command", "python3"),
                             ("windows", OrderedDict((("command", "python"),))),
                             ("args", [script, *args]), ("options", OrderedDict((("cwd", "${workspaceFolder}"),))),
                             ("problemMatcher", matcher)))
        if group:
            entry["group"] = group
        return entry

    tasks = [
        task("build", ["build"], OrderedDict((("kind", "build"), ("isDefault", True)))),
        task("build release", ["build", "release"], {"kind": "build"}),
        task("test", ["test"], OrderedDict((("kind", "test"), ("isDefault", True)))),
        task("configure", ["configure"], None),
        task("doctor", ["doctor"], None),
    ]
    return tasks


def vscode_launch(project: Project) -> List[dict]:
    configs = []
    for app in project.apps:
        program = project.folder() + app
        entry: Dict[str, object] = OrderedDict((("name", OWNED + app), ("request", "launch")))
        if project.msvc:
            entry.update((("type", "cppvsdbg"), ("program", project.folder("windows") + app + ".exe"),
                          ("console", "integratedTerminal")))
        else:
            osx: Dict[str, object] = OrderedDict((("MIMode", "lldb"),))
            if "osx" in project.folders:
                osx = OrderedDict((("program", project.folder("osx") + app), ("MIMode", "lldb")))
            entry.update((("type", "cppdbg"), ("program", program), ("MIMode", "gdb"), ("osx", osx),
                          ("windows", OrderedDict((("program", project.folder("windows") + app + ".exe"),
                                                   ("miDebuggerPath", "gdb.exe")))),
                          ("externalConsole", False)))
        entry.update((("args", []), ("cwd", "${workspaceFolder}"), ("preLaunchTask", OWNED + "build")))
        configs.append(entry)
    return configs


def vs_launch(project: Project) -> List[dict]:
    return [OrderedDict((("type", "default"), ("project", "CMakeLists.txt"), ("projectTarget", f"{app}.exe"),
                         ("name", OWNED + app), ("currentDir", "${workspaceRoot}"), ("args", [])))
            for app in project.apps]


def write_vscode(project: Project) -> List[str]:
    written = []
    folder = project.path(VSCODE)

    settings = read_json(os.path.join(folder, "settings.json")) or OrderedDict()
    settings.update(SETTINGS)
    if write_json(os.path.join(folder, "settings.json"), settings):
        written.append(f"{VSCODE}/settings.json")

    tasks = read_json(os.path.join(folder, "tasks.json")) or OrderedDict((("version", "2.0.0"), ("tasks", [])))
    tasks.setdefault("version", "2.0.0")
    tasks["tasks"] = merged(list(tasks.get("tasks") or []), vscode_tasks(project), "label")
    if write_json(os.path.join(folder, "tasks.json"), tasks):
        written.append(f"{VSCODE}/tasks.json")

    launch = read_json(os.path.join(folder, "launch.json")) or OrderedDict((("version", "0.2.0"),
                                                                            ("configurations", [])))
    launch.setdefault("version", "0.2.0")
    launch["configurations"] = merged(list(launch.get("configurations") or []), vscode_launch(project), "name")
    if write_json(os.path.join(folder, "launch.json"), launch):
        written.append(f"{VSCODE}/launch.json")

    extensions = read_json(os.path.join(folder, "extensions.json")) or OrderedDict((("recommendations", []),))
    wanted = list(extensions.get("recommendations") or [])
    wanted += [name for name in EXTENSIONS if name not in wanted]
    extensions["recommendations"] = wanted
    if write_json(os.path.join(folder, "extensions.json"), extensions):
        written.append(f"{VSCODE}/extensions.json")
    return written


def write_vs(project: Project) -> List[str]:
    path = project.path(*VS_FILE.split("/"))
    launch = read_json(path) or OrderedDict((("version", "0.2.1"), ("defaults", OrderedDict()),
                                             ("configurations", [])))
    launch.setdefault("version", "0.2.1")
    launch["configurations"] = merged(list(launch.get("configurations") or []), vs_launch(project), "name")
    return [VS_FILE] if write_json(path, launch) else []


def present(root: str) -> List[str]:
    """The IDEs this project has pk's files for."""
    found = []
    tasks = os.path.join(root, VSCODE, "tasks.json")
    if os.path.isfile(tasks):
        try:
            data = read_json(tasks) or {}
        except IdeError:
            data = {}
        if any(str(task.get("label", "")).startswith(OWNED) for task in data.get("tasks") or []
               if isinstance(task, dict)):
            found.append("vscode")
    vs = os.path.join(root, *VS_FILE.split("/"))
    if os.path.isfile(vs):
        try:
            data = read_json(vs) or {}
        except IdeError:
            data = {}
        if any(str(config.get("name", "")).startswith(OWNED) for config in data.get("configurations") or []
               if isinstance(config, dict)):
            found.append("vs")
    return found


def let_past_gitignore(root: str, ide: str) -> bool:
    """Swaps the template's '.vscode/' (or '.vs/') line for the lines that keep
    pk's files in git and the rest of the folder out. True when it changed."""
    if ide not in GITIGNORE:
        return False
    path = os.path.join(root, ".gitignore")
    if not os.path.isfile(path):
        return False
    with open(path, encoding="utf-8", errors="surrogateescape", newline="") as file:
        text = file.read()
    old, new = GITIGNORE[ide]
    lines = text.split("\n")
    if new[1] in (line.strip() for line in lines):
        return False
    index = next((i for i, line in enumerate(lines) if line.strip() in (old, old.rstrip("/"))), None)
    if index is None:
        return False
    lines[index:index + 1] = new
    with open(path, "w", encoding="utf-8", errors="surrogateescape", newline="") as file:
        file.write("\n".join(lines))
    return True


def write(project: Project, ide: str) -> List[str]:
    if ide == "vscode":
        return write_vscode(project)
    if ide == "vs":
        return write_vs(project)
    return []


def remove(root: str, ide: str) -> List[str]:
    """Takes out what pk wrote: its tasks, launch configurations and settings.
    A file left with nothing of the user's goes."""
    gone = []
    if ide == "vscode":
        folder = os.path.join(root, VSCODE)
        for name, key, inner in (("tasks.json", "label", "tasks"), ("launch.json", "name", "configurations")):
            path = os.path.join(folder, name)
            data = read_json(path)
            if data is None:
                continue
            data[inner] = [item for item in data.get(inner) or [] if not str(item.get(key, "")).startswith(OWNED)]
            gone += drop_or_write(path, data, f"{VSCODE}/{name}", lambda d, inner=inner: not d.get(inner))
        path = os.path.join(folder, "settings.json")
        data = read_json(path)
        if data is not None:
            for key, value in SETTINGS.items():
                if data.get(key) == value:
                    del data[key]
            gone += drop_or_write(path, data, f"{VSCODE}/settings.json", lambda d: not d)
        path = os.path.join(folder, "extensions.json")
        data = read_json(path)
        if data is not None:
            data["recommendations"] = [n for n in data.get("recommendations") or [] if n not in EXTENSIONS]
            gone += drop_or_write(path, data, f"{VSCODE}/extensions.json", lambda d: not d.get("recommendations"))
        if os.path.isdir(folder) and not os.listdir(folder):
            os.rmdir(folder)
    elif ide == "vs":
        path = os.path.join(root, *VS_FILE.split("/"))
        data = read_json(path)
        if data is not None:
            data["configurations"] = [c for c in data.get("configurations") or []
                                      if not str(c.get("name", "")).startswith(OWNED)]
            gone += drop_or_write(path, data, VS_FILE, lambda d: not d.get("configurations"))
    return gone


def drop_or_write(path: str, data: dict, shown: str, empty) -> List[str]:
    if empty(data) and set(data) <= {"version", "defaults", "tasks", "configurations", "recommendations"}:
        os.remove(path)
        return [shown]
    return [shown] if write_json(path, data) else []


# -- the command ----------------------------------------------------------------

HOW = {
    "vscode": "open the folder; the 'pk: build' task builds (Ctrl+Shift+B), F5 debugs an app",
    "vs": "File > Open > Folder: Visual Studio reads CMakePresets.json; 'pk: <app>' debugs an app",
    "clion": "open the folder: CLion reads CMakePresets.json (pk build once first, for the dependencies)",
    "xcode": "pk build -G xcode, then open {tree}/{project}.xcodeproj",
}


def usage(self_name: str) -> str:
    return (f"usage: {self_name} ide                      which IDEs have their files, how to open the project\n"
            f"       {self_name} ide add IDE [IDE...]     write the files: {', '.join(IDES)}\n"
            f"       {self_name} ide update               write them again (new apps, a moved tree)\n"
            f"       {self_name} ide remove IDE [IDE...]  take out what pk wrote\n")


def refuse(code: str, message: str, *fixes: str, status: int = 2) -> int:
    from .problems import Problem, fix_hint, report  # 'pk new' loads this file on its own

    report(Problem(code, message, fixes=[fix_hint(fix) for fix in fixes], status=status))
    return status


def main(args: List[str], project: Project, self_name: str = "pk", name: str = "") -> int:
    command = args[0] if args else ""
    if command in ("-h", "--help", "help"):
        sys.stdout.write(usage(self_name))
        return 0
    if not command or command in ("list", "status", "show"):
        have = present(project.root)
        for ide in IDES:
            mark = "files" if ide in have else ("-    " if ide in ("vscode", "vs") else "ready")
            sys.stdout.write(f"  {ide:<7} {mark}  {HOW[ide].format(project=name, tree=project.folders[''])}\n")
        if not have:
            sys.stdout.write(f"\n{self_name} ide add vscode    (or vs) writes the files\n")
        return 0
    if command not in ("add", "update", "remove", "rm"):
        return refuse("PK105", f"ide: unknown command '{command}'", f"{self_name} ide add vscode    (or vs)",
                      f"{self_name} ide help")
    if command == "update":
        wanted = present(project.root)
        if len(args) > 1:
            return refuse("PK106", "ide update takes no IDE: it updates the ones the project has",
                          f"{self_name} ide update")
        if not wanted:
            sys.stdout.write(f"no IDE files here ('{self_name} ide add vscode' writes them)\n")
            return 0
    else:
        wanted = []
        for word in ",".join(args[1:]).split(","):
            if not word.strip():
                continue
            ide = resolve(word)
            if not ide:
                return refuse("PK105", f"no IDE '{word}': {', '.join(IDES)}", f"{self_name} ide {command} vscode")
            if ide not in wanted:
                wanted.append(ide)
        if not wanted:
            return refuse("PK106", f"ide {command}: which IDE?", f"{self_name} ide {command} vscode    (or vs)")
    try:
        for ide in wanted:
            if command in ("remove", "rm"):
                for path in remove(project.root, ide):
                    sys.stdout.write(f"  {path}\n")
                sys.stdout.write(f"{ide}: pk's files are out\n")
                continue
            written = write(project, ide)
            for path in written:
                sys.stdout.write(f"  wrote {path}\n")
            if command == "add" and let_past_gitignore(project.root, ide):
                sys.stdout.write(f"  .gitignore: {ide}'s files go into git now\n")
            if not written and ide in ("vscode", "vs"):
                sys.stdout.write(f"{ide}: up to date\n")
            sys.stdout.write(f"{ide}: {HOW[ide].format(project=name, tree=project.folders[''])}\n")
    except (IdeError, OSError) as error:
        return refuse("PK215" if isinstance(error, OSError) else "PK202", f"ide: {error}",
                      f"{self_name} ide help    (what pk writes, and what it leaves alone)", status=1)
    return 0


def refresh(project: Project) -> Tuple[List[str], List[str]]:
    """'pk ide update' for 'pk tree apply': the files written, and problems."""
    written, problems = [], []
    for ide in present(project.root):
        try:
            written += write(project, ide)
        except (IdeError, OSError) as error:
            problems.append(str(error))
    return written, problems
