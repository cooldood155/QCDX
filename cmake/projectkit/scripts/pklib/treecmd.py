"""pk tree: show, check, draw and change where each part of a project lives.

'pk tree apply' moves a project from its tree to another one: the parts'
files move, the files that name those paths (CMakeLists.txt, presets, the
recipe, CI, profiles, settings, .gitignore, pre-commit, README) and the
#include lines of headers that are found somewhere else are updated, parts the
new tree leaves out are deleted, and .pk/tree.conf is written. All of it or
nothing: a failure on the way puts every file back.

'pk new --tree=...' is the same 'apply', run on a fresh copy of the template.
"""

from __future__ import annotations

import os
import posixpath
import re
import shutil
import sys
import tempfile
import textwrap
from typing import Callable, Dict, Iterable, List, NamedTuple, Optional, Sequence, Tuple

from . import ide
from . import recipe as pkrecipe
from . import tree as pktree
from .names import identifier
from .problems import Problem, closest, fix_hint, fix_run
from .problems import report as report_problem
from .common import GIT, C, capture, confirm, err, is_relative, lines, out, run, setup_output
from .tree import BY_KEY, PARTS, Tree, TreeError

USAGE = """\
usage: {self} [show]                    the tree of this project, drawn
       {self} check [FILE]              check FILE, or this project's tree against its files
       {self} draw [--out=FILE]         write the drawing to edit (default {drawing})
       {self} move PART PATH [flag...]  move one part: {self} move tests test
       {self} layout NAME [flag...]     put your code in another layout: {layouts}
       {self} apply FILE|NAME [flag...] move this project to that tree
       {self} reset [FILE]              go back to the last tree that worked
       {self} list                      the trees and layouts NAME can be
       {self} NAME|FILE                 that tree, drawn (to copy and edit: {self} minimal > my.tree)

A tree is a .conf file ('part = path' lines, 'omit = part ...'), a drawing
('pk tree draw'), or a NAME: classic, minimal, or one of your own in
{user}/NAME.conf (PK_HOME moves ~/.pk). A layout is the part of a tree that
has your code.

headers, sources, apps and tests have a folder per library or app, and PATH
says where it is:
  src               src/NAME/, a folder for each below it
  libs/{{name}}/src   {{name}} is the library's, anywhere in the path
  src/.             right in src/, one library without a folder of its own
Parts can share a folder: headers next to their sources, tests next to what
they test (core_test.cpp), main.cpp next to a library's sources.

flags (move, layout, apply):
  --layout=NAME       with this layout for your code
  --place=PART=PATH   and this part there (more than once, or comma separated)
  --omit=PART,...     also leave these parts out
  --dry-run           show what would move and change, touch nothing
  --yes, -y           do not ask before moving or deleting
  --no-commit         stage the change but do not commit it

parts (optional ones can be left out):
{parts}"""

# Files that name the parts' paths and are updated by 'apply'. Everything else
# is only searched afterwards, and reported when it still names an old path.
REWRITE_ROOT = ("CMakeLists.txt", "CMakePresets.json", ".gitignore", ".pre-commit-config.yaml", ".clang-tidy",
                "README.md", "AGENTS.md", ".gitlab-ci.yml", "azure-pipelines.yml")
REWRITE_PARTS = {"profiles": None, "helpers": (".conf", ".md", ".txt"), "cmake": (".cmake", ".in")}
SKIP_DIRS = {".git", "build", "stage", "_install", "__pycache__", ".cache", ".conan-cache"}

_PREFIXES = ("${CMAKE_CURRENT_LIST_DIR}/", "${CMAKE_CURRENT_SOURCE_DIR}/", "${PROJECT_SOURCE_DIR}/",
             "${CMAKE_SOURCE_DIR}/", "${sourceDir}/", "${PK_REPO_ROOT}/")


class ApplyError(Exception):
    pass


# -- references ---------------------------------------------------------------

def reference_regex(olds: Iterable[str], escaped: bool = False) -> "re.Pattern[str]":
    """Old part paths where they are used as paths. A one-word path ('src',
    'cmake') only when a path continues after it ('src/x') or right after
    ${VAR}/; a longer one ('cmake/projectkit') also on its own, and so does
    deps.json. Never inside a longer word, never after '../'. `escaped`: also
    as a regular expression has them, with a \\ before each dot."""
    olds = list(olds)

    def spelled(name: str) -> str:
        either = {re.escape(name), re.escape(re.escape(name))} if escaped else {re.escape(name)}
        return f"(?:{'|'.join(sorted(either))})" if len(either) > 1 else either.pop()

    def alternatives(paths: Sequence[str]) -> str:
        # '/' or '\\' between the names: README and docs show Windows paths too
        return "|".join(("/" if escaped else r"[/\\]").join(map(spelled, p.split("/")))
                        for p in sorted(paths, key=len, reverse=True)) or "(?!)"

    longer = alternatives([old for old in olds if "/" in old or old in [BY_KEY[key].default for key in pktree.FILES]])
    names = alternatives(olds)
    after_var = "|".join(f"(?<={re.escape(prefix)})" for prefix in _PREFIXES)
    start = r"(?:(?<=\./)(?<!\.\./)|(?<![\w.\-/$}\\]))"
    return re.compile(
        rf"(?:{after_var})(?P<whole>{names})(?![\w.\-])"
        rf"|{start}(?P<longer>{longer})(?![\w.\-])"
        rf"|{start}(?P<inner>{names})(?=[/\\])")


def rewrite_references(text: str, moves: Dict[str, str], escape: bool = False) -> str:
    if not moves:
        return text
    pattern = reference_regex(moves, escape)

    def replace(match: "re.Match[str]") -> str:
        found = match.group("whole") or match.group("longer") or match.group("inner")
        found = re.sub(r"\\(.)", r"\1", found) if escape else found
        new = moves[found.replace("\\", "/")]
        end = match.end()
        if not new:  # right in the project's folder: 'src/x.cpp' is 'x.cpp', 'src/' is './'
            return "\x02"
        if "\\" in found or (end < len(text) and text[end] == "\\"):
            new = new.replace("/", "\\")
        return re.escape(new) if escape else new

    text = pattern.sub(replace, text)
    return re.sub(r"\x02[/\\](?=[\w.*<{])", "", text).replace("\x02", r"\." if escape else ".")


def done(text: str) -> str:
    """Marks text as already right: rewrite_rest() leaves it alone."""
    return f"\x03{text}\x03"


def rewrite_rest(text: str, moves: Dict[str, str]) -> str:
    """rewrite_references() for everything that done() didn't mark."""
    return "".join(part[1:-1] if part.startswith("\x03") else rewrite_references(part, moves)
                   for part in re.split(r"(\x03[^\x03]*\x03)", text))


def rewrite_profile_toolchains(text: str, new: Tree) -> str:
    """os.path.join(profile_dir, "..", "cmake", "toolchains", "x.cmake") in a
    profile: the path from the profiles to the toolchains, recomputed."""
    relative = os.path.relpath(new.rel("toolchains"), new.rel("profiles")).replace(os.sep, "/")
    parts = ", ".join(f'"{part}"' for part in relative.split("/"))
    return re.sub(r'os\.path\.join\(profile_dir((?:,\s*"[^"]*")*?),\s*"([^"/\\]+\.cmake)"\)',
                  lambda m: f'os.path.join(profile_dir, {parts}, "{m.group(2)}")', text)


def rewrite_cmakelists(text: str, old: Tree, new: Tree) -> str:
    """Where the tools are, or without them (CMakeFiles has done the
    libraries, apps and tests)."""
    if old.has("tools") and not new.has("tools"):
        match = subdirectory(text, old.rel("tools"))
        if match:
            text = text[:match.start()] + text[match.end():].lstrip("\n")
        text = re.sub(r"^[ \t]*pk_require_host_tools\(\)\n", "", text, flags=re.MULTILINE)
    elif old.rel("tools") != new.rel("tools"):
        text = re.sub(rf"(add_subdirectory\(\s*){re.escape(old.rel('tools'))}(\s*\))",
                      lambda m: m.group(1) + new.rel("tools") + m.group(2), text)
    return text


def code_patterns(tree: Tree, key: str, names: Sequence[str]) -> List[str]:
    """What Conan has to export of a part: its folder, or what is right in the
    project's own folder."""
    if tree.rel(key):
        return [tree.rel(key) + "/*"]
    if not tree.flat(key):
        return [f"{tree.folder(key, name).split('/')[0]}/*" for name in names]
    return [f"*.{ext}" for ext in (*pktree.SOURCE_EXTS, *pktree.HEADER_EXTS)] + \
        [f"!{folder}/*" for folder in ("build", "stage")]


def rewrite_exports(text: str, old: Tree, new: Tree, moves: Dict[str, str], names: Sequence[str] = ()) -> str:
    """The recipe's exports_sources: what 'conan create' needs to build is the
    kit, the cmake files, the code and (for a tree that is not classic) the
    tree itself."""
    match = re.search(r"^([ \t]*)exports_sources[ \t]*=[ \t]*\(([^)]*)\)", text, re.MULTILINE)
    if not match:
        return rewrite_references(text, moves)
    indent = match.group(1)
    entries = re.findall(r'"([^"]*)"', match.group(2))

    def covered(path: str, kept: List[str]) -> bool:
        return any(entry.endswith("/*") and (path + "/").startswith(entry[:-1]) for entry in kept) or \
            path in kept

    before = {pattern for key in pktree.ITEMS if old.has(key) for pattern in code_patterns(old, key, names)}
    parts = ("kit", "cmake", "toolchains", "headers", "sources", "apps", "tools", "tests")
    wanted = {key: code_patterns(new, key, names) if key in pktree.ITEMS else [new.rel(key) + "/*"]
              for key in parts if new.has(key)}

    kept: List[str] = []
    for entry in entries:
        if entry in before:  # a folder of the code: the new ones follow in its place
            now = [pattern for key in pktree.ITEMS if entry in code_patterns(old, key, names) for pattern in
                   wanted.get(key, [])]
            kept += [pattern for pattern in now if pattern not in kept]
            continue
        entry = rewrite_references(entry, moves)
        folder = entry[:-2] if entry.endswith("/*") else entry
        if any(not new.has(key) and BY_KEY[key].folder and folder == old.rel(key) for key in BY_KEY):
            continue
        if entry == pktree.TREE_FILE and new.is_classic():
            continue
        kept.append(entry)
    kept = [entry for index, entry in enumerate(kept)
            if entry not in kept[:index] and not covered(entry[:-2] if entry.endswith("/*") else entry,
                                                         [other for other in kept if other != entry])]
    for patterns in wanted.values():
        kept += [pattern for pattern in patterns
                 if pattern not in kept and not covered(pattern[:-2] if pattern.endswith("/*") else pattern, kept)]
    if not new.is_classic() and pktree.TREE_FILE not in kept:
        kept.insert(2 if len(kept) >= 2 else len(kept), pktree.TREE_FILE)
    body = ",\n".join(f'{indent}  "{entry}"' for entry in kept)
    replacement = f"{indent}exports_sources = (\n{body})"
    return rewrite_references(text[:match.start()], moves) + replacement + rewrite_references(text[match.end():], moves)


def installs(cmake: str) -> bool:
    """Whether a root CMakeLists.txt makes a package of the libraries."""
    return re.search(r"^[ \t]*pk_install_package\(", cmake, re.MULTILINE) is not None


def move_recipe(text: str, old: Tree, new: Tree, moves: Dict[str, str], names: Sequence[str] = ()) -> str:
    """conanfile.py for the new tree, wherever it is in the old and the new one."""
    text = pkrecipe.to_root(text, old.rel("recipe"), old.rel("deps"))
    text = rewrite_exports(text, old, new, {source: target for source, target in moves.items()
                                            if source != old.rel("recipe")}, names)
    return pkrecipe.from_root(text, new.rel("recipe"), new.rel("deps"))


def agents_text(tree: Tree, name: str, example: str = "", installed: bool = True) -> List[str]:
    """What the template's AGENTS.md says about the project's code: the rows
    of its table, the examples (of the library `example`, the project's own
    without it), and what follows them."""
    link = example or name
    library, compiled, app, tests = (tree.has(key) for key in ("headers", "sources", "apps", "tests"))
    upper = identifier(link).upper()

    def folder(key: str, item: str = "<name>") -> str:
        return f"`{tree.folder(key, item) or '.'}/`"

    def holder(key: str) -> str:
        return f"`{posixpath.join(tree.rel(unit(tree, key)), 'CMakeLists.txt')}`"

    code = "sources" if compiled else "headers" if library else "apps"
    found = f"{'Sources' if compiled or not library else 'Headers'} are found by convention: a new " \
            f"`{'.cpp' if compiled or not library else '.hpp'}` in {folder(code, link)} is built without\n" \
            "touching CMake."
    rows = [
        f"| library | {folder('sources')}, public headers in {folder('headers')} | {holder('sources')} |\n"
        if compiled else f"| library | {folder('headers')} | {holder('sources')} |\n" if library else "",
        f"| application | {folder('apps')} | {holder('apps')} |\n" if app else "",
        f"| tests | {folder('tests')} | {holder('tests')} |\n" if tests else ""]
    calls = [
        f"pk_create_library(NAME {link} REQUIRE_SOURCES REQUIRE_PUBLIC_HEADERS DEPS_PRIVATE zlib)\n" if compiled else
        f"pk_create_library(NAME {link} REQUIRE_PUBLIC_HEADERS DEPS_INTERFACE zlib)\n" if library else "",
        f"pk_create_app(NAME {name} DEFAULT_DIRS{f' LINK_PRIVATE {link}::{link}' if library else ''} DEPS fmt)\n"
        if app else "",
        f"pk_create_test(NAME {link}{f' PRIVATE_INCLUDES {tree.folder(code, link) or chr(46)}' if compiled else ''})\n"
        if tests else ""]
    found += f" Public headers export with `{upper}_EXPORT` from\n`<{link}/export.hpp>`.\n" if compiled else "\n"
    if library and installed:
        found += f"\n`pk stage` and `pk verify` build `{tree.rel('helpers', 'verify/consumer.cpp')}` against\nthe " \
                 "installed library: change it with the headers and functions it uses.\n"
    return ["".join(rows), "".join(calls), found]


def rewrite_agents(text: str, plan: "Plan") -> str:
    """Those lines for the new tree, and the paths in all others."""
    name = project_name(plan.root)
    example = plan.main("sources") if plan.old.has("headers") else ""
    for before, after in zip(agents_text(plan.old, name, example, plan.installed),
                             agents_text(plan.new, name, example, plan.installed)):
        text = text.replace(before, done(after), 1)
    if not plan.new.has("tools"):
        text = re.sub(r"^\| build-time tool \|[^\n]*\n", "", text, flags=re.MULTILINE)
    return rewrite_rest(text, plan.part_moves)


# The settings that name what is in the installed tree, not in the project
INSTALLED = re.compile(r"#?[ \t]*(?:export[ \t]+)?PK_RELEASE_(?:EXCLUDE|ASSETS)[ \t]*=")


def rewrite_header_filter(text: str, old: Tree, new: Tree) -> str:
    """.clang-tidy's HeaderFilterRegex names the folders of the headers."""
    def folders(tree: Tree) -> List[str]:
        return list(dict.fromkeys(tree.rel(key) for key in ("headers", "sources") if tree.has(key)))

    def change(match: "re.Match[str]") -> str:
        words = (match.group(2) or "").strip("()/").split("|")
        before = set() if "" in folders(old) else {re.escape(folder) for folder in folders(old)}
        if not before <= set(words) or bool(before) != bool(match.group(2)):
            return match.group(0)
        if "" in folders(new):
            return match.group(1) + ".*" + match.group(3)
        kept = [word for word in words if word and word not in before]
        return match.group(1) + "(" + "|".join([*map(re.escape, folders(new)), *kept]) + ")/.*" + match.group(3)
    return re.sub(r"^(HeaderFilterRegex:\s*'\(\^\|/\))(\([^()]*\)/)?\.\*(.*)$", change, text, flags=re.MULTILINE)


def drop_readme_rows(text: str, old: Tree, new: Tree) -> str:
    """The generated README without what the new tree leaves out: rows of the layout, commands, releases."""
    gone = [part for part in PARTS if old.has(part.key) and not new.has(part.key)]
    for part in gone:
        if part.folder:
            text = re.sub(rf"^\|[ \t]*`{re.escape(old.rel(part.key))}/[^`\n]*`[^\n]*\n", "", text, flags=re.MULTILINE)
        command = {"apps": "pk run", "tests": "pk test"}.get(part.key)
        if command:
            text = re.sub(rf"^{command} +# [^\n]*\n", "", text, flags=re.MULTILINE)
        if part.key == "tests":
            text = text.replace("ctest --preset native-debug\n", "", 1)
        if part.key == "apps":
            text = text.replace("needs to build with pk and debug the application.\n", "needs to build with pk.\n")
        if part.key == "release-ci":
            text = re.sub(r"^## Releases\n(?:(?!^## |^---$)[^\n]*\n)*", "", text, flags=re.MULTILINE)
    return text


ROWS = (("headers", re.compile(r"public headers")), ("sources", re.compile(r"library sources and private headers")),
        ("apps", re.compile(r"the application")), ("tests", re.compile(r"(?:[\w.]+ )?tests")))
BOTH = "the library's headers and sources"


def rewrite_readme(text: str, old: Tree, new: Tree, name: str, moves: Dict[str, str]) -> str:
    """The rows of the generated README's layout that say where the code is:
    one for each folder, whatever is in it. The paths in all other lines."""
    kept, rows, position = [], [], -1
    folders = {old.folder(key, name) + "/" if old.folder(key, name) else "./" for key in pktree.ITEMS if old.has(key)}
    for line in text.splitlines(True):
        row = re.fullmatch(r"\| `([^`]+)` \| ([^|]*) \|\n", line)
        words = row.group(2).replace(BOTH, "public headers, library sources and private headers").split(", ") \
            if row and row.group(1) in folders else []
        keys = [next((key for key, phrase in ROWS if phrase.fullmatch(word)), "") for word in words]
        if keys and all(keys):
            position = len(kept) if position < 0 else position
            rows += [(key, word) for key, word in zip(keys, words) if new.has(key)]
        else:
            kept.append(line)
    if not rows:
        return rewrite_rest(text, moves)
    where: Dict[str, List[str]] = {}
    for key, _phrase in ROWS:
        where.setdefault(new.folder(key, name) + "/" if new.folder(key, name) else "./", []).extend(
            word for found, word in rows if found == key)
    apart = "public headers, library sources and private headers"
    made = [f"| `{folder}` | {', '.join(words)} |\n".replace(apart, BOTH) for folder, words in where.items() if words]
    return rewrite_rest("".join([*kept[:position], done("".join(made)), *kept[position:]]), moves)


# -- the project's CMake files --------------------------------------------------

KINDS = {"library": ("headers", "sources"), "app": ("apps",), "test": ("tests",)}
_CREATE = re.compile(r"\bpk_create_(library|app|test)\s*\(")
_WORDS = re.compile(r'"((?:[^"\\]|\\.)*)"|([^\s()"]+)')
_LOCAL = re.compile(r"\bCMAKE_CURRENT_\w+|\badd_subdirectory\s*\(|\binclude\s*\(|\bSOURCES\b|"
                    r"\b(?:SOURCE|INCLUDE|BASE)_DIR\b")
# The calls that are in one CMakeLists.txt each, in the order they have to be
UNITS = ("sources", "apps", "tests")


class Call(NamedTuple):
    kind: str         # library, app or test
    name: str
    words: List[str]  # every argument
    path: str         # the file it is in


def create_calls(text: str, path: str = "") -> List[Call]:
    """The pk_create_library/app/test() calls of a CMake file."""
    text = re.sub(r"#[^\n]*", "", text)
    found = []
    for match in _CREATE.finditer(text):
        depth, index = 1, match.end()
        while index < len(text) and depth:
            depth += {"(": 1, ")": -1}.get(text[index], 0)
            index += 1
        words = [quoted or plain for quoted, plain in _WORDS.findall(text[match.end():index - 1])]
        if "NAME" in words[:-1]:
            found.append(Call(match.group(1), words[words.index("NAME") + 1], words, path))
    return found


# The arguments of those calls that name files and folders
PATH_ARGS = {"SOURCE_DIR", "INCLUDE_DIR", "BASE_DIR", "PRIVATE_INCLUDES", "SOURCES", "PUBLIC_HEADERS",
             "PRIVATE_HEADERS", "RC_FILE"}


def rewrite_words(text: str, plan: "Plan") -> str:
    """The folders these calls are given by a word of their own (SOURCE_DIR
    src): rewrite_references() can't tell such a word from any other. And what
    a test's PRIVATE_INCLUDES has, the folder the library's are included from."""
    old, new = plan.old, plan.new
    pieces, position = [], 0
    for match in _CREATE.finditer(text):
        depth, end = 1, match.end()
        while end < len(text) and depth:
            depth += {"(": 1, ")": -1}.get(text[end], 0)
            end += 1
        words = text[match.end():end]
        name = next((call.name for call in create_calls(match.group(0) + words)), "")
        folders = dict(plan.part_moves)
        if name and old.has("sources") and new.has("sources"):
            folders[old.base("sources", name)] = new.base("sources", name)

        argument = ""

        def change(found: "re.Match[str]") -> str:
            nonlocal argument
            word = found.group(0)
            if re.fullmatch(r"[A-Z][A-Z_]+", word):
                argument = word
            return done(folders[word] or ".") if argument in PATH_ARGS and word in folders else word
        pieces += [text[position:match.end()], re.sub(r"[^\s()\"]+", change, words)]
        position = end
    return "".join([*pieces, text[position:]])


def project_calls(root: str, tree: Tree) -> List[Call]:
    """The calls of every CMakeLists.txt and .cmake file outside the kit."""
    found: List[Call] = []
    skip = {tree.rel("kit"), tree.rel("toolchains"), tree.rel("profiles")}
    for directory, dirs, files in os.walk(root):
        relative = os.path.relpath(directory, root).replace(os.sep, "/")
        here = "" if relative == "." else relative + "/"
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and here + d not in skip)
        for name in sorted(files):
            if name == "CMakeLists.txt" or name.endswith(".cmake"):
                found += create_calls(read_file(os.path.join(directory, name)), here + name)
    return found


def read_file(path: str) -> str:
    with open(path, encoding="utf-8", errors="surrogateescape", newline="") as file:
        return file.read().replace("\r\n", "\n")


def indented(text: str) -> str:
    return "".join("  " + line if line.strip() else line for line in text.splitlines(True))


_COMMAND = re.compile(r"\s*(\w+)\s*\(")
_OPENS = {"if": 1, "foreach": 1, "while": 1, "function": 1, "macro": 1, "block": 1, "endif": -1, "endforeach": -1,
          "endwhile": -1, "endfunction": -1, "endmacro": -1, "endblock": -1}
_GUARD = re.compile(r"\A(?P<lead>(?:[ \t]*(?:#[^\n]*)?\n)*)if\((?P<condition>[^\n]*)\)[ \t]*\n(?P<body>.*?)"
                    r"^endif\([^\n]*\)[ \t]*\n\Z", re.MULTILINE | re.DOTALL)


def statements(text: str) -> List[str]:
    """A CMake file as its statements at the top level (an if() with
    everything up to its endif() is one), each with the comments before it."""
    found, now, nest, depth, busy = [], "", 0, 0, False
    for line in (text if text.endswith("\n") or not text else text + "\n").splitlines(True):
        code = re.sub(r'"(?:[^"\\]|\\.)*"', '""', line)
        code = code.split("#", 1)[0]
        command = _COMMAND.match(code) if depth == 0 else None
        if command:
            nest += _OPENS.get(command.group(1).lower(), 0)
            busy = True
        depth += code.count("(") - code.count(")")
        now += line
        if busy and depth <= 0 and nest <= 0:
            found.append(now)
            now, nest, depth, busy = "", 0, 0, False
    return found + ([now] if now.strip() else [])


def subdirectory(text: str, folder: str) -> Optional["re.Match[str]"]:
    """The root CMakeLists.txt's add_subdirectory(FOLDER), with the if() around
    it when there is one of its own."""
    call = rf'[ \t]*add_subdirectory\(\s*"?{re.escape(folder)}"?\s*\)[ \t]*\n'
    guarded = rf"^if\((?P<condition>[^\n]*)\)[ \t]*\n{call}[ \t]*endif\([^\n]*\)[ \t]*\n"
    return re.search(guarded, text, re.MULTILINE) or re.search(rf"^{call}", text, re.MULTILINE)


def add_line(folder: str) -> str:
    return f"add_subdirectory({folder})\n" if re.fullmatch(r"[\w./+-]+", folder) else f'add_subdirectory("{folder}")\n'


def unit(tree: Tree, key: str) -> str:
    """The part whose folder has the CMake code of this one: a library's is
    next to its headers where it has no sources."""
    return "headers" if key == "sources" and not tree.has("sources") and tree.has("headers") else key


class Piece(NamedTuple):
    """The CMake code of one part: its pk_create_...() calls and what belongs
    to them."""
    key: str
    condition: str  # of the if() around it, '' without one
    body: str

    def guarded(self) -> str:
        return f"if({self.condition})\n{indented(self.body)}endif()\n" if self.condition else self.body


class CMakeFiles:
    """What becomes of the CMakeLists.txt files next to the libraries' and
    apps' folders: each goes with its part. Parts that share a folder share
    the file, and what is right in the project's folder is in the root
    CMakeLists.txt."""

    def __init__(self, root: str, old: Tree, new: Tree) -> None:
        self.root = root
        self.root_text = read_file(os.path.join(root, "CMakeLists.txt"))
        self.writes: Dict[str, str] = {}
        self.deletes: List[str] = []
        self.problems: List[str] = []
        self.into: Dict[str, str] = {}  # a CMakeLists.txt -> where its code is afterwards
        if old.has("headers") and not new.has("headers"):  # no library is left to install
            self.root_text = "".join(each for each in statements(self.root_text) if not re.search(
                r"^[ \t]*pk_install_package\(", each, re.MULTILINE))

        before: Dict[str, List[str]] = {}  # folder -> the parts whose code its CMakeLists.txt has
        after: Dict[str, List[str]] = {}
        for key in UNITS:
            folder = old.rel(unit(old, key))
            if not old.has(unit(old, key)) or (folder and not os.path.isfile(self.file(folder))):
                continue
            before.setdefault(folder, []).append(key)
            if new.has(unit(new, key)):
                after.setdefault(new.rel(unit(new, key)), []).append(key)
        changed = [folder for folder in before if before[folder] != after.get(folder)]
        self.into = {f"{folder}/CMakeLists.txt": f"{folder}/CMakeLists.txt" for folder in before if folder}
        if not changed:
            return
        # Whatever a changed file has goes somewhere else; so does what is where it goes
        changed += [folder for folder in after if folder in before and folder not in changed and
                    any(key not in before[folder] for key in after[folder])]
        pieces: Dict[str, List[Piece]] = {}
        for folder in changed:
            here, there = unit(old, before[folder][0]), unit(new, before[folder][0])
            straight = len(before[folder]) == 1 and folder and new.has(there) and \
                after[new.rel(there)] == before[folder] and \
                old.pattern(here)[len(folder):] == new.pattern(there)[len(new.rel(there)):]
            for piece in self.take(folder, before[folder], bool(straight)):
                pieces.setdefault(piece.key, []).append(piece)
        if self.problems:
            return
        for folder, keys in after.items():
            mine = [piece for key in keys for piece in pieces.get(key, [])]
            for key in keys:
                if old.rel(unit(old, key)):
                    self.into[f"{old.rel(unit(old, key))}/CMakeLists.txt"] = posixpath.join(folder, "CMakeLists.txt")
            if mine:
                self.put(folder, mine, [old.rel(unit(old, key)) for key in keys])
        self.root_text = re.sub(r"\n*\x01(?:\n|\x01|@pk [^\x01]*\x01)*", "\n\n", self.root_text)
        self.deletes = [path for path in self.deletes if path not in self.writes]

    def file(self, folder: str) -> str:
        return os.path.join(self.root, *folder.split("/"), "CMakeLists.txt")

    def take(self, folder: str, keys: List[str], straight: bool) -> List[Piece]:
        """The code of these parts out of a file, a marker in its place."""
        if folder:
            match = subdirectory(self.root_text, folder)
            if not match:
                self.problems.append(f"CMakeLists.txt has no add_subdirectory({folder}) on a line of its own, "
                                     f"so pk can't put what {folder}/CMakeLists.txt has somewhere else")
                return []
            text = read_file(self.file(folder))
            if not straight:
                self.check_local(folder, text)
            self.root_text = self.root_text[:match.start()] + f"\x01@pk {folder}\x01" + self.root_text[match.end():]
            self.deletes.append(f"{folder}/CMakeLists.txt")
            condition = match.groupdict().get("condition") or ""
            if len(keys) == 1:
                return [Piece(keys[0], condition, text.strip("\n") + "\n")]
        else:
            text = self.root_text
        found: List[Piece] = []
        kept: List[str] = []
        waiting = ""  # what is before the first call goes with it
        for statement in statements(text):
            kinds = {call.kind for call in create_calls(statement)}
            key = next((key for key in keys if any(key in parts for kind, parts in KINDS.items() if kind in kinds)), "")
            if not key and not folder:
                kept.append(statement)
                continue
            if not key and not found:
                waiting += statement
                continue
            guard = _GUARD.match(statement)
            if key and guard and not re.search(r"^else", guard.group("body"), re.MULTILINE):
                lead = waiting + guard.group("lead").strip("\n")
                body = (lead + "\n" if lead.strip() else "") + textwrap.dedent(guard.group("body"))
                found.append(Piece(key, guard.group("condition"), body))
            else:
                found.append(Piece(key or found[-1].key, "", (waiting + statement).lstrip("\n")))
            waiting = ""
            if not folder:
                kept.append(f"\x01@pk {key}\x01")
        if not folder:
            self.root_text = "".join(kept)
        return found

    def put(self, folder: str, pieces: List[Piece], origins: List[str]) -> None:
        """These parts' code into the CMakeLists.txt of a folder."""
        if not folder:
            for piece, origin in zip(pieces, origins):
                self.mark(origin or piece.key, piece.guarded())
            return
        conditions = {piece.condition for piece in pieces}
        body = "\n".join(piece.body if len(conditions) == 1 else piece.guarded() for piece in pieces)
        condition = conditions.pop() if len(conditions) == 1 else ""
        add = f"if({condition})\n  {add_line(folder)}endif()\n" if condition else add_line(folder)
        self.writes[f"{folder}/CMakeLists.txt"] = body
        tests = any(piece.key == "tests" for piece in pieces)
        self.mark(origins[0] or pieces[0].key, add, after_testing=tests and len(pieces) == 1)
        if tests:
            self.testing_first(folder)

    def mark(self, marker: str, block: str, after_testing: bool = False) -> None:
        """Puts a block where the marker is (which stays, for more of them);
        \x01 becomes one empty line in the end."""
        position = self.root_text.find(f"\x01@pk {marker}\x01")
        testing = self.testing()
        if after_testing and testing and testing.start() > position:
            position = testing.end()
        if position < 0:
            position = len(self.root_text)
        block = "\x01" + block.strip("\n") + "\x01"
        self.root_text = self.root_text[:position] + block + self.root_text[position:]

    def check_local(self, folder: str, text: str) -> None:
        """Lines whose meaning depends on the folder the file is in."""
        for number, line in enumerate(text.splitlines(), 1):
            code = line.split("#", 1)[0]
            if _LOCAL.search(code) and not re.fullmatch(r"\s*include\(\w+\)\s*", code):
                self.problems.append(f"{folder}/CMakeLists.txt line {number} depends on the folder the file is in "
                                     f"({code.strip()}): give it paths from ${{PROJECT_SOURCE_DIR}}, or move it "
                                     "into the root CMakeLists.txt yourself first")

    def testing(self) -> Optional["re.Match[str]"]:
        return re.search(r"^if\([^\n]*\)[ \t]*\n[ \t]*enable_testing\(\)[ \t]*\n[ \t]*endif\([^\n]*\)[ \t]*\n",
                         self.root_text, re.MULTILINE) or \
            re.search(r"^[ \t]*enable_testing\(\)[ \t]*\n", self.root_text, re.MULTILINE)

    def testing_first(self, target: str) -> None:
        """enable_testing() only counts for folders added after it."""
        block, first = self.testing(), self.root_text.find("\x01" + add_line(target).strip("\n") + "\x01")
        if block and 0 <= first < block.start():
            text = self.root_text[:block.start()] + "\x01" + self.root_text[block.end():]
            self.root_text = text[:first] + "\x01" + block.group(0).strip("\n") + "\x01" + text[first:]


# -- planning -----------------------------------------------------------------

def walk(root: str, top: str) -> List[str]:
    """Every file below root/top, relative to root, with '/'; for the
    project's own folder ('') only what is right in it."""
    found = []
    base = os.path.join(root, *top.split("/"))
    if top and os.path.isfile(base):
        return [top]
    for directory, dirs, files in os.walk(base):
        dirs[:] = sorted(dirs) if top else []
        for name in sorted(files):
            found.append(os.path.relpath(os.path.join(directory, name), root).replace(os.sep, "/"))
    return found


def moving_keys(old: Tree, new: Tree) -> List[str]:
    """The movable parts both trees have: pk's, and the user's own that both
    name (one only the new tree names is just recorded; its folder is
    wherever the user puts it)."""
    keys = [key for key in BY_KEY if BY_KEY[key].movable and old.has(key) and new.has(key)]
    return keys + [key for key in new.own() if key in old.own()]


class Plan:
    def __init__(self, root: str, old: Tree, new: Tree) -> None:
        self.root = root
        self.old = old
        self.new = new
        self.moves: List[Tuple[str, str]] = []      # (from, to), files
        self.deletes: List[str] = []                # files and folders, relative
        self.where: Dict[str, str] = {}             # every code file -> its place in the new tree
        self.part_moves: Dict[str, str] = {}        # old path -> new path, for the files that name them
        self.shown: List[Tuple[str, str]] = []      # (from, to), what show_plan() prints
        self.public: List[str] = []                 # private headers that are public there
        self.problems: List[str] = []
        self.calls = project_calls(root, old)
        self.installed = installs(read_file(os.path.join(root, "CMakeLists.txt")))
        self.cmake = CMakeFiles(root, old, new)
        self.build()

    def names(self, key: str) -> List[str]:
        """The libraries (or apps) with a folder in this part: those the CMake
        files name, so tests/data/ isn't taken for one."""
        kind = next(kind for kind, keys in KINDS.items() if key in keys)
        named = {call.name for call in self.calls if call.kind == kind}
        found = self.old.names(self.root, key)
        return [name for name in found if name in named] if named and "$" not in "".join(named) else found

    def main(self, key: str) -> str:
        """The one library or app of a part without folders of their own."""
        kind = next(kind for kind, keys in KINDS.items() if key in keys)
        named = [call.name for call in self.calls if call.kind == kind and "$" not in call.name]
        project = project_name(self.root)
        return project if project in named or not named else named[0]

    def renamed(self, key: str) -> bool:
        """Only the folder around the libraries' own ones is another:
        src/{name} -> code/src/{name}."""
        old, new = self.old, self.new
        return old.pattern(key)[len(old.rel(key)):] == new.pattern(key)[len(new.rel(key)):]

    def target(self, path: str, names: Dict[str, List[str]]) -> Optional[str]:
        """Where a file goes; None when the new tree leaves its part out. What
        is no library's own (tests/data/) only goes with a renamed folder."""
        for key in pktree.FILES:
            if path == self.old.rel(key):
                return self.new.rel(key)
        place = self.old.place(path)
        if place is None:
            return path
        key, name, rest, own = place
        if key not in self.new.paths:  # a folder of the user's own that the new tree doesn't name stays
            return path
        if not self.new.has(key):
            return None
        if key not in pktree.ITEMS:
            return self.new.rel(key, rest)
        if own and name and name not in names[key]:  # a folder that is no library's
            own, rest = False, path[len(self.old.rel(key)):].lstrip("/")
        if not own:
            return "/".join(filter(None, (self.new.rel(key), rest))) if self.renamed(key) else path
        return "/".join(filter(None, (self.new.folder(key, name or self.main(key)), rest)))

    def build(self) -> None:
        old, new = self.old, self.new
        self.back = sorted(key for key in old.omit if key not in new.omit and
                           not os.path.exists(new.path(self.root, key)))
        for key in self.back:
            self.problems.append(f"{key}: this project left it out, and pk cannot bring its files back "
                                 f"({BY_KEY[key].default} is gone)")
        for missing in old.missing(self.root):
            self.problems.append(f"the current tree does not match the files ({missing}): "
                                 "'pk tree reset' or fix that first")
        self.problems += self.cmake.problems
        for key, why in (("sources", "a library without sources is only headers"),
                         ("headers", "a project without a library has no public headers")):
            places = [(path, old.place(path)) for path in walk(self.root, old.rel(key)) if pktree.is_code(path)] \
                if old.has(key) and not new.has(key) else []
            code = [path for path, place in places if place and place.part == key and place.own]
            if code:
                self.problems.append(f"{key}: {why}, and {code[0]}" + (f" and {len(code) - 1} more are"
                                     if len(code) > 1 else " is") + " there: move or delete what it doesn't need first")

        for part in PARTS:
            if old.has(part.key) and not new.has(part.key) and old.rel(part.key) and \
                    not any(old.rel(part.key) == tree.rel(key) for tree in (old, new) for key in tree.paths
                            if new.has(key)):
                path = old.rel(part.key)
                if os.path.lexists(os.path.join(self.root, *path.split("/"))):
                    self.deletes.append(path)
        if old.has("verify-ci") or old.has("release-ci"):
            if not new.has("verify-ci") and not new.has("release-ci") and \
               os.path.isdir(os.path.join(self.root, *pktree.PK_SETUP.split("/"))):
                self.deletes.append(pktree.PK_SETUP)

        recipe = old.path(self.root, "recipe")
        if os.path.isfile(recipe) and (old.rel("recipe"), old.rel("deps")) != (new.rel("recipe"), new.rel("deps")):
            try:
                move_recipe(read_file(recipe), old, new, {old.rel("deps"): new.rel("deps")})
            except pkrecipe.RecipeError as error:
                self.problems.append(f"recipe: {old.rel('recipe')} has no line '{error}' any more, which has to "
                                     "change with its folder: change the recipe by hand, or leave it where it is")

        names = {key: self.names(key) for key in pktree.ITEMS if old.has(key)}
        self.names_of = names
        for key in names:
            if new.has(key) and new.flat(key) and len(names[key]) > 1:
                kind = "app" if key == "apps" else "library"
                self.problems.append(f"{key}: {new.shown(key)} has room for one {kind}, and this project has "
                                     f"{len(names[key])} ({', '.join(names[key])}): give each a folder with "
                                     f"{key}={new.shown(key)}{pktree.NAME}")
        if self.problems:
            return
        units = {*self.cmake.deletes, *self.cmake.writes}
        files: Dict[str, None] = {}
        for key in dict.fromkeys([*moving_keys(old, new), *(key for key in pktree.ITEMS if old.has(key))]):
            if old.rel(key) in self.deletes:
                continue
            for path in walk(self.root, old.rel(key)):
                files[path] = None
            for name in names.get(key, []) if not old.rel(key) else []:
                files.update(dict.fromkeys(walk(self.root, old.folder(key, name))))
        for path in files:
            if path in units or self.cmake.into.get(path) == path:
                continue
            target = self.target(path, names)
            if target is None:
                if not any(path == gone or path.startswith(gone + "/") for gone in self.deletes):
                    self.deletes.append(path)
                continue
            place = old.place(path)
            if place and place.part in pktree.ITEMS:
                self.where[path] = target
                now = new.place(target)
                if place.part == "sources" and now and now.part == "headers":
                    self.public.append(target)
            if target != path:
                self.moves.append((path, target))

        self.references(names)
        leaving = {path for path, _ in self.moves} | set(self.cmake.deletes) | set(self.cmake.writes)
        for path in self.deletes:
            leaving.update(walk(self.root, path))
        targets = {path.lower() for path in self.cmake.writes}
        for source, target in self.moves:
            if target.lower() in targets:
                self.problems.append(f"two files would both move to {target}")
            targets.add(target.lower())
            if os.path.lexists(os.path.join(self.root, *target.split("/"))) and target not in leaving:
                self.problems.append(f"{target} is already there (moving {source})")

    def references(self, names: Dict[str, List[str]]) -> None:
        """part_moves: the folders, and the files that don't go with theirs."""
        old, new = self.old, self.new
        shown: Dict[Tuple[str, str], None] = {}
        # Parts that were in one folder: what names it means the sources
        for key in sorted(moving_keys(old, new), key=lambda key: key == "sources"):
            if key not in pktree.ITEMS:
                pairs = [(old.rel(key), new.rel(key))]
                if old.rel(key) != new.rel(key) and os.path.exists(old.path(self.root, key)):
                    end = "" if key in pktree.FILES else "/"
                    shown[(old.rel(key) + end, new.rel(key) + end)] = None
            else:
                known = [*(names[key] or [self.main(key)]), *([] if old.flat(key) else ["<name>", "NAME"])]
                pairs = [(old.folder(key, name), new.folder(key, name)) for name in known]
                if not old.flat(key) and self.renamed(key):
                    pairs.append((old.rel(key), new.rel(key)))
                if old.pattern(key) != new.pattern(key):
                    shown[(old.shown(key), new.shown(key))] = None
            for source, target in pairs:
                if source and source != target:
                    self.part_moves[source] = target
                else:
                    self.part_moves.pop(source, None)
        self.shown = list(shown)
        for source, target in self.cmake.into.items():
            self.part_moves[source] = target
        folders = dict(self.part_moves)
        for source, target in self.moves:
            if rewrite_references(source, folders) != target:
                self.part_moves[source] = target

    def rewrite_files(self) -> List[str]:
        """Files to update, at their place in the new tree."""
        new = self.new
        found = [name for name in (*REWRITE_ROOT, new.rel("recipe"))
                 if os.path.isfile(os.path.join(self.root, *name.split("/")))]
        workflows = os.path.join(self.root, ".github", "workflows")
        if os.path.isdir(workflows):
            found += [f".github/workflows/{n}" for n in sorted(os.listdir(workflows)) if n.endswith((".yml", ".yaml"))]
        for key, suffixes in REWRITE_PARTS.items():
            for path in walk(self.root, new.rel(key)):
                place = new.place(path)
                if (suffixes is None or path.endswith(suffixes)) and place and place.part == key:  # not the kit's
                    found.append(path)
        for path in {*self.where.values(), *self.cmake.writes}:
            if path.endswith(("CMakeLists.txt", ".cmake")) and path not in found:
                found.append(path)
        return found


# -- #include lines -------------------------------------------------------------

_INCLUDE = re.compile(r'^([ \t]*#[ \t]*(?:include|import)[ \t]*)(<|")([^>"\n]+)([>"])', re.MULTILINE)


class Includes:
    """The #include lines that have to change because a header, or the file
    that includes it, went somewhere else."""

    def __init__(self, plan: Plan) -> None:
        self.plan = plan
        self.spelled: Dict[str, str] = {}  # <NAME/x.hpp> before -> after
        self.public: Dict[str, str] = {}   # include/NAME/x.hpp -> NAME/x.hpp, after
        for source, target in plan.where.items():
            place = plan.old.place(source)
            if place is None or not place.own or source.lower().endswith(tuple(
                    f".{ext}" for ext in pktree.SOURCE_EXTS)):
                continue
            name = place.name or plan.main(place.part)
            if place.name and place.name not in plan.names_of[place.part]:
                continue
            before = self.from_base(source, plan.old.base(place.part, name))
            after = self.from_base(target, plan.new.base(place.part, name))
            if before and after and (place.part == "headers" or before not in self.spelled):
                self.spelled[before] = after
            now = plan.new.place(target)
            if after and now and now.part == "headers":
                self.public[target] = after

    @staticmethod
    def from_base(path: str, base: str) -> str:
        return path[len(base) + 1:] if base and path.startswith(base + "/") else "" if base else path

    def rewrite(self, text: str, source: str, target: str) -> str:
        """The text of the file that was `source` and is `target` now."""
        def change(match: "re.Match[str]") -> str:
            start, opening, name, closing = match.groups()
            new = self.spelled.get(name, name)
            if opening == '"':
                found = posixpath.normpath(posixpath.join(posixpath.dirname(source), name))
                now = self.plan.where.get(found)
                if now and now == posixpath.normpath(posixpath.join(posixpath.dirname(target), name)):
                    new = name
                elif now:  # a public header by its name for everyone, any other from here
                    new = self.public.get(now) or posixpath.relpath(now, posixpath.dirname(target) or ".")
            return start + opening + new + closing
        return _INCLUDE.sub(change, text)


# -- doing --------------------------------------------------------------------

class Journal:
    """Every change, so a failure can put every file back."""

    def __init__(self, root: str) -> None:
        self.root = root
        self.backup = tempfile.mkdtemp(prefix="pk-tree.")
        self.steps: List[Tuple[str, str, str]] = []

    def full(self, path: str) -> str:
        return os.path.join(self.root, *path.split("/"))

    def move(self, source: str, target: str) -> None:
        os.makedirs(os.path.dirname(self.full(target)), exist_ok=True)
        os.replace(self.full(source), self.full(target))
        self.steps.append(("move", source, target))

    def write(self, path: str, data: bytes) -> None:
        saved = os.path.join(self.backup, str(len(self.steps)))
        shutil.copy2(self.full(path), saved)
        with open(self.full(path), "wb") as file:
            file.write(data)
        self.steps.append(("write", path, saved))

    def delete(self, path: str) -> None:
        saved = os.path.join(self.backup, str(len(self.steps)))
        source = self.full(path)
        if os.path.isdir(source) and not os.path.islink(source):
            shutil.copytree(source, saved, symlinks=True)
            shutil.rmtree(source)
        else:
            shutil.copy2(source, saved, follow_symlinks=False)
            os.remove(source)
        self.steps.append(("delete", path, saved))

    def create(self, path: str, data: bytes) -> None:
        existed = os.path.exists(self.full(path))
        if existed:
            self.write(path, data)
            return
        os.makedirs(os.path.dirname(self.full(path)), exist_ok=True)
        with open(self.full(path), "wb") as file:
            file.write(data)
        self.steps.append(("create", path, ""))

    def undo(self) -> None:
        for kind, first, second in reversed(self.steps):
            try:
                if kind == "move":
                    os.makedirs(os.path.dirname(self.full(first)), exist_ok=True)
                    os.replace(self.full(second), self.full(first))
                elif kind == "write":
                    shutil.copy2(second, self.full(first))
                elif kind == "delete":
                    if os.path.isdir(second):
                        shutil.copytree(second, self.full(first), symlinks=True)
                    else:
                        os.makedirs(os.path.dirname(self.full(first)), exist_ok=True)
                        shutil.copy2(second, self.full(first), follow_symlinks=False)
                elif kind == "create":
                    os.remove(self.full(first))
            except OSError as error:
                err(f"  could not undo {kind} {first}: {error}")
        self.done()

    def done(self) -> None:
        shutil.rmtree(self.backup, ignore_errors=True)


def remove_empty_dirs(root: str, folders: Sequence[str]) -> None:
    for folder in sorted(set(folders), key=lambda f: -f.count("/")):
        path = os.path.join(root, *folder.split("/"))
        while os.path.isdir(path) and os.path.abspath(path) != os.path.abspath(root):
            try:
                os.rmdir(path)
            except OSError:
                break
            path = os.path.dirname(path)


def perform(plan: Plan) -> List[str]:
    """Carry out a checked plan; every file is put back if anything fails.
    Returns the files that still name an old path (left alone)."""
    root, old, new = plan.root, plan.old, plan.new
    journal = Journal(root)
    try:
        gone = [*plan.deletes, *(path for path in plan.cmake.deletes
                                 if not any(path.startswith(folder + "/") for folder in plan.deletes))]
        for path in gone:
            journal.delete(path)
        # Files that change places: one goes aside until the other's place is free
        leaving = {source for source, _ in plan.moves}
        for source, target in plan.moves:
            if target in leaving:
                journal.move(source, source + ".pk-tree")
        for source, target in sorted(plan.moves, key=lambda move: move[1] in leaving):
            journal.move(source + ".pk-tree" if target in leaving else source, target)
        for path, text in plan.cmake.writes.items():
            journal.create(path, text.encode("utf-8", errors="surrogateescape"))
        if plan.cmake.root_text != read_file(journal.full("CMakeLists.txt")):
            journal.write("CMakeLists.txt", plan.cmake.root_text.encode("utf-8", errors="surrogateescape"))
        remove_empty_dirs(root, [os.path.dirname(path) for path in [*leaving, *gone] if "/" in path])
        rewrite_includes(plan, journal)

        for path in plan.rewrite_files():
            with open(journal.full(path), "rb") as file:
                data = file.read()
            if b"\0" in data:
                continue
            text = data.decode("utf-8", errors="surrogateescape")
            name = path.rsplit("/", 1)[-1]
            updated = rewrite_references(text, plan.part_moves)
            if name == ".pre-commit-config.yaml":  # its paths are regular expressions, not those in its comments
                updated = "".join(rewrite_references(part, plan.part_moves, escape=not part.startswith("#"))
                                  for part in re.split(r"((?:(?<=\s)|(?<![^\n]))#[^\n]*)", text))
            if name.endswith((".cmake", "CMakeLists.txt")):  # what the calls name first, then paths in the rest
                updated = rewrite_rest(rewrite_words(text, plan), plan.part_moves)
            if path == "CMakeLists.txt":
                updated = rewrite_cmakelists(updated, old, new)
            elif path == new.rel("recipe"):
                updated = move_recipe(text, old, new, plan.part_moves, sorted({
                    call.name for call in plan.calls if call.kind != "test"}))
            elif path == "CMakePresets.json" and old.has("tests") != new.has("tests"):
                # no tests at all is only an error where there should be some
                actions = ('"noTestsAction": "error"', '"noTestsAction": "ignore"')
                updated = updated.replace(*(actions if old.has("tests") else reversed(actions)))
            elif path == ".clang-tidy":
                updated = rewrite_header_filter(text, old, new)
            elif path == "README.md":
                updated = rewrite_readme(drop_readme_rows(text, old, new), old, new, project_name(root),
                                         plan.part_moves)
            elif path == "AGENTS.md":
                updated = rewrite_agents(text, plan)
            elif name.endswith(".conf"):
                updated = rewrite_rest("".join(done(line) if INSTALLED.match(line) else line
                                               for line in text.splitlines(True)), plan.part_moves)
            elif path.startswith(new.rel("profiles") + "/"):
                updated = rewrite_profile_toolchains(updated, new)
            if updated != text:
                journal.write(path, updated.encode("utf-8", errors="surrogateescape"))

        conf = journal.full(pktree.TREE_FILE)
        if new.is_classic():
            if os.path.exists(conf):
                journal.delete(pktree.TREE_FILE)
                remove_empty_dirs(root, [".pk"])
        else:
            journal.create(pktree.TREE_FILE, new.to_conf().encode())
        drawing = journal.full(pktree.DRAWING_FILE)
        if os.path.isfile(drawing):
            journal.write(pktree.DRAWING_FILE, new.draw(project_name(root)).encode())

        problems = new.missing(root)
        if problems:
            raise ApplyError("after moving, the tree does not match the files:\n  " + "\n  ".join(problems))
        parsed = pktree.load(root)
        if parsed != new:
            raise ApplyError(f"{pktree.TREE_FILE} does not read back as the tree that was applied")
    except BaseException:
        journal.undo()
        raise
    journal.done()
    return stale_references(root, new, plan.part_moves)


def rewrite_includes(plan: Plan, journal: Journal) -> None:
    includes = Includes(plan)
    files = dict(plan.where)
    for path in walk(plan.root, plan.new.rel("helpers")):  # the consumer 'pk verify' builds
        if pktree.is_code(path):
            files[path] = path
    for source, target in files.items():
        path = journal.full(target)
        if not os.path.isfile(path) or os.path.getsize(path) > 5_000_000:
            continue
        with open(path, "rb") as file:
            data = file.read()
        if b"\0" in data or b"include" not in data and b"import" not in data:
            continue
        updated = includes.rewrite(data.decode("utf-8", "surrogateescape"), source, target).encode(
            "utf-8", "surrogateescape")
        if updated != data:
            journal.write(target, updated)


def stale_references(root: str, new: Tree, moves: Dict[str, str]) -> List[str]:
    """file:line of text files (outside the kit) that still name a moved path."""
    if not moves:
        return []
    pattern = reference_regex(list(moves))
    # 'pk sync' owns these, they keep QCDX's paths
    synced = {new.rel("kit"), pktree.PK_SETUP} | {new.rel("scripts", name) for name in pktree.SCRIPT_NAMES}
    synced |= {pktree.TREE_FILE, pktree.DRAWING_FILE}
    found = []
    for directory, dirs, files in os.walk(root):
        relative = os.path.relpath(directory, root).replace(os.sep, "/")
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and
                         (d if relative == "." else f"{relative}/{d}") not in synced)
        for name in sorted(files):
            path = os.path.join(directory, name)
            if (name if relative == "." else f"{relative}/{name}") in synced:
                continue
            try:
                with open(path, "rb") as file:
                    data = file.read(2_000_000)
            except OSError:
                continue
            if b"\0" in data or name in ("deps.json", "conan.lock", "compile_commands.json"):
                continue
            for number, line in enumerate(data.decode("utf-8", errors="replace").splitlines(), 1):
                for match in pattern.finditer(line) if not INSTALLED.match(line) else ():
                    named = re.match(r"[\w./\\+-]*", line[match.start():]).group(0)  # type: ignore[union-attr]
                    if not os.path.exists(os.path.join(root, *re.split(r"[/\\]", named.rstrip("./\\")))):
                        found.append(f"{os.path.relpath(path, root).replace(os.sep, '/')}:{number}: {line.strip()}")
                        break
    return found


def project_name(root: str) -> str:
    from .common import detect_project

    return detect_project(root) or os.path.basename(root)


# -- the command --------------------------------------------------------------

def git_ok(root: str, *args: str) -> bool:
    return capture(["git", *args], cwd=root)[0] == 0


def in_git(root: str) -> bool:
    return git_ok(root, "rev-parse", "--verify", "-q", "HEAD")


def describe(tree: Tree) -> str:
    if tree.is_classic():
        return "classic (no .pk/tree.conf)"
    return pktree.TREE_FILE


def show_plan(plan: Plan) -> None:
    if plan.shown:
        out(f"{C.bold}move{C.reset}")
        for old, new in plan.shown:
            out(f"  {old:<28} -> {new}")
    for path, target in plan.cmake.into.items():
        if path != target:
            out(f"  {path:<28} -> into {target}")
    includes = [(old, new) for old, new in sorted(Includes(plan).spelled.items()) if old != new]
    if includes:
        out(f"{C.bold}#include{C.reset}")
        for old, new in includes[:5]:
            out(f"  {'<' + old + '>':<28} -> <{new}>")
        if len(includes) > 5:
            out(f"  ... and {len(includes) - 5} more")
    if plan.public:
        out(f"{C.bold}public now{C.reset}  headers next to their sources get installed; a folder called private/ "
            "keeps them out")
        for path in plan.public[:5]:
            out(f"  {path}")
        if len(plan.public) > 5:
            out(f"  ... and {len(plan.public) - 5} more")
    if plan.deletes:
        out(f"{C.bold}leave out (delete){C.reset}")
        for path in plan.deletes:
            count = len(walk(plan.root, path))
            out(f"  {path}" + ("/" if os.path.isdir(os.path.join(plan.root, *path.split("/"))) else "")
                + (f"  ({count} files)" if count > 1 else ""))
    out(f"{C.bold}update{C.reset}  files that name those paths, and {pktree.TREE_FILE}")


def refresh_ide(root: str, new: Tree) -> List[str]:
    """'pk ide update' after the scripts moved: the IDE files name pk.py's path.
    'ide' is imported with this module, before the kit moves away from it."""
    if not ide.present(root):
        return []
    script = os.path.join(root, *new.rel("scripts", "pk.py").split("/"))
    env = dict(os.environ, PK_REPO_ROOT=root, NO_COLOR="1")
    if run([sys.executable, script, "ide", "update"], cwd=root, env=env) != 0:
        err("'pk ide update' failed: the IDE files may name the old path of pk.py")
    found = [ide.VS_FILE] if os.path.isfile(os.path.join(root, *ide.VS_FILE.split("/"))) else []
    return found + [f"{ide.VSCODE}/{name}" for name in ide.VSCODE_FILES
                    if os.path.isfile(os.path.join(root, ide.VSCODE, name))]


def cmd_apply(root: str, self_name: str, args: List[str]) -> int:
    spec = layout = ""
    omit: List[str] = []
    places: List[str] = []
    dry_run = assume_yes = no_commit = False
    apply_usage = [fix_hint(f"{self_name} apply FILE|NAME [--layout=NAME] [--place=PART=PATH] [--omit=PART,...] "
                            "[--dry-run] [--yes] [--no-commit]")]
    for arg in args:
        key, sep, value = arg.partition("=")
        if arg in ("--dry-run", "-n"):
            dry_run = True
        elif arg in ("--yes", "-y"):
            assume_yes = True
        elif arg == "--no-commit":
            no_commit = True
        elif sep and key == "--omit":
            omit += [word for word in re.split(r"[,\s]+", value) if word]
        elif sep and key == "--layout":
            layout = value
        elif sep and key == "--place":
            places += [word.strip() for word in value.split(",") if word.strip()]
        elif arg.startswith("-"):
            report_problem(Problem("PK102", f"{self_name} apply: unknown flag '{arg}'", fixes=apply_usage, status=2))
            return 2
        elif not spec:
            spec = arg
        else:
            report_problem(Problem("PK106", f"{self_name} apply: one tree at a time ({spec}, {arg})",
                                   fixes=apply_usage, status=2))
            return 2
    if not (spec or layout or places or omit):
        report_problem(Problem("PK106", f"{self_name} apply: which tree?",
                               fixes=[*apply_usage, fix_hint(f"{self_name} list    (the trees there are)")], status=2))
        return 2

    try:
        old = pktree.load(root)
    except TreeError as error:
        report_problem(Problem("PK201", "the current tree is broken, nothing changed", str(error),
                               [fix_hint(f"{self_name} reset    (goes back to the last tree that worked)")]))
        return 1
    asked = " ".join([spec or layout, *places]).strip() or f"--omit={','.join(omit)}"
    try:
        new = pktree.arranged(pktree.resolve(spec) if spec else old, layout, places, omit, "" if spec else asked)
    except TreeError as error:
        report_problem(Problem("PK900", f"{asked} is not a tree pk can use, nothing changed", str(error),
                               [fix_hint(f"{self_name} check {spec}    (what exactly is wrong)") if spec else
                                fix_hint(f"{self_name} help    (what a path can be), {self_name} list    (the "
                                         "layouts)")]))
        return 1

    if new == old:
        out(f"the project already has this tree ({describe(old)})")
        return 0
    plan = Plan(root, old, new)
    if plan.problems:
        fixes = []
        if plan.back:
            # the only problem: the same command works without those parts
            without = ["pk", "tree", "apply", *([spec] if spec else []),
                       *([f"--layout={layout}"] if layout else []), *(f"--place={place}" for place in places),
                       f"--omit={','.join(sorted({*omit, *plan.back}))}"]
            fixes = [fix_run(without, "without them", rerun=False)] if len(plan.problems) == len(plan.back) else []
            fixes.append(fix_hint(f"or take {'it' if len(plan.back) == 1 else 'them'} from a new project that has "
                                  f"{'it' if len(plan.back) == 1 else 'them'}    (TREE.md says how)"))
        report_problem(Problem("PK900", "the new tree cannot be applied, nothing changed",
                               details=[f"  {problem}" for problem in plan.problems], fixes=fixes))
        return 1
    show_plan(plan)

    git = in_git(root)
    touched = sorted({p.split("/")[0] for s, t in plan.moves for p in (s, t)} | set(plan.deletes) |
                     set(REWRITE_ROOT) | {".pk", ".github"})
    if git and not dry_run:
        own = {pktree.DRAWING_FILE}
        try:
            own.add(os.path.relpath(os.path.abspath(spec), root).replace(os.sep, "/"))
        except ValueError:  # another drive (Windows): not in the project anyway
            pass
        dirty = [line for line in lines(["git", "status", "--porcelain", "--", *[t for t in touched if os.path.lexists(
            os.path.join(root, *t.split("/")))]], cwd=root) if line[3:].strip('"') not in own]
        if dirty:
            report_problem(Problem("PK900", "uncommitted changes where files move, nothing changed",
                                   details=[f"  {line}" for line in dirty],
                                   fixes=[fix_hint("commit or stash them first: git stash push")]))
            return 1
    if dry_run:
        out("\ndry run: nothing changed")
        return 0
    if plan.deletes and not assume_yes and not confirm("delete what is left out, and move the rest?"):
        out("nothing changed")
        return 0
    if not plan.deletes and not assume_yes and not confirm("move the files?"):
        out("nothing changed")
        return 0

    try:
        stale = perform(plan)
    except (ApplyError, OSError, TreeError) as error:
        report_problem(Problem("PK900", str(error), "every file is back where it was"))
        return 1

    out(f"{C.green}done{C.reset}: the project has the new tree ({describe(new)})")
    ide_files = refresh_ide(root, new)
    if stale:
        out(f"{C.yellow}check{C.reset}: these lines still name an old path (pk left them alone):")
        for line in stale[:40]:
            out(f"  {line}")
        if len(stale) > 40:
            out(f"  ... and {len(stale) - 40} more")
    if git:
        folders = {plan.old.rel(p.key) for p in plan.old.parts() if p.movable and plan.old.has(p.key)} | \
                  {plan.new.rel(p.key) for p in plan.new.parts() if p.movable and plan.new.has(p.key)}
        loose = {path for move in plan.moves for path in move
                 if not any(folder and path.startswith(folder + "/") for folder in folders)}
        candidates = sorted((folders - {""}) | loose | set(plan.deletes) | set(plan.rewrite_files()) |
                            {pktree.TREE_FILE} | set(ide_files))
        tracked = set(lines(["git", "ls-files", "--", *candidates], cwd=root))
        paths = [p for p in candidates if os.path.lexists(os.path.join(root, *p.split("/")))
                 or p in tracked or any(t.startswith(p + "/") for t in tracked)]
        if run(["git", "add", "-A", "--", *paths], cwd=root) != 0:
            err("git add failed; the files moved, stage them yourself")
            return 1
        if no_commit:
            out("staged; review with 'git diff --cached --stat', then commit")
        elif run([*GIT, "commit", "-q", "-m", f"pk tree: {new.origin}"], cwd=root) != 0:
            err("the commit failed; the change is staged, commit it yourself")
            return 1
        else:
            out(f"committed: pk tree: {new.origin}")
    out("build trees remember old paths: run 'pk rebuild' (or 'pk full-clean') before the next build")
    return 0


def cmd_check(root: str, self_name: str, args: List[str]) -> int:
    if args:
        try:
            tree = pktree.resolve(args[0])
        except TreeError as error:
            report_problem(Problem("PK900", f"{args[0]} is not a tree pk can use", str(error)))
            return 1
        out(f"{C.green}ok{C.reset}: {args[0]} is a tree pk can use")
        old = pktree.load_or_exit(root)
        plan = Plan(root, old, tree)
        if plan.problems:
            report_problem(Problem("PK900", "applying it here would stop", "\n".join(plan.problems),
                                   [fix_hint("put right what the lines above name, in the tree or in the project")]))
            return 1
        return 0
    try:
        tree = pktree.load(root)
    except TreeError as error:
        report_problem(Problem("PK201", "the project tree (.pk/tree.conf) is broken", str(error),
                               [fix_hint(f"{self_name} reset    (goes back to the last tree that worked)")]))
        return 1
    missing = tree.missing(root)
    if missing:
        report_problem(Problem("PK201", f"the project tree does not match the files ({describe(tree)})",
                               "\n".join(missing),
                               [fix_hint(f"{self_name} reset    (finds the last tree that matches)"),
                                fix_hint("put those files back")]))
        return 1
    out(f"{C.green}ok{C.reset}: {describe(tree)} matches the files")
    return 0


def fitted(name: str, root: str) -> Tree:
    """A tree of pk's (or yours), without the optional parts that are not here."""
    tree = pktree.resolve(name)
    gone = {part.key for part in PARTS if part.optional and not os.path.exists(tree.path(root, part.key))}
    return Tree(tree.paths, tree.omit | gone, tree.origin)


def last_working(root: str) -> Tuple[Optional[Tree], str]:
    """The tree to go back to: .pk/tree.conf when it reads and matches the
    files, else the committed one, else the classic tree, else any other
    tree pk knows that matches."""
    candidates: List[Tuple[str, Callable[[], Tree]]] = [("this project's tree.conf", lambda: pktree.load(root))]
    if in_git(root):
        code, text = capture(["git", "show", f"HEAD:{pktree.TREE_FILE}"], cwd=root)
        if code == 0:
            candidates.append(("the committed tree.conf", lambda: pktree.parse_conf(text, "HEAD:" + pktree.TREE_FILE)))
    candidates.append(("the classic tree", lambda: Tree()))
    candidates += [(f"the {name} tree", lambda name=name: fitted(name, root)) for name in pktree.preset_names()]
    for label, make in candidates:
        try:
            tree = make()
        except TreeError:
            continue
        if not tree.missing(root):
            return tree, label
    return None, ""


def cmd_reset(root: str, self_name: str, args: List[str]) -> int:
    target = args[0] if args else pktree.DRAWING_FILE
    tree, label = last_working(root)
    if tree is None:
        report_problem(Problem("PK201", "no tree matches the files any more",
                               "tree.conf, the committed one and the classic one all miss a part",
                               [fix_hint(f"{self_name} check    (lists what is missing), then put those files back")]))
        return 1
    conf = os.path.join(root, *pktree.TREE_FILE.split("/"))
    current = None
    try:
        current = pktree.load(root)
    except TreeError:
        pass
    if current != tree:
        if tree.is_classic():
            if os.path.exists(conf):
                os.remove(conf)
        else:
            os.makedirs(os.path.dirname(conf), exist_ok=True)
            with open(conf, "w", encoding="utf-8", errors="surrogateescape", newline="\n") as file:
                file.write(tree.to_conf())
        out(f"restored {label}" + (f" to {pktree.TREE_FILE}" if not tree.is_classic() else ""))
    path = os.path.join(root, *target.replace("\\", "/").split("/")) if is_relative(target) else target
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", errors="surrogateescape", newline="\n") as file:
        file.write(tree.draw(project_name(root)))
    out(f"{C.green}ok{C.reset}: {os.path.relpath(path, root)} is the tree that works now ({label})")
    return 0


def cmd_draw(root: str, self_name: str, args: List[str]) -> int:
    target = ""
    for arg in args:
        if arg.startswith("--out="):
            target = arg[len("--out="):]
        else:
            report_problem(Problem("PK106", f"{self_name} draw: unknown argument '{arg}'",
                                   fixes=[fix_hint(f"{self_name} draw [--out=FILE]")], status=2))
            return 2
    tree = pktree.load_or_exit(root)
    target = target or pktree.DRAWING_FILE
    path = os.path.join(root, *target.replace("\\", "/").split("/")) if is_relative(target) else target
    if target == "-":
        out(tree.draw(project_name(root)).rstrip())
        return 0
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", errors="surrogateescape", newline="\n") as file:
        file.write(tree.draw(project_name(root)))
    out(f"wrote {os.path.relpath(path, root)}: edit it, then '{self_name} apply {os.path.relpath(path, root)}'")
    return 0


def cmd_move(root: str, self_name: str, args: List[str]) -> int:
    """'pk tree move PART PATH' is 'pk tree apply --place=PART=PATH'."""
    words = [arg for arg in args if not arg.startswith("-")]
    if len(words) != 2:
        report_problem(Problem("PK106", f"{self_name} move: which part, and where to?", fixes=[
            fix_hint(f"{self_name} move tests test    ({self_name} help: the parts, and what a path can be)"),
            fix_hint(f"{self_name} move sources src/.    (right in src/, without a folder per library)")], status=2))
        return 2
    return cmd_apply(root, self_name, [f"--place={words[0]}={words[1]}", *(a for a in args if a.startswith("-"))])


def cmd_layout(root: str, self_name: str, args: List[str]) -> int:
    """'pk tree layout NAME' is 'pk tree apply --layout=NAME'."""
    words = [arg for arg in args if not arg.startswith("-")]
    if len(words) != 1:
        for name in pktree.layout_names():
            out(f"  {name:<9} {layout_line(name)}")
        if not words:
            return 0
        report_problem(Problem("PK106", f"{self_name} layout: one layout at a time ({', '.join(words)})", status=2))
        return 2
    return cmd_apply(root, self_name, [f"--layout={words[0]}", *(a for a in args if a.startswith("-"))])


def layout_line(name: str) -> str:
    """Where a layout puts everything, for a library or app called NAME."""
    try:
        tree = pktree.arranged(Tree(), name)
    except TreeError as error:
        return str(error).splitlines()[0]
    return "  ".join(tree.shown(key) for key in pktree.ITEMS)


def cmd_list() -> int:
    out("trees for 'pk tree apply NAME' and 'pk new --tree=NAME':")
    for name in pktree.preset_names():
        tree = pktree.resolve(name)
        moved = ", ".join(f"{k}={v}" for k, v in sorted(tree.moved().items())) or "everything in its classic place"
        omitted = " ".join(sorted(tree.omit))
        out(f"  {name:<12} {moved}" + (f"; leaves out {omitted}" if omitted else ""))
    out(f"your own: {pktree.user_trees_dir()}/NAME.conf (or a drawing, NAME.tree)")
    out(f"\nlayouts for 'pk tree layout NAME' and 'pk new --layout=NAME' ({', '.join(pktree.ITEMS)}):")
    for name in pktree.layout_names():
        out(f"  {name:<12} {layout_line(name)}")
    out(f"your own: {pktree.user_layouts_dir()}/NAME.conf (or a drawing, NAME.tree)")
    return 0


def usage(self_name: str) -> str:
    rows = [f"  {part.key:<13}{part.default:<30}{part.about}" + (" (optional)" if part.optional else "")
            for part in PARTS]
    return USAGE.format(self=self_name, drawing=pktree.DRAWING_FILE, user=pktree.user_trees_dir(),
                        layouts=", ".join(pktree.layout_names()), parts="\n".join(rows))


def main(args: List[str], root: str, self_name: str = "pk tree") -> int:
    setup_output()
    command = args[0] if args else "show"
    rest = args[1:]
    if command in ("-h", "--help", "help"):
        out(usage(self_name))
        return 0
    if command == "show":
        tree = pktree.load_or_exit(root)
        out(f"# {describe(tree)}")
        out(tree.draw(project_name(root)).rstrip())
        missing = tree.missing(root)
        if missing:
            out(f"\n{C.yellow}does not match the files{C.reset}: " + "; ".join(missing))
        return 0
    if command == "check":
        return cmd_check(root, self_name, rest)
    if command == "draw":
        return cmd_draw(root, self_name, rest)
    if command == "apply":
        return cmd_apply(root, self_name, rest)
    if command == "move":
        return cmd_move(root, self_name, rest)
    if command in ("layout", "layouts"):
        return cmd_layout(root, self_name, rest)
    if command == "reset":
        return cmd_reset(root, self_name, rest)
    if command == "list":
        return cmd_list()
    if command in pktree.preset_names() or os.path.isfile(command):
        try:
            out(pktree.resolve(command).draw(project_name(root)).rstrip())
            return 0
        except TreeError as error:
            report_problem(Problem("PK900", f"{command} is not a tree pk can use", str(error)))
            return 1
    if command in pktree.layout_names():
        out(pktree.arranged(pktree.load_or_exit(root), command).draw(project_name(root)).rstrip())
        return 0
    right = closest(command, ["show", "check", "draw", "move", "layout", "apply", "reset", "list", "help",
                              *pktree.preset_names(), *pktree.layout_names()])
    report_problem(Problem("PK105", f"{self_name}: neither a command nor a tree: '{command}'",
                           fixes=[*([fix_hint(f"{self_name} {right}")] if right else []),
                                  fix_hint(f"{self_name} help    (the commands), {self_name} list    (the trees)")],
                           status=2))
    return 2
