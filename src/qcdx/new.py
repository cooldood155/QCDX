"""pk new: a ready-to-build project from the template and the kit.

The template's sample project is called 'qcdx'; the project's own
scripts/bootstrap.py (the same code as 'pk rename') gives it the new name, so
creating and renaming a project can never disagree.
"""

from __future__ import annotations

import functools
import os
import re
import shutil
import subprocess
import sys
import tempfile
import types
from pathlib import Path
from typing import Dict, List, Optional, Sequence

from . import config, errors, registry, resources, system
from .layout import tree_part
from .readme import fit

TEMPLATE_NAME = "qcdx"
OPTIONS = ("kind", "lang", "ext", "namespace", "description", "version", "author", "url", "license", "tree", "layout",
           "place", "cxx-std", "c-std", "deps", "generator", "tests", "kit", "ide", "vcs", "ci", "cross", "presets",
           "modules")
SWITCHES = ("modules",)  # --modules is --modules=on
MANAGERS = ("conan", "vcpkg", "fetch", "cpm", "xrepo", "system", "conda", "spack", "none")
TEMPLATE_DESCRIPTION = "Template project built on ProjectKit"
ITEMS = ("headers", "sources", "apps", "tests")  # a tree's parts with a folder per library or app

USAGE = """\
usage: pk new NAME [DIR] [flag...]
       pk new                  on a terminal: asks for the name and every choice

Creates DIR (default ./NAME) with a library, an application, tests and a
build-time tool, all named NAME, that configures and builds right away. 'pk
add' puts more of them in it later.

  NAME                  letters, digits and _ - . +, like rocket, my-lib or
                        Notepad++ (2-101, a letter or a digit first; not a
                        name CMake, CTest or Windows keep for themselves)
  --namespace=NAME      the C++ namespace, a::b too: default NAME as C++ can
                        have it (my_lib for my-lib, time_ for time)
  --kind=KIND           full (default, all of those), library (no application),
                        header-only (a library of headers, and tests) or app
                        (an application in src/, nothing else)
  --lang=LANG           what the sample is written in: c++ (default) or c; both
                        languages build in either
  --ext=HEADER/SOURCE   what C++ files end with: hpp/cpp (default), h/cpp, hh/cc,
                        hxx/cxx, ... ('pk add' goes on with what there is)
  --description=TEXT    project(DESCRIPTION) and the Conan recipe
  --version=X.Y.Z       first version, default 0.0.0
  --author=TEXT         recipe author, default from 'git config user.name/email'
  --url=URL             recipe url, e.g. the repository's address
  --license=SPDX        recipe license, e.g. MIT (add the LICENSE file yourself)
  --tree=NAME|FILE      where each part goes: classic (default), minimal, one of
                        yours in ~/.pk/trees, or a tree file ('pk tree --help')
  --layout=NAME|FILE    where your code goes: classic (default, src/NAME/ and
                        include/NAME/), single, flat, merged (headers next to
                        their sources), libs, tiny, or yours in ~/.pk/layouts;
                        'pk tree list' shows where each puts everything
  --place=PART=PATH     one part somewhere else, more than once or comma
                        separated: --place=tests=test, --place=sources=src/.
                        (right in src/), --place=headers=lib/{name}/api
                        ('pk tree help': the parts, and what PATH can be)
  --omit=PART,...       leave parts out, e.g. --omit=tools,clangd,pre-commit
  --deps=MANAGER        where dependencies come from: conan (default), vcpkg,
                        fetch or cpm (CMake downloads their sources), xrepo,
                        conda, spack, system (what the system has), or none
                        (system, no packages, and plain tests unless --tests
                        says otherwise); 'pk dep switch' changes it later
  --tests=FRAMEWORK     catch2 (default), gtest, doctest, boost (Boost.Test), or
                        none (plain executables, no test package at all)
  --generator=NAME      CMake generator: Ninja (default), "Unix Makefiles",
                        "Ninja Multi-Config", ... or make, mingw, msys, multi
  --cxx-std=N           C++ standard: 17, 20, 23 (default) or 26
  --c-std=N             C standard: 99, 11, 17 or 23 (default)
  --kit=KIT             where the kit is: vendored (default, a copy in the
                        project), shared (this QCDX's kit, installed once in
                        ~/.pk/kits and shared), or a kit 'pk kit list' shows
                        (a version, or a saved kit's name); 'pk kit' changes it
  --ide=IDE,...         files for vscode and/or vs (Visual Studio); 'pk ide'
                        adds them later, and says how CLion and Xcode open it
  --ci=CI,...           files for github (default: GitHub Actions), gitlab
                        (GitLab CI) and/or azure (Azure Pipelines), or none;
                        'pk ci' changes them later
  --modules             the sample's interface is a C++ module (import NAME;), not a
                        header; 'pk add module' puts one in any project
  --cross=TARGET,...    the systems it can be built for from another one: default
                        the nine a new project has ('pk cross list' in one),
                        others ('pk cross add'), or none
  --presets=PATTERN     what the CMake presets are called: {target}-{type}
                        (default: native-debug), '[{target}-]{type}' (debug),
                        '{os}-{arch}-{compiler}-{type}' (linux-x86_64-gcc-debug)
  --vcs=git|none        version control: git (default, a repository and its
                        first commit) or none; pk rename, sync, tree apply and
                        release work either way. --no-git is --vcs=none
  --force               allow a DIR that exists and is not empty; a file of
                        yours in the project's way is kept as NAME.old
  -h, --help            this message

Defaults for every flag but --description and --force can be set once, in
~/.pk/config: 'pk config --help'. Flags given here win."""

# Same header pk.py's state_write() uses, so 'pk new' and 'pk sync' agree.
STATE = """\
# Written by "pk sync": the template cmake/projectkit comes from and
# the template commit it was last synced to. Keep it committed.
url={url}
branch={branch}
commit={commit}
"""

README_FOOTER = """
---

Created with [QCDX](https://github.com/cooldood155/QCDX) {version} (`pk new`).
Supported platforms and toolchains:
[BUILDING.md](https://github.com/cooldood155/QCDX/blob/v{version}/docs/BUILDING.md).
"""


class NewError(Exception):
    def __init__(self, message: str, fixes: Sequence[str] = ()) -> None:
        super().__init__(message)
        self.fixes = list(fixes)


def write_lf(path: Path, text: str) -> None:
    """Write with LF endings everywhere, like the template (.gitattributes eol=lf).

    Not Path.write_text(newline=...): that argument needs Python 3.10.
    """
    with open(path, "w", encoding="utf-8", newline="\n") as file:
        file.write(text)


def git_identity() -> str:
    try:
        name = system.git(["config", "user.name"]).stdout.strip()
        email = system.git(["config", "user.email"]).stdout.strip()
    except OSError:
        return ""
    name, email = name.replace('"', "'"), email.replace('"', "")
    if name and email:
        return f"{name} <{email}>"
    return name


def set_recipe_field(text: str, field: str, value: str) -> str:
    """Set (or add, after description) a class attribute of the recipe;
    an empty value removes it, so nothing of the template's recipe is kept."""
    line = '  {} = "{}"'.format(field, value.replace("\\", "\\\\"))
    pattern = re.compile(rf"^[ \t]*{field}[ \t]*=.*$", re.MULTILINE)
    if not value:
        return re.sub(rf"^[ \t]*{field}[ \t]*=.*\n", "", text, count=1, flags=re.MULTILINE)
    if pattern.search(text):
        return pattern.sub(lambda _m: line, text, count=1)
    anchor = re.compile(r"^([ \t]*description[ \t]*=.*)$", re.MULTILINE)
    return anchor.sub(lambda m: f"{m.group(1)}\n{line}", text, count=1)


def kit_names() -> types.SimpleNamespace:
    return kit_module("names")


@functools.lru_cache(maxsize=None)
def kit_module(name: str) -> types.SimpleNamespace:
    """One of the kit's own stand-alone modules (pklib/<name>.py)."""
    source = resources.real_kit_root() / "cmake" / "projectkit" / "scripts" / "pklib" / f"{name}.py"
    namespace = {"__name__": f"pklib_{name}", "__file__": str(source)}
    exec(compile(source.read_text(encoding="utf-8"), f"pklib/{name}.py", "exec"), namespace)
    return types.SimpleNamespace(**namespace)


def kit_generators() -> types.SimpleNamespace:
    return kit_module("generators")


def home_path(path: str) -> str:
    """'~/x' as the shell means it: cmd and PowerShell pass it on as it is, and
    so does bash after an '='."""
    return os.path.expanduser(path) if path == "~" or path.startswith(("~/", "~\\")) else path


def child_env(target: Path, **more: str) -> Dict[str, str]:
    """For the new project's own pk.py: its root, and no git variables of a
    hook that runs pk new."""
    return dict(system.git_env(), PK_REPO_ROOT=str(target), PK_SELF_NAME="pk", NO_COLOR="1", **more)


def resolve_tree(spec: str, omit: List[str], layout: str = "", places: Sequence[str] = ()):
    """The tree a new project gets, checked before anything is created."""
    kit_tree = resources.kit_tree()

    def named(value: str) -> str:
        value = home_path(value)
        return os.path.abspath(value) if value and os.path.isfile(value) else value

    option = "tree"
    try:
        tree = kit_tree.resolve(named(spec) or "classic")
        option = "layout"
        if layout:
            kit_tree.resolve_layout(named(layout))
        option = "place"
        kit_tree.arranged(tree, "", places)
        option = "omit"
        kit_tree.arranged(tree, "", (), omit)
        option = "tree"
        words = [word for word in (named(spec), named(layout), *places) if word and word != "classic"]
        return kit_tree.arranged(tree, named(layout), places, omit, ", ".join(words) or "classic")
    except kit_tree.TreeError as error:
        raise NewError(f"--{option}: {error}")


def apply_tree(target: Path, tree) -> None:
    """Move the fresh classic project to its tree with the project's own
    'pk tree apply', the same code that moves an existing project."""
    handle, conf = tempfile.mkstemp(prefix="pk-new-tree.", suffix=".conf")
    os.close(handle)
    try:
        write_lf(Path(conf), tree.to_conf())
        script = target / "scripts" / "pk.py"
        result = system.run([sys.executable, str(script), "tree", "apply", conf, "--yes", "--no-commit"], target,
                            child_env(target))
    finally:
        os.remove(conf)
    if result.returncode != 0:
        sys.stderr.write(result.stdout + result.stderr)
        raise NewError("moving the project to its tree failed (output above)")
    marker = "still name an old path"
    if marker in result.stdout:
        sys.stderr.write("  pk new: these lines still name a classic path (a QCDX bug, please report it):\n"
                         + result.stdout.split(marker, 1)[1].split("\n", 1)[1])


def code_files(target: Path) -> List[Path]:
    """The project's own C and C++ files, not the kit's."""
    kit, tree = tree_part(target, "kit", "cmake/projectkit"), resources.kit_tree()
    return [path for path in target.rglob("*") if tree.is_code(path.name) and kit not in path.parents
            and path.is_file()]


PAIRS = {"cpp": "hpp", "cc": "hh", "cxx": "hxx", "c++": "h++"}


def extensions(value: str) -> tuple:
    """--ext: (header, source). 'cc' alone is 'hh/cc'."""
    header, _, source = value.lower().replace(".", "").replace(",", "/").rpartition("/")
    header = header or PAIRS.get(source, "")
    if source not in PAIRS or header not in ("h", *PAIRS.values()):
        raise NewError(f"--ext is HEADER/SOURCE of h, {', '.join(PAIRS.values())} and {', '.join(PAIRS)}, "
                       f"not '{value}'")
    return header, source


def set_extensions(target: Path, tree, header: str, source: str) -> None:
    """Renames the sample's files. What the kit generates (export.hpp) keeps its name."""
    folders = {target.joinpath(*path.split("/")) if path else target for path in
               (tree.rel(key) for key in (*ITEMS, "tools") if tree.has(key))}
    own = [path for folder in folders for path in sorted(folder.rglob("*") if folder != target else folder.glob("*"))
           if path.is_file() and path.suffix in (".hpp", ".cpp")]
    names = {}
    for path in own:
        new = path.with_suffix(f".{header if path.suffix == '.hpp' else source}")
        names[path.name] = new.name
        if new != path:
            path.rename(new)
    pattern = re.compile(r"(?<![\w.-])(" + "|".join(map(re.escape, names)) + r")(?![\w.])")
    helpers = target.joinpath(*tree.rel("helpers", "verify").split("/"))
    code = (f".{header}", f".{source}", ".cpp", "CMakeLists.txt")
    files = [path for folder in (*folders, helpers) if folder.is_dir()
             for path in (folder.rglob("*") if folder != target else folder.glob("*"))
             if path.is_file() and path.name.endswith(code)]
    for path in files:
        text = path.read_text(encoding="utf-8")
        new = pattern.sub(lambda match: names[match.group(1)], text)
        if new != text:
            write_lf(path, new)
    agents = target / "AGENTS.md"
    if agents.is_file():
        write_lf(agents, agents.read_text(encoding="utf-8").replace("a new `.cpp`", f"a new `.{source}`", 1))


def name_sample(target: Path, name: str) -> None:
    """core.hpp is <NAME/core.hpp> in a folder of its library's; without one
    the sample is <NAME.hpp>, which can't be another library's."""
    for file in code_files(target):
        if file.parent.name == name and file.stem in ("core", "tests_core"):
            file.rename(file.with_name(file.name.replace("core", name)))
    for file in code_files(target):
        text = file.read_text(encoding="utf-8")
        named = re.sub(rf"<{re.escape(name)}/core\.(h|hpp)>", lambda m: f"<{name}/{name}.{m.group(1)}>", text)
        if named != text:
            write_lf(file, named)


def set_standards(target: Path, cxx: str, c: str) -> None:
    """The project's own 'pk std', after the tree is applied (it finds the
    profiles wherever the tree put them)."""
    args = [f"--cxx={cxx}"] if cxx else []
    args += [f"--c={c}"] if c else []
    project_pk(target, ["std", *args], "the standards")


def project_pk(target: Path, args: List[str], what: str) -> None:
    """Runs the new project's own pk.py (wherever the tree put it)."""
    script = tree_part(target, "scripts", "scripts") / "pk.py"
    result = system.run([sys.executable, str(script), *args], target, child_env(target))
    if result.returncode != 0:
        sys.stderr.write(result.stdout + result.stderr)
        raise NewError(f"setting {what} failed (output above)")


def tidy(target: Path) -> None:
    """A long project name leaves lines past .clang-format's limit: formats the sources then, with a clang-format."""
    config = target / ".clang-format"
    found = re.search(r"^ColumnLimit:\s*(\d+)", config.read_text(encoding="utf-8"), re.MULTILINE) \
        if config.is_file() else None
    if found and any(len(line) > int(found.group(1)) for path in code_files(target)
                     for line in path.read_text(encoding="utf-8").splitlines()):
        system.run([sys.executable, str(tree_part(target, "scripts", "scripts") / "pk.py"), "format"], target,
                   child_env(target))


def drop_tool_pins(target: Path) -> None:
    """--deps=none: no 'kind: tool' packages either (the CMake pin is Conan's)."""
    import json

    path = target / "deps.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["packages"] = {name: entry for name, entry in data.get("packages", {}).items()
                        if entry.get("kind") != "tool"}
    write_lf(path, json.dumps(data, indent=2) + "\n")


def set_manager(target: Path, manager: str) -> None:
    project_pk(target, ["dep", "switch", manager], "the package manager")


def create(name: str, directory: Optional[str], description: str, version: str, author: str, url: str,
           license_id: str, use_git: bool, force: bool, tree_spec: str = "", omit: Optional[List[str]] = None,
           cxx_std: str = "", c_std: str = "", deps: str = "", generator: str = "", tests: str = "",
           kit_spec: str = "", ide: str = "", layout: str = "", places: Sequence[str] = (),
           namespace: str = "", kind: str = "", lang: str = "", ci: str = "", ext: str = "",
           cross: str = "", preset_names: str = "", modules: str = "") -> Path:
    names, kinds = kit_names(), kit_module("kinds")
    if names.problem(name):
        better = names.suggestion(name)
        raise NewError(names.problem(name), [f"pk new {better}"] if better else [])
    if namespace and names.namespace_problem(namespace):
        raise NewError(f"--namespace: {names.namespace_problem(namespace)}")
    kind = kind or kinds.DEFAULT
    if kind not in kinds.KINDS:
        raise NewError(f"--kind is one of {', '.join(kinds.KINDS)}, not '{kind}'")
    lang = {"cpp": "c++", "cxx": "c++"}.get(lang.lower(), lang.lower()) or "c++"
    if lang not in kit_module("samples").LANGS:
        raise NewError(f"--lang is c++ or c, not '{lang}'")
    if modules and modules.lower() not in (*config.TRUE, *config.FALSE):
        raise NewError(f"--modules is on or off, not '{modules}'")
    module = config.flag(modules)
    if module and (lang == "c" or kind == "header-only" or cxx_std == "17"):
        raise NewError("--modules: " + (
            "C has none" if lang == "c" else "a module is compiled, and this is only headers" if kind == "header-only"
            else "they need C++20 (--cxx-std=20 or newer)"))
    exts = extensions(ext) if ext else ("hpp", "cpp")
    if ext and lang != "c++":
        raise NewError("--ext is for C++ files, C's are .h and .c")
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version):
        raise NewError("--version must be X.Y.Z")
    for label, value, choices in (("cxx-std", cxx_std, ("17", "20", "23", "26")),
                                  ("c-std", c_std, ("99", "11", "17", "23"))):
        if value and value not in choices:
            raise NewError(f"--{label} is one of {', '.join(choices)}, not '{value}'")
    if deps and deps not in MANAGERS:
        raise NewError(f"--deps is one of {', '.join(MANAGERS)}, not '{deps}'")
    frameworks = kit_module("frameworks")
    if tests and tests not in frameworks.FRAMEWORKS:
        raise NewError(f"--tests is one of {', '.join(frameworks.FRAMEWORKS)}, not '{tests}'")
    if generator:
        known = kit_generators()
        if not known.resolve(generator):
            raise NewError(f"--generator: unknown generator '{generator}': {', '.join(known.known())}, or "
                           "make, mingw, msys, multi, nmake, xcode, vs")

    ides = [word for word in re.split(r"[,\s]+", ide) if word]
    known_ides = kit_module("ide")
    for word in ides:
        if not known_ides.resolve(word):
            raise NewError(f"--ide: no IDE '{word}': {', '.join(known_ides.IDES)}")
    known_cis = kit_module("cihost")
    try:
        cis = known_cis.parse(ci) if ci else None
    except ValueError as error:
        raise NewError(f"--ci: no CI '{error}': {', '.join(known_cis.CIS)} or none; any other one runs "
                       "'pk ci run' (CI.md)")

    known_crosses, known_presets = kit_module("crosses"), kit_module("presets")
    crossed = None if cross in ("", "default") else [] if cross == "none" else [
        word[len("cross-"):] if word.startswith("cross-") else word for word in re.split(r"[,\s]+", cross) if word]
    for word in crossed or []:
        if not known_crosses.find(word):
            better = known_crosses.suggestions(word)
            raise NewError(f"--cross: no target '{word}'" + (f"; did you mean {better[0]}?" if better else "")
                           + " ('pk cross list --all' in a project shows them)")
    if preset_names and known_presets.problem(preset_names):
        raise NewError(f"--presets: '{preset_names}': {known_presets.problem(preset_names)}")

    shared_ref = ""
    if kit_spec and kit_spec != "vendored":
        kits = resources.kits()
        shared_ref = resources.version() if kit_spec == "shared" else kit_spec
        problem = kits.ref_problem(shared_ref)
        if problem:
            raise NewError(f"--kit: {problem}; or vendored, shared")
        if shared_ref != resources.version() and not kits.find(shared_ref):
            raise NewError(f"--kit: kit '{shared_ref}' is not installed ('pk kit list' shows what is; "
                           f"'pk kit install {shared_ref}' for a release)")
    for label, value in (("description", description), ("author", author), ("url", url),
                         ("license", license_id)):
        if '"' in value or "\n" in value:
            raise NewError(f"--{label} cannot contain quotes or newlines")

    target = place_for(name, directory, force)
    there = target.exists()
    crowded = there and any(target.iterdir())
    if kind == "app" and not layout and not any(place.startswith("apps") for place in places):
        places = [*places, "apps=src/."]  # one application and nothing beside it
    omit = [*(omit or []), *(known_cis.PARTS if cis is not None and "github" not in cis else ())]
    tree = resolve_tree(tree_spec, [*omit, *kinds.OMIT[kind]], layout, places)

    print(f"pk new: {name} in {target} (QCDX {resources.version()})")
    longest = len(str(target)) + 3 * len(name) + 75  # build/native-relwithdebinfo/tests/CMakeFiles/NAME_tests.dir/...
    if os.name == "nt" and longest > 259:
        print(f"  note: paths in its build trees get about {longest} characters long, and Windows stops at 260: "
              "give it a shorter name or folder")
    place = beside(target) if crowded else target
    try:
        fill(place, name, namespace or names.namespace(name), description, version, author, url, license_id, tree,
             cxx_std, c_std, deps, generator, tests, shared_ref, kit_spec, ides, kind, lang, cis, exts, crossed,
             preset_names, module)
        if crowded:
            for old in move_in(place, target):
                print(f"  yours is kept as {old}")
    except BaseException:  # half a project helps nobody: 'pk new' again would find the folder not empty
        if not crowded:
            for made in list(target.iterdir()) if target.is_dir() else []:
                shutil.rmtree(made, ignore_errors=True) if made.is_dir() else made.unlink()
            if not there and target.is_dir():
                target.rmdir()
        raise
    finally:
        if crowded:
            shutil.rmtree(str(place), ignore_errors=True)
    if not (use_git and init_git(target, name)):
        write_sync_base(target)
    return target


def beside(target: Path) -> Path:
    """A new folder next to the target, or a temporary one where that can't be."""
    try:
        return Path(tempfile.mkdtemp(prefix=f".{target.name}-", dir=str(target.parent)))
    except OSError:
        return Path(tempfile.mkdtemp(prefix="pk-new."))


def move_in(made: Path, target: Path) -> List[str]:
    """Moves a new project into a folder that has files; the new names of those
    that were in its way."""
    kept = []

    def set_aside(path: Path) -> None:
        old, number = path.with_name(f"{path.name}.old"), 1
        while old.exists():
            number += 1
            old = path.with_name(f"{path.name}.old{number}")
        path.rename(old)
        kept.append(old.relative_to(target).as_posix())

    for path in sorted(made.rglob("*")):
        place = target / path.relative_to(made)
        if path.is_dir():
            if place.exists() and not place.is_dir():
                set_aside(place)
            place.mkdir(exist_ok=True)
            continue
        if place.is_file() and place.read_bytes() == path.read_bytes():
            continue
        if place.exists():
            set_aside(place)
        shutil.move(str(path), str(place))
    return kept


def place_for(name: str, directory: Optional[str], force: bool) -> Path:
    """The new project's folder, or a NewError when it can't be there."""
    names = kit_names()
    target = system.full_path(Path(home_path(directory or name)))
    if names.path_problem(str(target)):
        raise NewError(names.path_problem(str(target)), names.path_fixes(str(target)))
    if target.exists() and (not target.is_dir() or (any(target.iterdir()) and not force)):
        raise NewError(f"{target} exists and is not {'empty' if target.is_dir() else 'a folder'}",
                       ["pk new --force ...    (uses it anyway; a file of yours in the way is kept as NAME.old)"]
                       if target.is_dir() else [])
    return target


def fill(target: Path, name: str, namespace: str, description: str, version: str, author: str, url: str,
         license_id: str, tree, cxx_std: str, c_std: str, deps: str, generator: str, tests: str, shared_ref: str,
         kit_spec: str, ides: List[str], kind: str, lang: str, cis: Optional[List[str]], exts: tuple,
         crossed: Optional[List[str]], preset_names: str, module: bool) -> None:
    """Writes the project into `target`; create() has checked every choice."""
    names, frameworks, known_ides = kit_names(), kit_module("frameworks"), kit_module("ide")
    samples = kit_module("samples")
    resources.copy_tree(resources.template_root(), target)
    resources.copy_kit(target)

    if name != TEMPLATE_NAME or namespace != TEMPLATE_NAME:
        bootstrap = [sys.executable, str(target / "scripts" / "bootstrap.py"), name, f"--from={TEMPLATE_NAME}",
                     f"--namespace={namespace}", "--yes", "--force", "--allow-ambiguous"]
        result = system.run(bootstrap, target, dict(child_env(target), PK_SELF_NAME="pk rename"))
        if result.returncode != 0:
            sys.stderr.write(result.stdout + result.stderr)
            raise NewError("renaming the template failed (output above)")
    if namespace != name:
        why = " (C++, C or a system's headers have that word already)" if namespace == f"{name}_" else ""
        print(f"  namespace: {namespace}{why}")

    # Description and version are set here, not by the rename, which is
    # skipped when NAME is the template's own name.
    cmake = target / "CMakeLists.txt"
    text = cmake.read_text(encoding="utf-8")
    quoted = (description or name).replace("\\", "\\\\").replace("$", "\\$")
    text = re.sub(r'(DESCRIPTION\s*)"[^"]*"', lambda m: f'{m.group(1)}"{quoted}"', text, count=1)
    text = re.sub(r"(project\s*\([^)]*?VERSION\s+)[0-9]+\.[0-9]+\.[0-9]+", lambda m: m.group(1) + version, text,
                  count=1, flags=re.IGNORECASE)
    write_lf(cmake, text)

    recipe = target / "conanfile.py"
    text = set_recipe_field(recipe.read_text(encoding="utf-8"), "description", description or name)
    # The template's recipe names its own author, url and license; a new
    # project gets the given values (author: the git identity) or none.
    for field, value in (("license", license_id), ("author", author or git_identity()), ("url", url)):
        text = set_recipe_field(text, field, value)
    write_lf(recipe, text)

    readme = target / "README.md"
    if readme.is_file():
        text = readme.read_text(encoding="utf-8").replace(TEMPLATE_DESCRIPTION, description or name, 1)
        # the rename made 'pipx install qcdx' install the project
        text = text.replace(f"pipx install {name}`", "pipx install qcdx`")
        write_lf(readme, text + README_FOOTER.format(version=resources.version()))

    state = target / "scripts" / "helpers" / "pk" / "upstream.conf"
    state.parent.mkdir(parents=True, exist_ok=True)
    write_lf(state, STATE.format(url=resources.UPSTREAM_URL, branch=resources.UPSTREAM_BRANCH,
                                 commit=resources.commit()))

    if deps == "none" or not tree.has("tests"):
        tests = tests or "none"
    tests = tests or frameworks.DEFAULT
    word = names.identifier(name)
    if kind != "full" or lang != "c++" or tests != frameworks.DEFAULT or module:
        sample = samples.Library(name, namespace, word, lang, word, word if module else "")
        kit_module("kinds").apply(str(target), samples, sample, kind, tests)
    if kind != "full":
        print(f"  kind: {kind}")
    if lang != "c++":
        print(f"  language: {lang.upper()}")
    if module:
        print(f"  C++ module: import {word}; (needs GCC 14, Clang 16 or Visual Studio 2022, and CMake 3.28)")
    if tests != frameworks.DEFAULT:
        frameworks.apply(str(target), name, tests)
        if tree.has("tests"):
            print(f"  tests: {tests}")
    if deps == "none":
        drop_tool_pins(target)

    template = names.template_folder(str(resources.kit_root()))
    if name != TEMPLATE_NAME and names.kit_uses(name, str(target / "cmake" / "projectkit"), template):
        print(f"  note: the kit uses '{name}' as its own word, 'pk rename' away from it needs --allow-ambiguous")

    if not tree.is_classic():
        if tree.has("headers") and tree.folder("headers", name) == tree.base("headers", name):
            name_sample(target, name)
        apply_tree(target, tree)
        moved = ", ".join(f"{key} -> {tree.folder(key, name) or '.'}" if key in ITEMS else f"{key} -> {path}"
                          for key, path in tree.moved().items())
        print(f"  tree: {tree.origin}" + (f"; {moved}" if moved else "")
              + (f"; left out: {' '.join(sorted(tree.omit))}" if tree.omit else ""))
    if exts != ("hpp", "cpp"):
        set_extensions(target, tree, *exts)
        print(f"  files: .{exts[0]} and .{exts[1]}")

    if (cxx_std and cxx_std != "23") or (c_std and c_std != "23"):
        set_standards(target, cxx_std, c_std)
        print(f"  standards: C++{cxx_std or '23'}, C{c_std or '23'}")

    if deps and deps != "conan":
        set_manager(target, "system" if deps == "none" else deps)
        print(f"  dependencies: {deps}")
    if readme.is_file():
        write_lf(readme, fit(readme.read_text(encoding="utf-8"), tests, deps or "conan", deps != "none"))

    if generator and generator.lower() != "ninja":
        project_pk(target, ["generator", generator], "the generator")
        print(f"  generator: {generator}")

    if shared_ref:
        from . import kit

        try:
            kit.share(target, shared_ref, "discard", quiet=True)
        except kit.Fail as fail:
            raise NewError(f"--kit={kit_spec}: {fail.message}")
        print(f"  kit: shared {shared_ref} ({kit.short(resources.kits().kit_dir(shared_ref))}), none in the project")
        made = resources.kits().version_of(resources.kits().body(resources.kits().kit_dir(shared_ref)))
        if made != resources.version():
            print(f"  note: kit {shared_ref} is QCDX {made}'s, the rest of the project QCDX {resources.version()}'s")

    if cis is not None:
        missing = [each for each in cis if each != "github" or not tree.has("verify-ci")]
        if missing:
            project_pk(target, ["ci", "add", *missing], "the CI files")
        print(f"  ci: {', '.join(cis) or 'none'}")
    if crossed is not None:
        standard = kit_module("crosses").STANDARD
        for verb, wanted in (("remove", [each for each in standard if each not in crossed]),
                             ("add", [each for each in crossed if each not in standard])):
            if wanted:
                project_pk(target, ["cross", verb, *wanted], "the cross targets")
        print(f"  cross targets: {', '.join(crossed) or 'none'}")
    if preset_names and preset_names != kit_module("presets").DEFAULT:
        project_pk(target, ["presets", "names", preset_names], "the presets' names")
        print(f"  presets: {preset_names}")
    if ides:
        project_pk(target, ["ide", "add", *ides], "the IDE files")
        print(f"  ide: {', '.join(known_ides.resolve(word) for word in ides)}")
    tidy(target)


def write_sync_base(target: Path) -> None:
    """Without git, 'pk sync' merges against the kit as it came: this QCDX's."""
    plain = kit_module("plainsync")
    pairs = [(path, path) for path in plain.DEFAULT_PATHS]
    plain.write_base(str(target), plain.read_files(plain.files_of(str(resources.kit_root()), pairs, local=False)))
    print(f"  no version control: {plain.BASE_FILE} keeps the kit as it came, for 'pk sync'")


def last_line(text: str) -> str:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return lines[-1] if lines else "(git said nothing)"


def init_git(target: Path, name: str) -> bool:
    """False when the project is in no git repository afterwards."""
    git = system.git
    try:
        # the folder's place in its repository: '' at the top. Not its path,
        # which MSYS2's git spells /c/... and another git C:/...
        inside = git(["rev-parse", "--show-prefix"], target)
    except OSError:
        print("  git not found, skipped the repository (run 'git init' later)")
        return False
    if inside.returncode == 0 and inside.stdout.strip():
        top = git(["rev-parse", "--show-toplevel"], target).stdout.strip()
        print(f"  inside the git repository {top}, no new repository created")
        return True
    if inside.returncode != 0:
        made = git(["init", "-q", "-b", "main"], target)
        if made.returncode != 0:
            made = git(["init", "-q"], target)  # git older than 2.28
        if made.returncode != 0:
            print(f"  'git init' failed, skipped the repository: {last_line(made.stderr)}")
            return False
    staged = git(["add", "-A"], target)
    if staged.returncode != 0:
        print(f"  git: 'git add' failed, nothing is committed: {last_line(staged.stderr)}")
        return True
    message = f"Create {name} with QCDX {resources.version()}"
    # Inherit the terminal so a commit signing passphrase can be asked for. No packing in the background: on
    # Windows the next git command can fail on a file that is just being packed.
    commit = ["git", "-c", "gc.auto=0", "-c", "maintenance.auto=false", "commit", "-q", "-m", message]
    try:
        committed = subprocess.run(commit, cwd=str(target), env=system.git_env()).returncode == 0
        fixed = False
        if not committed and git(["diff", "--quiet"], target).returncode != 0:
            # A commit hook (pre-commit from git's template directory, say)
            # fixed files and failed, as formatters do: commit with its fixes.
            fixed = True
            git(["add", "-A"], target)
            committed = subprocess.run(commit, cwd=str(target), env=system.git_env()).returncode == 0
    except KeyboardInterrupt:
        print(f"\n  git: first commit interrupted, files are staged (finish with: git commit -m \"{message}\")")
        return True
    if committed:
        print(f"  git: first commit '{message}'" + (" (with the commit hooks' fixes)" if fixed else ""))
    elif fixed:
        print("  git: files are staged; the commit hooks failed twice, even after their own fixes (their output is "
              f"above). Fix what they report, then: git add -A && git commit -m \"{message}\"")
    else:
        print("  git: files are staged, the first commit failed (check user.name/user.email or the signing key, "
              "then commit)")
    return True


LAYOUTS = {
    "classic": "src/NAME/ include/NAME/ apps/NAME/ tests/NAME/: any number of libraries",
    "single": "src/ include/NAME/ app/ tests/: one library, one app",
    "flat": "src/ (with main.cpp) include/ tests/: no folder of their own at all",
    "merged": "src/NAME/ has the headers too, apps/NAME/ tests/NAME/",
    "libs": "libs/NAME/ has everything of a library, apps/NAME/",
    "tiny": "right in the project's folder, tests/: for a few files",
}

KINDS = {
    "full": "a library, an application that uses it, tests and a build-time tool",
    "library": "a library and its tests",
    "header-only": "a library of headers, nothing to link, and its tests",
    "app": "an application right in src/, nothing else",
}

QUESTIONS = (
    # key, question, choices (empty: free text)
    ("kind", "what it is", KINDS),
    ("lang", "language of the sample code (both build in either)", ("c++", "c")),
    ("tree", "tree (minimal: the kit, scripts and settings out of sight in .pk/)", ("classic", "minimal")),
    ("layout", "layout (where your code goes)", LAYOUTS),
    ("kit", "kit (vendored: a copy in the project; shared: installed once, in ~/.pk/kits)",
     ("vendored", "shared")),
    ("deps", "package manager", MANAGERS),
    ("tests", "test framework", ("catch2", "gtest", "doctest", "boost", "none")),
    ("generator", "generator", ("Ninja", "Unix Makefiles", "Ninja Multi-Config")),
    ("ci", "CI (files that build and test every push there)", ("github", "gitlab", "azure", "none")),
    ("cxx-std", "C++ standard", ("23", "17", "20", "26")),
    ("c-std", "C standard", ("23", "99", "11", "17")),
    ("namespace", "C++ namespace (a::b is one in another)", ()),
    ("license", "license (SPDX id, empty for none)", ()),
    ("description", "one-line description", ()),
)


def interactive() -> bool:
    return os.environ.get("PK_INTERACTIVE") == "1" or (sys.stdin.isatty() and sys.stdout.isatty())


def answered(prompt: str) -> Optional[str]:
    """What is typed at the prompt, None at the end of a piped input. On a
    terminal Ctrl-D stops the questions, as Ctrl-C does."""
    try:
        return system.typed(prompt)
    except EOFError:
        if sys.stdin.isatty():
            raise KeyboardInterrupt from None
        return None


def ask(question: str, default: str, choices=()) -> str:
    """One question; Enter keeps the default, a choice can be its number, and
    a '.' (no more questions) comes back as it is."""
    shown = f" [{default}]" if default else ""
    if choices:
        print(f"{question}:")
        about = choices if isinstance(choices, dict) else {}
        choices = list(choices)
        for index, choice in enumerate(choices, 1):
            print(f"  {index}. {choice}{'  ' + about[choice] if choice in about else ''}"
                  f"{'  (default)' if choice == default else ''}")
    while True:
        answer = answered(f"{question}{shown}: " if not choices else f"choose 1-{len(choices)}{shown}: ")
        if not answer:
            return default
        if not choices and '"' in answer:
            print("  no double quotes: it goes into CMakeLists.txt and conanfile.py as it is")
            continue
        if answer == ".":
            return answer
        if choices and answer.isdigit() and 1 <= int(answer) <= len(choices):
            return choices[int(answer) - 1]
        if not choices or answer in choices or answer.lower() in (c.lower() for c in choices):
            return next((c for c in choices if c.lower() == answer.lower()), answer)
        print(f"  '{answer}' is not one of: {', '.join(choices)}")


def wizard(options: Dict[str, str], force: bool = False) -> Optional[str]:
    """'pk new' with no NAME, on a terminal: asks for everything, with your
    ~/.pk/config defaults (and the flags given) as the answers Enter keeps."""
    print("pk new: a new C/C++ project. Enter keeps the [default], a . keeps all of them from there on;\n"
          "'pk new --help' has every flag.\n")
    names = kit_names()
    while True:
        name = answered("project name: ")
        if name is None:
            return None
        problem = names.problem(name) if name else "a name is needed"
        if not problem:
            try:
                place_for(name, None, force)
                break
            except NewError as error:
                problem = str(error)
        print(f"  {problem}")
    options["namespace"] = options["namespace"].replace("{name}", names.identifier(name)) or names.namespace(name)
    for key, question, choices in QUESTIONS:
        if key == "tests" and options.get("kind") == "app":
            continue  # it has none
        default = options.get(key, "")
        if not default and choices:
            default = next(iter(choices))
        answer = ask(question, default, choices)
        while key == "namespace" and answer != "." and names.namespace_problem(answer):
            print(f"  {names.namespace_problem(answer)}")
            answer = ask(question, default, choices)
        print()
        if answer == ".":
            break
        if options.get(key) or answer != default:  # pk's own defaults can depend on the other answers
            options[key] = answer
    return name


def main(argv: List[str]) -> int:
    name = ""
    directory: Optional[str] = None
    options = dict(dict.fromkeys(OPTIONS, ""), version="0.0.0")
    omit: List[str] = []
    use_git, force = True, False

    saved, warnings = config.defaults()
    for warning in warnings:
        sys.stderr.write(f"warning: {warning}\n")
    for option in options:
        if option != "description" and f"new.{option}" in saved:
            options[option] = saved[f"new.{option}"]
    if "new.omit" in saved:
        omit = [word for word in re.split(r"[,\s]+", saved["new.omit"]) if word]
    if "new.git" in saved:
        use_git = config.flag(saved["new.git"])
    if saved.get("new.vcs"):
        use_git = saved["new.vcs"] != "none"

    given_omit = False
    places: List[str] = [word.strip() for word in options["place"].split(",") if word.strip()]
    for arg in argv:
        key, sep, value = arg.partition("=")
        if arg in ("-h", "--help"):
            print(USAGE)
            return 0
        if sep and key == "--vcs":
            if value not in ("git", "none"):
                errors.report("PK104", f"pk new: --vcs is git or none, not '{value}'")
                return 2
            use_git = value == "git"
        elif sep and key == "--place":
            places += [word.strip() for word in value.split(",") if word.strip()]
        elif sep and key[2:] in options and key.startswith("--"):
            options[key[2:]] = value
        elif sep and key == "--omit":
            if not given_omit:
                omit, given_omit = [], True
            omit += [word for word in re.split(r"[,\s]+", value) if word]
        elif arg == "--no-git":
            use_git = False
        elif arg == "--git":
            use_git = True
        elif arg == "--force":
            force = True
        elif arg.startswith("--") and arg[2:] in SWITCHES:
            options[arg[2:]] = "on"
        elif not sep and arg.startswith("--") and (arg[2:] in options or arg == "--omit"):
            errors.report("PK104", f"pk new: {arg} needs a value, written {arg}=VALUE")
            return 2
        elif arg.startswith("-"):
            flags = [f"--{option}" for option in options] + ["--omit", "--no-git", "--git", "--force", "--help"]
            right = errors.closest(key, flags)
            errors.report("PK102", f"pk new: unknown option {arg}",
                          fixes=([f"{right}, not {key}"] if right else []) + ["pk new --help    (every option)"])
            return 2
        elif not name:
            name = arg
        elif directory is None:
            directory = arg
        else:
            errors.report("PK106", f"pk new: unexpected argument {arg}", fixes=["pk new NAME [DIR] [flag...]"])
            return 2
    if not name and interactive():
        name = wizard(options, force) or ""
    if not name:
        errors.report("PK106", "pk new: missing NAME", fixes=["pk new NAME [DIR] [flag...]",
                                                            "pk new --help    (every option)",
                                                            "pk new    (on a terminal: asks for everything)"])
        return 2
    url = options["url"].replace("{name}", name)
    namespace = options["namespace"].replace("{name}", kit_names().identifier(name))
    from . import workspace

    try:
        there = workspace.taken_name(name, system.full_path(Path(home_path(directory or name))))
        if there:
            raise NewError(f"the workspace this folder is in has a project called {name}: {there}",
                           ["another name: its projects find each other by it"])
        target = create(name, directory, options["description"], options["version"], options["author"],
                        url, options["license"], use_git, force, options["tree"], omit,
                        options["cxx-std"], options["c-std"], options["deps"], options["generator"],
                        options["tests"], options["kit"], options["ide"], options["layout"], places, namespace,
                        options["kind"], options["lang"], options["ci"], options["ext"], options["cross"],
                        options["presets"], options["modules"])
    except NewError as error:
        message, option = str(error), re.match(r"--([\w-]+)", str(error))
        if option and f"new.{option.group(1)}" in saved and not any(arg.startswith(option.group()) for arg in argv):
            message = f"new.{message[2:]} (set in {config.config_file()})"  # a flag nobody typed
        errors.report("PK904", f"pk new: {message}", fixes=error.fixes)
        return 1
    registry.remember(target)
    shown = system.shown(target)
    if re.search(r"[^\w./\\:~+@,-]", shown):
        shown = f'"{shown}"'
    steps = [f"cd {shown}", "pk doctor        check the tools",
             "pk build         install dependencies, configure and build"]
    tree = resources.kit_tree().load(str(target))
    if tree.has("apps"):
        steps.append(f"pk run           run the {name} application")
    if tree.has("tests"):
        steps.append("pk test          build and run the tests")
    steps.append("pk tree          where each part of the project lives")
    print("\nnext:\n" + "".join(f"  {step}\n" for step in steps))
    if not options["license"]:
        print("  Choose a license: add a LICENSE file (releases attach it) and pass --license next time\n"
              "  (or set it once: pk config set new.license MIT).")
    workspace.join(target)
    return 0
