"""What a project can be called, and what it is called where.

The name itself is on folders, files, #include paths, CMake's targets and
packages and the programs: letters, digits and _ - . + go. C++ and CMake's
variables get an identifier made of it (my-lib: my_lib, MY_LIB_EXPORT), the
C++ namespace is that too unless 'pk new --namespace' says otherwise, and
Conan's package is the name in lower case. CMake makes the same identifier and
namespace in ProjectSetup.cmake (pk_identifier(), pk_namespace()).
"""

from __future__ import annotations

import os
import re
import unicodedata
from typing import Dict, FrozenSet, Iterator, List, Tuple

NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.+-]{1,100}")
RESERVED_CMAKE_CTEST = {
    "all", "clean", "edit_cache", "help", "install", "list_install_components", "package",
    "package_source", "rebuild_cache", "test",
}
# if(off) is false in CMake, whatever a variable of the same name holds
CMAKE_FALSE = {"off", "no", "false", "ignore", "notfound"}
# target_link_libraries() reads these as something else than a target
LINK_KEYWORDS = {"debug", "optimized", "general"}
# .gitignore leaves these folders out wherever they are, src/<name>/ too
IGNORED_FOLDERS = {"build", "stage", "release"}
# Targets the kit makes next to the project's own: <name>::options ...
KIT_TARGETS = {"options", "warnings", "codegen", "fuzzing", "static", "shared"}
# libNAME.so of the C library itself: musl's loader (Alpine) never opens another one of that name. And C++'s own
C_LIBRARIES = {"dl", "pthread", "rt", "util", "xnet", "c++", "stdc++"}
RESERVED_WINDOWS = {"con", "prn", "aux", "nul"} | {f"com{n}" for n in range(10)} | {f"lpt{n}" for n in range(10)}
KIT_CODE = (".cmake", ".in", ".sh", ".py", ".conf")
# Modules that list the names of other programs and systems, which no project's files use.
KIT_DATA = ("names.py", "shells.py", "systems.py")
COMMENT = re.compile(rb"\s*(?://|#(?!\s*(?:include|define|undef|if|el|endif|pragma|error)))")


# Signs CMake or Ninja read as something else, in the path of a project.
PATH_SIGNS = {";": "';' (it separates CMake's lists)", '"': "'\"' (CMake's quoting)",
              "<": "'<' (CMake's generator expressions)", ">": "'>' (CMake's generator expressions)",
              "|": "'|' (Ninja's build files)", "\n": "a line break", "\r": "a line break"}
if os.sep != "\\":
    PATH_SIGNS["\\"] = "'\\' (CMake's quoting)"


def path_problem(path: str) -> str:
    """Why CMake can't build a project in this folder, or ''."""
    found = [what for sign, what in PATH_SIGNS.items() if sign in path]
    if found:
        return f"CMake can't build in a folder with {found[0]} in its path: {path}"
    if network_folder(path):
        return f"Windows' cmd, which every build starts, can't work in a network folder without a drive letter: {path}"
    return ""


def network_folder(path: str, windows: bool = os.name == "nt") -> str:
    """The \\\\server\\share a Windows path starts with, or ''."""
    found = re.match(r"[\\/]{2}(?![?.][\\/])[^\\/]+[\\/][^\\/]+", path) if windows else None
    return found.group(0) if found else ""


def path_fixes(path: str, windows: bool = os.name == "nt") -> List[str]:
    """What to do about a path_problem()."""
    share = network_folder(path, windows).replace("/", "\\")
    if not share:
        return ["rename that folder, or move the project to another one"]
    if re.match(r"\\\\wsl(?:\$|\.localhost)\\", share, re.IGNORECASE):
        return ["run pk inside WSL: this folder is on its disk    (wsl, then cd to the project)"]
    return [f"net use P: {share}    (gives the share a drive letter; then cd P:{path[len(share):]})"]


_words: Tuple[FrozenSet[str], ...] = ()


def taken(word: str, inner: bool = False) -> bool:
    """Whether C++, its C library or a system's headers have this word already
    (names.txt), so that no namespace can be called that. In another namespace
    (`inner`) only keywords and macros are in the way."""
    global _words
    if not _words:
        kit = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        with open(os.path.join(kit, "names.txt"), encoding="utf-8") as file:
            language, _, library = file.read().partition("\n# The C library")
        _words = tuple(frozenset(each for line in part.splitlines() if not line.startswith("#")
                                 for each in line.split()) for part in (language, library))
    language, library = _words
    return word in language or not inner and (
        word in library or word.startswith("pthread_") or word.endswith("_t") or f"{word}*" in library
        or re.fullmatch(r"std[0-9]+", word) is not None
        or re.sub(r"(?:f|l|b?f(?:16|32|64|128)x?)$", "", word) + "*" in library)


def identifier(name: str) -> str:
    """The name as C++ and CMake's variables can have it: my-lib is my_lib,
    notepad++ is notepadpp, and 3d is n3d."""
    word = re.sub(r"[^A-Za-z0-9_]", "_", name.replace("++", "pp"))
    return f"n{word}" if word[:1].isdigit() else word


def namespace(name: str) -> str:
    """The C++ namespace of a name: time is time_, C has a time() already."""
    word = identifier(name)
    return f"{word}_" if taken(word) else word


def namespace_problem(words: str) -> str:
    """Why C++ can't have this namespace (a::b is one in another), or ''."""
    for place, word in enumerate(words.split("::")):
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", word):
            return f"'{words}' is no C++ namespace: letters, digits and _, no digit first, and :: between two"
        if "__" in word or word.startswith("_"):
            return f"'{word}' is C++'s own: names with '__', or a '_' first, are kept for the compiler"
        if taken(word, inner=place > 0):
            return f"C++, its C library or a system's headers have a '{word}' already"
    return ""


_PROJECT = re.compile(r"^[ \t]*project[ \t]*\(\s*(?:\"([^\"\n$]+)\"|([A-Za-z0-9_.+-]+))", re.MULTILINE | re.IGNORECASE)


def project_name(text: str) -> str:
    """The name in a CMakeLists.txt's project() call, or ''."""
    found = _PROJECT.search(text)
    return found.group(1) or found.group(2) if found else ""


def suggestion(name: str) -> str:
    """The name with nothing in it that can't be, or ''."""
    plain = unicodedata.normalize("NFKD", name.replace("\u00df", "ss")).encode("ascii", "ignore").decode()
    plain = re.sub(r"([-_.])[-_.]+", r"\1", re.sub(r"[^A-Za-z0-9_.+-]+", "-", plain)).strip("-_.+")
    return plain if plain != name and not problem(plain) else ""


def problem(name: str) -> str:
    """Why a project can't be called that, or ''."""
    lower = name.lower()
    if not NAME.fullmatch(name) or "__" in identifier(name) or name[-1] in "-.":
        why = "has two signs in a row" if NAME.fullmatch(name) and "__" in identifier(name) else \
            f"ends with a '{name[-1]}'" if NAME.fullmatch(name) else "can't be a project's name"
        better = suggestion(name)
        return f"'{name}' {why}: a name is 2-101 letters (A-Z), digits and _ - . +, a letter or a digit first" + \
            (f", like {better}" if better else "")
    if name in RESERVED_CMAKE_CTEST:
        return f"'{name}' is a reserved CMake/CTest target name"
    if lower in CMAKE_FALSE or lower.endswith("-notfound"):
        return f"'{name}' means false in CMake"
    if lower.split(".")[0] in RESERVED_WINDOWS:
        return f"'{name}' is a reserved Windows device name"
    if name in LINK_KEYWORDS:
        return f"'{name}' is a keyword of CMake's target_link_libraries()"
    if lower in IGNORED_FOLDERS:
        return f"'{name}' is a folder git ignores (.gitignore), so src/{name}/ would never be committed"
    if name in KIT_TARGETS:
        return f"'{name}' is a target the kit makes itself (NAME::{name})"
    if lower in C_LIBRARIES:
        return f"'{name}' is a library of the compiler's own (-l{name}), so programs would not find yours"
    return ""


CODE_EXTS = tuple(f".{ext}" for ext in (
    "c", "cc", "cpp", "cxx", "c++", "h", "hh", "hpp", "hxx", "h++", "ipp", "tpp", "txx", "inl", "ixx", "cppm", "mpp",
    "ccm", "cxxm", "c++m", "m", "mm", "cu"))
# C and C++ that is no code: comments, strings, and what #include names; and a module's name, which has no ::
_C_PARTS = re.compile(r"""
    (?P<module> ^[ \t]*(?:export[ \t]+)?(?:module|import)[ \t]+[A-Za-z_][\w.]*[ \t]*(?::[ \t]*[\w.]+[ \t]*)?; )
  | (?P<comment> //(?:\\\r?\n|[^\n])* | /\*.*?(?:\*/|\Z) )
  | (?P<text> \#[ \t]*(?:include|import)[ \t]*(?:<[^>\n]*>|"[^"\n]*") | __has_include[ \t]*\([^)\n]*\)
    | (?:u8|[uUL])?R"(?P<end>[^()\\\s]{0,16})\(.*?(?:\)(?P=end)"|\Z)
    | "(?:\\.|[^"\\\n])*" | (?<![A-Za-z0-9_])'(?:\\.|[^'\\\n])+' )""", re.DOTALL | re.VERBOSE | re.MULTILINE)
_PYTHON_PARTS = re.compile(r"""
    (?P<text> \#[^\n]* | (?P<end>\"\"\"|\'\'\').*?(?:(?P=end)|\Z) | "(?:\\.|[^"\\\n])*" | '(?:\\.|[^'\\\n])*' )""",
                           re.DOTALL | re.VERBOSE)
_FENCE = re.compile(r"^[ \t]*```[ \t]*(?:c|cc|cpp|c\+\+|cxx|h|hpp)[ \t]*\r?\n(?P<code>.*?)^[ \t]*```",
                    re.DOTALL | re.MULTILINE | re.IGNORECASE)
# What CMake calls after the name as it is, not after a prefix in capitals
_CMAKES = re.compile(r"_(?:FOUND|NOT_FOUND_MESSAGE|DIR|ROOT|FIND_[A-Z_]+|CONFIG|CONSIDERED_[A-Z]+|SOURCE_DIR|"
                     r"BINARY_DIR|IS_TOP_LEVEL|DESCRIPTION|HOMEPAGE_URL|VERSION(?:_(?:MAJOR|MINOR|PATCH|TWEAK))?)(?![A-Za-z0-9_])")


class Names:
    """Everything a project called `name` is called."""

    def __init__(self, name: str, spaces: str = "") -> None:
        self.name = name
        self.word = identifier(name)
        self.namespace = spaces or namespace(name)
        self.upper = self.word.upper()
        self.title = self.word[:1].upper() + self.word[1:]
        self.package = name.lower()


class Renamer:
    """Gives the files of a project another name, each place its own form of it."""

    def __init__(self, old: Names, new: Names) -> None:
        self.old, self.new = old, new
        forms: Dict[str, str] = {}
        for form in (old.name, old.word, old.package, old.upper, old.title):  # the one it is read as at a tie
            forms.setdefault(form, r"(?![A-Za-z0-9])" if form == old.upper not in (old.name, old.title) else
                             r"(?![a-z0-9])")
        if old.namespace != old.word:
            forms[old.namespace] = r"(?![A-Za-z0-9_])"
        spelled = "|".join(re.escape(form) + forms[form] for form in sorted(forms, key=len, reverse=True))
        self.pattern = re.compile(rf"(?<![A-Za-z0-9_])(?P<under>_*)(?P<form>{spelled})")

    def _form(self, found: "re.Match[str]", code: str) -> str:
        """What the form found becomes, in `code` ('c', 'python' or '')."""
        old, new, text, after = self.old, self.new, found.group("form"), found.string[found.end():found.end() + 40]
        before = found.string[max(0, found.start() - 40):found.start()]
        under, longer = found.group("under"), re.match(r"_[A-Za-z0-9]", after) is not None
        if text == old.upper and re.match(r"_[A-Z0-9]", after) and not _CMAKES.match(after):
            return new.upper
        names_a_space = re.search(r"\b(?:namespace|NAMESPACE)[ \t]+(?:\w+::)*$", before) is not None
        if text == old.namespace and not under and not longer and (code == "c" or names_a_space):
            outer = new.namespace[:-len(old.namespace)] if new.namespace.endswith(f"::{old.namespace}") else ""
            return text if outer and before.endswith(outer) else new.namespace
        if code == "c":
            if text == old.word:
                whole = text + re.match(r"\w*", after).group()  # type: ignore[union-attr]
                # time() and time_t are C's, whatever the project is called
                return text if old.namespace != old.word and not under and taken(whole) else new.word
            order = ("upper", "title", "name", "package")
        elif code == "module":
            order = ("word", "upper", "title", "name", "package")
        elif code == "python":
            order = ("title", "word", "upper", "name", "package") if after[:1].isupper() else \
                ("word", "upper", "title", "name", "package")
        elif under:
            order = ("word", "upper", "title", "name", "package")
        elif re.match(r"/(?:[0-9]|\[|\{)", after) or code == "recipe":  # a Conan reference, or the recipe's name
            order = ("package", "name", "word", "upper", "title")
        else:
            order = ("name", "package", "word", "upper", "title")
        if text == f"{old.word}_":  # read as the namespace, but this is the name and a _ after it
            return f"{getattr(new, order[0])}_"
        return next((getattr(new, each) for each in order if text == getattr(old, each)), text)

    def _some(self, text: str, code: str = "") -> str:
        return self.pattern.sub(lambda found: found.group("under") + self._form(found, code), text)

    def _parts(self, text: str, parts: "re.Pattern[str]", code: str) -> str:
        pieces, at = [], 0
        for part in parts.finditer(text):
            pieces.append(self._some(text[at:part.start()], code))
            inside = part.group()
            if parts is _C_PARTS and part.group("module"):
                pieces.append(self._some(inside, "module"))
            elif part.lastgroup == "comment" or parts is _C_PARTS and part.group("comment"):
                # what a comment says of name:: or of a namespace is about the code
                pieces.append(self.pattern.sub(lambda found: found.group("under") + self._form(
                    found, "c" if found.string.startswith("::", found.end()) else ""), inside))
            else:
                pieces.append(self._some(inside))
            at = part.end()
        return "".join([*pieces, self._some(text[at:], code)])

    def path(self, name: str) -> str:
        """A file's or folder's name."""
        return self._some(name)

    def text(self, path: str, data: bytes) -> bytes:
        """What the file at `path` has in it."""
        text = data.decode("latin-1")  # every byte is one letter, whatever the file is written in
        base = os.path.basename(path).lower()
        base = base[:-3] if base.endswith(".in") else base
        if not self.pattern.search(text):
            return data
        if base.endswith(CODE_EXTS):
            text = self._parts(text, _C_PARTS, "c")
        elif base.endswith(".py"):
            if base == "conanfile.py":
                text = re.sub(r"^([ \t]*name[ \t]*=[ \t]*)([\"'])(.*?)\2",
                              lambda m: f"{m.group(1)}{m.group(2)}{self._some(m.group(3), 'recipe')}{m.group(2)}\0",
                              text, count=1, flags=re.MULTILINE)
                done, _, rest = text.rpartition("\0")
                line = done.rfind("\n") + 1 if done else 0
                text = self._parts(done[:line], _PYTHON_PARTS, "python") + done[line:] + \
                    self._parts(rest, _PYTHON_PARTS, "python")
            else:
                text = self._parts(text, _PYTHON_PARTS, "python")
        elif base.endswith((".md", ".markdown")):
            pieces, at = [], 0
            for fence in _FENCE.finditer(text):
                pieces += [self._some(text[at:fence.start("code")]), self._parts(fence.group("code"), _C_PARTS, "c")]
                at = fence.end("code")
            text = "".join([*pieces, self._some(text[at:])])
        else:
            text = self._some(text)
        return text.encode("latin-1")

    def left(self, path: str, data: bytes) -> Iterator[Tuple[int, str]]:
        """The lines that have the old name although all was renamed."""
        renamed = self.text(path, data)
        if renamed != data:
            for number, (now, then) in enumerate(zip(data.splitlines(), renamed.splitlines()), 1):
                if now != then:
                    yield number, now.decode("utf-8", "replace").strip()


def template_folder(kit_root: str) -> str:
    """The files a new project gets, next to the kit of an installed QCDX or
    in its repository; '' when only the project's own kit is here."""
    for folder in (os.path.join(kit_root, "template"), os.path.join(os.path.dirname(kit_root), "template")):
        if kit_root and os.path.isfile(os.path.join(folder, "CMakePresets.json")):
            return folder
    return ""


def _bytes(pattern: "re.Pattern[str]") -> "re.Pattern[bytes]":
    return re.compile(pattern.pattern.encode("ascii"))


def _lines_with(pattern: "re.Pattern[bytes]", top: str, suffixes: Tuple[str, ...] = ()) -> List[str]:
    """The lines of code, not of comments or documents, that `pattern` is in."""
    found = []
    for directory, dirs, files in os.walk(top):
        dirs[:] = sorted(d for d in dirs if d not in ("build", "__pycache__"))
        for file_name in sorted(files):
            path = os.path.join(directory, file_name)
            if (suffixes and not file_name.endswith(suffixes)) or file_name in KIT_DATA or \
                    file_name.endswith(".md") or os.path.islink(path):
                continue
            try:
                with open(path, "rb") as file:
                    data = file.read()
            except OSError:
                continue
            if b"\0" in data or not pattern.search(data):
                continue
            for number, line in enumerate(data.splitlines(), 1):
                if pattern.search(line) and not COMMENT.match(line):
                    text = line.decode("utf-8", "replace").strip()
                    found.append(f"{path.replace(os.sep, '/')}:{number}: {text[:100]}")
    return found


def kit_uses(name: str, kit: str, template: str = "") -> List[str]:
    """The lines where the name is a word of QCDX's own, so a project's files
    can have it without meaning the project: in the files a new project gets
    (`template`), and as a keyword of the kit's CMake functions. Without the
    template any word of the kit's code counts, which is more than needed."""
    names = Names(name)
    words = _bytes(Renamer(names, names).pattern)
    if not template:
        return _lines_with(words, kit, KIT_CODE)
    keyword = re.compile(rb"(?<![A-Za-z0-9_])" + names.upper.encode() + rb"(?![A-Za-z0-9])")
    return _lines_with(words, template) + _lines_with(keyword, kit, (".cmake",))
