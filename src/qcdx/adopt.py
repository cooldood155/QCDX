"""pk adopt: an existing CMake project becomes a QCDX project. pk eject: a
QCDX project becomes a plain CMake project, without pk, its scripts or the
kit to keep in sync.

adopt makes a project with 'pk new' in a temporary folder and copies what pk
needs from it next to the project's own files, which it never changes (but
for two lines in the root CMakeLists.txt, after project(), that load the
kit). It records what it added in .pk/adopted.json, so 'pk eject' can take
exactly that away again.
"""

from __future__ import annotations

import datetime
import json
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Dict, List, Optional, Sequence

from . import errors, kit, new, registry, resources, system
from .readme import ejected

ADOPT_USAGE = """\
usage: pk adopt [DIR] [flag...]

Makes the CMake project in DIR (default: here) a QCDX project, so pk build,
test, run, format, analyze, stage, ... work on it. Its code and CMake files
stay as they are; pk adds what it needs next to them: CMakePresets.json,
deps.json, scripts/ (pk.py, ... and pk's settings in scripts/helpers/),
profiles/, cmake/toolchains/, the kit (cmake/projectkit/, or none with
--kit=shared) and the format and editor files the project has none of. In
CMakeLists.txt, right after project(), two lines load the kit, for the pk_*
functions (pk_create_library, ...) in new code.

  --name=NAME       QCDX's name for it: the prefix of its cache variables
                    (NAME_BUILD_TESTS) and presets; default project()'s, lower case
                    (time_project for project(time), which pk can't use)
  --deps=MANAGER    system (default: CMake finds what the system has, as it does
                    now), conan, vcpkg, fetch, cpm, xrepo, conda or spack; 'pk
                    dep switch' changes it later
  --kit=KIT         vendored (default), shared, or a kit 'pk kit list' shows
  --generator=NAME  the presets' CMake generator, default Ninja
  --ci[=CI,...]     also the CI files: github (the default: the verify and
                    release workflows, and pk-setup), gitlab, azure; 'pk ci add'
                    does it later
  --no-cmake        leave CMakeLists.txt alone (pk builds it anyway; the pk_*
                    functions are not there then)
  --dry-run         show what would be added and changed, change nothing
  -y, --yes         do not ask

'pk eject' takes back exactly what adopt added."""

EJECT_USAGE = """\
usage: pk eject [--into=DIR] [--dry-run] [--yes] [--force]

Makes this project a plain CMake project: no pk, no pk scripts, no kit to keep
in sync. It still builds with CMake alone (with Conan first, when deps.json
says "manager": "conan"), through its presets:

  - the kit's CMake modules (the pk_* functions, nothing of pk's Python) move
    to cmake/modules/ (--into=DIR) and are the project's own from then on
  - removed: scripts/*.py and pk's settings (scripts/helpers/), .pk/, the
    pk-setup action, the CI files that run pk's scripts (GitHub's workflows,
    .gitlab-ci.yml, azure-pipelines.yml) and AGENTS.md (it is about pk)
  - kept: CMakeLists.txt files, CMakePresets.json, conanfile.py, deps.json and
    the profiles; README.md gets the commands that build without pk

A project made with 'pk adopt' goes back to what it was: only what adopt
added is removed, and the lines it put in CMakeLists.txt. Commit first: git
is how to undo it (--force ejects with uncommitted changes)."""

MANIFEST = ".pk/adopted.json"
GITIGNORE = ("build/", "stage/", ".pk/tree.txt", "__pycache__/")
OPTIONAL_FILES = (".clang-format", ".clang-tidy", ".clangd", ".gitattributes")
MODULE_EXTRAS = ("templates", "names.txt", "scripts/analyser_launcher.py", "scripts/tidy_cache.py",
                 "scripts/tidy_modules.py", "LICENSE")
# What pk's commands (and the tools they run) make in a project by themselves:
# eject takes away the ones that were not there before 'pk adopt'.
VCPKG_WRITTEN = "Written by pk from deps.json"
ARTIFACTS = ("build", "stage", "_install", "compile_commands.json", "CMakeUserPresets.json", "ConanPresets.json",
             ".ninja_deps", ".ninja_log", ".cache/clangd")


def read_exact(path: Path) -> str:
    """A text file as it is on disk: its line endings untouched, and the bytes
    that are not UTF-8 (an old file in Windows' code page) too."""
    with open(path, encoding="utf-8", errors="surrogateescape", newline="") as file:
        return file.read()


def write_exact(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", errors="surrogateescape", newline="") as file:
        file.write(text)


def digest(text: str) -> str:
    import hashlib

    return hashlib.sha256(text.encode("utf-8", "surrogateescape")).hexdigest()


def newline_of(text: str) -> str:
    return "\r\n" if "\r\n" in text else "\n"


def lf(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", errors="surrogateescape", newline="\n") as file:
        file.write(text)


def project_call_end(text: str) -> int:
    """Index just after the closing ')' of the first project() call, or -1."""
    match = re.search(r"^[ \t]*project[ \t]*\(", text, re.MULTILINE | re.IGNORECASE)
    if not match:
        return -1
    index, depth, quoted = match.end(), 1, False
    while index < len(text) and depth:
        char = text[index]
        if quoted:
            if char == "\\":
                index += 1
            elif char == '"':
                quoted = False
        elif char == '"':
            quoted = True
        elif char == "#" and not quoted:
            newline = text.find("\n", index)
            index = len(text) if newline < 0 else newline
            continue
        elif char in "()":
            depth += 1 if char == "(" else -1
        index += 1
    return index if depth == 0 else -1


def cmake_block(shared: bool) -> str:
    """What adopt puts right after project()'s ')': a blank line, the lines,
    and no newline of its own (the line project() ends keeps its)."""
    found = kit.LOCATOR_LINE + "\n" + f"list(APPEND CMAKE_MODULE_PATH {kit.SHARED_PATH})" if shared else \
        'list(APPEND CMAKE_MODULE_PATH "${CMAKE_CURRENT_LIST_DIR}/cmake/projectkit")'
    return ("\n\n# Added by 'pk adopt' (QCDX): the kit, for the pk_* functions in new code\n"
            f"{found}\ninclude(ProjectKit)")


TESTING = re.compile(r"^[ \t]*(enable_testing|add_test|include[ \t]*\([ \t]*CTest)\b", re.MULTILINE | re.IGNORECASE)


def has_tests(root: Path) -> bool:
    """Any CMake file of the project registers tests (CTest)."""
    for directory, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in (".git", "build", "_deps") and not d.startswith("cmake-build")]
        for name in files:
            if name == "CMakeLists.txt" or name.endswith(".cmake"):
                if TESTING.search((Path(directory) / name).read_text(encoding="utf-8", errors="replace")):
                    return True
    return False


def git_dirty(root: Path) -> bool:
    try:
        result = system.git(["status", "--porcelain"], root)
    except OSError:
        return False
    return result.returncode == 0 and bool(result.stdout.strip())


def ask(prompt: str, yes: bool) -> bool:
    if yes:
        return True
    if not kit.interactive():
        raise kit.Fail("PK302", "not asking on a non-interactive input", fixes=["--yes answers yes",
                                                                                "--dry-run shows what happens"])
    return kit.confirm(prompt)


# -- adopt --------------------------------------------------------------------------

def adopt(directory: Path, name: str, deps: str, kit_spec: str, generator: str, cis: List[str], cmake: bool,
          dry_run: bool, yes: bool) -> int:
    root = system.full_path(directory)
    lists = root / "CMakeLists.txt"
    if not lists.is_file():
        raise kit.Fail("PK908", f"no CMakeLists.txt in {root}", "pk adopt works on a CMake project",
                       ["pk new NAME    (a new project)"])
    if (root / "CMakePresets.json").is_file() and (root / "scripts" / "pk.py").is_file():
        raise kit.Fail("PK908", f"{root} is a QCDX project already", fixes=["pk doctor", "pk kit"])
    if (root / "CMakePresets.json").is_file():
        fix = ("git mv CMakePresets.json CMakeUserPresets.json    (yours keep working, next to pk's)"
               if not (root / "CMakeUserPresets.json").exists() else
               "move your presets out of CMakePresets.json (into CMakeUserPresets.json)")
        raise kit.Fail("PK908", "the project has a CMakePresets.json", "pk builds through presets of its own, "
                       "in CMakePresets.json", [fix])
    text = read_exact(lists)
    names = new.kit_names()
    if not name:
        name = names.project_name(text)
        if name and names.problem(name):  # project(test): fine there, but pk's own files can't be called that
            name = names.suggestion(name) or names.suggestion(f"{name}_project") or f"{name}_project"
    if not name:
        raise kit.Fail("PK908", "no project() name in CMakeLists.txt to take the name from", fixes=["--name=NAME"])
    if names.problem(name):
        raise kit.Fail("PK908", f"--name: {names.problem(name)}", fixes=["--name=NAME"])
    managers = ["system"] + [manager for manager in new.MANAGERS if manager not in ("none", "system")]
    if deps not in managers:
        raise kit.Fail("PK105", f"--deps is {', '.join(managers)}, not '{deps}'")
    if deps == "conan" and any((root / f).exists() for f in ("conanfile.py", "conanfile.txt")):
        raise kit.Fail("PK908", "--deps=conan: the project has a conanfile of its own",
                       "pk's recipe reads deps.json; it would replace yours",
                       ["--deps=system    (keep yours; pk runs CMake, your Conan steps stay yours)"])
    at = project_call_end(text)
    if cmake and at < 0:
        raise kit.Fail("PK908", "no project() call in CMakeLists.txt to put the kit's lines after",
                       fixes=["--no-cmake"])
    shared = bool(kit_spec) and kit_spec != "vendored"
    for folder in ("cmake/projectkit", "scripts/helpers", "profiles"):
        if (root / folder).exists():
            raise kit.Fail("PK908", f"{folder}/ is there already", "pk adopt puts its own there",
                           [f"move {folder}/ away first"])

    print(f"pk adopt: {root.name} as '{name}' (QCDX {resources.version()}, dependencies: {deps}"
          f"{', shared kit' if shared else ''})")
    with tempfile.TemporaryDirectory(prefix="pk-adopt.") as temporary:
        made = Path(temporary) / name
        stdout = sys.stdout
        try:
            sys.stdout = open(os.devnull, "w")
            new.create(name, str(made), "", "0.0.0", "", "", "", False, False, deps=deps,
                       generator=generator, tests="none" if deps != "conan" else "", kit_spec=kit_spec,
                       ci=",".join(["github", *cis]))
        except new.NewError as error:
            raise kit.Fail("PK908", f"making pk's files failed: {error}")
        finally:
            sys.stdout.close()
            sys.stdout = stdout

        wanted: List[str] = ["CMakePresets.json", "deps.json"]
        if deps == "conan":
            wanted += ["conanfile.py", "conan.lock"]
        for folder in ("scripts", "profiles", "cmake/toolchains", ".pk") + (() if shared else ("cmake/projectkit",)):
            wanted += [f"{folder}/{rel}" for rel in resources.kits().files(str(made / folder))
                       if (made / folder).is_dir()]
        wanted += [f"cmake/{name}Config.cmake.in"]
        wanted += [f for f in OPTIONAL_FILES if (made / f).is_file()]
        ci_files = [path for ci in cis for path, _kept in new.kit_module("cihost").FILES[ci]]
        wanted += ci_files
        added, skipped = [], []
        for rel in wanted:
            if not (made / rel).is_file():
                continue
            if (root / rel).exists():
                if rel in OPTIONAL_FILES or rel in ci_files:
                    skipped.append(rel)
                    continue
                raise kit.Fail("PK908", f"{rel} is there already", "pk adopt needs to put its own there",
                               [f"move {rel} away first"])
            added.append(rel)

        # pk test runs CTest: a project with tests keeps the tests part, in
        # tests/ or test/ (or a tests/ made for it).
        paths: Dict[str, str] = {}
        omit = [part for part in ("apps", "tools") if not (root / part).is_dir()]
        if not (root / "tests").is_dir():
            if (root / "test").is_dir():
                paths["tests"] = "test"
            elif not has_tests(root):
                omit.append("tests")
        omit += [part for part, path in (("clang-format", ".clang-format"), ("clang-tidy", ".clang-tidy"),
                                         ("clangd", ".clangd"), ("pre-commit", ".pre-commit-config.yaml"))
                 if not (root / path).exists() and path not in added]
        if "github" not in cis:
            omit += ["verify-ci", "release-ci"]
        created = [folder for folder in ("include", "src") if not (root / folder).is_dir()]
        if "tests" not in omit and "tests" not in paths and not (root / "tests").is_dir():
            created.append("tests")

        print("adds:")
        for rel in summarize(added):
            print(f"  {rel}")
        for folder in created:
            print(f"  {folder}/.gitkeep    (pk's tree has a {folder}/ folder" +
                  (", for the tests CTest runs)" if folder == "tests" else ")"))
        if skipped:
            print("keeps yours: " + ", ".join(skipped))
        if cmake:
            print("CMakeLists.txt, after project():" + cmake_block(shared)[1:].replace("\n", "\n  "))
        if dry_run:
            print("dry run: nothing changed")
            return 0
        if not ask("go ahead?", yes):
            print("nothing changed")
            return 1

        for rel in added:
            target = root / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(made / rel, target)
        if (made / "deps.json").is_file():
            data = json.loads((made / "deps.json").read_text(encoding="utf-8"))
            data["packages"] = {}
            lf(root / "deps.json", json.dumps(data, indent=2) + "\n")
    for folder in created:
        lf(root / folder / ".gitkeep", "")
        added.append(f"{folder}/.gitkeep")
    if omit or paths:
        tree_module = resources.kit_tree()
        conf = root / ".pk" / "tree.conf"
        tree = tree_module.load(str(root)) if conf.is_file() else tree_module.Tree()
        lf(conf, tree_module.Tree({**tree.paths, **paths}, set(tree.omit) | set(omit), "adopt").to_conf())
        if ".pk/tree.conf" not in added:
            added.append(".pk/tree.conf")
    # The two files adopt changes are kept as they were, line endings and all,
    # with what adopt wrote: eject puts them back exactly when nothing else
    # changed them since.
    originals: Dict[str, Optional[str]] = {}
    written: Dict[str, str] = {}
    block = ""
    if cmake:
        block = cmake_block(shared).replace("\n", newline_of(text))
        originals["CMakeLists.txt"] = text
        written["CMakeLists.txt"] = digest(text[:at] + block + text[at:])
        write_exact(lists, text[:at] + block + text[at:])
    ignore = root / ".gitignore"
    old_ignore = read_exact(ignore) if ignore.is_file() else None
    have = (old_ignore or "").splitlines()
    extra = [line for line in GITIGNORE if line not in have]
    if extra:
        newline = newline_of(old_ignore or "")
        start = old_ignore or ""
        if start and not start.endswith(("\n", "\r")):
            start += newline
        text_ignore = start + (newline if start else "") + newline.join(["# pk (QCDX)"] + extra) + newline
        originals[".gitignore"] = old_ignore
        written[".gitignore"] = digest(text_ignore)
        write_exact(ignore, text_ignore)
    existed = [name_ for name_ in ARTIFACTS if (root / name_).exists()] + \
        ([".cache"] if (root / ".cache").exists() else [])
    builds = sorted(os.listdir(root / "build")) if (root / "build").is_dir() else []
    lf(root / MANIFEST, json.dumps({"format": 1, "qcdx": resources.version(), "name": name,
                                    "time": datetime.datetime.now().isoformat(timespec="seconds"),
                                    "added": sorted(added), "cmake": block, "gitignore": extra,
                                    "originals": originals, "written": written, "existed": existed,
                                    "build": builds}, indent=2) + "\n")
    registry.remember(root)
    print("\nadopted. next:\n  pk doctor        check the tools\n  pk build         configure and build\n"
          "  pk test          build and run the tests\n  pk eject         takes it all back")
    if deps == "conan":
        print("  conanfile.py is pk's: check its exports_sources (the folders 'conan create' builds from) and "
              "package_info() against your targets")
    from . import workspace

    workspace.join(root)
    return 0


def summarize(paths: Sequence[str]) -> List[str]:
    """Folders with many files as one line."""
    groups: Dict[str, List[str]] = {}
    for path in paths:
        parts = path.split("/")
        key = "/".join(parts[:min(len(parts) - 1, 2)]) if len(parts) > 1 else path
        groups.setdefault(key, []).append(path)
    return [f"{key}/ ({len(group)} files)" if len(group) > 1 else group[0] for key, group in groups.items()]


def adopt_main(argv: List[str]) -> int:
    directory = ""
    options = {"name": "", "deps": "system", "kit": "", "generator": ""}
    cis: List[str] = []
    cmake, dry_run, yes = True, False, False
    try:
        for arg in argv:
            key, sep, value = arg.partition("=")
            if arg in ("-h", "--help"):
                print(ADOPT_USAGE)
                return 0
            if sep and key[2:] in options and key.startswith("--"):
                options[key[2:]] = value
            elif key == "--ci":
                try:
                    cis = new.kit_module("cihost").parse(value) if sep else ["github"]
                except ValueError as error:
                    raise kit.Fail("PK105", f"--ci: no CI '{error}'", fixes=["--ci=github,gitlab,azure"])
            elif arg == "--no-cmake":
                cmake = False
            elif arg in ("--dry-run", "-n"):
                dry_run = True
            elif arg in ("--yes", "-y"):
                yes = True
            elif arg.startswith("-"):
                flags = [f"--{o}" for o in options] + ["--ci", "--no-cmake", "--dry-run", "--yes"]
                right = errors.closest(key, flags)
                raise kit.Fail("PK102", f"unknown option {arg}", fixes=([f"{right}, not {key}"] if right else [])
                               + ["pk adopt --help"])
            elif not directory:
                directory = arg
            else:
                raise kit.Fail("PK106", f"unexpected argument {arg}", fixes=["pk adopt [DIR] [flag...]"])
        return adopt(Path(directory or "."), options["name"], options["deps"], options["kit"],
                     options["generator"], cis, cmake, dry_run, yes)
    except kit.Fail as fail:
        errors.report(fail.code, f"pk adopt: {fail.message}", fail.why, fail.fixes)
        return 2 if fail.code.startswith("PK1") else 1


# -- eject --------------------------------------------------------------------------

def pk_calls(root: Path, skip: Sequence[Path]) -> List[str]:
    """file:line of CMake code (outside the kit and build output) calling a
    pk_* function."""
    found = []
    call = re.compile(r"^[ \t]*pk_[a-z0-9_]+[ \t]*\(", re.MULTILINE)
    for directory, dirs, files in os.walk(root):
        here = Path(directory)
        dirs[:] = [d for d in dirs if d not in (".git", "build", "stage", "_install", ".pk")
                   and not d.startswith("cmake-build") and here / d not in skip]
        for name in files:
            if name != "CMakeLists.txt" and not name.endswith(".cmake"):
                continue
            text = (here / name).read_text(encoding="utf-8", errors="replace")
            relative = (here / name).relative_to(root).as_posix()
            for match in call.finditer(text):
                found.append(f"{relative}:{text.count(chr(10), 0, match.start()) + 1}")
    return found


def leave_pk_folder(root: Path) -> None:
    """Moves the parts in .pk/ to their classic places (pk's own tree apply),
    so nothing is left there; every other part stays where it is."""
    tree_module = resources.kit_tree()
    tree = tree_module.load(str(root))
    inside = [key for key, path in tree.paths.items() if path.startswith(".pk/") and tree.has(key)]
    if not inside:
        return
    paths = {key: tree_module.BY_KEY[key].default if key in inside and key in tree_module.BY_KEY else path
             for key, path in tree.paths.items()}
    handle, conf = tempfile.mkstemp(prefix="pk-eject.", suffix=".conf")
    os.close(handle)
    try:
        lf(Path(conf), tree_module.Tree(paths, tree.omit, "eject").to_conf())
        script = root.joinpath(*tree.rel("scripts", "pk.py").split("/"))
        env = dict(os.environ, PK_REPO_ROOT=str(root), PK_SELF_NAME="pk", NO_COLOR="1")
        result = system.run([sys.executable, str(script), "tree", "apply", conf, "--yes", "--no-commit"], root, env)
    finally:
        os.remove(conf)
    if result.returncode != 0:
        sys.stderr.write(result.stdout + result.stderr)
        raise kit.Fail("PK909", "moving the parts out of .pk/ failed (output above); nothing else changed")


BUILDING = """
## Building

{intro}

```bash
{steps}
```

`native-release` (and `-relwithdebinfo`, `-minsizerel`) build the other types;
`cmake --list-presets` lists them all.
"""


def building_section(manager: str, profiles: str) -> str:
    steps = []
    if manager == "conan":
        steps.append(f"conan install . -pr:a {profiles}/native -s build_type=Debug --build=missing")
    steps += ["cmake --preset native-debug", "cmake --build --preset native-debug",
              "ctest --preset native-debug"]
    intro = ("With CMake and Conan (deps.json lists the packages, conanfile.py reads it):" if manager == "conan"
             else "With CMake:")
    return BUILDING.format(intro=intro, steps="\n".join(steps))


def drop_exports(root: Path) -> None:
    """The recipe's exports_sources without the .pk/ files (there is no .pk/)."""
    text = kit.changed_exports(root, lambda entries: [entry for entry in entries if not entry.startswith(".pk/")])
    if text is not None:
        lf(kit.recipe_file(root), text)


def packages(root: Path) -> Dict[str, object]:
    """deps.json, wherever the tree has it; {} when it can't be read."""
    path = resources.kit_tree().load(str(root)).path(str(root), "deps")
    try:
        return dict(json.loads(Path(path).read_text(encoding="utf-8")))
    except (OSError, ValueError, TypeError):
        return {}


def eject_plan(root: Path) -> List[str]:
    """What eject removes, from the project as its tree is now."""
    tree_module = resources.kit_tree()
    tree = tree_module.load(str(root))
    kit_rel = tree.rel("kit")
    remove: List[str] = []
    for name in tree_module.SCRIPT_NAMES:
        if root.joinpath(*tree.rel("scripts", name).split("/")).is_file():
            remove.append(tree.rel("scripts", name))
    if root.joinpath(*tree.rel("helpers").split("/")).is_dir():
        remove.append(tree.rel("helpers") + "/")
    if root.joinpath(*kit_rel.split("/")).is_dir():
        remove.append(kit_rel + "/")
    for rel in (".pk/", ".github/actions/pk-setup/"):
        if (root / rel).exists():
            remove.append(rel)
    runs_pk = re.compile(rf"{re.escape(tree.rel('scripts'))}/(pk|verify|package|release|bootstrap)\.py|pk-setup")
    for path in (*sorted((root / ".github" / "workflows").glob("*.y*ml")), root / ".gitlab-ci.yml",
                 root / "azure-pipelines.yml"):
        if path.is_file() and runs_pk.search(path.read_text(encoding="utf-8", errors="replace")):
            remove.append(path.relative_to(root).as_posix())
    agents = root / "AGENTS.md"
    if agents.is_file() and "built on ProjectKit" in agents.read_text(encoding="utf-8", errors="replace"):
        remove.append("AGENTS.md")
    return remove


def copy_modules(source: Path, target: Path, version: str, tree) -> None:
    """The kit's CMake modules (and what they read) into target: what a
    project keeps of the kit once pk is gone. Its tree is in them then."""
    target.mkdir(parents=True, exist_ok=True)
    for path in sorted(source.glob("*.cmake")):
        shutil.copy2(path, target / path.name)
    for extra in MODULE_EXTRAS:
        path = source.joinpath(*extra.split("/"))
        if path.is_dir():
            shutil.copytree(path, target.joinpath(*extra.split("/")),
                            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        elif path.is_file():
            target.joinpath(*extra.split("/")).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target.joinpath(*extra.split("/")))
    constants = target / "Constants.cmake"
    if constants.is_file():
        text = constants.read_text(encoding="utf-8")
        parts = re.search(r'set\(PK_TREE_DEFAULTS\n(.*?)\)', text, re.DOTALL)
        names = re.findall(r'"([^"=]+)=', parts.group(1)) if parts else []
        names += [key for key in tree.own() if key not in names]
        body = "\n".join(f'  "{key}={tree.paths[key]}"' for key in names)
        if parts:
            text = text[:parts.start()] + f"set(PK_TREE_DEFAULTS\n{body})" + text[parts.end():]
        lf(constants, text.replace('set(PK_TREE_OMITTED "")', f'set(PK_TREE_OMITTED "{";".join(sorted(tree.omit))}")')
           .replace("every folder's classic place.", "where this project has each part."))
    lf(target / "README.md", f"# CMake modules\n\nThe CMake functions this project uses (pk_create_library, "
                             f"pk_create_app, ...), from the kit\nof QCDX {version} (ProjectKit), under the "
                             "MIT license (LICENSE). They are this\nproject's own now: 'pk eject' left them "
                             "here, and nothing updates them.\n")


def modules_block(modules: str) -> str:
    return ("\n\n# The pk_* functions this project calls, kept by 'pk eject' (QCDX's, MIT)\n"
            f'list(APPEND CMAKE_MODULE_PATH "${{CMAKE_CURRENT_LIST_DIR}}/{modules}")\ninclude(ProjectKit)')


def new_since(root: Path, record: Dict[str, object]) -> List[str]:
    """What pk's commands made in the project after 'pk adopt' (build trees,
    stage/, presets Conan wrote, ...): eject removes those too."""
    existed = set(record.get("existed") or [])  # type: ignore[arg-type]
    found = [name for name in ARTIFACTS if name not in existed and (root / name).exists()]
    vcpkg = root / "vcpkg.json"
    if vcpkg.is_file() and VCPKG_WRITTEN in vcpkg.read_text(encoding="utf-8", errors="replace"):
        found.append("vcpkg.json")  # pk writes it from deps.json
    if "build" in existed and (root / "build").is_dir():
        before = set(record.get("build") or [])  # type: ignore[arg-type]
        found += [f"build/{name}" for name in sorted(os.listdir(root / "build")) if name not in before]
    return found


def undo_adopt(root: Path, record: Dict[str, object], dry_run: bool, yes: bool, modules: str = "",
               calls: Sequence[str] = ()) -> int:
    """Takes away what 'pk adopt' added, and what pk made since. With
    `modules`, the project's CMake calls pk_* functions: only the kit's CMake
    modules stay, in that folder, for them."""
    kits = resources.kits()
    added = [str(rel) for rel in record.get("added", []) if (root / str(rel)).exists()]  # type: ignore[union-attr]
    keep_deps = False
    if modules:
        keep_deps = bool(packages(root).get("packages"))
        if keep_deps and "deps.json" in added:
            added.remove("deps.json")
        target = root.joinpath(*modules.split("/"))
        if target.exists() and (not target.is_dir() or any(target.iterdir())):
            raise kit.Fail("PK909", f"{modules}/ is there already, and not empty", fixes=["--into=DIR"])
    remove = added + [rel for rel in new_since(root, record) if not (keep_deps and rel == "vcpkg.json")] + [MANIFEST]
    print(f"pk eject: back to before 'pk adopt' ({record.get('time', '?')})")
    if modules:
        print(f"keeps the kit's CMake modules in {modules}/: {len(calls)} pk_* calls need them, e.g. {calls[0]}"
              + ("; and deps.json, which lists packages" if keep_deps else ""))
    print("removes:")
    for rel in summarize(remove):
        print(f"  {rel}")
    files = "CMakeLists.txt and .gitignore" if record.get("gitignore") else "CMakeLists.txt"
    if modules:
        print(f"and points the kit's lines in CMakeLists.txt at {modules}/")
    elif record.get("cmake") or record.get("gitignore"):
        print(f"and puts {files} back as they were")
    if dry_run:
        print("dry run: nothing changed")
        return 0
    if not ask("go ahead?", yes):
        print("nothing changed")
        return 1

    staged = None
    if modules:
        tree = resources.kit_tree().load(str(root))
        source = Path(kits.locate(str(root))) if kits.shared_ref(str(root)) else \
            root.joinpath(*tree.rel("kit").split("/"))
        staged = Path(tempfile.mkdtemp(prefix="pk-eject."))
        copy_modules(source, staged / "modules", kits.version_of(str(source)), tree)

    originals = dict(record.get("originals") or {})  # type: ignore[arg-type]
    written = dict(record.get("written") or {})  # type: ignore[arg-type]
    lists = root / "CMakeLists.txt"
    block = str(record.get("cmake") or "")
    if block:
        text = read_exact(lists)
        if not modules and "CMakeLists.txt" in originals and digest(text) == written.get("CMakeLists.txt"):
            write_exact(lists, str(originals["CMakeLists.txt"]))
        else:
            found = next((variant for variant in (block, block.replace("\r\n", "\n"),
                                                  block.replace("\n", "\r\n").replace("\r\r\n", "\r\n"))
                          if variant in text), "")
            if found:
                again = modules_block(modules).replace("\n", newline_of(text)) if modules else ""
                write_exact(lists, text.replace(found, again, 1))
            else:
                print("  note: CMakeLists.txt no longer has the lines adopt added as they were: change them by hand")
    ignore = root / ".gitignore"
    extra = [str(line) for line in record.get("gitignore") or []]  # type: ignore[union-attr]
    if extra and ignore.is_file():
        text = read_exact(ignore)
        if ".gitignore" in originals and digest(text) == written.get(".gitignore"):
            if originals[".gitignore"] is None:
                ignore.unlink()
            else:
                write_exact(ignore, str(originals[".gitignore"]))
        else:
            lines = [line for line in text.splitlines(keepends=True)
                     if line.rstrip("\r\n") not in extra and line.rstrip("\r\n") != "# pk (QCDX)"]
            write_exact(ignore, "".join(lines))

    for rel in remove:
        path = root.joinpath(*rel.split("/"))
        if path.is_dir() and not path.is_symlink():
            kits.remove_tree(str(path))
        elif path.exists() or path.is_symlink():
            path.unlink()
    folders = {Path(rel).parent for rel in remove} | {Path(".cache")}
    for folder in sorted(folders, key=lambda p: -len(p.parts)):
        if folder.parts and (str(folder) != ".cache" or ".cache" not in (record.get("existed") or [])):
            kit.remove_empty(root / folder)
    if staged is not None:
        target = root.joinpath(*modules.split("/"))
        if target.is_dir():
            target.rmdir()
        shutil.copytree(staged / "modules", target)
        kits.remove_tree(str(staged))
    registry.forget([str(root)])
    if modules:
        print(f"done: no pk left, but the kit's CMake modules in {modules}/ that your pk_* calls use")
    else:
        print("done: the project is as it was before 'pk adopt'")
    return 0


def eject(root: Path, into: str, dry_run: bool, yes: bool, force: bool) -> int:
    kits = resources.kits()
    tree_module = resources.kit_tree()
    adopted = root / MANIFEST
    record = json.loads(adopted.read_text(encoding="utf-8")) if adopted.is_file() else None
    tree = tree_module.load(str(root))
    calls = pk_calls(root, [root.joinpath(*tree.rel("kit").split("/"))])
    if git_dirty(root) and not force and not dry_run:
        raise kit.Fail("PK909", "the repository has uncommitted changes", "git is how to undo an eject",
                       ["commit first", "--force ejects anyway"])
    if record is not None:
        return undo_adopt(root, record, dry_run, yes, (into or "cmake/modules") if calls else "", calls)

    manager = str(packages(root).get("manager", "conan"))
    modules = into or "cmake/modules"
    target = root.joinpath(*modules.split("/"))
    if target.exists() and (not target.is_dir() or any(target.iterdir())):
        raise kit.Fail("PK909", f"{modules}/ is there already, and not empty", fixes=["--into=DIR"])
    shared = kits.shared_ref(str(root))
    if shared:
        kits.locate(str(root))  # the shared kit must be here: its modules are what stays

    print(f"pk eject: {root.name} becomes a plain CMake project")
    print(f"moves the kit's CMake modules to {modules}/; they are the project's own then"
          + (f" ({len(calls)} pk_* calls, e.g. {calls[0]})" if calls else ""))
    print("removes:")
    for rel in eject_plan(root):
        print(f"  {rel}")
    print("README.md: a 'Building' section with the commands that build without pk, in the place of pk's")
    if dry_run:
        print("dry run: nothing changed")
        return 0
    if not ask("go ahead?", yes):
        print("nothing changed")
        return 1

    leave_pk_folder(root)
    tree = tree_module.load(str(root))
    kit_rel = tree.rel("kit")
    source = Path(kits.locate(str(root))) if shared else root.joinpath(*kit_rel.split("/"))
    if not (source / "ProjectKit.cmake").is_file():
        raise kit.Fail("PK909", f"no kit at {source}", fixes=["pk tree check", "pk kit"])
    remove = eject_plan(root)
    scripts_rel = tree.rel("scripts")

    with tempfile.TemporaryDirectory(prefix="pk-eject.") as temporary:
        staged = Path(temporary) / "modules"
        copy_modules(source, staged, kits.version_of(str(source)), tree)

        lists = root / "CMakeLists.txt"
        text = lists.read_text(encoding="utf-8", errors="surrogateescape")
        text = re.sub(r"^[ \t]*" + re.escape(kit.LOCATOR_LINE) + r"[ \t]*\r?\n", "", text, count=1,
                      flags=re.MULTILINE)
        new_path = f'"${{CMAKE_CURRENT_LIST_DIR}}/{modules}"'
        replaced = False
        for old in (kit.SHARED_PATH, f'"${{CMAKE_CURRENT_LIST_DIR}}/{kit_rel}"'):
            if old in text:
                text, replaced = text.replace(old, new_path, 1), True
                break
        if not replaced:
            print(f"  note: CMakeLists.txt does not name the kit the way pk new writes it: add {new_path} to "
                  "CMAKE_MODULE_PATH yourself")

        for rel in remove:
            path = root.joinpath(*rel.rstrip("/").split("/"))
            if path.is_dir():
                kits.remove_tree(str(path))
            elif path.is_file():
                path.unlink()
        for folder in (root.joinpath(*scripts_rel.split("/")), root / ".github"):
            kit.remove_empty(folder)
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.is_dir():
            target.rmdir()
        shutil.copytree(staged, target)
        lf(lists, text)
    drop_exports(root)
    readme = root / "README.md"
    section = building_section(manager, tree.rel("profiles"))
    if readme.is_file():
        lf(readme, ejected(system.read_text(readme), section, modules))
    else:
        lf(readme, f"# {root.name}\n" + section)
    registry.forget([str(root)])
    print("done: build with 'cmake --preset native-debug'" + (" after 'conan install'" if manager == "conan" else "")
          + " (README.md has the steps)")
    if (root / ".git").exists():
        print("review with 'git status', then commit")
    return 0


def eject_main(argv: List[str], project: Optional[Path]) -> int:
    into, dry_run, yes, force = "", False, False, False
    try:
        for arg in argv:
            key, sep, value = arg.partition("=")
            if arg in ("-h", "--help"):
                print(EJECT_USAGE)
                return 0
            if sep and key == "--into":
                into = value.replace("\\", "/").strip("/")
            elif arg in ("--dry-run", "-n"):
                dry_run = True
            elif arg in ("--yes", "-y"):
                yes = True
            elif arg == "--force":
                force = True
            else:
                raise kit.Fail("PK102" if arg.startswith("-") else "PK106", f"unexpected argument {arg}",
                               fixes=["pk eject [--into=DIR] [--dry-run] [--yes] [--force]"])
        if project is None:
            raise kit.Fail("PK200", "pk eject works on a QCDX project, and there is none here",
                           fixes=["cd into the project"])
        return eject(project, into, dry_run, yes, force)
    except kit.Fail as fail:
        errors.report(fail.code, f"pk eject: {fail.message}", fail.why, fail.fixes)
        return 2 if fail.code.startswith("PK1") else 1
    except resources.kits().KitError as error:
        errors.report(error.code, f"pk eject: {error.message}", error.why, error.fixes)
        return 1
