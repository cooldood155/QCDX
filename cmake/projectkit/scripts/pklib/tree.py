"""The project tree: where each part of a project lives.

A project without '.pk/tree.conf' has the classic tree, the one the template
has always had. A project with one reads every part's folder from it, so the
kit, the scripts, the settings and the profiles can live out of sight (in
'.pk/', for example) and optional parts can be left out entirely.

Two ways to write a tree, both read by 'pk tree apply' and 'pk new --tree':

  tree.conf    one 'part = path' line per part, plus 'omit = part part ...'
  drawing      a picture of the tree; a line ending in '<part>' places that
               part, deleting an optional part's line leaves it out

Headers, sources, apps and tests are a folder per library or app, and the path
says where that is:

  sources = src               src/NAME/ (a folder for each below it)
  sources = libs/{name}/src   {name} is the library's, anywhere in the path
  sources = src/.             right in src/, one library without its own folder

Two of them can share a folder: headers next to their sources, tests next to
what they test (told by their name: core_test.cpp), main.cpp next to a library.

'.pk/tree.conf' is written by pk only: it is the tree that works right now,
which is also what 'pk tree reset' goes back to. CMake (Layout.cmake), the
wrappers in scripts/ and the pk-setup action read the same file.

Standard library only, Python 3.9+.
"""

from __future__ import annotations

import itertools
import os
import re
from typing import Dict, Iterable, List, NamedTuple, Optional, Set, Tuple

TREE_FILE = ".pk/tree.conf"
DRAWING_FILE = ".pk/tree.txt"

KIT_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PRESETS_DIR = os.path.join(KIT_DIR, "trees")
LAYOUTS_DIR = os.path.join(KIT_DIR, "layouts")


class Part(NamedTuple):
    key: str
    default: str
    folder: bool    # a folder (moved as a whole) or a single file
    movable: bool   # False: fixed where tools look for it, can only be omitted
    optional: bool  # may be left out
    about: str


# Order is the order of tree.conf and of the drawing's tagged lines.
PARTS: Tuple[Part, ...] = (
    Part("kit", "cmake/projectkit", True, True, False, "ProjectKit, the CMake kit ('pk sync' updates it)"),
    Part("scripts", "scripts", True, True, False, "pk.py, verify.py, package.py, release.py, bootstrap.py"),
    Part("helpers", "scripts/helpers", True, True, False, "settings: pk, release, verify and package"),
    Part("profiles", "profiles", True, True, False, "Conan profiles: native, cross targets, CI"),
    Part("toolchains", "cmake/toolchains", True, True, False, "CMake toolchain files of the cross profiles"),
    Part("cmake", "cmake", True, True, False, "package config templates (<project>Config.cmake.in)"),
    Part("headers", "include", True, True, True, "public headers, a folder per library"),
    Part("sources", "src", True, True, True, "library sources, a folder per library"),
    Part("apps", "apps", True, True, True, "applications, a folder per app"),
    Part("tests", "tests", True, True, True, "tests, a folder per library"),
    Part("tools", "tools", True, True, True, "build-time tools (code generators)"),
    Part("deps", "deps.json", False, True, False, "the packages the project uses ('pk dep')"),
    Part("lock", "conan.lock", False, True, False, "the versions Conan takes ('pk dep lock')"),
    Part("recipe", "conanfile.py", False, True, False, "the project's own Conan recipe"),
    Part("clang-format", ".clang-format", False, False, True, "clang-format style ('pk format')"),
    Part("clang-tidy", ".clang-tidy", False, False, True, "clang-tidy checks ('pk analyze')"),
    Part("clangd", ".clangd", False, False, True, "clangd editor settings"),
    Part("pre-commit", ".pre-commit-config.yaml", False, False, True, "pre-commit hooks"),
    Part("verify-ci", ".github/workflows/verify.yml", False, False, True, "CI: verify every push"),
    Part("release-ci", ".github/workflows/release.yml", False, False, True, "CI: release on a v*.*.* tag"),
)
BY_KEY: Dict[str, Part] = {part.key: part for part in PARTS}

# Single files that can be in any folder, under their own names.
FILES = ("deps", "lock", "recipe")

# The parts with a folder per library or app, and what stands for its name.
ITEMS = ("headers", "sources", "apps", "tests")
NAME = "{name}"

# The files CMake collects (Constants.cmake has the same lists).
SOURCE_EXTS = ("c", "cc", "cpp", "cxx", "c++")
HEADER_EXTS = ("h", "hh", "hpp", "hxx", "h++", "ipp", "tpp", "txx", "inl")
MODULE_EXTS = ("cppm", "ixx", "mpp", "ccm", "cxxm", "c++m")  # C++ module interfaces
CODE_EXTS = (*SOURCE_EXTS, *HEADER_EXTS, *MODULE_EXTS)
_EXT = "|".join(re.escape(ext) for ext in SOURCE_EXTS)
_TEST_EXT = _EXT + "|" + "|".join(re.escape(ext) for ext in HEADER_EXTS[:5])
# In a folder that parts share, a file's name says whose it is (Layout.cmake
# has the same patterns).
TEST_FILE = re.compile(rf"(?:tests?(?:[_-].*)?|.*[._-]tests?|.*Tests?|(?:fuzz(?:er)?|bench(?:mark)?)[_-].*"
                       rf"|.*[._-](?:fuzz(?:er)?|bench(?:mark)?))\.(?:{_TEST_EXT})")
FUZZ_INPUT = re.compile(r"(?:^|/)corpus/(?:fuzz(?:er)?[_-][^/]*|[^/]*[._-]fuzz(?:er)?)/")
MAIN_FILE = re.compile(rf"(?:.*[_-])?main\.(?:{_EXT})")
PRIVATE = "private"  # headers next to their sources are public, except in this folder

# A tree may name folders of its own ('docs = documentation'): pk moves them
# with the tree and CMake's pk_tree_dir() returns them; nothing needs them.
OWN_ABOUT = "your own part ('pk_tree_dir(var <name>)' in CMake)"
_OWN_NAME = re.compile(r"[a-z][a-z0-9-]*")


def own_problem(key: str) -> Optional[str]:
    """Why key can't name a part of the user's own, or None."""
    import difflib

    if not _OWN_NAME.fullmatch(key) or key == "omit":
        return f"'{key}' is not a part name (letters, digits and -, starting with a letter)"
    close = difflib.get_close_matches(key, list(BY_KEY), n=1, cutoff=0.75)
    if close:
        return f"'{key}' is not a part; did you mean '{close[0]}'? (a part of your own needs a name of its own)"
    return None

# Always at the root: CMake and git only look for them there.
FIXED = ("CMakeLists.txt", "CMakePresets.json", "README.md", ".gitignore", ".gitattributes")

# Folders no part may live in: generated, or owned by git and GitHub.
RESERVED = ("build", "stage", "_install", ".git", ".github", ".pk/tree.conf", ".pk/tree.txt", ".pk/kit.conf",
            ".pk/kit.cmake", ".pk/sync-base.zip")

# Parts CMake globs for sources: nothing of the kit may land inside them.
CODE = ("headers", "sources", "apps", "tests", "tools")
INFRA = ("kit", "scripts", "helpers", "profiles", "toolchains", "cmake")

# The synced kit files, by part ('pk sync' maps them through the tree).
SCRIPT_NAMES = ("pk.py", "verify.py", "package.py", "release.py", "bootstrap.py")
PK_SETUP = ".github/actions/pk-setup"

_SEGMENT = re.compile(r"[A-Za-z0-9_.+-]+")
_CODE_SEGMENT = re.compile(r"[\w.+ -]*[\w+-]")  # your code's folders: any language's letters, and spaces
_CONF_LINE = re.compile(r"(?:export[ \t]+)?(?:PK_TREE_)?([A-Za-z][A-Za-z0-9_-]*)[ \t]*=[ \t]*(.*)", re.IGNORECASE)
_TAG = re.compile(r"<([A-Za-z][A-Za-z0-9_-]*)>")
_TAGS = re.compile(_TAG.pattern + r"([^<]*)")                    # with the words after it
_LABEL = re.compile(r"((?:[^\s<]+ )*[^\s<]*/)(?=\s|$)|(\S+)")   # a folder's name can have spaces
# ASCII ('|-- ', '`-- ', '+-- ', '\-- ') and the box drawing 'tree' prints.
_GLYPHS = "|`+\\- \u2502\u251c\u2514\u2500\u252c\u2570"


class TreeError(Exception):
    """A tree that cannot be used; the message says where and why."""


def _key(name: str) -> str:
    return name.strip().lower().replace("_", "-")


def _clean(path: str) -> str:
    """Quotes, '\\', a leading './' and trailing '/' go; a leading '/' stays, so absolute paths fail the check."""
    path = path.strip().strip("\"'").replace("\\", "/").rstrip("/")
    while path.startswith("./") and len(path) > 3:
        path = path[2:]
    return path[:-2] if NAME in path and path.endswith("/.") else path


def pattern_of(path: str) -> str:
    """Where the files of a library or app are, with {name} for its name:
    src is src/{name}, src/. is src itself, . the project's own folder ('')."""
    if path == "." or path.endswith("/."):
        return path[:-2]
    return path if NAME in path else f"{path}/{NAME}"


def _inside(path: str, folder: str) -> bool:
    """True when path is folder itself or below it (case-insensitive, like
    Windows and macOS file systems)."""
    path, folder = path.lower(), folder.lower()
    return path == folder or path.startswith(folder + "/")


def omit_key(word: str) -> Optional[str]:
    """A part named by its key ('clangd') or its classic path ('.clangd',
    'tools/')."""
    word = _clean(word)
    if _key(word) in BY_KEY:
        return _key(word)
    for part in PARTS:
        if word.lower() == part.default.lower():
            return part.key
    return None


def is_code(path: str) -> bool:
    return path.lower().endswith(tuple(f".{ext}" for ext in CODE_EXTS))


def _has_code(folder: str) -> bool:
    return any(is_code(name) for _directory, _dirs, files in os.walk(folder) for name in files)


def beside(keys: List[str], rest: str) -> str:
    """Whose a file is in a folder these parts share: tests and main.cpp by
    their names, headers by their ending, the rest are the library's sources."""
    *folders, name = rest.split("/")
    if "tests" in keys and (TEST_FILE.fullmatch(name) or FUZZ_INPUT.search(rest)):
        return "tests"
    if "apps" in keys and MAIN_FILE.fullmatch(name):
        return "apps"
    if "headers" in keys and name.lower().endswith(tuple(f".{ext}" for ext in HEADER_EXTS)) and \
            PRIVATE not in folders:
        return "headers"
    return next(key for key in ("sources", "headers", "apps", "tests") if key in keys)


class Place(NamedTuple):
    """Where a file is in the tree."""
    part: str
    name: str   # the library or app whose folder it is in ('' without a folder per library)
    rest: str   # its path in that folder
    own: bool   # False: next to the libraries' folders (src/CMakeLists.txt), rest is its path in the part's


class Tree:
    """Where every part is, relative to the project root, with '/'."""

    def __init__(self, paths: Optional[Dict[str, str]] = None, omit: Iterable[str] = (), origin: str = "classic"):
        self.paths = {part.key: part.default for part in PARTS}
        self.paths.update(paths or {})
        for key in FILES:  # deps = conan is conan/deps.json
            name, path = BY_KEY[key].default, self.paths[key]
            if path.rsplit("/", 1)[-1].lower() != name:
                self.paths[key] = "/".join([path, name] if path not in ("", ".") else [name])
        self.omit: Set[str] = set(omit)
        self.origin = origin

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Tree) and self.omit == other.omit and self._where() == other._where()

    def _where(self) -> Dict[str, str]:
        return {key: self.pattern(key) for key in self.paths if self.has(key)}  # one that's left out is nowhere

    def __repr__(self) -> str:
        return f"Tree({self.origin})"

    def has(self, key: str) -> bool:
        return key not in self.omit

    def own(self) -> List[str]:
        """The parts of the user's own, in the order they were given."""
        return [key for key in self.paths if key not in BY_KEY]

    def part(self, key: str) -> Part:
        return BY_KEY.get(key) or Part(key, self.paths[key], True, True, True, OWN_ABOUT)

    def parts(self) -> List[Part]:
        return list(PARTS) + [self.part(key) for key in self.own()]

    def pattern(self, key: str) -> str:
        """A part's path, with {name} where a library's or app's name goes."""
        return pattern_of(self.paths[key]) if key in ITEMS else self.paths[key]

    def flat(self, key: str) -> bool:
        """The one library or app is right in the part's folder."""
        return key in ITEMS and NAME not in self.pattern(key)

    def rel(self, key: str, *parts: str) -> str:
        """The folder a part is in (or a path inside it), relative, with '/':
        '' is the project's own."""
        top = itertools.takewhile(lambda segment: NAME not in segment, self.pattern(key).split("/"))
        return "/".join(segment for segment in [*top, *(p.strip("/") for p in parts)] if segment)

    def path(self, root: str, key: str, *parts: str) -> str:
        """A part's folder (or a path inside it) as a native absolute path."""
        return os.path.join(root, *filter(None, self.rel(key, *parts).split("/")))

    def folder(self, key: str, name: str) -> str:
        """The folder of a library or app, relative, with '/'."""
        return self.pattern(key).replace(NAME, name)

    def base(self, key: str, name: str) -> str:
        """The folder a library's headers are included from: src/{name} gives
        <name/x.hpp>, any other folder <x.hpp>."""
        pattern = self.pattern(key)
        if pattern.split("/")[-1] == NAME:
            pattern = pattern[:-len(NAME)].rstrip("/")
        return pattern.replace(NAME, name)

    def shown(self, key: str) -> str:
        """The part's folder for a message: src/NAME/."""
        return (self.pattern(key).replace(NAME, "NAME") or ".") + "/"

    def names(self, root: str, key: str) -> List[str]:
        """The libraries or apps that have a folder on disk; none when they
        have no folder of their own."""
        found: Set[str] = set()
        elsewhere = {self.pattern(part.key).split("/")[0].lower() for part in self.parts() if self.has(part.key)}
        elsewhere |= {reserved.split("/")[0] for reserved in RESERVED}

        def look(folder: str, segments: List[str], name: str) -> None:
            if not segments:
                found.add(name)
                return
            if name or NAME not in segments[0]:
                inside = os.path.join(folder, segments[0].replace(NAME, name))
                if os.path.isdir(inside):
                    look(inside, segments[1:], name)
                return
            rule = re.compile(re.escape(segments[0]).replace(re.escape(NAME), "(.+)", 1)
                              .replace(re.escape(NAME), r"\1"))
            for entry in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
                match = rule.fullmatch(entry)
                inside = os.path.join(folder, entry)
                if not match or entry.startswith(".") or not os.path.isdir(inside):
                    continue
                if folder != root or (entry.lower() not in elsewhere and _has_code(inside)):
                    look(inside, segments[1:], match.group(1))

        if NAME in self.pattern(key):
            look(root, self.pattern(key).split("/"), "")
        return sorted(name for name in found if key in self._owners(self.folder(key, name) + "/x")[0])

    def _rules(self) -> List[Tuple[int, "re.Pattern[str]", str, bool]]:
        """(depth, folder, part, a library's own) of every folder of the tree.
        Of two that are as deep the one without {name} is meant: src/app is
        the apps' beside the libraries' src/{name}."""
        rules = []
        for part in self.parts():
            if not part.folder or not self.has(part.key):
                continue
            pattern = self.pattern(part.key)
            if part.key in ITEMS and pattern:
                rule = "/".join(re.escape(segment) for segment in pattern.split("/"))
                rule = rule.replace(re.escape(NAME), "(?P<name>[^/]+)", 1).replace(re.escape(NAME), "(?P=name)")
                rules.append((3 * pattern.count("/") + (4 if NAME in pattern else 5), re.compile(rule + "/"), part.key,
                              True))
            if self.rel(part.key):
                rules.append((3 * self.rel(part.key).count("/") + 3, re.compile(re.escape(self.rel(part.key)) + "/"),
                              part.key, False))
        return rules

    def _owners(self, path: str) -> Tuple[Dict[str, "re.Match[str]"], bool]:
        """The parts of the deepest folder that has the path, and whether that
        is a library's (or an app's) own."""
        found = [(depth, rule.match(path), key, own) for depth, rule, key, own in self._rules()]
        best = max((depth for depth, match, _key, _own in found if match), default=0)
        return ({key: match for depth, match, key, _own in found if match and depth == best},
                any(own for depth, match, _key, own in found if match and depth == best))

    def place(self, path: str) -> Optional[Place]:
        """The part a project's file belongs to: the deepest folder that has
        it, and in one that parts share, by its name."""
        inside, own = self._owners(path)
        if not inside:  # code right in the project's own folder
            keys = [key for key in ITEMS if self.has(key) and not self.pattern(key)]
            return Place(beside(keys, path), "", path, True) if keys and "/" not in path and is_code(path) else None
        match = next(iter(inside.values()))
        rest = path[match.end():]
        if own and rest == "CMakeLists.txt" and NAME not in self.pattern(next(iter(inside))):
            own = False  # the one library's folder is the part's too
        key = beside(list(inside), rest) if own else \
            next(key for key in ("sources", "apps", "tests", *inside) if key in inside)
        return Place(key, match.groupdict().get("name") or "", rest, own)

    def is_classic(self) -> bool:
        return self == Tree()

    def moved(self) -> Dict[str, str]:
        return {key: path for key, path in self.paths.items()
                if key in BY_KEY and self.pattern(key) != Tree().pattern(key)}

    # -- checks ---------------------------------------------------------------

    def problems(self) -> List[str]:
        found = []
        for key in self.omit:
            if key not in BY_KEY:
                found.append(f"omit: '{key}' is not a part")
            elif not BY_KEY[key].optional:
                found.append(f"omit: '{key}' cannot be left out, every project needs it")
        if self.has("sources") and not self.has("headers"):
            found.append("omit: 'headers' can only be left out together with 'sources' (a project without a library); "
                         "headers=src/{name} puts them next to the sources")
        for key in self.own():
            problem = own_problem(key)
            if problem:
                found.append(problem)
        for part in self.parts():
            problem = self.path_problem(part)
            if problem:
                found.append(f"{part.key}: {problem}")
        if found:
            return sorted(set(found))

        here = [part.key for part in self.parts() if part.movable and self.has(part.key)]
        for first, second in itertools.combinations(here, 2):
            if self.rel(first).lower() == self.rel(second).lower() != "" and not {first, second} <= set(ITEMS):
                found.append(f"{first} and {second}: both are '{self.rel(first)}'")
        for key in here:
            if key != "kit" and self.pattern(key) and _inside(self.pattern(key), self.paths["kit"]):
                found.append(f"{key}: '{self.paths[key]}' is inside the kit, which 'pk sync' replaces")
        for key in INFRA:
            for code in CODE:
                if self.has(code) and self.rel(code) and _inside(self.paths[key], self.rel(code)):
                    found.append(f"{key}: '{self.paths[key]}' is inside {code} ('{self.paths[code]}'), "
                                 "where CMake looks for sources")
        return sorted(set(found))

    def path_problem(self, part: Part) -> str:
        """What is wrong with a part's path by itself, or ''."""
        path = self.paths[part.key]
        if not part.movable:
            return "" if path == part.default else (f"stays at '{part.default}' (tools only look there); "
                                                    "it can only be left out")
        item = part.key in ITEMS
        if NAME in path and not item:
            return f"'{path}': {NAME} is for {', '.join(ITEMS[:-1])} and {ITEMS[-1]}, which have a folder per library"
        pattern = self.pattern(part.key)
        if item and not pattern:  # right in the project's own folder
            return ""
        words = _CODE_SEGMENT if part.key in CODE else _SEGMENT
        segments = pattern.replace(NAME, "name").split("/")
        if not pattern or any(not words.fullmatch(s) or s in (".", "..") for s in segments):
            return f"'{path}' is not a relative path of plain names (letters, digits and _ . + -)"
        if any(_inside(pattern, reserved) for reserved in RESERVED):
            return f"'{path}' is inside a folder pk keeps for itself or for git"
        if pattern.lower() in (name.lower() for name in FIXED):
            return f"'{path}' is a file that stays at the root"
        return ""

    def check(self) -> "Tree":
        found = self.problems()
        if found:
            raise TreeError(f"{self.origin}:\n  " + "\n  ".join(found))
        return self

    def missing(self, root: str, required_only: bool = False) -> List[str]:
        """Parts this tree places that are not on disk. An optional single file
        (.clangd, a workflow) that is gone harms nothing and is not counted,
        and neither is the kit of a project on a shared kit ('pk kit') or the
        folder of the package's templates."""
        found = []
        shared = bool(shared_kit(root))
        for part in PARTS:
            optional = part.optional and part.key not in ("headers", "sources")  # a library needs its folders
            if not self.has(part.key) or (optional and (not part.folder or required_only)):
                continue
            if part.key in FILES and (required_only or self.paths[part.key] == part.default):
                continue  # a project that isn't on Conan can be without them
            if part.key == "kit" and shared or part.key == "cmake":
                continue  # an application has no package, and no template for one
            path = self.path(root, part.key)
            if part.folder and not os.path.isdir(path):
                found.append(f"{part.key}: no folder '{self.rel(part.key)}/'")
            elif not part.folder and not os.path.isfile(path):
                found.append(f"{part.key}: no file '{self.rel(part.key)}'")
        return found

    # -- writing --------------------------------------------------------------

    def to_conf(self) -> str:
        width = max(len(part.key) for part in self.parts())
        lines = [
            "# The tree of this project: where each part lives, relative to the root.",
            "# Written by pk; change it with 'pk tree move PART PATH' or 'pk tree apply",
            "# FILE' (which also move the files), never by hand. 'pk tree' shows it,",
            "# 'pk tree reset' restores it. Your code: src is src/NAME/ (a folder per",
            "# library or app), {name} is that name anywhere in a path, src/. is src/.",
            "",
        ]
        for part in PARTS:
            if part.movable and self.has(part.key):
                lines.append(f"{part.key:<{width}} = {self.paths[part.key]}")
        omitted = [part.key for part in PARTS if part.key in self.omit]
        lines.append(f"{'omit':<{width}} = {' '.join(omitted)}".rstrip())
        if self.own():
            lines += ["", "# parts of this project's own"]
            lines += [f"{key:<{width}} = {self.paths[key]}" for key in self.own()]
        return "\n".join(lines) + "\n"

    def draw(self, name: str = "project") -> str:
        """The tree as an editable picture (ASCII only)."""
        nodes: Dict[str, Dict] = {}

        def add(path: str, tag: str = "", folder: bool = True) -> None:
            node = nodes
            segments = path.split("/")
            for index, segment in enumerate(segments):
                last = index == len(segments) - 1
                label = segment + ("/" if (folder or not last) else "")
                entry = node.setdefault(label, {"tags": [], "children": {}})
                if last and tag:
                    entry["tags"].append(tag)
                node = entry["children"]

        for part in self.parts():
            if not self.has(part.key):
                continue
            mark = f"<{part.key}>" + (" flat" if self.flat(part.key) else "") + \
                (" yours" if part.key not in BY_KEY else " optional" if part.optional else "")
            path = self.paths[part.key]
            add((self.pattern(part.key) or ".") if self.flat(part.key) else path, mark, part.folder)
        for fixed in FIXED:
            add(fixed, "", False)

        def order(label: str) -> Tuple[int, str]:
            return (0 if label.endswith("/") else 1, label.lower())

        lines: List[str] = []

        def walk(node: Dict, prefix: str) -> None:
            labels = sorted(node, key=order)
            for index, label in enumerate(labels):
                last = index == len(labels) - 1
                text = prefix + ("`-- " if last else "|-- ") + label
                tags = " ".join(node[label]["tags"])
                if tags:
                    text = f"{text:<40} {tags}"
                lines.append(text)
                walk(node[label]["children"], prefix + ("    " if last else "|   "))

        walk(nodes, "")
        omitted = [part for part in PARTS if part.key in self.omit]
        header = [
            "# pk tree: a drawing of this project. Edit it, then: pk tree apply " + DRAWING_FILE,
            "#",
            "#   move a part     put its line under another folder, or rename its folder",
            "#   leave one out   delete its line (only lines marked optional)",
            "#   a part is a line ending in <name>; every other line is only a picture",
            "#   your own part   a folder line ending in <name> of your choosing",
            "#   your code       a library or app has a folder of its own below <headers>,",
            "#                   <sources>, <apps> and <tests> (src/NAME/). A folder called",
            "#                   {name} says it is somewhere else (libs/{name}/src/), and",
            "#                   the word flat after the <part> that it has none (src/)",
            "#",
            "# A broken drawing changes nothing: 'pk tree apply' checks it first, and",
            "# 'pk tree reset' redraws the tree that works now.",
            "",
            f"{name}/",
        ]
        footer = []
        if omitted:
            footer = ["", "# left out (a new project can have them: pk new NAME --tree=...):"]
            width = max(len(part.default) for part in omitted)
            tags = max(len(part.key) for part in omitted) + 2
            footer += [f"#   {part.default:<{width}}  {'<' + part.key + '>':<{tags}}  {part.about}"
                       for part in omitted]
        return "\n".join(header + lines + footer) + "\n"


# -- reading ------------------------------------------------------------------

def is_drawing(text: str) -> bool:
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if _TAG.search(line) or stripped[0] in _GLYPHS.replace(" ", "").replace("-", ""):
            return True
    return False


def parse_conf(text: str, origin: str = "tree.conf") -> Tree:
    paths: Dict[str, str] = {}
    omit: Set[str] = set()
    problems = []
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.split(" #", 1)[0].split("\t#", 1)[0].strip()
        if not line or line.startswith("#"):
            continue
        match = _CONF_LINE.fullmatch(line)
        if not match:
            problems.append(f"line {number}: expected 'part = path', got: {line}")
            continue
        key, value = _key(match.group(1)), match.group(2).strip().strip("\"'")
        if key == "omit":
            for word in value.replace(",", " ").split():
                part = omit_key(word)
                if part is None:
                    problems.append(f"line {number}: omit: '{word}' is not a part "
                                    f"({', '.join(p.key for p in PARTS if p.optional)} can be left out)")
                else:
                    omit.add(part)
        elif key in BY_KEY or not own_problem(key):
            if key in paths:
                problems.append(f"line {number}: '{key}' is set twice")
            paths[key] = _clean(value)
        else:
            problems.append(f"line {number}: {own_problem(key)}")
    if problems:
        raise TreeError(f"{origin}:\n  " + "\n  ".join(problems))
    return Tree(paths, omit, origin).check()


def parse_drawing(text: str, origin: str = "drawing") -> Tree:
    paths: Dict[str, str] = {}
    lines_of: Dict[str, int] = {}
    problems = []
    # (column of the name, path) of every open folder; the project itself is
    # the sentinel at column -1, which nothing pops.
    stack: List[Tuple[int, str]] = [(-1, "")]
    first = True
    for number, raw in enumerate(text.expandtabs(4).splitlines(), 1):
        line = raw.split(" #", 1)[0].rstrip()
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        column = 0
        while column < len(line) and line[column] in _GLYPHS:
            column += 1
        body = line[column:]
        if not body.strip():
            continue  # a spacer line, glyphs only
        name = next(filter(None, _LABEL.match(body).groups()))  # type: ignore[union-attr]
        if first:
            first = False
            if column == 0 and name.endswith("/") and not _TAG.search(body):
                continue  # the project folder itself
        clean = name.strip("/")
        if not clean:
            problems.append(f"line {number}: a tree line with no name")
            continue
        while stack[-1][0] >= column:
            stack.pop()
        parent = stack[-1][1]
        path = parent or "." if clean == "." else f"{parent}/{clean}" if parent else clean
        if name.endswith("/"):
            stack.append((column, path))
        for tag, words in _TAGS.findall(body):
            key = _key(tag)
            if "flat" in words.split() and path != "." and NAME not in path:
                path += "/."
            if key not in BY_KEY and own_problem(key):
                problems.append(f"line {number}: <{tag}> {own_problem(key).split(' ', 1)[1]}")
            elif key not in BY_KEY and not name.endswith("/"):
                problems.append(f"line {number}: <{key}> of your own must be a folder (end the line's name with /)")
            elif key in paths:
                problems.append(f"line {number}: <{key}> is already on line {lines_of[key]}")
            else:
                paths[key] = path
                lines_of[key] = number
            path = path[:-2] if path.endswith("/.") else path
    omit = set()
    for part in PARTS:
        if part.key not in paths and part.key not in FILES:  # those are where they always were
            if part.optional:
                omit.add(part.key)
            else:
                problems.append(f"<{part.key}> is missing: every project needs {part.about.split(',')[0]}")
    if problems:
        raise TreeError(f"{origin}:\n  " + "\n  ".join(problems))
    return Tree(paths, omit, origin).check()


def parse(text: str, origin: str) -> Tree:
    return parse_drawing(text, origin) if is_drawing(text) else parse_conf(text, origin)


def read_text(path: str) -> str:
    """A tree file's text, whichever program saved it: 'pk tree minimal >
    my.tree' in PowerShell 5.1 saves UTF-16."""
    with open(path, "rb") as file:
        data = file.read()
    return data.decode("utf-16" if data[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig", "replace")


def load(root: str) -> Tree:
    """The tree of the project at root: classic when it has no tree.conf."""
    path = os.path.join(root, *TREE_FILE.split("/"))
    try:
        text = read_text(path)
    except FileNotFoundError:
        return Tree()
    except OSError as error:
        raise TreeError(f"{TREE_FILE}: {error}")
    return parse_conf(text, TREE_FILE)


def _user_dir(name: str) -> str:
    return os.path.join(os.environ.get("PK_HOME") or os.path.join(os.path.expanduser("~"), ".pk"), name)


def user_trees_dir() -> str:
    return _user_dir("trees")


def user_layouts_dir() -> str:
    return _user_dir("layouts")


def _named(folders: Iterable[str]) -> List[str]:
    names = set()
    for folder in folders:
        if os.path.isdir(folder):
            names.update(os.path.splitext(n)[0] for n in os.listdir(folder) if n.endswith((".conf", ".tree", ".txt")))
    return sorted(names)


def preset_names() -> List[str]:
    return _named((PRESETS_DIR, user_trees_dir()))


def layout_names() -> List[str]:
    return _named((LAYOUTS_DIR, user_layouts_dir()))


def _read(spec: str, folders: Tuple[str, str], what: str, names: List[str]) -> Tree:
    candidates = [spec]
    if not os.path.splitext(spec)[1] and os.sep not in spec and "/" not in spec:
        for folder in folders:
            candidates += [os.path.join(folder, spec + ext) for ext in (".conf", ".tree", ".txt")]
    for candidate in candidates:
        if os.path.isfile(candidate):
            return parse(read_text(candidate), candidate if candidate == spec else spec)
    raise TreeError(f"no {what} '{spec}': not a file, and not one of: {', '.join(names) or 'none'}")


def resolve(spec: str) -> Tree:
    """A tree from a file path, a tree of ~/.pk/trees or a built-in one
    (classic, minimal)."""
    return _read(spec, (user_trees_dir(), PRESETS_DIR), "tree", preset_names())


def resolve_layout(spec: str) -> Dict[str, str]:
    """Where a layout (a name, or a file) puts headers, sources, apps and tests."""
    layout = _read(spec, (user_layouts_dir(), LAYOUTS_DIR), "layout", layout_names())
    more = [key for key in [*layout.moved(), *layout.own(), *sorted(layout.omit)] if key not in ITEMS]
    if more:
        raise TreeError(f"{spec}: a layout only places {', '.join(ITEMS[:-1])} and {ITEMS[-1]}, not {more[0]} "
                        "(a whole tree goes with --tree)")
    return {key: layout.paths[key] for key in ITEMS}


def arranged(tree: Tree, layout: str = "", places: Iterable[str] = (), omit: Iterable[str] = (),
             origin: str = "") -> Tree:
    """The tree with a layout's folders for the code, then with each
    PART=PATH of `places`, and without the parts of `omit`; checked."""
    paths = dict(tree.paths)
    changes = [layout] if layout else []
    if layout:
        paths.update(resolve_layout(layout))
    for place in places:
        key, sep, path = place.partition("=")
        key = _key(key)
        if not sep or not path.strip():
            raise TreeError(f"'{place}' is not PART=PATH (sources=src/{{name}}, tests=test/.)")
        if key not in BY_KEY and own_problem(key):
            raise TreeError(own_problem(key) or "")
        paths[key] = _clean(path)
        changes.append(f"{key}={paths[key]}")
    gone = set()
    for word in omit:
        part = omit_key(word)
        if part is None:
            raise TreeError(f"'{word}' is not a part ({', '.join(p.key for p in PARTS if p.optional)} can be left out)")
        gone.add(part)
    name = origin or (f"{tree.origin}, {', '.join(changes)}" if changes and tree.origin != "classic"
                      else ", ".join(changes) or tree.origin)
    return Tree(paths, tree.omit | gone, name).check()


# -- what the rest of the kit asks ---------------------------------------------

KIT_CONF = ".pk/kit.conf"


def shared_kit(root: str) -> str:
    """The shared kit .pk/kit.conf names ('pk kit'), or '' when the project's
    kit is in its tree. pklib/kits.py has the rest; this module stays
    stand-alone."""
    value = ""
    try:
        text = read_text(os.path.join(root, *KIT_CONF.split("/")))
    except OSError:
        return value
    for line in text.splitlines():
        match = re.match(r"\s*kit\s*=\s*([^\s#]+)", line, re.IGNORECASE)
        if match:
            value = match.group(1).strip("\"'")
    return value


def sync_map(tree: Tree) -> List[Tuple[str, str]]:
    """(QCDX path, path here) of every synced kit path this project has. QCDX
    itself always has the classic tree."""
    pairs = [("cmake/projectkit", tree.rel("kit"))]
    pairs += [(f"scripts/{name}", tree.rel("scripts", name)) for name in SCRIPT_NAMES]
    if tree.has("verify-ci") or tree.has("release-ci"):
        pairs.append((PK_SETUP, PK_SETUP))
    return pairs


def find_root(start: str) -> Optional[str]:
    """The project above start: the folder with CMakeLists.txt and
    CMakePresets.json (only the root has a CMakePresets.json)."""
    directory = os.path.abspath(start)
    while True:
        if os.path.isfile(os.path.join(directory, "CMakePresets.json")) and \
           os.path.isfile(os.path.join(directory, "CMakeLists.txt")):
            return directory
        parent = os.path.dirname(directory)
        if parent == directory:
            return None
        directory = parent


def load_or_exit(root: str) -> Tree:
    """load(), or a clear message and exit code 2 for a broken tree.conf."""
    try:
        return load(root)
    except TreeError as error:
        import sys

        sys.stderr.write(f"error[PK201]: the project tree ({TREE_FILE}) is broken\n   why  {error}\n"
                         "   fix  pk tree reset    (goes back to the last tree that worked)\n"
                         "    or  pk tree check    (what exactly is wrong)\n  docs  pk explain PK201\n")
        raise SystemExit(2)


def profile(root: str, name: str) -> str:
    """A profile's absolute path: <profiles>/<name>."""
    return load_or_exit(root).path(root, "profiles", name)


def helper(root: str, relative: str) -> str:
    """A settings file inside the helpers part, relative to the root."""
    return load_or_exit(root).rel("helpers", relative)
