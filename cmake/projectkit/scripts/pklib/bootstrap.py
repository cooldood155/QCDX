"""Rename of a project created from the template: directories, file names and
file contents, in that order.

The kit (cmake/projectkit/, or wherever .pk/tree.conf puts it) is never changed
because nothing in it uses a specific project name, and neither are the files
'pk sync' and 'pk kit' keep (the scripts/*.py launchers, pk-setup, .pk/kit.*). Git is how you undo; the
script won't run on a dirty git repository tree unless the --force flag is given.
"""

from __future__ import annotations

import os
import re
from sys import stdin
from typing import Dict, Iterator, List, Optional, Set

from . import tree as pktree
from .problems import Problem, fix_hint
from .problems import report as report_problem
from .names import CODE_EXTS, Names, Renamer, kit_uses, namespace_problem, problem, template_folder
from .common import (KIT_DIR, C, capture, confirm, detect_project, entry, has_file, out, repo_root, run,
                     setup_output)

USAGE = """\
usage: {self} <new-name> [flag...]
       {self} --namespace=NAMESPACE [flag...]

Renames every directory, file name and file content occurrence of the current
project name. The kit ({kit}) is excluded.

flags:
  --from=NAME          current name, default: the name in project()
  --namespace=NAME     the C++ namespace of its code, a::b too; default: the
                       new name (my_lib for my-lib), in the place of the old
                       name's. Alone it renames only the namespace
  --description=TEXT   replace DESCRIPTION in CMakeLists.txt and the recipe
  --url=URL            replace url in the recipe
  --version=X.Y.Z      replace VERSION in CMakeLists.txt
  --dry-run            list what would change, touch nothing
  --yes, -y            do not ask for confirmation
  --force              run even when the git tree is dirty
  --allow-ambiguous    rename even when the kit uses the current name as a
                       word; review every change with 'git diff' afterwards
  --help, -h           this message

A name is 2-101 letters, digits and _ - . + (a letter or a digit first) and not
a name CMake, CTest or Windows keep for themselves. Each place gets the form it
can have: for my-lib that is my-lib in folders, files, #include, CMake targets
and strings, my_lib in C++ code and MY_LIB in macros and CMake options.

Only whole parts of identifiers are renamed: for a project called 'name',
'name_app' and 'NAME_BUILD_TESTS' change, 'names' and 'skip_name' do not."""

NEXT = """
next:
  git diff --stat
  ./{scripts}/package.py reference
  ./{scripts}/package.py install --build_type=Debug
  cmake --preset native-debug
  ./{scripts}/verify.py run --build_type=Debug

then review by hand:
  CMakeLists.txt   DESCRIPTION and VERSION
  conanfile.py     description, url, package_info libs
  README.md        still describes the template"""

GENERATED = {".git", "build", "stage", "_install", ".conan-cache"}


def is_kit(folder: str) -> bool:
    """A kit's folder, also another project's below this one (a submodule)."""
    return os.path.isfile(os.path.join(folder, "ProjectKit.cmake"))


def current_namespace(paths: List[str], default: str) -> str:
    """The namespace the project's code is in: the name's own one, that one in
    others (acme::name), or what its files open most."""
    counts: Dict[str, int] = {}
    for path in paths:
        if path.lower().endswith(CODE_EXTS):
            text = (read_text_bytes(path) or b"").decode("latin-1")
            for found in re.finditer(r"^[ \t]*(?:inline[ \t]+)?namespace[ \t]+([A-Za-z_]\w*(?:::\w+)*)[ \t]*\{", text,
                                     re.MULTILINE):
                counts[found.group(1)] = counts.get(found.group(1), 0) + 1
    whole = {found.group() for name in counts
             for found in [re.match(rf"(?:\w+::)*{re.escape(default)}(?![\w])", name)] if found}
    if default in whole or not counts:
        return default
    return min(whole, key=len) if whole else max(sorted(counts), key=lambda name: counts[name])


def app_namespace(text: str, project: Names) -> str:
    """The app of the project's name has its generated app_paths() in the
    project's namespace: pk_create_app() says so where that is another one than
    the name gives."""
    def change(found: "re.Match[str]") -> str:
        call, gap, rest = found.group("call"), found.group("gap") or " ", found.group("rest")
        given = re.search(r"\s+NAMESPACE\s+([^\s()]+)", rest)
        if given and given.group(1) != project.namespace:
            return found.group()
        rest = rest.replace(given.group(), "", 1) if given else rest
        return call + (f"{gap}NAMESPACE {project.namespace}" if project.namespace != Names(project.name).namespace
                       else "") + rest

    return re.sub(rf"(?P<call>\bpk_create_app\((?P<gap>\s*)NAME\s+{re.escape(project.name)}(?=[\s)]))(?P<rest>[^()]*)",
                  change, text)


def die(message: str) -> None:
    report_problem(Problem("PK901", message))
    raise SystemExit(1)


def usage_error(code: str, message: str) -> int:
    report_problem(Problem(code, message, fixes=[fix_hint("pk rename NEW_NAME [--dry-run]"),
                                                 fix_hint("pk rename --help    (every flag)")], status=2))
    return 2


def note(message: str) -> None:
    out(f"{C.bold}--{C.reset} {message}")


def shown_path(path: str) -> str:
    return path.replace(os.sep, "/")


def relative(path: str) -> str:
    return os.path.normpath(path).replace(os.sep, "/")


def text_files(top: str, skip: Set[str], skip_paths: Set[str] = frozenset()) -> Iterator[str]:
    for directory, dirs, files in os.walk(top):
        dirs[:] = sorted(d for d in dirs if d not in skip and relative(os.path.join(directory, d)) not in skip_paths
                         and not is_kit(os.path.join(directory, d)))
        for name in sorted(files):
            path = os.path.join(directory, name)
            if os.path.islink(path) or relative(path) in skip_paths:
                continue
            yield path


def read_text_bytes(path: str) -> Optional[bytes]:
    try:
        with open(path, "rb") as file:
            data = file.read()
    except OSError:
        return None
    return None if b"\0" in data else data


def files_containing(top: str, skip: Set[str], needles: List[bytes], ignore_case: bool = False,
                     skip_paths: Set[str] = frozenset()) -> List[str]:
    found = []
    for path in text_files(top, skip, skip_paths):
        data = read_text_bytes(path)
        if data is None:
            continue
        haystack = data.lower() if ignore_case else data
        if any(needle in haystack for needle in needles):
            found.append(path)
    return found


def in_project_call(text: str, pattern: str, replacement: str) -> str:
    match = re.search(r"^[ \t]*project[ \t]*\(", text, re.MULTILINE | re.IGNORECASE)
    if not match:
        return text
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
        elif char in "()":
            depth += 1 if char == "(" else -1
        index += 1
    call = re.sub(pattern, lambda m: m.group(1) + replacement, text[match.start():index])
    return text[:match.start()] + call + text[index:]


def edit(path: str, change) -> None:
    with open(path, encoding="utf-8", errors="surrogateescape", newline="") as file:
        text = file.read()
    updated = change(text)
    if updated != text:
        with open(path, "w", encoding="utf-8", errors="surrogateescape", newline="") as file:
            file.write(updated)


def main(argv: List[str], root: Optional[str] = None) -> int:
    return entry(_main, argv, root)


def _main(argv: List[str], given_root: Optional[str]) -> int:
    root = repo_root(given_root, has_file("CMakeLists.txt"),
                     "no CMakeLists.txt found above {cwd}: set PK_REPO_ROOT")
    setup_output()
    layout = pktree.load_or_exit(root)
    kit_path = layout.rel("kit")
    # The kit and the files 'pk sync' and 'pk kit' own are QCDX's, never renamed.
    kept = {kit_path, pktree.PK_SETUP, ".pk/kit.conf", ".pk/kit.cmake"}
    kept |= {layout.rel("scripts", name) for name in pktree.SCRIPT_NAMES}
    self_name = "./" + layout.rel("scripts", "bootstrap.py")

    new_name = old_name = description = url = version = namespace = ""
    dry_run = assume_yes = force = allow_ambiguous = False
    for arg in argv:
        key, sep, value = arg.partition("=")
        if sep and key == "--from":
            old_name = value
        elif sep and key == "--namespace":
            namespace = value
        elif sep and key == "--description":
            description = value
        elif sep and key == "--url":
            url = value
        elif sep and key == "--version":
            version = value
        elif arg == "--dry-run":
            dry_run = True
        elif arg in ("--yes", "-y"):
            assume_yes = True
        elif arg == "--force":
            force = True
        elif arg == "--allow-ambiguous":
            allow_ambiguous = True
        elif arg in ("--help", "-h"):
            out(USAGE.format(self=self_name, kit=kit_path))
            return 0
        elif arg.startswith("-"):
            return usage_error("PK102", f"rename: unknown flag '{arg}'")
        elif not new_name:
            new_name = arg
        else:
            return usage_error("PK106", f"rename: one new name at a time ({new_name}, {arg})")

    if not new_name and not namespace:
        return usage_error("PK106", "rename: what is the new name?")
    if new_name and problem(new_name):
        die(problem(new_name))
    if namespace and namespace_problem(namespace):
        die(f"--namespace: {namespace_problem(namespace)}")

    old_name = old_name or detect_project(root)
    if not old_name:
        die("cannot determine the current name: pass --from=NAME")
    if old_name == new_name and not namespace:
        die(f"the project is already called '{new_name}'")
    new_name = new_name or old_name

    os.chdir(root)
    old, new = Names(old_name), Names(new_name)
    if namespace:
        old = Names(old_name, current_namespace(list(text_files(".", GENERATED, kept)), old.namespace))
        new = Names(new_name, namespace)
    renamer = Renamer(old, new)

    # A project on a shared kit has none in its tree: the kit it runs is this one.
    kit = KIT_DIR if pktree.shared_kit(root) else os.path.join(*kit_path.split("/"))
    template = template_folder(os.environ.get("PK_QCDX_KIT", ""))

    uses = kit_uses(old_name, kit, template) if old_name != new_name else []
    # Trying to rename a project using the same name as a kit word:
    if uses and not allow_ambiguous:
        report_problem(Problem(
            "PK901", f"the kit uses '{old_name}' as its own word",
            "the project uses it the same way where it is not the project name, and a rename cannot tell them "
            "apart. Nothing changed", [fix_hint("--allow-ambiguous, then check 'git diff' before committing"),
                                       fix_hint("rename it by hand")], [f"  {line}" for line in uses[:5]]))
        return 1
    # Naming project a kit word:
    to_kit_word = old_name != new_name and bool(kit_uses(new_name, kit, template))
    if to_kit_word:
        out(f"{C.yellow}warning{C.reset}  the kit uses '{new_name}' internally as its own word.\n"
            f"Renaming to '{new_name}' works, but renaming away from it later will be refused, because the\n"
            f"rename can't tell the project name apart from the kit's word. Passing --allow-ambiguous\n"
            f"renames away from it anyway, but check 'git diff' afterwards for unexpected changes.")

        if not stdin.isatty() and not allow_ambiguous and not dry_run:
            die("not asking on a non-interactive input: pass --allow-ambiguous to bypass")

    in_git = capture(["git", "rev-parse", "--git-dir"])[0] == 0
    if not force and not dry_run and in_git and capture(["git", "status", "--porcelain"])[1].strip():
        die("the git tree is dirty; commit first so this is revertible, or pass --force")

    if to_kit_word and not assume_yes and not dry_run:
        if not confirm(f"Type the full word 'yes' to rename to {new_name} anyway:", ("yes",)):
            note("nothing changed.")
            return 1

    def paths_to_rename() -> List[str]:
        found = []
        for directory, dirs, files in os.walk("."):
            dirs[:] = sorted(d for d in dirs if d not in GENERATED and not is_kit(os.path.join(directory, d))
                             and relative(os.path.join(directory, d)) not in kept)
            found.extend(os.path.join(directory, n) for n in dirs + sorted(files) if renamer.path(n) != n)
        return sorted(found, key=lambda p: p.count(os.sep), reverse=True)

    def files_to_edit() -> List[str]:
        found = []
        for path in text_files(".", GENERATED, skip_paths=kept):
            data = read_text_bytes(path)
            if data is not None and renamer.text(path, data) != data:
                found.append(path)
        return found

    renames = paths_to_rename()
    edits = files_to_edit()

    if old_name != new_name:
        note(f"project name: {old_name} -> {new_name}")
        note(f"identifiers:  {old.upper} -> {new.upper}, {old.title} -> {new.title}")
    if old.namespace != old_name or new.namespace != new_name:
        note(f"namespace:    {old.namespace} -> {new.namespace}" + (
            f" ('{new.word}' is a word of C++, C or a system's headers)"
            if new.namespace == f"{new.word}_" and not namespace else ""))
    out(f"\n{C.bold}paths to rename ({len(renames)}){C.reset}")
    for path in renames:
        out(f"  {shown_path(path)}")
    out(f"\n{C.bold}files to rewrite ({len(edits)}){C.reset}")
    for path in edits:
        out(f"  {shown_path(path)}")
    out()

    if dry_run:
        note("dry run, nothing changed")
        return 0
    if to_kit_word and not allow_ambiguous and assume_yes:
        report_problem(Problem("PK901", "--yes doesn't cover renaming to a kit word, nothing changed", fixes=[
            fix_hint("run it without --yes, and type yes when asked"), fix_hint("--allow-ambiguous")]))
        return 1
    elif not assume_yes and not confirm(f"rename {old_name} to {new_name}?"):
        note("nothing changed")
        return 0

    for path in renames:
        if not os.path.lexists(path):
            continue
        directory, base = os.path.split(path)
        new_base = renamer.path(base)
        if new_base == base:
            continue
        # Two steps where only the case changes: Windows and macOS say the new one is there
        steps = [os.path.join(directory, new_base)]
        if new_base.lower() == base.lower():
            steps.insert(0, os.path.join(directory, f"{new_base}.pk-rename"))
        for target in steps:
            if in_git and capture(["git", "ls-files", "--error-unmatch", path])[0] == 0:
                if run(["git", "mv", path, target]) != 0:
                    die(f"git mv failed: {shown_path(path)}")
            else:
                try:
                    os.rename(path, target)
                except OSError:
                    die(f"mv failed: {shown_path(path)}")
            path = target

    for path in files_to_edit():
        data = read_text_bytes(path)
        if data is None:
            continue
        updated = renamer.text(path, data)
        if updated != data:
            with open(path, "wb") as file:
                file.write(updated)

    for path in text_files(".", GENERATED, kept):
        if os.path.basename(path) == "CMakeLists.txt":
            edit(path, lambda t: app_namespace(t, new))

    recipe = os.path.join(*layout.rel("recipe").split("/"))
    if description:
        edit("CMakeLists.txt", lambda t: in_project_call(
            t, r'(DESCRIPTION\s*)"[^"]*"', f'"{description}"'))
        if os.path.isfile(recipe):
            edit(recipe, lambda t: re.sub(
                r'^([ \t]*description[ \t]*=[ \t]*)".*"', lambda m: f'{m.group(1)}"{description}"',
                t, flags=re.MULTILINE))

    if url and os.path.isfile(recipe):
        edit(recipe, lambda t: re.sub(
            r'^([ \t]*url[ \t]*=[ \t]*)".*"', lambda m: f'{m.group(1)}"{url}"', t, flags=re.MULTILINE))

    if version:
        if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version):
            die("--version must be X.Y.Z, the recipe parses that shape")
        edit("CMakeLists.txt", lambda t: in_project_call(
            t, r"(VERSION\s*)[0-9]+\.[0-9]+\.[0-9]+", version))

    out()
    if old_name == new_name:
        out(f"{C.green}renamed{C.reset} the namespace {old.namespace} to {new.namespace}")
        return 0
    if any(renamer.pattern.search(form) for form in vars(new).values()):
        out(f"{C.green}renamed{C.reset} ('{new_name}' contains '{old_name}', leftovers not checked)")
        out(NEXT.format(scripts=layout.rel("scripts")))
        return 0
    left = [f"{shown_path(path)}:{number}: {line[:100]}" for path in text_files(".", {".git", "build"}, kept)
            for number, line in renamer.left(path, read_text_bytes(path) or b"")]
    inside = files_containing(".", {".git", "build"}, [old_name.lower().encode()], ignore_case=True, skip_paths=kept)
    if left:
        out(f"{C.yellow}warning{C.reset}  still naming '{old_name}', a bug in the rename:")
        for line in left:
            out(f"  {line}")
    elif inside:
        out(f"{C.green}no '{old_name}' names remain outside the kit{C.reset}, only longer words "
            f"containing it (left alone, check by hand):")
        for path in inside:
            out(f"  {shown_path(path)}")
    else:
        out(f"{C.green}no occurrences of {old_name} remain outside the kit{C.reset}")

    out(NEXT.format(scripts=layout.rel("scripts")))
    return 0
