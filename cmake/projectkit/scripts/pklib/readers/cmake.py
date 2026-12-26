"""CMake: what configure prints, its errors (also when CMake re-runs during a
build to regenerate the build files) and what 'cmake --install' prints."""

from __future__ import annotations

import os
import re
import sys
from typing import Dict, List, Optional, Tuple

from .. import systems, tools
from ..problems import fix_hint, fix_run, short_path
from . import Context, Diagnosis, LineFilter, documents, excerpt, line_filter, reader

CMAKE = "https://cmake.org/cmake/help/latest"

documents("PK500", f"{CMAKE}/manual/cmake.1.html")
documents("PK501", f"{CMAKE}/variable/CMAKE_LANG_COMPILER.html")
documents("PK502", "https://cmake.org/download/")
documents("PK503", f"{CMAKE}/command/find_package.html")
documents("PK504", f"{CMAKE}/manual/cmake.1.html#cmdoption-cmake-fresh")
documents("PK605", f"{CMAKE}/manual/cmake.1.html#install-a-project")


GIT_CHATTER = ("Cloning into ", "HEAD is now at ", "Updating files:", "Submodule ", "remote: ", "Receiving objects",
               "Resolving deltas", "Note: switching to ")


@line_filter("cmake")
class CMakeFilter(LineFilter):
    """Prints CMake's warnings and what the project's own message() calls say
    (meant to be read); hides the '-- ' status lines, which go to the status
    line, and the error, which is printed with the problem."""

    holds_errors = True

    def line(self, text: str) -> Tuple[bool, str]:
        if text.startswith(("CMake Warning", "CMake Deprecation Warning")):
            self.block = "warning"
            return True, ""
        if text.startswith("CMake Error"):
            self.block = "error"
            return False, ""
        if self.block in ("warning", "error") and (not text.strip() or text.startswith((" ", "\t", "Call Stack"))):
            return self.block == "warning", ""
        if text.startswith(("The following files were removed", "The following files were added")):
            self.block = "glob"  # the globs noticed a change; the error says so when it matters
            return False, ""
        if self.block == "glob" and (not text.strip() or re.match(r"\s+[-+]", text)):
            return False, ""
        if re.match(r"Preset (?:CMake|environment) variables:$", text):
            self.block = "preset"  # which CMake lists again with every --preset
            return False, ""
        if self.block == "preset" and (not text.strip() or text.startswith("  ")):
            return False, ""
        self.block = ""
        if text.startswith("-- "):
            return False, text[3:]
        if text.startswith(GIT_CHATTER):  # FetchContent's git clone, for the fetch manager
            return False, text.strip()
        return bool(text.strip()), ""


@line_filter("cmake-install")
class InstallFilter(LineFilter):
    def line(self, text: str) -> Tuple[bool, str]:
        if text.startswith(("-- Installing: ", "-- Up-to-date: ", "-- Set non-toolchain portion")):
            return False, text[3:]
        if text.startswith("-- Install configuration"):
            return False, ""
        return bool(text.strip()), ""


def error_blocks(text: str, limit: int = 24, first_paragraph: bool = False) -> List[str]:
    """The 'CMake Error' blocks: the heading and its indented lines (only up
    to the first blank line with `first_paragraph`)."""
    blocks: List[str] = []
    inside = False
    for line in text.splitlines():
        if line.startswith("CMake Error"):
            inside = True
            if blocks:
                blocks.append("")
            blocks.append(line)
        elif inside and not line.strip() and first_paragraph and blocks[-1].strip():
            inside = False
        elif inside and (not line.strip() or line.startswith((" ", "\t", "Call Stack"))):
            blocks.append(line)
        else:
            inside = False
    while blocks and not blocks[-1].strip():
        blocks.pop()
    if len(blocks) > limit:
        blocks = blocks[:limit] + [f"... ({len(blocks) - limit} more lines in the log)"]
    return blocks


@excerpt("cmake")
def cmake_excerpt(text: str, context: Context) -> List[str]:
    return error_blocks(text, first_paragraph=True)


def is_kit_file(path: str) -> bool:
    return "projectkit/" in path.replace("\\", "/")


def first_error(text: str) -> Tuple[str, str]:
    """(where, what) of the first 'CMake Error'. `where` is the first place
    in the call stack outside the kit, so the line of your CMakeLists.txt
    that called the kit, not the kit's own message(); `what` is the message
    on one line, without the kit's "'pk_create_library' (func): " prefix."""
    lines = text.splitlines()
    start = next((index for index, line in enumerate(lines) if line.startswith("CMake Error")), -1)
    if start < 0:
        return "", ""
    heading = re.match(r"CMake Error(?: at (.+?):(\d+) \(([^)]*)\))?:?\s*(.*)$", lines[start])
    frames = [(heading.group(1), heading.group(2), heading.group(3))] if heading and heading.group(1) else []
    message: List[str] = [heading.group(4)] if heading and heading.group(4) else []
    in_stack = False
    for line in lines[start + 1:]:
        if line.startswith("Call Stack"):
            in_stack = True
        elif not line.strip():
            if in_stack:
                break
        elif not line.startswith((" ", "\t")):
            break
        elif in_stack:
            frame = re.match(r"\s+(.+?):(\d+) \(([^)]*)\)\s*$", line)
            if frame:
                frames.append((frame.group(1), frame.group(2), frame.group(3)))
        else:
            message.append(line.strip())
    what = re.sub(r"^'(\w+)' \(func\):\s*", r"\1: ", " ".join(message)).strip()
    own = next((frame for frame in frames if not is_kit_file(frame[0])), frames[0] if frames else None)
    where = f"{short_path(own[0])}:{own[1]} ({own[2]})" if own else ""
    return where, what


def glob_changes(text: str) -> Tuple[List[str], List[str]]:
    """The files CMake's globs found removed and added since the last
    configure (its 'GLOB mismatch!' report)."""
    removed: List[str] = []
    added: List[str] = []
    target: Optional[List[str]] = None
    for line in text.splitlines():
        if line.startswith("The following files were removed"):
            target = removed
        elif line.startswith("The following files were added"):
            target = added
        elif target is not None and re.match(r"\s+[-+]", line):
            target.append(short_path(line.strip()[1:]))
        else:
            target = None
    return removed, added


def program_fix(tool: str) -> Dict[str, object]:
    argv = tools.python_install(tool)
    return fix_run(argv, f"installs the newest {tool}") if argv else fix_hint(f"pipx install {tool}")


def compiler_hint() -> str:
    return systems.hint("gcc") + ("    (or Visual Studio's Build Tools)" if sys.platform == "win32" else "")


def tools_words(said: List[str]) -> Tuple[str, List[str]]:
    """What the compiler and the linker said in a test build of CMake's, without the commands around it: the line
    that says what is wrong, and all of them."""
    words = [line for line in map(str.strip, said) if line and " -o " not in line and not re.match(
        r"It fails with|is not able|Change Dir|Run Build|FAILED|\[\d+/\d+\]|ninja: build stopped", line)]
    error = next((line for line in words
                  if re.search(r"error|fatal|cannot |not found|denied|No such|\*\*\*|license", line)), "")
    return error, words if len(words) > 1 else []


def no_lto(text: str, said: str) -> Diagnosis:
    """check_ipo_supported() failed. Its output is wrapped like a message: a paragraph for every line."""
    error, _ = tools_words([" ".join(part.split()) for part in re.split(r"\n\s*\n", said)])
    kind = "clang" if re.search(r"CXX compiler identification is \w*Clang", text) else "gcc"
    fixes = [fix_hint("pk build --no-lto")]
    if "LLVMgold" in said:
        fixes.insert(0, fix_hint("install the package with LLVMgold.so, clang's plugin for the linker (llvm-gold), or "
                                 "lld and set LDFLAGS=-fuse-ld=lld"))
    return Diagnosis("PK300", f"{kind} can't link with --lto here{': ' + error if error else ''}", fixes, [])


def broken_compiler(language: str, compiler: str, said: str) -> Diagnosis:
    """CMake's own test program doesn't compile."""
    error, words = tools_words(said.splitlines())
    flags = [name for name in ("CFLAGS", "CXXFLAGS", "CPPFLAGS", "LDFLAGS") if os.environ.get(name)]
    if re.search(r"xcrun: error|active developer path|No developer tools", said):
        cause = "xcode-select --install    (Apple's command line tools: an update of macOS can remove them)"
    elif "Xcode license" in said:
        cause = "sudo xcodebuild -license accept"
    elif flags:
        cause = f"check {', '.join(f'{name}={os.environ[name]}' for name in flags)} in the environment, or unset it"
    else:
        cause = f"install the compiler again, a part of it is missing: {compiler_hint()}"
    return Diagnosis("PK501", f"the {language} compiler {short_path(compiler)} can't build an empty program"
                              f"{': ' + error if error else ''}", [fix_hint(cause)], words)


KINDS = {"GNU": "gcc", "Clang": "clang", "AppleClang": "apple-clang"}


def old_compiler(text: str, language: str, value: str, context: Context) -> Diagnosis:
    """The compiler has no flag for the project's C++ or C standard."""
    from .. import standards

    label = f"C++{value}" if language == "CXX" else f"C{value}"
    named = re.search(rf"The {language} compiler identification is (\w+) (\d+)", text)
    kind = KINDS.get(named.group(1), "") if named else ""
    fixes: List[Dict[str, object]] = []
    if named and kind:
        wanted = standards.from_cmake(str(context.get("root", "."))) or \
            standards.Standards(standards.DEFAULT_CXX, standards.DEFAULT_C)
        fits = standards.newest_for(kind, int(named.group(2)), wanted)
        if fits != wanted:
            fixes.append(fix_run(["pk", "std", fits.cxx, fits.c], f"the newest standards {kind} {named.group(2)} has"))
        need = standards.MINIMUMS[kind]["cxx" if language == "CXX" else "c"].get(value)
        fixes.append(fix_hint(f"a newer compiler{f': {label} needs {kind} {need} or newer' if need else ''}    "
                              "(pk build --toolchain=NAME picks one)"))
        return Diagnosis("PK401", f"{kind} {named.group(2)} has no {label}", fixes,
                         docs=(f"{CMAKE}/prop_tgt/{language}_STANDARD.html",))
    return Diagnosis("PK401", f"this compiler has no {label}, or this CMake doesn't know its flag for it",
                     [fix_hint("pk std CXX C    (older standards)"), fix_hint("a newer compiler or CMake")],
                     docs=(f"{CMAKE}/prop_tgt/{language}_STANDARD.html",))


def no_modules(file: str, needs: List[str]) -> Diagnosis:
    """A C++ module, and something here is too old for one: Modules.cmake says what."""
    fixes: List[Dict[str, object]] = []
    for need in needs:
        if need.startswith("CMake"):
            fixes.append(program_fix("cmake"))
        elif need.startswith("C++20"):
            fixes.append(fix_run(["pk", "std", "20"], "C++20 for the project"))
        elif need.startswith("GCC"):
            newer = [*(f"gcc-{number}" for number in range(20, 13, -1)),
                     *(f"clang-{number}" for number in range(26, 15, -1))]
            found = next((name for name in newer if tools.find(name)), "")
            fixes.append(fix_run(["pk", "configure", f"--toolchain={found}"], "a compiler here that has them")
                         if found else
                         fix_hint("a newer compiler    (pk build --toolchain=NAME picks one)"))
        elif need.startswith("Ninja or"):
            fixes.append(fix_run(["pk", "configure", "-G", "Ninja"], "Ninja for this build tree"))
        else:
            fixes.append(program_fix("ninja"))
    return Diagnosis("PK508", f"{file} is a C++ module, which needs {', and '.join(needs)}", fixes)


# What git, curl (CMake's downloads) and vcpkg say when a server can't be reached
UNREACHABLE = re.compile(r"Could not resolve (?:host|proxy)|Couldn't (?:resolve|connect)"
                         r"|Failed to connect to|Could not connect to"
                         r"|Connection (?:timed out|refused|reset)|Operation timed out"
                         r"|Timeout was reached|Network is unreachable|Temporary failure in name resolution"
                         r"|CONNECT tunnel failed|from proxy after CONNECT|Proxy Authentication Required",
                         re.IGNORECASE)
CERTIFICATE = re.compile(r"SSL certificate problem|certificate verif(?:y|ication) failed|local issuer certificate"
                         r"|SSL peer certificate|CERT_TRUST|SEC_E_UNTRUSTED_ROOT", re.IGNORECASE)


@reader("configure", order=40)
@reader("deps", order=60)
def no_network(text: str, context: Context) -> Optional[Diagnosis]:
    # not from a warning or a status line, which a configure that fails on something else can have too
    text = re.sub(r"^CMake (?:Deprecation )?Warning.*?(?=^CMake |^-- |\Z)|^-- [^\n]*$", "", text,
                  flags=re.MULTILINE | re.DOTALL)
    flat = re.sub(r"\s+", " ", text)
    found = CERTIFICATE.search(flat) or UNREACHABLE.search(flat)
    if not found or "Unable to connect to remote" in flat:  # that one is Conan's, which says which remote
        return None
    hosts = re.findall(r"https?://(?:[^/@\s]*@)?([\w.-]+)", flat[:found.end()])
    host = hosts[-1] if hosts else "the server"
    if CERTIFICATE.search(flat):
        why = f"{host} answered with a certificate this machine doesn't trust: a proxy between you and it has its own"
        fixes = [fix_hint("git config --global http.sslCAInfo FILE.pem    (the proxy's certificate, from who runs it)"),
                 fix_hint("SSL_CERT_FILE=FILE.pem in the environment    (CMake's own downloads)")]
    else:
        why = f"no connection to {host}"
        fixes = [fix_hint("check the network, or HTTPS_PROXY when there is a proxy, then run the command again")]
    return Diagnosis("PK402", why, fixes, docs=("kit:PK_DEP.md#behind-a-proxy-offline-or-with-a-mirror",))


# CMake deletes its own files in a tree that has no cache yet, also those of another CMake in there
@reader("configure", order=45)
def two_at_once(text: str, context: Context) -> Optional[Diagnosis]:
    if "CMake Error: This should not have happened." not in text:
        return None
    return Diagnosis("PK500", "another CMake configured this build tree at the same time: that of an IDE, or of a "
                              "build that was stopped a moment ago", [
        fix_run(["pk", "build"], "again, once the other one is done"),
        fix_run(["pk", "configure", "--reset"], "when that doesn't help")])


@reader("configure", order=50)
@reader("build", order=10)
def cmake_errors(text: str, context: Context) -> Optional[Diagnosis]:
    if "CMake Error" not in text and context.get("step") == "build":
        return None  # CMake did not re-run in this build
    details = context.get("excerpt") if context.get("tool") == "cmake" else error_blocks(text, first_paragraph=True)

    match = re.search(r"No CMAKE_(C|CXX)_COMPILER could be found", text)
    if match:
        language = "C++" if match.group(1) == "CXX" else "C"
        fixes = [fix_hint(compiler_hint()), fix_run(["pk", "configure", "--reset"], "after installing it")]
        if os.name == "nt":
            from .. import msvc

            if msvc.installations():
                fixes.insert(0, fix_run(["pk", "build", "--toolchain=msvc"], "with the Visual Studio that is here"))
            elif tools.find("gcc") and not tools.yours("gcc"):  # winget's, say: only new terminals have it
                fixes.insert(0, fix_hint(f"open a new terminal: {tools.find('gcc')} is installed, and not on this "
                                         "one's PATH"))
        return Diagnosis("PK501", f"CMake found no {language} compiler", fixes, details,
            (f"{CMAKE}/variable/CMAKE_LANG_COMPILER.html",))

    # LLVM's clang on a Windows without Visual Studio: it has no libraries of its own
    if re.search(r"No CMAKE_RC_COMPILER could be found|could not open '(?:libcmtd?|msvcrtd?|oldnames|kernel32)\.lib'",
                 text, re.IGNORECASE) and re.search(r"compiler identification is Clang", text):
        return Diagnosis("PK501", "this clang builds with Visual Studio's libraries and the Windows SDK, and they are "
                                  "not here", [
            fix_hint("winget install Microsoft.VisualStudio.2022.BuildTools    (then add 'Desktop development with "
                     "C++' in its installer)"),
            fix_hint("or a compiler that brings its own, from MSYS2: pacman -S mingw-w64-ucrt-x86_64-clang (or -gcc)")],
            details)

    # CC=clang and no CXX: CMake takes the g++ it finds for C++
    if re.search(r"current\s+configuration\s+mixes\s+Clang\s+and", text):
        return Diagnosis("PK501", "C and C++ got two compilers that don't go together on Windows: CC or CXX names one, "
                                  "and CMake found the other itself", [
            fix_hint("pk build --toolchain=NAME    (clang, gcc or msvc: it sets both)"),
            fix_hint("or set both CC and CXX, or neither")], details)

    match = re.search(r"The (\S+) compiler\s+\"([^\"]+)\"\s+is not able to compile a simple test program\.(.*?)"
                      r"CMake will not be able to correctly generate", text, re.DOTALL)
    if match:
        return broken_compiler(match.group(1), match.group(2), match.group(3))

    match = re.search(r"_LTO\s+is\s+on\s+but\s+this\s+toolchain\s+cannot\s+do\s+it:(.*?)(?:Call Stack|\Z)", text,
                      re.DOTALL)
    if match:
        return no_lto(text, match.group(1))

    match = re.search(r"This toolchain cannot build with\s+(\S+);\s+the\s+runtime\s+library\s+is", text)
    if match:
        from .compilers import runtime_fixes

        kind = "clang" if re.search(r"CXX compiler identification is \w*Clang", text) else "gcc"
        if match.group(1).startswith("/"):
            kind = "clang-cl" if kind == "clang" else "msvc"
        return Diagnosis("PK300", f"{kind}'s runtime library for {match.group(1)} is not installed",
                         runtime_fixes(kind, "sanitize" in match.group(1)), details)

    if re.search(r"GCC\s+has\s+no\s+sanitizers\s+on\s+Windows", text):
        return Diagnosis("PK300", "GCC has no sanitizers on Windows",
                         [fix_hint(line) for line in systems.sanitizer_hints()], details)

    match = re.search(r"The current compiler \((\w+)\)\s+cannot\s+link\s+libFuzzer", text)
    if match:
        return Diagnosis("PK300", f"this compiler ({match.group(1)}) has no libFuzzer",
                         [fix_hint(line) for line in systems.fuzzer_hints(match.group(1))]
                         + [fix_hint("pk test    (the inputs that are there, with any compiler)")], details)

    match = re.search(r"'([^']+)'\s+is\s+a\s+benchmark,\s+and\s+the\s+project\s+has\s+nothing", text)
    if match:
        return Diagnosis("PK503", f"{' '.join(match.group(1).split())} is a benchmark, and the project has nothing to "
                         "measure it with", [
                             fix_run(["pk", "dep", "add", "benchmark"], "Google Benchmark"),
                             fix_hint("or a main() of its own in the file: pk takes the time of the whole program")],
                         docs=("kit:PK.md#benchmarks",))

    match = re.search(r'requires the language dialect\s+"(CXX|C)(\d+)"', text)
    if match:
        return old_compiler(text, match.group(1), match.group(2), context)

    match = re.search(r"Running\s+'([^']+)'\s+'--version'\s+failed with:\s+(\S[^\n]*)", text)
    if match:
        tool = re.sub(r"\.exe$", "", os.path.basename(match.group(1)))
        fixes = [program_fix("ninja")] if tool == "ninja" else [fix_hint(f"install {tool} again")]
        return Diagnosis("PK300", f"{match.group(1)} is there but does not run: {match.group(2).strip()}", fixes,
                         details)

    match = re.search(r"has\s+a\s+C\+\+\s+module,\s+(\S+)\.\s+That\s+needs,\s+or\s+newer:\s*\n"
                      r"((?: +\S[^\n]*\n)+)", text)
    if match:
        return no_modules(match.group(1), [line.strip() for line in match.group(2).splitlines()])

    match = re.search(r"CMake (\d+\.\d+(?:\.\d+)?) or higher is required\.\s+You are running version (\S+)", text)
    if match:
        return Diagnosis("PK502", f"the project needs CMake {match.group(1)}, this one is {match.group(2)}",
                         [program_fix("cmake")], details)

    match = (re.search(r'Could not find a package configuration file provided by\s+"([^"]+)"', text)
             or re.search(r'By not providing "Find([^"]+)\.cmake"', text))
    if match:
        name = match.group(1)
        where = re.search(r"CMake Error at ((?:[A-Za-z]:)?[^:\n]+:\d+) \(find_package\)", text)
        why = f"find_package({name}) found nothing{' at ' + where.group(1) if where else ''}"
        from .. import managers

        if managers.read(str(context.get("root", "."))) == "system":
            fixes = [fix_hint(f"install {name} with the system's package manager, development files included "
                              "(apt, dnf, pacman, MSYS2's pacman, brew)"),
                     fix_run(["pk", "dep", "switch", "fetch"], "or let CMake fetch the packages QCDX knows",
                             rerun=False)]
        else:
            fixes = [fix_hint(f"pk dep add the package that provides {name}"),
                     fix_hint("or install the system package with its development files")]
        return Diagnosis("PK503", why, fixes, details, (f"{CMAKE}/command/find_package.html",))

    match = re.search(r"SHA256 hash of\s+(.+?)\s+does not match expected value\s+expected:\s*'(\w+)'\s+"
                      r"actual:\s*'(\w+)'", text)
    if match:
        name = re.search(r"fc-stamp/([^/\s]+)/", text)
        package = name.group(1) if name else "a package"
        return Diagnosis("PK507", f"the archive for {package} is not the one deps.json pins", [
            fix_hint(f"check its \"url\" in deps.json; when the new archive is right, set \"sha256\": "
                     f"\"{match.group(3)}\""),
            fix_run(["pk", "configure", "--reset"], "then configure again")], details,
            ("kit:PK_DEP.md#package-managers",))

    if re.search(r"does not match the source|Does not match the generator used previously"
                 r"|is different than the directory", text):
        return Diagnosis("PK504", "the build tree was configured from somewhere else", [
            fix_run(["pk", "configure", "--reset"], "configure it fresh")], details)

    # CMake before 4 has no quotes around it, and goes on in the next line at a space in a long one
    match = re.search(r"Could not find toolchain file:\s*(?:\"([^\"]+)\"|(\S[^\n]*(?:\n +\S[^\n]*)*))", text)
    file = " ".join((match.group(1) or match.group(2)).split()) if match else ""
    if file and file == os.environ.get("CMAKE_TOOLCHAIN_FILE"):
        return Diagnosis("PK202", f"the environment variable CMAKE_TOOLCHAIN_FILE names {file}, which is not there",
                         [fix_hint("unset CMAKE_TOOLCHAIN_FILE    (or point it at the file)")], details)
    if file:
        return Diagnosis("PK505", f"{short_path(file)} does not exist", [
            fix_run(["pk", "deps", "--update"], "install the dependencies again, which writes it")], details)

    # after the toolchain file: without that CMake finds no build program either
    if "CMake was unable to find a build program corresponding to" in text:
        name = re.search(r'corresponding to\s+"([^"]+)"', text)
        generator = name.group(1) if name else "the generator"
        from .. import generators

        tool = generators.tool(generator) or "its build tool"
        fixes = [program_fix("ninja")] if tool == "ninja" else [fix_hint(f"install {tool}")]
        if tool == "ninja" and tools.find("make"):
            fixes.append(fix_run(["pk", "build", "-G", "make"], "build with make instead", rerun=False))
        return Diagnosis("PK300", f"{generator} needs {tool}, which is not on PATH", fixes, details)

    match = re.search(r"need (xmake), and it\s+is\s+not\s+on\s+PATH|and (git)\s+is\s+not\s+on\s+PATH", text)
    if match:
        tool = match.group(1) or match.group(2)
        fix = program_fix(tool)
        if tool == "xmake" and sys.platform.startswith("linux"):  # few distributions have a package of it
            fix = fix_hint("curl -fsSL https://xmake.io/shget.text | bash    (xmake's installer)")
        return Diagnosis("PK300", f"a package's manager needs {tool}, which is not on PATH", [fix], details)

    where, what = first_error(text)
    removed, _added = glob_changes(text)
    noticed = f"; since the last build these were removed: {', '.join(removed)}" if removed else ""

    match = re.search(r"(Sources|Public headers) are required\s+when\s+the\s+'(REQUIRE_\w+)'\s+option", text)
    if match:
        files = "source files" if match.group(1) == "Sources" else "public headers"
        command = where.rsplit("(", 1)[-1].rstrip(")") if "(" in where else "the target"
        place = where.split(" (")[0] or "?"
        fixes = [fix_hint(f"git restore {' '.join(removed)}    (when deleting them was a mistake)")] if removed else []
        fixes += [fix_hint(f"add {'a .cpp' if files == 'source files' else 'a header'} where the target looks "
                           "for its files"),
                  fix_hint(f"remove {match.group(2)} from {place} when the target really has none")]
        return Diagnosis("PK506", f"{command} at {place} needs {files} ({match.group(2)}) and found none{noticed}",
                         fixes, details)

    if "CMake Error" not in text:
        return None
    match = re.search(r"No sources found for '([^']+)' in (?:no 'SOURCE_DIR'|its folders)", what)
    if match:
        return Diagnosis("PK506", f"{where}: {match.group(1)} has no source files", [
            fix_hint(f"pk_create_app(NAME {match.group(1)} DEFAULT_DIRS)    (takes what is in its own folder)"),
            fix_hint("or name them: SOURCES a.cpp b.cpp, SOURCE_DIR folder")], details)
    place = re.match(r"(?:(?:Error (?:in cmake code )?)?at )?(?P<file>(?:[A-Za-z]:)?[^:\n]+):(?P<line>\d+)",
                     where or what)
    fixes = [fix_hint("pk configure --reset    (when the build tree itself is the problem)")]
    if place and not is_kit_file(place.group("file")) and "CMakeFiles" not in place.group("file"):
        file, line = short_path(place.group("file")), place.group("line")
        fixes = [fix_hint(f"correct {file} line {line}")]
        if re.match(r"CMake Error at [^\n]*projectkit/Dependencies\.cmake:", text[text.index("CMake Error"):]):
            fixes = [fix_hint(f"correct deps.json, or the call in {file} line {line}    (PK_DEP.md)")]
        if re.search(r'"(?:<<<<<<<|=======|>>>>>>>)', what):
            fixes = [fix_hint(f"settle the merge conflict in {file}: keep what is right, and delete its <<<<<<<, "
                              "======= and >>>>>>> lines")]
    return Diagnosis("PK500", f"{where + ': ' if where else ''}{what}{noticed}", fixes, error_blocks(text))
