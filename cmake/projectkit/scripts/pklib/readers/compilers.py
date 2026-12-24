"""GCC, Clang and MSVC, and their linkers (ld, lld, link.exe, Apple's ld):
the errors they print, under any build tool."""

from __future__ import annotations

import itertools
import os
import re
from typing import Dict, List, NamedTuple, Optional

from ..common import is_relative
from ..problems import fix_hint, fix_run, short_path
from . import Context, Diagnosis, reader

# path:line[:column]: [fatal] error: message (GCC, Clang; Windows paths too)
# path(line[,column]): [fatal] error[ C1234]: message (MSVC; clang-cl's have no number, MSBuild makes it 'error : ')
ERROR = re.compile(r"^(?P<file>(?:[A-Za-z]:)?[^\s:][^:]*?):(?P<line>\d+)(?::(?P<column>\d+))?: "
                   r"(?:fatal )?error: (?P<message>.*)$|"
                   r"^(?P<mfile>.+?)\((?P<mline>\d+)(?:,\d+)?\): (?:fatal )?error(?: ?: | (?=\w+: ))(?P<mmessage>.*)$")

NO_MAIN = re.compile(r"undefined reference to [`'](?:WinMain|wWinMain|main)'|unresolved external symbol "
                     r"_?w?(?:WinMain|main)\b|Undefined symbols for architecture \S+:\s*\"_main\""
                     r"|undefined symbol: _?w?(?:WinMain|main)$", re.MULTILINE)


# What clang links for a sanitizer or coverage: a package of its own on most systems
RUNTIME = re.compile(r"(?:cannot find|cannot open|no such file or directory:?|library not found for) *[`'\"]?\S*?"
                     r"(libclang_rt\.[\w.-]+|clang_rt\.[\w.-]+|lib(?:asan|ubsan|tsan|lsan|gcov)[\w.-]*|-l(?:asan|ubsan|"
                     r"tsan|lsan|gcov))", re.IGNORECASE)


@reader("build", order=30)
def no_runtime(text: str, context: Context) -> Optional[Diagnosis]:
    found = RUNTIME.search(text)
    if not found:
        return None
    return Diagnosis("PK300", f"the compiler's runtime library for this option is not installed: {found.group(1)}",
                     runtime_fixes("clang" if "clang_rt" in found.group(1) else "gcc"))


def runtime_fixes(kind: str) -> List[Dict[str, object]]:
    """How to get the runtime of the sanitizers and coverage."""
    from .. import systems

    return [fix_hint(systems.runtime_hint(kind)),
            fix_hint("another compiler (pk build --toolchain=NAME), or build without the option (--no-coverage, "
                     "--no-sanitize)")]


@reader("build", order=40)
def no_main(text: str, context: Context) -> Optional[Diagnosis]:
    if not NO_MAIN.search(text):
        return None
    program = str(context.get("target") or "the executable")
    # the link command: the line naming the program and its objects, which CMake
    # keeps at <dir>/CMakeFiles/<target>.dir/<source>.o(bj)
    objects = r"(\S+?)/CMakeFiles/[^/\s]+\.dir/(\S+?)\.(?:obj|o)\b"
    link = next((line for line in text.splitlines() if context.get("target") and str(context["target"]) in
                 line.replace("\\", "/") and re.search(objects, line) and not line.startswith("FAILED")), "")
    sources = sorted({f"{folder}/{source}" for folder, source in re.findall(objects, link)
                      if not source.startswith("__/")})
    mingw = " (MinGW then looks for WinMain instead)" if "WinMain" in text else ""
    where = f" in {sources[0]}" if len(sources) == 1 else ""
    details = [line for line in context.get("excerpt", []) if "crtexe" not in line or "undefined" in line]
    return Diagnosis("PK606", f"{program} has no main(){mingw}", [
        fix_hint(f"define int main(){where}, outside any namespace (with wxWidgets: wxIMPLEMENT_APP)"),
        fix_hint("when main() or wxIMPLEMENT_APP is in a static library, move it into the app's own source: "
                 "the linker skips a library's files that nothing in the program calls into"),
        fix_hint("or add the file that has main() to the app")], details)


# A library the linker was told to link and can't open: a name (-lNAME) or a file
NO_LIBRARY = re.compile(r"\bld(?:\.\w+)*: cannot find (?:-l(?P<ld>[^\s:]+)|(?P<path>[^\n]+?))(?:: [^\n:/\\]+)?$"
                        r"|unable to find library -l(?P<lld>[^\s:]+)|mold: fatal: library not found: (?P<mold>\S+)"
                        r"|library (?:not found for -l(?P<apple>\S+)|'(?P<macos>[^'\n]+)' not found)"
                        r"|LNK1(?:104|181): cannot open (?:input )?file '(?P<link>[^'\n]+\.(?:lib|obj))'"
                        r"|lld-link: error: could not open '(?P<lldlink>[^'\n]+)'"
                        r"|error: no such file or directory: '(?P<driver>[^'\n]+\.(?:a|so|dylib|lib))'", re.MULTILINE)


@reader("build", order=45)
def no_library(text: str, context: Context) -> Optional[Diagnosis]:
    found = NO_LIBRARY.search(text)
    if not found:
        return None
    name = next(filter(None, found.groupdict().values()))
    if "?" in name:
        return Diagnosis("PK601", f"MinGW's linker can't open {name}: it only knows the letters of Windows' code page, "
                                  "and that path has others (the ?)", [
            fix_hint("a folder with a plain name for what is in there    (CONAN_HOME moves Conan's packages)"),
            fix_hint("or Windows' UTF-8 code page: Region > Administrative > Change system locale > Beta: Use "
                     "Unicode UTF-8")])
    return Diagnosis("PK601", f"the linker finds no library {short_path(name)}", [
        fix_hint("when deps.json has the package, link it by its name there: pk_create_library(... DEPS_PRIVATE NAME), "
                 "pk_create_app(... DEPS NAME)"),
        fix_hint("otherwise 'pk dep add' the package that has it, install the system's (its -dev or -devel package), "
                 "or check the spelling")])


# A crash of the compiler or another tool, in the words of GCC, Clang, cl.exe, the shell, Make, Ninja and samurai
SIGNAL = r"(?:Segmentation fault|Bus error|Illegal instruction)"
CRASH = re.compile(r"internal compiler error: (?!Killed)|PLEASE (?:submit|ATTACH)|\bfatal error C1001\b"
                   rf"|unable to execute command: {SIGNAL}|terminated with signal (?:4|7|10|11)\b"
                   rf"|^(?:\S*sh: .*|make(?:\[\d+\])?: \*\*\* \[.*\] )?{SIGNAL}(?: \(core dumped\))?$"
                   r"|^FAILED: \[code=(?:132|135|138|139|3221225477)\] "
                   r"|^ninja: job terminated due to signal (?:4|7|10|11):", re.MULTILINE)


@reader("build", order=28)
def crashed(text: str, context: Context) -> Optional[Diagnosis]:
    found = CRASH.search(text)
    if not found:
        return None
    compiler = re.match("internal|PLEASE|fatal|unable", found.group(0))
    target = str(context.get("target") or "")
    return Diagnosis("PK609", ("the compiler" if compiler else "a program the build runs") + " crashed"
                     + (f" making {target}" if target else ""), [
        fix_run(["pk", "build", "-j1"], "one at a time: a crash that is gone then was the machine's memory"),
        fix_hint("the same crash again: another version of the compiler, or another one    (pk build --toolchain=NAME)"
                 if compiler else "the same crash again: 'pk build -v' shows the command, run it by itself")])


# An option the compiler doesn't take. GCC, its cc1, Clang and cl.exe say so without a file and line
DRIVER = r"(?:\S*(?:cc1\w*|g\+\+|gcc|c\+\+|cc|clang(?:\+\+|-cl)?)(?:-[\d.]+)?(?:\.exe)?|<command-line>)"
OPTION = re.compile(rf"^{DRIVER}: (?:fatal )?error: (?P<gcc>(?:'-|(?:unrecogni[sz]ed|unknown|unsupported|invalid) "
                    r"|bad value|missing argument|command-line option|\S+ redefined)[^\n]*)"
                    r"|^error: (?P<clang>unknown warning option [^\n]*)"
                    r"|^cl : Command line error (?P<cl>[^\n]+)", re.MULTILINE)


@reader("build", order=29)
def bad_option(text: str, context: Context) -> Optional[Diagnosis]:
    found = OPTION.search(text)
    if not found:
        return None
    return Diagnosis("PK600", f"the compiler refuses an option: {next(filter(None, found.groups()))}", [
        fix_hint("take it out where it is given: the target's options in its CMakeLists.txt, CMAKE_CXX_FLAGS in a "
                 "preset or profile, or CXXFLAGS in the environment"),
        fix_hint("or build with a compiler that has it    (pk build --toolchain=NAME)")])


# One name defined in two places: ld, lld and mold, Apple's ld, link.exe
TWICE = (re.compile(r"^(?:\S*ld(?:\.\w+)*: )?(?P<one>\S.*?): multiple definition of [`'](?P<name>.+?)'; "
                    r"(?P<two>\S.*?): first defined here", re.MULTILINE),
         re.compile(r"duplicate symbol: (?P<name>[^\n]+)\n>>> defined at (?P<one>[^\n]+)\n(?:>>>  [^\n]*\n)?"
                    r">>> defined at (?P<two>[^\n]+)"),
         re.compile(r"mold: error: duplicate symbol: (?P<one>\S+): (?P<two>\S+): (?P<name>[^\n]+)"),
         re.compile(r"duplicate symbol '(?P<name>[^'\n]+)' in:\s+(?P<one>\S+)\s+(?P<two>\S+)"),
         re.compile(r"(?P<one>\S+) : error LNK2005: \"?(?P<name>[^\"\n]+?)\"?(?: \(\?[^\n]*?\))? already defined in "
                    r"(?P<two>\S+)"))


SOURCE = r"\.(?:c|cc|cpp|cxx|m|mm|h|hpp|hxx|ipp)):(\d+)"


def source_of(place: str) -> str:
    """The source file in what a linker calls a place: FILE:LINE, or an object CMake named after its source."""
    slashed, project = place.replace("\\", "/"), re.escape(os.getcwd().replace("\\", "/") + "/")
    found = (re.search(f"(?i:{project})([^:\n]+?" + SOURCE, slashed)  # its folder can have spaces in its name
             or re.search(r"((?:(?<![\w.])[A-Za-z]:)?[^\s:()]+" + SOURCE, place))
    if found:  # line 0: lld-link doesn't know it
        return short_path(found.group(1)) + (f":{found.group(2)}" if found.group(2) != "0" else "")
    found = re.search(r"(?:^|[\s(])(?P<folder>[^\s()]*?/)?CMakeFiles/[^/]+\.dir/(?P<source>\S+?)\.o(?:bj)?\b", slashed)
    if not found:
        return place.split("(")[0].rstrip(":")
    # the build tree has the project's folders in it: apps/CMakeFiles/demo_app.dir/demo/main.cpp.o
    whole = (found.group("folder") or "") + found.group("source")
    return whole if os.path.isfile(whole) else found.group("source")


# What an older binutils says about a newer Clang's debug information, in the middle of its other messages
DWARF = re.compile(r"\S*\bld(?:\.\w+)*: DWARF error: [^\n]*\n?")


@reader("build", order=48)
def defined_twice(text: str, context: Context) -> Optional[Diagnosis]:
    text = DWARF.sub("", text)
    found = next(filter(None, (pattern.search(text) for pattern in TWICE)), None)
    if not found:
        return None
    name, places = found.group("name").strip(), [source_of(found.group("one")), source_of(found.group("two"))]
    if name.lstrip("_") in ("main", "WinMain"):
        extra = next((place for place in places if not os.path.basename(place).startswith("main.")), places[0])
        fix = f"a program has one main(): {extra}'s belongs in an app of its own (apps/NAME/), or goes"
    else:
        fix = "keep one of them; what is defined in a header needs 'inline' in front of it"
    return Diagnosis("PK601", f"{name} is defined twice: in {places[0]} and in {places[1]}", [fix_hint(fix)])


@reader("build", order=50)
def link_error(text: str, context: Context) -> Optional[Diagnosis]:
    match = (re.search(r"undefined reference to [`'](.+?)'", text)
             or re.search(r"unresolved external symbol \"?([^\"\n]+?)\"?(?: \(\?[^\n]*?\))? referenced", text)
             or re.search(r"Undefined symbols for architecture \S+:\s*\"(.+?)\"", text)
             or re.search(r"undefined symbol: (.+)", text))  # lld's (the BSDs' linker) and mold's
    if not match:
        return None
    used = re.search(r"in function [`'](?P<name>.+?)'|>>> referenced by (?P<file>.+?)(?: \((?P<path>.+)\))?$", text,
                     re.MULTILINE)
    where = ""
    if used:
        where = used.group("name") or source_of(used.group("path") or used.group("file"))
        if used.group("path") and not is_relative(where):  # not the project's
            where = used.group("file")
    why = f"nothing defines {match.group(1)}" + (f" (used in {where})" if where else "")
    return Diagnosis("PK601", why, [fix_hint("define it, add the source file that defines it to the target, or "
                                             "link the library that has it")])


@reader("build", order=60)
def missing_header(text: str, context: Context) -> Optional[Diagnosis]:
    match = (re.search(r"fatal error: ([^\s:]+): No such file or directory", text)
             or re.search(r"fatal error: '([^']+)' file not found", text)
             or re.search(r"C1083: Cannot open include file: '([^']+)'", text))
    if not match:
        return None
    where = ERROR.match(text[text.rfind("\n", 0, match.start()) + 1:].split("\n", 1)[0])
    at = f" ({short_path(where.group('file') or where.group('mfile'))}:{where.group('line') or where.group('mline')})" \
        if where else ""
    return Diagnosis("PK602", f"no header {match.group(1)} on the include path{at}", [
        fix_hint("when deps.json has the package, link it to the target that includes it: "
                 "pk_create_library(... DEPS_PUBLIC NAME) if a public header includes it, else DEPS_PRIVATE; "
                 "pk_create_app(... DEPS NAME)"),
        fix_hint("otherwise 'pk dep add' the package that has it, or check the spelling")])


# libstdc++'s and libc++'s own headers, and the lines of an error that name a place
LIBRARY = re.compile(r"[\\/]include[\\/]c\+\+[\\/](?P<version>v1|\d+)[^\\/]*[\\/]")
PLACE = re.compile(r"^((?:[A-Za-z]:)?[^\s:][^:\n]*):\d+:\d+: +(?:(?:fatal )?error|note|required)\b", re.MULTILINE)


@reader("build", order=65)
def library_too_new(text: str, context: Context) -> Optional[Diagnosis]:
    """Clang 14 with GCC 14's library as C++23: the compiler can't even read
    the library's headers. A template used wrongly also fails in them, but
    then a note names the line of the project that used it."""
    places = PLACE.findall(text)
    if not places or not all(LIBRARY.search(place) for place in places):
        return None
    from .. import standards

    version = LIBRARY.search(places[0]).group("version")  # type: ignore[union-attr]
    library = "libc++" if version == "v1" else f"libstdc++ {version}"
    wanted = standards.from_cmake(str(context.get("root", "."))) or \
        standards.Standards(standards.DEFAULT_CXX, standards.DEFAULT_C)
    fixes = []
    if wanted.cxx in standards.CXX_STANDARDS[1:]:
        older = standards.CXX_STANDARDS[standards.CXX_STANDARDS.index(wanted.cxx) - 1]
        fixes.append(fix_run(["pk", "std", older], f"C++{older}, which needs less of the library"))
    fixes.append(fix_hint(f"a compiler as new as {library}    (pk build --toolchain=NAME picks one)"))
    return Diagnosis("PK401", f"this compiler can't compile the headers of its own C++ library, {library}, as "
                              f"C++{wanted.cxx}", fixes)


class First(NamedTuple):
    """The first error of a build. `mine` is the project's own FILE:LINE it comes from, when it is in a header of
    the system's or a package's: the line that uses a template of it wrongly, or that includes it."""
    file: str
    line: str
    message: str
    mine: str


FILE = r"^(?P<file>(?:[A-Za-z]:)?[^\s:][^:]*?)(?::(?P<line>\d+)(?::\d+)?|\((?P<mline>\d+)(?:,\d+)?\)): +"
# GCC says where a template is used before the error, Clang, clang-cl and MSVC in notes after it
REQUIRED = re.compile(FILE + r"(?:recursively )?required (?:from|by)\b")
NOTED = re.compile(FILE + r"note: (?:in .* (?:requested|required) here$|see (?:the first )?reference to )")
# GCC's list of includes goes from the header to the source, Clang's from the source to the header
INCLUDED = re.compile(r"^(?P<by> +from|In file included from) (?P<file>(?:[A-Za-z]:)?[^\s:][^:]*?):(?P<line>\d+)"
                      r"(?::\d+)?[,:]$")
ANOTHER = re.compile(r"\b(?:error|warning)(?: \w+)?: ")


def own(path: str, context: Context) -> str:
    """`path` as the project calls it, "" when it isn't its own: outside it, or in the build folder."""
    if is_relative(path) and not re.match("[A-Za-z]:", path):
        return path
    build = str(context.get("tree") or "build").replace("\\", "/").split("/")[0]
    for real in (os.path.abspath, os.path.realpath):
        try:
            name = os.path.relpath(real(path), real(str(context.get("root") or "."))).replace(os.sep, "/")
        except (OSError, ValueError):  # another drive
            continue
        if name.split("/")[0] not in ("..", build) and not re.match("[A-Za-z]:", name):
            return name
    return ""


def first_error(text: str, context: Context) -> Optional[First]:
    # MSBuild has the place of a note on a line of its own, and the project's file behind every message
    text = re.sub(r"^ +(\S.*\(\d+(?:,\d+)?\)):\n +", r"\1: note: ", text, flags=re.MULTILINE)
    lines = re.sub(r" \[[^\[\]\n]+\.vcxproj\]$", "", text, flags=re.MULTILINE).splitlines()
    index, found = next(((index, found) for index, found in enumerate(map(ERROR.match, lines)) if found), (0, None))
    if found is None:
        return None
    file = found.group("file") or found.group("mfile")
    if ".." in file and os.path.exists(os.path.normpath(file)):
        file = os.path.normpath(file)
    error = First(file, found.group("line") or found.group("mline"),
                  found.group("message") or found.group("mmessage") or "", "")
    if own(file, context):
        return error
    before, stack = [], []
    for line in reversed(lines[:index]):
        if ANOTHER.search(line) or ": note: " in line:
            break
        before.insert(0, line)
    after = list(itertools.takewhile(lambda line: not ANOTHER.search(line), lines[index + 1:]))
    for line in reversed(lines[:index]):  # GCC doesn't repeat it for a second message about the same header
        include = INCLUDED.match(line)
        if include:
            stack.insert(0, include)
        elif stack:
            break
    if not any(include.group("by").startswith(" ") for include in stack):  # Clang's
        stack.reverse()
    for place in (*map(REQUIRED.match, before), *map(NOTED.match, after), *stack):
        name = own(place.group("file"), context) if place else ""
        if name:
            return error._replace(mine=f"{name}:{place.groupdict()['line'] or place.groupdict().get('mline')}")
    return error


# Apple writes its headers for its own clang. A GCC gets through most of them, with corrected copies of some that were
# made when it was built, and those don't fit the other headers of a newer macOS
APPLE = re.compile(r"/MacOSX[\d.]*\.sdk/(?:usr/include/|System/Library/Frameworks/)(?P<header>.+)")
GCC = re.compile(r"(?:^|/)(?:gcc|g\+\+)(?:-mp)?-(?P<version>\d+)$")


@reader("build", order=66)
def gcc_and_apple(text: str, context: Context) -> Optional[Diagnosis]:
    gcc, error = GCC.search(str(context.get("compiler") or "")), first_error(text, context)
    header = APPLE.search(error.file) if gcc and error else None
    if not gcc or not error or not header:
        return None
    return Diagnosis("PK600", f"GCC {gcc.group('version')} can't compile macOS' own {header.group('header')}"
                              + (f", which {error.mine} includes" if error.mine else "")
                              + f": line {error.line}, {error.message}", [
        fix_run(["pk", "build", "--toolchain=clang"], "Apple's clang, which those headers are made for", rerun=False),
        fix_hint("or a GCC made for this macOS    (brew install gcc)")])


# Visual Studio's C++ library refuses a Clang (or cl.exe) older than itself
STL = re.compile(r"error STL100[01]: Unexpected compiler version, expected (?P<wanted>[^\n\"']+?) or newer")


@reader("build", order=64)
def older_than_visual_studio(text: str, context: Context) -> Optional[Diagnosis]:
    found = STL.search(text)
    if not found:
        return None
    fixes = [fix_hint("a newer LLVM    (winget upgrade LLVM.LLVM), or the clang in Visual Studio's installer"),
             fix_run(["pk", "build", "--toolchain=msvc"], "Visual Studio's own compiler", rerun=False)]
    return Diagnosis("PK401", f"Visual Studio's C++ library needs {found.group('wanted')} or newer, and this compiler "
                              "is older", fixes if "Clang" in found.group("wanted") else
                     [fix_hint("update Visual Studio, so that its compiler and library are of one version")])


@reader("build", order=70)
def compile_error(text: str, context: Context) -> Optional[Diagnosis]:
    error = first_error(text, context)
    if error is None:
        return None
    place, why = f"{short_path(error.file)}:{error.line}", error.message
    if error.mine:
        place, why = error.mine, f"{why}, in {place}"
    file, _, line = place.rpartition(":")
    return Diagnosis("PK600", f"{place}: {why}", [
        fix_hint(f"start at {os.path.basename(file)} line {line}; later errors often follow from the first")])
