"""pk add: one more library, application, test or class in a project, where
its tree has them.

It writes the files and the pk_create_...() call that builds them. A part the
project left out ('omit' in .pk/tree.conf) comes back with the first thing
that needs it.
"""

from __future__ import annotations

import os
import posixpath
import re
from typing import Callable, Dict, List, NamedTuple, Optional, Sequence, Tuple

from . import frameworks, samples, treecmd
from . import tree as pktree
from .common import C, out
from .names import Names, identifier, namespace_problem, problem
from .problems import Problem, closest, fix_edit, fix_hint, fix_run
from .problems import report as report_problem
from .recipe import RecipeError
from .tree import Tree, TreeError

USAGE = """\
usage: {self} lib NAME [flag...]           a library: sample code, tests, pk_create_library()
       {self} app NAME [flag...]           an application: main and pk_create_app()
       {self} test NAME                    tests for a library that has none
       {self} fuzz [LIBRARY/]NAME          a fuzz test, which '{pk} fuzz' runs
       {self} bench [LIBRARY/]NAME         a benchmark, which '{pk} bench' runs
       {self} class [LIBRARY/]NAME [flag...]   a class: a header and a source of a library
       {self} file [LIBRARY/]NAME [flag...]    a header and a source, with nothing in them yet
       {self} module [LIBRARY/]NAME        a C++ module: its interface and a source

Everything goes where the project's tree has it ('{pk} tree'), and is built
by the next '{pk} build'. LIBRARY is only needed when there is more than one
besides the project's own; folders go too: {self} class engine/math/Vector.

flags:
  --link=LIBRARY,...  lib, app: libraries of this project to link. An app links
                      the project's own one without it; --link=none: no library
  --header-only       lib: only headers; class, file: no source
  --sources           lib: compiled, in a project that is only headers so far
  --private           class, file: the header goes to the sources, not installed
  --modules           lib: a C++ module instead of a header
  --namespace=NAME    the C++ namespace, a::b too
  --lang=c, c++       lib, app, file: the language, without it the project's
  --no-tests          lib: no tests for it
  -n, --dry-run       show what would be written, touch nothing

A package is added with '{pk} dep add NAME/VERSION'."""

KINDS = ("lib", "app", "test", "fuzz", "bench", "class", "file", "module")
SPELLED = {"library": "lib", "application": "app", "tests": "test", "cls": "class", "header": "file", "source": "file",
           "benchmark": "bench"}


class AddError(Exception):
    def __init__(self, message: str, why: str = "", fixes: Sequence[Dict[str, object]] = (), code: str = "PK910",
                 status: int = 1) -> None:
        super().__init__(message)
        self.why, self.fixes, self.code, self.status = why, list(fixes), code, status


class Flags(NamedTuple):
    link: Optional[List[str]]
    header_only: bool
    sources: bool
    private: bool
    namespace: str
    lang: str
    tests: bool
    dry_run: bool
    modules: bool = False


def snake(name: str) -> str:
    """HttpServer -> http_server."""
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", "_", name).lower()


class Project:
    """The project as it is, and what goes into it."""

    def __init__(self, root: str, tree: Tree, self_name: str) -> None:
        self.root, self.tree, self.pk = root, tree, self_name.rsplit(" ", 1)[0]
        self.name = treecmd.project_name(root)
        self.old = Tree(tree.paths, tree.omit, tree.origin)
        self.calls = treecmd.project_calls(root, tree)
        libraries = self.named("library")
        # the library AGENTS.md's examples are about, before and after
        self.example = [self.name if self.name in libraries or not libraries else libraries[0]] * 2
        self.files: Dict[str, str] = {}  # what is written, by its path
        self.made: List[str] = []        # the new ones among them, for the message

    # -- what is there --------------------------------------------------------

    def named(self, kind: str) -> List[str]:
        return [call.name for call in self.calls if call.kind == kind and "$" not in call.name]

    def path(self, relative: str) -> str:
        return os.path.join(self.root, *relative.split("/"))

    def text(self, relative: str) -> Optional[str]:
        if relative in self.files:
            return self.files[relative]
        path = self.path(relative)
        return treecmd.read_file(path) if os.path.isfile(path) else None

    def create(self, relative: str, text: str) -> None:
        if self.text(relative) is not None or os.path.lexists(self.path(relative)):
            raise AddError(f"{relative} is there already", "nothing was changed")
        self.files[relative] = text
        self.made.append(relative)

    def lang(self, given: str, library: str = "") -> str:
        """The language asked for, or the one the library (or the project) is
        written in: C when that has sources in C and nothing of C++."""
        if given:
            return given
        folders = {self.tree.folder(key, library) if library else self.tree.rel(key)
                   for key in ("headers", "sources", "apps") if self.tree.has(key)}
        names = [name.lower() for folder in folders for name in self.code_in(folder)]
        plain = [name for name in names if name.endswith((".c", ".h"))]
        if library and plain and len(plain) == len(names) and not any(name.endswith(".c") for name in names):
            return self.lang("")  # only .h files, which both languages have
        return "c" if plain and len(plain) == len(names) and any(name.endswith(".c") for name in names) else "c++"

    def code_in(self, folder: str) -> List[str]:
        """The names of the C and C++ files below a folder."""
        return [name for _directory, dirs, files in os.walk(self.path(folder)) if folder or not dirs.clear()
                for name in files if pktree.is_code(name)]

    def compiled(self, library: str) -> bool:
        """Whether the library has sources (its headers say NAME_EXPORT then)."""
        if not self.tree.has("sources"):
            return False
        folder = self.tree.folder("sources", library)
        return any(name.lower().endswith(tuple(f".{ext}" for ext in (*pktree.SOURCE_EXTS, *pktree.MODULE_EXTS)))
                   for name in
                   self.code_in(folder)) or any(path.startswith(f"{folder}/") for path in self.files)

    def names_of(self, library: str) -> Names:
        """The library's namespace: the one its headers have, for the
        project's own library also when that isn't its name."""
        from .bootstrap import current_namespace

        folders = {self.tree.folder(key, library) for key in ("headers", "sources") if self.tree.has(key)}
        paths = [os.path.join(directory, name) for folder in folders for directory, _dirs, files in
                 os.walk(self.path(folder)) for name in files] if "" not in folders else \
            [self.path(name) for name in os.listdir(self.root)]
        own = Names(library)
        return Names(library, current_namespace(paths, own.namespace))

    # -- parts ----------------------------------------------------------------

    def need(self, *keys: str) -> None:
        """Brings back parts the tree leaves out. Not into a folder another
        part has: beside an app that is right in src/, a library goes to
        libs/NAME/."""
        gone = [key for key in keys if not self.tree.has(key)]
        if not gone:
            return
        paths, omit = dict(self.tree.paths), self.tree.omit - set(gone)
        taken = {self.tree.rel(key) for key in pktree.ITEMS if self.tree.has(key)}
        aside = {"headers": "libs/{name}/include/{name}", "sources": "libs/{name}/src"}
        if set(gone) & set(aside) and any(self.tree.rel(key) in taken for key in gone if key in aside):
            paths.update({key: aside[key] for key in gone if key in aside})
        if "tests" in gone and self.tree.rel("tests") in taken:
            paths["tests"] = "tests"
        try:
            self.tree = Tree(paths, omit, "project").check()
        except TreeError as error:
            raise AddError(f"the tree has no place for {' and '.join(gone)}", str(error),
                           [fix_hint(f"{self.pk} tree help    (what a tree can be)")])

    def room(self, kind: str, *keys: str) -> None:
        """Says so when there is no folder for one more in these parts."""
        kinds = {"headers": "library", "sources": "library", "apps": "app", "tests": "test"}
        full = [key for key in keys if self.tree.has(key) and self.tree.flat(key) and self.named(kinds[key])]
        if full:
            others = self.named(kinds[full[0]])
            raise AddError(f"{self.tree.shown(full[0])} has room for one {kind}, and that is {others[0]}",
                           f"this project's {' and '.join(full)} have no folder of their own",
                           [fix_run(["pk", "tree", "apply", "--yes", *(
                               f"--place={key}={self.tree.rel(key) or pktree.BY_KEY[key].default}" for key in full)],
                               "gives each one a folder")])

    # -- CMake ----------------------------------------------------------------

    def call(self, key: str, code: str) -> None:
        """A pk_create_...() call into the CMakeLists.txt its part has, made
        and added to the root one when there is none."""
        folder = self.tree.rel(treecmd.unit(self.tree, key))
        file = posixpath.join(folder, "CMakeLists.txt")
        prefix = identifier(self.name).upper()
        condition = {"sources": f'NOT {prefix}_LIBRARY_TYPE STREQUAL "NONE"', "apps": f"{prefix}_BUILD_APPS",
                     "tests": f"{prefix}_BUILD_TESTS"}[key]
        text = self.text(file)
        if folder and text is not None:
            shared = any(self.tree.rel(treecmd.unit(self.tree, other)) == folder for other in treecmd.UNITS
                         if other != key and self.tree.has(treecmd.unit(self.tree, other)))
            guarded = re.search(rf"^if\({re.escape(condition)}\)$", text, re.MULTILINE) if shared else None
            block = f"if({condition})\n{treecmd.indented(code)}endif()\n" if guarded or (
                shared and key != "sources" and not self.has_line(folder, condition)) else code
            self.files[file] = text.rstrip("\n") + "\n\n" + block
            return
        if folder:
            self.files[file] = code
            self.made.append(file)
            code = treecmd.add_line(folder)
        self.root_call(key, f"if({condition})\n{treecmd.indented(code)}endif()\n")

    def has_line(self, folder: str, condition: str) -> bool:
        """Whether the root CMakeLists.txt adds the folder under this if()."""
        found = treecmd.subdirectory(self.text("CMakeLists.txt") or "", folder)
        return bool(found) and (found.groupdict().get("condition") or "") == condition  # type: ignore[union-attr]

    def root_call(self, key: str, block: str) -> None:
        """A block into the root CMakeLists.txt, before what has to come after
        it: applications need the libraries, tests enable_testing()."""
        text = self.text("CMakeLists.txt") or ""
        after = {"sources": ["apps", "testing", "tests", "install"], "apps": ["testing", "tests", "install"],
                 "tests": ["install"], "install": []}[key]
        kinds = {"apps": "app", "tests": "test"}
        folders = {other: self.tree.rel(other) for other in kinds if self.tree.has(other)}

        def is_a(statement: str, what: str) -> bool:
            if what == "testing":
                return "enable_testing(" in statement
            if what == "install":
                return re.search(r"\b(?:pk_install_package|pk_link_compile_commands|pk_enable_cpack|install)\(",
                                 statement) is not None
            if folders.get(what) and treecmd.subdirectory(statement.lstrip("\n"), folders[what]) is not None:
                return True
            return any(call.kind == kinds[what] for call in treecmd.create_calls(statement))

        statements = treecmd.statements(text)
        place = next((index for index, statement in enumerate(statements)
                      if any(is_a(statement, what) for what in after)), len(statements))
        if key == "tests" and not any(is_a(statement, "testing") for statement in statements):
            block = "enable_testing()\n" + block
        statements.insert(place, "\n" + block)
        text = "".join(each if each.endswith("\n") else each + "\n" for each in statements)
        self.files["CMakeLists.txt"] = re.sub(r"\n{3,}", "\n\n", text)

    # -- the four things ------------------------------------------------------

    def check_name(self, kind: str, name: str) -> None:
        wrong = problem(name)
        if wrong:
            raise AddError(wrong)
        if name in self.named({"lib": "library"}.get(kind, kind)):
            raise AddError(f"there is a {'library' if kind == 'lib' else kind} {name} already")

    def links(self, flags: Flags, default: Sequence[str]) -> str:
        found = list(default) if flags.link is None else flags.link
        for name in found:
            if name not in self.named("library") and not any(
                    f"NAME {name}\n" in text for path, text in self.files.items() if path.endswith("CMakeLists.txt")):
                right = closest(name, self.named("library"))
                raise AddError(f"--link: there is no library {name} in this project" +
                               (f"; did you mean {right}?" if right else ""),
                               fixes=[fix_hint(f"{self.pk} dep add {name}/VERSION    (a package)")])
        return "".join(f"\n  {word}{' '.join(f'{name}::{name}' for name in found)}" for word in ["LINK_PRIVATE "]
                       if found)

    def library(self, name: str, flags: Flags) -> None:
        self.check_name("lib", name)
        only = flags.header_only or (self.tree.has("headers") and not self.tree.has("sources") and not flags.sources)
        if not re.search(r"^[ \t]*pk_project_setup\(", self.text("CMakeLists.txt") or "", re.MULTILINE):
            raise AddError("CMakeLists.txt doesn't call pk_project_setup(), which pk's functions need",
                           "it isn't from pk's template. The call builds into bin/ and lib/, and in C++23 where "
                           "CMAKE_CXX_STANDARD isn't set before it",
                           [fix_edit("CMakeLists.txt", r"^([ \t]*include\(ProjectKit\)[ \t]*)$",
                                     r"\g<1>\npk_project_setup()", "the call, after include(ProjectKit)")])
        # An application's own library is part of its programs, no package has it
        inside = not treecmd.installs(self.text("CMakeLists.txt") or "")
        words, lang = Names(name, flags.namespace), self.lang(flags.lang)
        if flags.modules:
            self.modules_go(lang, only)
        self.need(*(["headers"] if only else ["headers", "sources"]))
        self.room("library", "headers", "sources", *(["tests"] if flags.tests else []))
        headers = self.tree.folder("headers", name)
        sources = self.tree.folder("sources", name)
        library = samples.Library(name, words.namespace, words.word, lang, identifier(self.name),
                                  words.word if flags.modules else "")
        file_of = self.renamed(name)
        self.create(posixpath.join(headers, file_of(library.header)), samples.header(library, only=only))
        if not only:
            self.create(posixpath.join(sources, file_of(library.source)),
                        self.spelled(samples.source(library), library))
        lines = [f"pk_create_library(\n  NAME {name}"]
        if only and lang == "c":
            lines.append("  LANGUAGE C")
        lines += ["  LOCKED_STATIC", "  NO_INSTALL"] if inside and not only else ["  NO_INSTALL"] if inside else []
        lines += ["  VERSION_HEADER"] if only else ["  REQUIRE_SOURCES"]
        lines += [] if flags.modules else ["  REQUIRE_PUBLIC_HEADERS"]
        self.call("sources", "\n".join(lines) + self.links(flags, ()).replace(
            "LINK_PRIVATE", "LINK_INTERFACE" if only else "LINK_PRIVATE") + ")\n")
        if not only and not inside:
            self.recipe(name, words.word.upper())
        if not self.named("library"):
            self.example[1] = name
        if flags.tests and self.tree.has("tests"):
            self.test(name, library, file_of)

    def test(self, name: str, library: Optional[samples.Library] = None,
             file_of: Callable[[str], str] = lambda file: file) -> None:
        libraries = self.named("library")
        if library is None:
            if name not in libraries:
                right = closest(name, libraries)
                raise AddError(f"there is no library {name}" + (f"; did you mean {right}?" if right else ""),
                               fixes=[fix_hint(f"{self.pk} add lib {name}    (makes it, with tests)")])
            if name in self.named("test"):
                raise AddError(f"{name} has tests already", f"in {self.tree.folder('tests', name) or '.'}/: every "
                               "new source there is built into them", [fix_hint(f"{self.pk} test    (runs them)")])
            library, file_of = self.version_of(name), self.renamed(name)
        self.need("tests")
        self.room("test", "tests")
        folder = self.tree.folder("tests", name)
        framework = self.framework()
        if library:
            text = self.spelled(samples.test(library, framework), library)
            file = file_of(samples.test_file(library, framework))
        else:
            text, file = self.empty_test(name, framework)
        self.create(posixpath.join(folder, file), text)
        says = "" if self.names_framework() or framework == frameworks.DEFAULT else f" FRAMEWORK {framework}"
        self.call("tests", f"pk_create_test(NAME {name}{says})\n")
        if framework != "none" and framework not in self.packages():
            self.add_package(framework)

    def empty_test(self, name: str, framework: str) -> Tuple[str, str]:
        """A test of a library whose code pk doesn't know: that its first
        public header compiles and links."""
        return samples.EMPTY_TESTS[framework].replace("@INCLUDE@", self.includes(name)).replace("@NAME@", name).replace(
            "@WORD@", identifier(name)), f"tests_{identifier(name).lower()}.cpp"

    def among_tests(self, kind: str, given: str, what: str) -> Tuple[str, str]:
        """(library, name) of a file in a library's tests that CMake makes a program of its own."""
        *folders, name = [word for word in given.split("/") if word]
        libraries = self.named("library")
        library = "/".join(folders) if folders else self.name if self.name in libraries or not libraries else \
            libraries[0] if len(libraries) == 1 else ""
        if not library:
            raise AddError(f"which library is it for? {', '.join(libraries)}", code="PK106", status=2,
                           fixes=[fix_hint(f"{self.pk} add {kind} {each}/{name}") for each in libraries[:3]])
        if library not in libraries:
            right = closest(library, libraries)
            raise AddError(f"there is no library {library}" + (f"; did you mean {right}?" if right else ""),
                           f"{what} links the library whose functions it calls",
                           [fix_hint(f"{self.pk} add lib {library}    (makes it, with tests)")])
        if not re.fullmatch(r"[\w.+-]+", name):
            raise AddError(f"'{name}' can't be the name of a file")
        self.need("tests")
        if library not in self.named("test"):
            self.room("test", "tests")
            self.call("tests", f"pk_create_test(NAME {library})\n")
        return library, name

    def fuzz(self, given: str) -> None:
        """fuzz_NAME.cpp in the library's tests."""
        library, name = self.among_tests("fuzz", given, "a fuzz test")
        lang = self.lang("", library)
        folder = self.tree.folder("tests", library)
        stem = name if re.search(r"(^|[._-])fuzz(er)?([._-]|$)", name) else f"fuzz_{name}"
        _header, ext = self.extensions(folder, folder, lang)
        self.create(posixpath.join(folder, f"{stem}.{ext}"), samples.fuzz_test(self.includes(library), lang, stem))

    def bench(self, given: str) -> None:
        """bench_NAME.cpp in the library's tests, with what the project has to measure it, or Google Benchmark. A
        library in C needs none of that: its benchmark is a program that pk takes the time of."""
        framework, there = self.framework(), self.packages()
        library, name = self.among_tests("bench", given, "a benchmark")
        kind = frameworks.BENCHMARK if frameworks.BENCHMARK in there else \
            "catch2" if framework == "catch2" and framework in there else \
            "none" if self.lang("", library) == "c" else frameworks.BENCHMARK
        if kind == frameworks.BENCHMARK and kind not in there:
            self.add_package(kind)
        folder = self.tree.folder("tests", library)
        stem = name if re.search(r"(^|[._-])bench(mark)?([._-]|$)", name) else f"bench_{name}"
        _header, ext = self.extensions(folder, folder, "c" if kind == "none" else "c++")
        version = self.version_of(library)
        words = version or samples.Library(library, "", "", "c++", identifier(self.name))
        self.create(posixpath.join(folder, f"{stem}.{ext}"),
                    samples.benchmark(words, bool(version), self.includes(library), kind, name))

    def modules_go(self, lang: str, only: bool = False) -> None:
        """Stops where a C++ module can't be."""
        from . import standards

        if lang == "c":
            raise AddError("modules are C++'s, and this is C", fixes=[
                fix_hint(f"{self.pk} add lib NAME --lang=c++ --modules    (a C++ library with one)")])
        if only:
            raise AddError("a module is compiled, and this library is only headers", fixes=[
                fix_hint(f"{self.pk} add lib NAME --sources --modules    (a compiled library with one)")])
        wanted = standards.from_cmake(self.root)
        if wanted and wanted.cxx in ("98", "11", "14", "17"):
            raise AddError(f"modules need C++20, and this project is C++{wanted.cxx}", fixes=[
                fix_run(["pk", "std", "20"], "C++20 for the project")])

    def module_of(self, library: str) -> str:
        """The module that a library's first interface file is for, '' when it has none."""
        for key in ("headers", "sources"):
            for path in sorted(treecmd.walk(self.root, self.tree.folder(key, library))) if self.tree.has(key) else ():
                if path.lower().endswith(tuple(f".{ext}" for ext in pktree.MODULE_EXTS)):
                    found = re.search(r"^[ \t]*export[ \t]+module[ \t]+([\w.]+)[ \t]*;", self.text(path) or "",
                                      re.MULTILINE)
                    if found:
                        return found.group(1)
        return ""

    def module(self, given: str, flags: Flags) -> None:
        """A module's interface and its source: where a library's headers and sources are, or in the app's folder."""
        library, folders, name = self.belongs(given, "module")
        lang = self.lang("", library)
        apps = self.named("app")
        inside = library in self.named("library")
        if not inside and not apps:
            raise AddError("this project has no library and no application to put it in",
                           fixes=[fix_hint(f"{self.pk} add lib NAME --modules")])
        library = library if inside else self.name if self.name in apps else apps[0]
        self.modules_go(lang, inside and not self.compiled(library))
        if not re.fullmatch(r"[A-Za-z_]\w*", name) or any(not re.fullmatch(r"[A-Za-z_]\w*", each) for each in folders):
            raise AddError(f"'{given}' can't be the name of a module", "letters, digits and _, a letter first")
        words = self.names_of(library) if inside else Names(library)
        words = Names(library, flags.namespace) if flags.namespace else words
        sources = self.tree.folder("sources" if inside else "apps", library)
        headers = self.tree.folder("headers", library) if inside and self.tree.has("headers") else sources
        names = [file.lower() for folder in {headers, sources} for file in self.code_in(folder)]
        ext = max(pktree.MODULE_EXTS, key=lambda each: sum(file.endswith(f".{each}") for file in names))
        module = ".".join([words.word, *folders, name])
        self.create(posixpath.join(headers, *folders, f"{name}.{ext}"),
                    samples.module_interface(module, words.namespace, f"{library}/export.hpp" if inside else ""))
        self.create(posixpath.join(sources, *folders, f"{name}.{self.extensions(sources, sources, 'c++')[1]}"),
                    samples.module_source(module, words.namespace))

    def belongs(self, given: str, what: str) -> Tuple[str, List[str], str]:
        """The library, the folders in it and the name that ENGINE/math/NAME says; no library in an application."""
        libraries = self.named("library")
        *folders, name = [word for word in given.replace("::", "/").split("/") if word]
        if folders and folders[0] in libraries:
            return folders[0], folders[1:], name
        if self.name in libraries or len(libraries) == 1:
            return self.name if self.name in libraries else libraries[0], folders, name
        if libraries:
            raise AddError(f"in which library? {', '.join(libraries)}", fixes=[
                fix_hint(f"{self.pk} add {what} {each}/{given}") for each in libraries[:3]], code="PK106", status=2)
        return "", folders, name

    def includes(self, library: str) -> str:
        """The #include of a library's first public header, or the import of its module."""
        module = self.module_of(library)
        if module:
            return f"import {module};"
        headers = sorted(path for path in treecmd.walk(self.root, self.tree.folder("headers", library))
                         if pktree.is_code(path) and (self.tree.place(path) or (None,))[0] == "headers") \
            if self.tree.has("headers") else []
        base = self.tree.base("headers", library) if headers else ""
        spelled = [f"#include <{path[len(base) + 1:] if base else path}>" for path in headers[:1]]
        return "\n".join(spelled) or f"// #include <{library}/...>"

    def app(self, name: str, flags: Flags) -> None:
        self.check_name("app", name)
        self.need("apps")
        self.room("application", "apps")
        folder = self.tree.folder("apps", name)
        libraries = self.named("library")
        main = [library for library in [self.name, *libraries] if library in libraries][:1]
        links = self.links(flags, main)
        first = (main if flags.link is None else flags.link)[:1]
        version = self.version_of(first[0]) if first else None
        lang = self.lang(flags.lang)
        if version is None or version.lang == "c++" and lang == "c":  # nothing of it that this language can call
            library = samples.Library(name, "", identifier(name), lang, identifier(self.name))
            text = samples.app(library, name, alone=True)
        else:
            text = self.spelled(samples.app(version, name, lang=lang), version)
        self.create(posixpath.join(folder, f"main.{samples.EXTS[lang][1]}"), text)
        space = f"\n  NAMESPACE {flags.namespace}" if flags.namespace else ""
        self.call("apps", f"pk_create_app(\n  NAME {name}{space}\n  DEFAULT_DIRS{links})\n")

    def renamed(self, library: str) -> Callable[[str], str]:
        """core.hpp is <name/core.hpp>; without a folder of the library's name
        in the path the sample's files have the name: <name.hpp>."""
        own = self.tree.folder("headers", library) != self.tree.base("headers", library)
        return lambda file: file if own else file.replace("core", library)

    def spelled(self, text: str, library: samples.Library) -> str:
        """A sample's #include of the library's header, as it is here."""
        file = self.renamed(library.name)(library.header)
        return text if file == library.header else text.replace(f"<{library.name}/{library.header}>", f"<{file}>")

    def version_of(self, library: str) -> Optional[samples.Library]:
        """The library as the samples call it, when it has their version()."""
        for lang in samples.LANGS:
            words = self.names_of(library)
            made = samples.Library(library, words.namespace, words.word, lang, identifier(self.name),
                                   self.module_of(library) if lang == "c++" else "")
            text = self.text(posixpath.join(self.tree.folder("headers", library), self.renamed(library)(made.header)))
            if ("version()" if lang == "c++" else f"{words.word}_version(void)") in (text or ""):
                return made
        return None

    def file(self, given: str, flags: Flags, is_class: bool) -> None:
        """A header and a source in a library's folders, or in the app's."""
        library, folders, name = self.belongs(given, "class" if is_class else "file")
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*" if is_class else r"[\w.+-]+", name):
            raise AddError(f"'{name}' can't be the name of a {'class' if is_class else 'file'}",
                           "letters, digits and _, a letter first" if is_class else "")
        if library:
            words = self.names_of(library)
            public = self.tree.folder("headers", library)
            compiled = self.compiled(library)
            sources = self.tree.folder("sources", library) if self.tree.has("sources") else public
            if flags.private and not compiled:
                raise AddError(f"{library} is only headers, and all of them are public", code="PK106", status=2)
            headers, base = (sources, "") if flags.private else (public, self.tree.base("headers", library))
        else:  # an application's own
            apps = self.named("app")
            if not apps:
                raise AddError("this project has no library and no application to put it in",
                               fixes=[fix_hint(f"{self.pk} add lib NAME"), fix_hint(f"{self.pk} add app NAME")])
            library = self.name if self.name in apps else apps[0]
            words, compiled = Names(library), True
            headers = sources = self.tree.folder("apps", library)
            base, flags = "", flags._replace(private=True)
        if flags.namespace:
            words = Names(library, flags.namespace)
        own = self.lang("", library)
        lang = "c++" if is_class else flags.lang or own
        if own == "c" and lang == "c++":
            raise AddError(f"{library} is written in C" + (", which has no classes" if is_class else ""),
                           "one C++ source more and it is a C++ library, with another export header",
                           [fix_hint(f"{self.pk} add lib NAME --lang=c++    (a library for it)")])
        header_ext, source_ext = self.extensions(headers, sources, lang)
        stem = self.styled(name, [headers, sources]) if is_class else name
        header = posixpath.join(headers, *folders, f"{stem}.{header_ext}")
        spelled = f'"{stem}.{header_ext}"' if flags.private else \
            f"<{header[len(base) + 1:] if base else header}>"
        exported = compiled and not flags.private and not flags.header_only
        inline = flags.header_only or not compiled
        named = name if is_class else f"{words.word}_{identifier(name)}" if lang == "c" else ""
        export = f"{library}/export.{samples.EXTS[own][0]}" if exported else ""
        self.create(header, samples.file_header(words.namespace, words.word, named, lang, export, inline))
        if not inline:
            self.create(posixpath.join(sources, *folders, f"{stem}.{source_ext}"),
                        samples.file_source(spelled, words.namespace, named, lang))

    def extensions(self, headers: str, sources: str, lang: str) -> Tuple[str, str]:
        """What the files next to it end with."""
        names = [name.lower() for folder in {headers, sources} for name in self.code_in(folder)]
        found = []
        for known, default in ((pktree.HEADER_EXTS[:5], samples.EXTS[lang][0]),
                               (pktree.SOURCE_EXTS, samples.EXTS[lang][1])):
            counts = {ext: sum(name.endswith(f".{ext}") for name in names) for ext in known
                      if lang == "c" and ext in ("h", "c") or lang == "c++" and ext != "c"}
            best = max(counts, key=lambda ext: counts[ext], default=default)
            found.append(best if counts.get(best) else default)
        return found[0], found[1]

    def styled(self, name: str, folders: List[str]) -> str:
        """A class's file: HttpServer.hpp next to files with capitals, else
        http_server.hpp."""
        stems = [os.path.splitext(file)[0] for folder in folders for file in self.code_in(folder)]
        return name if any(re.match(r"[A-Z]", stem) for stem in stems) else snake(name)

    # -- the rest of the project ----------------------------------------------

    def packages(self) -> List[str]:
        import json

        try:
            return sorted(json.loads(self.text(self.tree.rel("deps")) or "{}").get("packages", {}))
        except ValueError:
            return []

    def names_framework(self) -> bool:
        """A pk_create_test() that says its FRAMEWORK, which counts for all."""
        return any("FRAMEWORK" in call.words for call in self.calls if call.kind == "test")

    def framework(self) -> str:
        """The project's test framework: what its tests say, or its packages have."""
        for call in self.calls:
            if call.kind == "test" and "FRAMEWORK" in call.words[:-1]:
                return call.words[call.words.index("FRAMEWORK") + 1]
        if self.named("test"):
            return frameworks.DEFAULT
        return next((name for name in frameworks.PACKAGES if name in self.packages()), "none")

    def add_package(self, name: str) -> None:
        import json

        from . import managers

        data = json.loads(self.text(self.tree.rel("deps")) or '{"schema": 1}')
        data.setdefault("packages", {})[name] = frameworks.package(name, managers.default_of(data))
        data["packages"] = dict(sorted(data["packages"].items()))
        managers.fill_known(data)
        self.files[self.tree.rel("deps")] = json.dumps(data, indent=2) + "\n"

    def recipe(self, name: str, upper: str) -> None:
        """conanfile.py: the library is in the package too. Only where the
        lines are still the template's."""
        file = self.tree.rel("recipe")
        text = self.text(file)
        if text is None:
            return
        libs = re.search(r"^([ \t]*self\.cpp_info\.libs = \[)([^\]]*)(\][ \t]*)$", text, re.MULTILINE)
        define = re.search(r'^([ \t]*)self\.cpp_info\.defines\.append\("\w+_STATIC_DEFINE"\)[ \t]*$', text,
                           re.MULTILINE)
        if not libs or not define:
            out(f"{C.yellow}note{C.reset}: {file}: package_info() says what a program links: add {name} to its libs")
            return
        # after the ones that may use it, as static libraries are linked
        text = text[:define.end()] + f'\n{define.group(1)}self.cpp_info.defines.append("{upper}_STATIC_DEFINE")' + \
            text[define.end():]
        self.files[file] = text[:libs.start()] + libs.group(1) + ", ".join(
            filter(None, [libs.group(2), f'"{name}"'])) + libs.group(3) + text[libs.end():]

    def finish(self) -> None:
        """What names the parts: .pk/tree.conf, the recipe's exports, the
        presets' test step, .clang-tidy, AGENTS.md."""
        if self.tree == self.old:
            return
        if not self.tree.is_classic() or self.text(pktree.TREE_FILE) is not None:
            self.files[pktree.TREE_FILE] = self.tree.to_conf()
        recipe = self.text(self.tree.rel("recipe"))
        if recipe is not None:
            names = sorted({call.name for call in self.calls if call.kind != "test"})
            try:
                self.files[self.tree.rel("recipe")] = treecmd.move_recipe(recipe, self.old, self.tree, {}, names)
            except RecipeError as error:
                raise AddError(f"{self.tree.rel('recipe')} has no line '{error}' any more, where the new folder goes",
                               "add it to what the recipe exports by hand, then to .pk/tree.conf")
        presets = self.text("CMakePresets.json")
        if presets is not None and self.tree.has("tests") and not self.old.has("tests"):
            self.files["CMakePresets.json"] = presets.replace('"noTestsAction": "ignore"', '"noTestsAction": "error"')
        agents = self.text("AGENTS.md")
        if agents is not None:
            installed = treecmd.installs(self.text("CMakeLists.txt") or "")
            for before, after in zip(treecmd.agents_text(self.old, self.name, self.example[0], installed),
                                     treecmd.agents_text(self.tree, self.name, self.example[1], installed)):
                agents = agents.replace(before, after, 1)
            self.files["AGENTS.md"] = agents
        tidy = self.text(".clang-tidy")
        if tidy is not None:
            self.files[".clang-tidy"] = treecmd.rewrite_header_filter(tidy, self.old, self.tree)

    def save(self) -> None:
        journal = treecmd.Journal(self.root)
        try:
            for path, text in self.files.items():
                data = text.encode("utf-8", "surrogateescape")
                if os.path.isfile(self.path(path)):
                    with open(self.path(path), "rb") as file:
                        now = file.read()
                    data = data.replace(b"\n", b"\r\n") if b"\r\n" in now else data
                    if data != now:
                        journal.write(path, data)
                else:
                    journal.create(path, data)
        except BaseException:
            journal.undo()
            raise
        journal.done()


def parse(args: List[str], self_name: str) -> Tuple[List[str], Flags]:
    words: List[str] = []
    values = {"link": None, "namespace": "", "lang": ""}  # type: Dict[str, Optional[str]]
    switches = {"--header-only": False, "--sources": False, "--private": False, "--no-tests": False,
                "--dry-run": False, "--modules": False}
    for arg in args:
        key, sep, value = arg.partition("=")
        if sep and key[2:] in values and key.startswith("--"):
            values[key[2:]] = value
        elif arg in ("-n", "--no-test", *switches):
            switches[{"-n": "--dry-run", "--no-test": "--no-tests"}.get(arg, arg)] = True
        elif arg.startswith("-"):
            right = closest(key, [*switches, *(f"--{name}=" for name in values)])
            raise AddError(f"add: unknown flag '{arg}'", code="PK102", status=2, fixes=[
                *([fix_hint(f"{right}, not {key}")] if right else []), fix_hint(f"{self_name} help")])
        else:
            words.append(arg)
    lang = {"cpp": "c++", "cxx": "c++"}.get(str(values["lang"]).lower(), str(values["lang"]).lower())
    if lang and lang not in samples.LANGS:
        raise AddError(f"--lang is c++ or c, not '{lang}'", code="PK104", status=2)
    spaces = str(values["namespace"] or "")
    if spaces and namespace_problem(spaces):
        raise AddError(f"--namespace: {namespace_problem(spaces)}", code="PK104", status=2)
    link = None if values["link"] is None else [
        word for word in re.split(r"[,\s]+", str(values["link"])) if word and word != "none"]
    return words, Flags(link, switches["--header-only"], switches["--sources"], switches["--private"], spaces, lang,
                        not switches["--no-tests"], switches["--dry-run"], switches["--modules"])


def run_add(root: str, self_name: str, args: List[str]) -> int:
    words, flags = parse(args, self_name)
    if not words:
        raise AddError(f"add what? One of {', '.join(KINDS)}", code="PK105", status=2, fixes=[
            fix_hint(f"{self_name} lib NAME    (a library, with tests)"),
            fix_hint(f"{self_name} help    (all of them, and every flag)")])
    kind = SPELLED.get(words[0].lower(), words[0].lower())
    if kind not in KINDS:
        right = closest(kind, [*KINDS, *SPELLED])
        fixes = [fix_hint(f"{self_name} {SPELLED.get(right, right)} NAME")] if right else []
        raise AddError(f"add what? '{words[0]}' is not one of {', '.join(KINDS)}", code="PK105", status=2, fixes=[
            *fixes, fix_hint(f"{self_name.rsplit(' ', 1)[0]} dep add {words[0]}    (when it is a package)")])
    if len(words) != 2:
        raise AddError(f"add {kind}: {'one name at a time' if len(words) > 2 else 'what is its name?'}", code="PK106",
                       status=2, fixes=[fix_hint(f"{self_name} {kind} {'NAME' if len(words) < 2 else words[1]}")])
    name = words[1]
    if flags.modules and kind != "lib":
        raise AddError(f"add {kind}: --modules is for a library", code="PK102", status=2, fixes=[
            fix_hint(f"{self_name} module {name}    (a module in a library there is)"),
            fix_hint(f"{self_name} lib {name} --modules    (a library made of one)")])
    try:
        project = Project(root, pktree.load(root), self_name)
    except TreeError as error:
        raise AddError("the project tree (.pk/tree.conf) is broken", str(error), code="PK201")
    if kind == "lib":
        project.library(name, flags)
    elif kind == "app":
        project.app(name, flags)
    elif kind == "test":
        project.test(name)
    elif kind == "fuzz":
        project.fuzz(name)
    elif kind == "bench":
        project.bench(name)
    elif kind == "module":
        project.module(name, flags)
    else:
        project.file(name, flags, kind == "class")
    project.finish()
    changed = [path for path, text in project.files.items() if path not in project.made and
               (not os.path.isfile(project.path(path)) or treecmd.read_file(project.path(path)) != text)]
    out(f"{C.bold}{'would add' if flags.dry_run else 'added'}{C.reset}")
    for path in project.made:
        out(f"  {path}")
    if changed:
        out(f"{C.bold}{'would change' if flags.dry_run else 'changed'}{C.reset}")
        for path in sorted(changed):
            out(f"  {path}")
    if flags.dry_run:
        out("dry run: nothing changed")
        return 0
    project.save()
    then = {"lib": "build", "app": f"run {name}", "test": "test", "fuzz": "fuzz", "bench": "bench"}.get(kind, "build")
    out(f"next: {project.pk} {then}")
    return 0


def main(args: List[str], root: str, self_name: str) -> int:
    """`self_name` is how the user calls this command: 'pk add'."""
    pk = self_name.rsplit(" ", 1)[0]
    if args[:1] in (["help"], ["-h"], ["--help"]) or "--help" in args or "-h" in args:
        out(USAGE.format(self=self_name, pk=pk))
        return 0
    try:
        return run_add(root, self_name, args)
    except AddError as error:
        report_problem(Problem(error.code, str(error), error.why, error.fixes, status=error.status))
        return error.status
