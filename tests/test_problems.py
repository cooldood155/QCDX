"""The error catalog (pklib/problems.py), the readers that explain each
tool's output and pick what quiet steps print (pklib/readers/), and 'pk fix'
/ 'pk explain'."""

import json
import os
import re
import sys
import time

import pytest

from conftest import ROOT, requires_git

sys.path.insert(0, str(ROOT / "cmake" / "projectkit" / "scripts"))

from pklib import problems as P  # noqa: E402
from pklib import readers, steps, systems  # noqa: E402

KIT_DOCS = ROOT / "cmake" / "projectkit" / "docs"

CONAN_CSTD = """\
detect_api: Found cc=gcc-13.3.0
ERROR: Error while processing 'profile.py' plugin, line 14
\t_check_correct_cstd(settings)
while calling '_check_correct_cstd', line 45
\tConanException: The provided compiler.cstd=23 is not supported by gcc 13. Supported values are: ['99', 'gnu99', \
'11', 'gnu11', '17', 'gnu17']
"""

CMAKE_FIND_PACKAGE = """\
-- demo: library 'demo' detected as COMPILED
CMake Error at CMakeLists.txt:54 (find_package):
  By not providing "FindFooBarLib.cmake" in CMAKE_MODULE_PATH this project
  has asked CMake to find a package configuration file provided by
  "FooBarLib", but CMake did not find one.

  Could not find a package configuration file provided by "FooBarLib" with
  any of the following names:


-- Configuring incomplete, errors occurred!
"""

NINJA_COMPILE = """\
[0/2] Re-checking globbed directories...
[1/4] Building CXX object src/CMakeFiles/demo.dir/demo/other.cpp.o
src/demo/other.cpp:3:9: warning: unused variable 'z' [-Wunused-variable]
[2/4] Building CXX object src/CMakeFiles/demo.dir/demo/core.cpp.o
FAILED: [code=1] src/CMakeFiles/demo.dir/demo/core.cpp.o
/usr/bin/c++ -DDEMO -I/demo/include -std=c++23 -o src/CMakeFiles/demo.dir/demo/core.cpp.o -c /demo/src/demo/core.cpp
/demo/src/demo/core.cpp: In function 'int broken()':
/demo/src/demo/core.cpp:16:23: error: 'undefined_thing' was not declared in this scope
   16 | int broken() { return undefined_thing; }
      |                       ^~~~~~~~~~~~~~~
ninja: build stopped: subcommand failed.
"""

NINJA_LINK = """\
[4/5] Linking CXX executable bin/demo
FAILED: [code=1] bin/demo
: && /usr/bin/c++ -m64 -g apps/main.cpp.o -o bin/demo lib/libdemo.a && :
/usr/bin/ld: lib/libdemo.a(core.cpp.o): in function `user()':
/demo/src/demo/core.cpp:17:(.text._Z4userv+0x9): undefined reference to `missing_def()'
collect2: error: ld returned 1 exit status
ninja: build stopped: subcommand failed.
"""

CTEST = """\
Test project /demo/build/native-debug
    Start 1: core_works
1/2 Test #1: core_works .......................   Passed    0.01 sec
    Start 2: core_breaks
2/2 Test #2: core_breaks ......................***Failed    0.02 sec
tests_core.cpp:12: FAILED:
  REQUIRE( demo::answer() == 42 )

50% tests passed, 1 tests failed out of 2

Total Test time (real) =   0.03 sec

The following tests FAILED:
\t  2 - core_breaks (Failed)
Errors while running CTest
"""


# Evan's MinGW link of an app without main(), on Windows
MINGW_NO_MAIN = """\
[1/2] Linking CXX executable bin\\incremental.exe
FAILED: [code=1] bin/incremental.exe
C:\\WINDOWS\\system32\\cmd.exe /C "cd . && C:\\msys64\\ucrt64\\bin\\x86_64-w64-mingw32-g++.exe -m64 -g \
apps/CMakeFiles/incremental_app.dir/incremental/main.cpp.obj \
apps/CMakeFiles/incremental_app.dir/__/generated/incremental/app_paths.cpp.obj \
-o bin\\incremental.exe lib/libincremental.a"
C:/msys64/ucrt64/bin/../lib/gcc/x86_64-w64-mingw32/16.2.0/../../../../x86_64-w64-mingw32/bin/ld.exe: \
C:/msys64/ucrt64/lib/libmingw32.a(lib64_libmingw32_a-crtexewin.o): in function `main':
D:/W/B/src/mingw-w64/mingw-w64-crt/crt/crtexewin.c:62:(.text.startup+0xc6): undefined reference to `WinMain'
collect2.exe: error: ld returned 1 exit status
ninja: build stopped: subcommand failed.
"""

# ... and the build after deleting the library's only source file
CMAKE_RERUN_NO_SOURCES = """\
[0/2] Re-checking globbed directories...
-- GLOB mismatch!
The following files were removed:
  -K:/Projects/incremental/src/incremental/core.cpp

[1/2] Re-running CMake...
-- incremental: Private headers are not required for library target 'incremental'.
CMake Error at cmake/projectkit/LibraryCreator.cmake:413 (message):
  'pk_create_library' (func): Sources are required when the 'REQUIRE_SOURCES'
  option is provided, yet no 'SOURCES' were provided.
Call Stack (most recent call first):
  src/CMakeLists.txt:1 (pk_create_library)


-- Configuring incomplete, errors occurred!

FAILED: [code=1] build.ninja K:/Projects/incremental/build/native-debug/cmake_install.cmake
C:\\msys64\\ucrt64\\bin\\cmake.exe --regenerate-during-build -SK:\\Projects\\incremental
ninja: error: rebuilding 'build.ninja': subcommand failed
"""


def kept(tool, text):
    keep_filter = readers.filter_for(tool)
    return [line for line in text.splitlines() if keep_filter.feed(line)[0]], keep_filter.warnings


def slug(heading):
    return re.sub(r"[^\w\- ]", "", heading.strip().lower()).replace(" ", "-")


# Every code has a title, an explanation and at least one place to read more
@pytest.mark.parametrize("code", sorted(P.CATALOG))
def test_every_code_is_complete(code):
    entry = P.CATALOG[code]
    assert re.fullmatch(r"PK[1-9]\d\d", code)
    assert entry.title and entry.explain.strip() and entry.docs


# Every kit document an error points at exists, and so does its #anchor
def test_kit_docs_and_anchors_exist():
    for entry in P.CATALOG.values():
        for doc in entry.docs:
            if not doc.startswith("kit:"):
                assert doc.startswith("https://")
                continue
            name, _, anchor = doc[len("kit:"):].partition("#")
            path = KIT_DOCS / name
            assert path.is_file(), doc
            if anchor:
                headings = re.findall(r"^#+ (.+)$", path.read_text(encoding="utf-8"), re.MULTILINE)
                assert anchor in [slug(heading) for heading in headings], doc


# Conan's cstd refusal is read, with the highest standard the compiler takes as the fix
def test_conan_standard_refusal(tmp_path):
    (tmp_path / "profiles").mkdir()
    (tmp_path / "profiles" / "native").write_text("[settings]\ncompiler.cppstd=23\ncompiler.cstd=23\n")
    code, why, fixes, details, docs = P.diagnose("deps", "conan", CONAN_CSTD,
                                                 {"profiles": ["profiles/native"], "root": str(tmp_path)})
    assert code == "PK401" and "compiler.cstd=23" in why and "gcc 13" in why
    assert any("profile_plugin" in doc for doc in docs)
    assert fixes[0]["edit"][0] == "profiles/native" and "compiler.cstd=17" in fixes[0]["say"]
    assert any("ConanException" in line for line in details)
    assert not any("_check_correct_cstd" in line for line in details)


# A missing find_package is named, with where it was asked for
def test_cmake_find_package():
    code, why, fixes, details, _docs = P.diagnose("configure", "cmake", CMAKE_FIND_PACKAGE)
    assert code == "PK503" and "FooBarLib" in why and "CMakeLists.txt:54" in why
    assert details[0].startswith("CMake Error at") and "Could not find" not in "\n".join(details)
    said = CMAKE_FIND_PACKAGE.replace("at CMakeLists.txt", "at apps/my tool/CMakeLists.txt")
    assert P.diagnose("configure", "cmake", said)[1].endswith(" at apps/my tool/CMakeLists.txt:54")


# A compile error points at the first error's file and line, without the command line
def test_compile_error():
    code, why, fixes, details, _docs = P.diagnose("build", "ninja", NINJA_COMPILE)
    assert code == "PK600" and "core.cpp:16" in why and "undefined_thing" in why
    assert not any(line.startswith("/usr/bin/c++") for line in details)
    verbose = P.diagnose("build", "ninja", NINJA_COMPILE, {"verbose": True})[3]
    assert any(line.startswith("/usr/bin/c++") for line in verbose)


# Windows paths (K:/...) are read like any other
def test_compile_error_with_a_windows_path():
    text = NINJA_COMPILE.replace("/demo/src", "K:/Projects/demo/src")
    code, why, _fixes, _details, _docs = P.diagnose("build", "ninja", text)
    assert code == "PK600" and why.startswith("K:/Projects/demo/src/demo/core.cpp:16:")


# An app without main() says so, also when MinGW asks for WinMain, and names the file
def test_no_main():
    code, why, fixes, details, _docs = P.diagnose("build", "ninja", MINGW_NO_MAIN)
    assert code == "PK606" and "bin/incremental.exe has no main()" in why and "WinMain" in why
    assert "apps/incremental/main.cpp" in fixes[0]["say"]
    assert not any("cmd.exe" in line for line in details)


# A kit error points at the line of the project that called the kit, and says what changed
def test_kit_error_points_at_the_project():
    code, why, fixes, _details, _docs = P.diagnose("build", "ninja", CMAKE_RERUN_NO_SOURCES)
    assert code == "PK506"
    assert "pk_create_library at src/CMakeLists.txt:1 needs source files" in why
    assert "LibraryCreator" not in why and "removed: K:/Projects/incremental/src/incremental/core.cpp" in why
    assert "git restore" in fixes[0]["say"]
    lines, _ = kept("ninja", CMAKE_RERUN_NO_SOURCES)
    assert lines == []


# A link error names the missing symbol and where it is used
def test_link_error():
    code, why, _fixes, _details, _docs = P.diagnose("build", "ninja", NINJA_LINK)
    assert code == "PK601" and "missing_def()" in why and "user()" in why


# The failed tests are named, and the fix reruns only them
def test_failed_tests():
    code, why, fixes, _details, _docs = P.diagnose("test", "ctest", CTEST)
    assert code == "PK700" and "core_breaks" in why
    assert fixes[0]["run"] == ["pk", "test", "--", "--rerun-failed"]


# Quiet output: no progress, no command lines; warnings, failing tests and summaries stay
def test_quiet_filters():
    lines, warnings = kept("ninja", NINJA_COMPILE)
    assert lines == ["src/demo/other.cpp:3:9: warning: unused variable 'z' [-Wunused-variable]"]
    assert warnings == 1
    lines, _ = kept("ninja", "[1/2] Building CXX object a.o\na.cpp:1:5: warning: unused [x]\n1 warning generated.\n"
                             "58323 warnings generated.\nSuppressed 58323 warnings (58323 in non-user code).\n"
                             "Use -header-filter=.* to display errors from all non-system headers.\n")
    assert lines == ["a.cpp:1:5: warning: unused [x]"]
    lines, _ = kept("cmake", "-- The CXX compiler identification is GNU 13\nCMake Warning at x.cmake:1 (message):\n"
                             "  careful\n\nhello from the project\n-- Configuring done\n" + CMAKE_FIND_PACKAGE)
    assert lines == ["CMake Warning at x.cmake:1 (message):", "  careful", "", "hello from the project"]
    lines, _ = kept("cmake", 'Preset CMake variables:\n\n  CMAKE_BUILD_TYPE="Debug"\n\nmy project says hello\n')
    assert lines == ["my project says hello"]  # CMake before 3.29 lists the preset's variables every time
    lines, _ = kept("ctest", CTEST)
    assert "2/2 Test #2: core_breaks ......................***Failed    0.02 sec" in lines
    assert "  REQUIRE( demo::answer() == 42 )" in lines
    assert not any("Passed" in line or "Start" in line or "Test project" in line for line in lines)
    assert "50% tests passed, 1 tests failed out of 2" in lines
    assert kept("conan", "======== Installing packages ========\nWARN: deprecated\n")[0] == []


# Conan Center's wxwidgets on MinGW: MinGW names (an option) and a Release wxWidgets, in one fix
def test_wxwidgets_mingw_debug(tmp_path):
    (tmp_path / "profiles").mkdir()
    (tmp_path / "profiles" / "native").write_text("include(default)\n\n[settings]\ncompiler.cppstd=23\n\n[conf]\n")
    (tmp_path / "deps.json").write_text('{"packages": {"wxwidgets": {"ref": "wxwidgets/[>=3.3 <3.4]"}}}')
    text = ("CMake Error at build/Debug/generators/cmakedeps_macros.cmake:81 (message):\n"
            "  Library 'wx_mswud_xrc-3.3' not found in package.  If 'wx_mswud_xrc-3.3' is\n"
            "  a system library, declare it with 'cpp_info.system_libs' property\n")
    context = {"root": str(tmp_path), "profiles": ["profiles/native"]}
    for step, tool in (("configure", "cmake"), ("build", "ninja")):
        code, why, fixes, _details, _docs = P.diagnose(step, tool, text, context)
        assert code == "PK408" and "no 'd' for Debug" in why
        steps = fixes[0]["steps"]
        assert steps[0]["run"] == ["pk", "dep", "set", "wxwidgets", "--option",
                                   "custom_disables=wxBUILD_WIN32_MSVC_NAMING", "--option", "stc=False"]
        assert steps[1]["edit"][0] == "profiles/native"

    (tmp_path / "deps.json").write_text('{"options": {"custom_disables": "wxBUILD_WIN32_MSVC_NAMING", "stc": "False"}}')
    _code, _why, fixes, _details, _docs = P.diagnose("configure", "cmake", text, context)
    assert "edit" in fixes[0] and fixes[0]["rerun"]
    P.record(str(tmp_path), P.Problem("PK408", "configure failed", fixes=fixes), [])
    assert P.apply_fix(str(tmp_path), [sys.executable], assume_yes=True, dry_run=False) == 0
    assert "[settings]\nwxwidgets/*:build_type=Release\ncompiler.cppstd=23" in \
        (tmp_path / "profiles" / "native").read_text()

    _code, _why, fixes, _details, _docs = P.diagnose("configure", "cmake", text, context)
    assert "conan-center-index" in fixes[0]["say"]

    text = text.replace("wx_mswud_xrc-3.3", "wxlexilla")
    code, why, fixes, _details, _docs = P.diagnose("configure", "cmake", text, context)
    assert code == "PK408" and "wxlexilla-3.3" in why
    assert fixes[0]["run"] == ["pk", "dep", "set", "wxwidgets", "--option", "stc=False"]


# A package that uses GDI+ without linking it (wxwidgets on MinGW) says what to link and where
def test_package_missing_system_library():
    text = ("[3/3] Linking CXX executable bin\\incremental.exe\n"
            "FAILED: [code=1] bin/incremental.exe\n"
            "C:\\msys64\\ucrt64\\bin\\c++.exe -o bin\\incremental.exe\n"
            "C:/msys64/ucrt64/bin/ld.exe: K:/Conan-Cache/p/b/wxwide5daf50330ab6/p/lib/libwx_mswu_core-3.3.a"
            "(graphics.cpp.obj):graphics.cpp:(.text+0xf0): undefined reference to `GdipDeletePath'\n"
            "collect2.exe: error: ld returned 1 exit status\n")
    code, why, fixes, _details, _docs = P.diagnose("build", "ninja", text)
    assert code == "PK409" and "libwx_mswu_core-3.3 uses GDI+" in why
    assert "target_link_libraries(wxWidgets::wxWidgets INTERFACE gdiplus)" in fixes[0]["say"]


# A tool no reader knows still fails readably: the step's code, its last lines, all output printed
def test_unknown_tool():
    code, why, _fixes, details, _docs = P.diagnose("build", "some-new-tool", "compiling\nit broke here\n")
    assert code == "PK604" and details == ["compiling", "it broke here"]
    assert kept("some-new-tool", "a\nb")[0] == ["a", "b"]


# A project's own readers are loaded after the kit's and come first with a lower order
def test_project_readers(tmp_path):
    (tmp_path / "mine.py").write_text(
        "from pklib.problems import fix_hint\n"
        "from pklib.readers import Diagnosis, reader\n\n"
        "@reader('configure', order=1)\n"
        "def assets(text, context):\n"
        "    if 'assets/ is missing' in text:\n"
        "        return Diagnosis('PK500', 'the assets were not downloaded', [fix_hint('./get-assets.sh')])\n")
    readers.load([str(tmp_path)])
    code, why, fixes, _details, _docs = P.diagnose("configure", "cmake", "CMake Error at a.cmake:1 (message):\n"
                                                   "  assets/ is missing\n")
    assert code == "PK500" and why == "the assets were not downloaded" and fixes[0]["say"] == "./get-assets.sh"


# The error always has the same rows, with 'pk explain CODE' last
def test_render_shape():
    problem = P.Problem("PK601", "build failed", "nothing defines f()", [P.fix_run(["pk", "configure"], "x"),
                                                                        P.fix_hint("or link it")], log="b/x.log")
    text = "\n".join(P.render(problem))
    assert text.startswith("error[PK601]: build failed")
    for row in ("   why  nothing defines f()", "   fix  pk configure", "    or  link it", "   log  b/x.log",
                "  docs  "):
        assert row in text
    assert text.endswith("pk explain PK601")


# 'pk fix' applies an edit, forgets the error and runs nothing else when the command was not recorded
def test_apply_fix_edits_the_file(tmp_path, capsys):
    (tmp_path / "profiles").mkdir()
    (tmp_path / "profiles" / "native").write_text("[settings]\ncompiler.cstd=23\n")
    _code, why, fixes, _details, _docs = P.diagnose("deps", "conan", CONAN_CSTD,
                                                    {"profiles": ["profiles/native"], "root": str(tmp_path)})
    P.record(str(tmp_path), P.Problem("PK401", "conan install failed", why, fixes), [])
    assert P.apply_fix(str(tmp_path), [sys.executable], assume_yes=False, dry_run=True) == 0
    assert "compiler.cstd=23" in (tmp_path / "profiles" / "native").read_text()
    assert P.apply_fix(str(tmp_path), [sys.executable], assume_yes=True, dry_run=False) == 0
    assert (tmp_path / "profiles" / "native").read_text() == "[settings]\ncompiler.cstd=17\n"
    assert P.last(str(tmp_path)) is None
    assert P.apply_fix(str(tmp_path), [sys.executable], assume_yes=True, dry_run=False) == 0
    assert "nothing to fix" in capsys.readouterr().out


# A typo in a project command records the command it meant, for 'pk fix'
@requires_git
def test_typos_are_recorded_for_pk_fix(pk, tmp_path):
    assert pk("new", "probe", "--no-git")[0] == 0
    project = tmp_path / "probe"
    code, out = pk("biuld", cwd=project)
    assert code == 2 and "error[PK100]: unknown command 'biuld'" in out and "pk build" in out
    data = json.loads((project / "build" / "pk-last-error.json").read_text())
    assert data["fixes"][0]["run"] == ["pk", "build"]
    code, out = pk("build", "--wererror", cwd=project)
    assert code == 2 and "pk build --werror" in out
    code, out = pk("fix", "-n", cwd=project)
    assert code == 0 and "pk build --werror" in out
    code, out = pk("explain", cwd=project)
    assert code == 0 and "PK102" in out and "last time" in out


# The global pk explains codes outside a project and lists them all
def test_global_explain(pk):
    code, out = pk("explain", "401")
    assert code == 0 and out.startswith("PK401") and "docs.conan.io" in out
    code, out = pk("explain", "--list")
    assert code == 0 and all(code in out for code in P.CATALOG)
    code, out = pk("explain", "PK998")
    assert code == 2 and "no error code" in out


# Every code has a fix line of its own, shown when an error came without one
def test_every_code_has_a_default_fix():
    assert set(P.DEFAULT_FIX) == set(P.CATALOG)
    for code, text in P.DEFAULT_FIX.items():
        assert text.strip() and text.format(pk="pk"), code
    lines = P.render(P.Problem("PK604", "it broke"), "pk")
    assert any("fix" in line and "pk build -v" in line for line in lines), lines


CMAKE_OLD_COMPILER = """\
-- The CXX compiler identification is GNU 9.5.0
CMake Error in /demo/build/CMakeFiles/CMakeScratch/TryCompile-RWYHIG/CMakeLists.txt:
  Target "cmTC_2376c" requires the language dialect "CXX23" .  But the
  current compiler "GNU" does not support this, or CMake does not know the
  flags to enable it.
"""
CLANG_AND_A_NEWER_LIBRARY = """\
[1/4] Building CXX object src/CMakeFiles/demo.dir/demo/core.cpp.o
FAILED: src/CMakeFiles/demo.dir/demo/core.cpp.o
In file included from /demo/src/demo/core.cpp:1:
/usr/include/c++/14/bits/iterator_concepts.h:1013:13: error: no matching function for call to '__begin'
/usr/include/c++/14/bits/ranges_base.h:595:5: note: in instantiation of template type alias 'x' requested here
"""


# A compiler older than the project's standard: the newest standards it has, as a fix pk runs
def test_a_compiler_too_old_for_the_standard(tmp_path):
    (tmp_path / "CMakeLists.txt").write_text("pk_project_setup(CXX_STANDARD 23 C_STANDARD 23)\n")
    code, why, fixes, _details, _docs = P.diagnose("configure", "cmake", CMAKE_OLD_COMPILER, {"root": str(tmp_path)})
    assert code == "PK401" and why == "gcc 9 has no C++23"
    assert fixes[0]["run"] == ["pk", "std", "20", "23"] and "gcc 11 or newer" in fixes[1]["say"]


# A compiler older than the C++ library it finds; a template used wrongly fails in the same headers, but names your line
def test_a_library_newer_than_the_compiler(tmp_path):
    (tmp_path / "CMakeLists.txt").write_text("pk_project_setup(CXX_STANDARD 23 C_STANDARD 23)\n")
    code, why, fixes, _details, _docs = P.diagnose("build", "ninja", CLANG_AND_A_NEWER_LIBRARY,
                                                   {"root": str(tmp_path)})
    assert code == "PK401" and "libstdc++ 14" in why and fixes[0]["run"] == ["pk", "std", "20"]
    yours = CLANG_AND_A_NEWER_LIBRARY + "/demo/src/demo/core.cpp:12:5: note: in instantiation of 'y' requested here\n"
    assert P.diagnose("build", "ninja", yours, {"root": str(tmp_path)})[0] == "PK600"


# The compiler's libraries for coverage and sanitizers are packages of their own
@pytest.mark.parametrize("step, tool, text", [
    ("build", "ninja", "FAILED: bin/demo\n/usr/bin/ld: cannot find /usr/lib/llvm-18/lib/clang/18/lib/linux/"
                       "libclang_rt.profile-x86_64.a: No such file or directory\n"),
    ("build", "ninja", "FAILED: bin/demo\n/usr/bin/ld: cannot find -lasan: No such file or directory\n"),
    ("build", "ninja", "ld.lld: error: unable to find library -lasan\n"),
    ("build", "ninja", "lld-link: error: could not open 'C:\\Program Files\\LLVM\\lib\\clang\\21\\lib\\windows\\"
                       "clang_rt.asan-x86_64.lib': no such file or directory\n"),
    ("configure", "cmake", "-- The CXX compiler identification is Clang 18.1.3\nCMake Error at x.cmake:1 (message):\n"
                           "  This toolchain cannot build with --coverage; the runtime library is\n"
                           "  probably not installed\n"),
])
def test_a_missing_runtime_library(step, tool, text, tmp_path):
    code, why, fixes, _details, _docs = P.diagnose(step, tool, text, {"root": str(tmp_path)})
    assert code == "PK300" and "runtime library" in why and "--no-sanitize" in fixes[-1]["say"], why


# Visual Studio has them in a part of its own
@pytest.mark.parametrize("step, tool, text", [
    ("build", "ninja", "LINK : fatal error LNK1356: cannot find library 'clang_rt.asan_dynamic-x86_64.lib'\n"),
    ("build", "ninja", "LINK : fatal error LNK1104: cannot open file 'clang_rt.asan_dynamic-x86_64.lib'\n"),
    ("configure", "cmake", "CMake Error at x.cmake:1 (message):\n  This toolchain cannot build with "
                           "/fsanitize=address; the runtime library is\n  probably not installed\n")])
def test_visual_studios_runtime_library(step, tool, text):
    code, why, fixes, *_ = P.diagnose(step, tool, text)
    assert code == "PK300" and "gcc" not in why and "C++ AddressSanitizer" in fixes[0]["say"], (why, fixes)


# On Windows the hint names a compiler that has them: not GCC, nor Clang next to it in MSYS2
@pytest.mark.parametrize("text, wanted", [
    ("  GCC has no sanitizers on Windows. Visual Studio's compiler has the\n  address sanitizer, and Clang\n",
     "CLANG64"),
    ("-- The CXX compiler identification is Clang 23.1.8\n  This toolchain cannot build with\n"
     "  -fsanitize=address,undefined; the runtime library is probably not\n  installed\n", "CLANG64"),
    ("-- The CXX compiler identification is Clang 21.1.0 with MSVC-like command-line\n  This toolchain cannot build "
     "with /fsanitize=address; the runtime library\n  is probably not installed\n", "CLANG64"),
    ("  The current compiler (Clang) cannot link libFuzzer, which comes with Clang\n", "pk fuzz")])
def test_sanitizers_on_windows(text, wanted, monkeypatch):
    monkeypatch.setattr(systems, "host_platform", lambda: "windows")
    monkeypatch.setenv("MINGW_PACKAGE_PREFIX", "mingw-w64-ucrt-x86_64")
    code, _why, fixes, *_ = P.diagnose("configure", "cmake", f"CMake Error at x.cmake:1 (message):\n{text}")
    said = "\n".join(fix["say"] for fix in fixes)
    assert code == "PK300" and "--toolchain=msvc" in said and wanted in said and "compiler-rt" not in said, said


# Build files a crash or a full disk left broken, which pk makes again by itself
def test_broken_build_files():
    for text in ("ninja: error: build.ninja:3: expected '=', got ':'\n",
                 "ninja: error: loading 'build.ninja': No such\n", "Makefile:12: *** missing separator.  Stop.\n",
                 "ninja: build stopped: Error writing to deps log: Is a directory.\n",
                 "ninja: error: build-Debug.ninja:29: expected '=', got eof\n",
                 "ninja: error: CMakeFiles/impl-Debug.ninja:19: lexing error\n",
                 "apps/my tool/CMakeFiles/x.dir/build.make:12: *** missing separator.  Stop.\n"):
        assert readers.broken_build_files(text), text
    for text in ("ninja: build stopped: subcommand failed.\n", "ninja: error: unknown target 'x'\n",
                 "ninja: build stopped: Error writing to deps log: No space left on device.\n",
                 "ninja: error: build.ninja:90: multiple rules generate x.txt [-w dupbuild=err]\n"):
        assert not readers.broken_build_files(text), text


# An environment variable that names no toolchain file, before the errors that follow from it
def test_a_toolchain_file_from_the_environment(monkeypatch):
    text = ("CMake Error at CMakeDetermineSystem.cmake:167 (message):\n  Could not find toolchain file:\n\n"
            "    /nowhere/x.cmake\n\n"
            "CMake Error: CMake was unable to find a build program corresponding to \"Ninja\".\n")
    assert P.diagnose("configure", "cmake", text, {"root": "."})[0] == "PK505"
    monkeypatch.setenv("CMAKE_TOOLCHAIN_FILE", "/nowhere/x.cmake")
    code, why, _fixes, _details, _docs = P.diagnose("configure", "cmake", text, {"root": "."})
    assert code == "PK202" and "CMAKE_TOOLCHAIN_FILE" in why


# A name with spaces in it, which CMake before 4 doesn't quote and continues in the next line
@pytest.mark.parametrize("said", [
    '  Could not find toolchain file:\n\n   "/p/my projects/a folder with a name/that is long/some where/x y.cmake"\n',
    "  Could not find toolchain file: /p/my projects/a folder with a name/that is\n  long/some where/x y.cmake\n"])
def test_a_toolchain_file_with_spaces(said, monkeypatch):
    text = (f"CMake Error at CMakeDetermineSystem.cmake:167 (message):\n{said}Call Stack (most recent call first):\n"
            "  CMakeLists.txt:2 (project)\n\n\nCMake Error: CMAKE_C_COMPILER not set, after EnableLanguage\n")
    file = "/p/my projects/a folder with a name/that is long/some where/x y.cmake"
    code, why, *_ = P.diagnose("configure", "cmake", text, {"root": "."})
    assert code == "PK505" and why == f"{file} does not exist", why
    monkeypatch.setenv("CMAKE_TOOLCHAIN_FILE", file)
    code, why, *_ = P.diagnose("configure", "cmake", text, {"root": "."})
    assert code == "PK202" and f"names {file}, which" in why, why


# LLVM's clang on a Windows without Visual Studio: neither rc nor any library is there
@pytest.mark.parametrize("said", [
    "CMake Error at C:/cmake/Modules/Platform/Windows-Clang.cmake:156 (enable_language):\n"
    "  No CMAKE_RC_COMPILER could be found.\n",
    "CMake Error at C:/cmake/Modules/CMakeTestCCompiler.cmake:65 (message):\n  The C compiler is not able to compile a "
    "simple test program.\n\n    lld-link: error: could not open 'msvcrtd.lib': no such file or directory\n"])
def test_clang_without_visual_studio(said):
    text = f"-- The C compiler identification is Clang 21.1.8 with GNU-like command-line\n{said}"
    code, why, fixes, *_ = P.diagnose("configure", "cmake", text)
    assert code == "PK501" and "Windows SDK" in why
    assert "BuildTools" in str(fixes[0]) and "pacman" in str(fixes[1])
    code, why, *_ = P.diagnose("configure", "cmake", text.replace("Clang 21.1.8", "GNU 16.2.0"))
    assert "Windows SDK" not in why


@pytest.mark.parametrize("line,name", [
    ("/usr/bin/ld: cannot find -lnosuch: No such file or directory", "nosuch"),
    ("/usr/bin/ld: cannot find -lnosuch", "nosuch"),
    ("/usr/lib64/ld.gold: cannot find -lnosuch", "nosuch"),
    ("mold: fatal: library not found: nosuch", "nosuch"),
    ("C:/msys64/ucrt64/bin/ld.exe: cannot find C:/my libs/libnosuch.a: No such file or directory",
     "C:/my libs/libnosuch.a"),
    ("ld.lld: error: unable to find library -lnosuch", "nosuch"),
    ("ld: library not found for -lnosuch", "nosuch"),
    ("ld: library 'nosuch' not found", "nosuch"),
    ("LINK : fatal error LNK1104: cannot open file 'nosuch.lib'", "nosuch.lib"),
    ("LINK : fatal error LNK1181: cannot open input file 'nosuch.lib'", "nosuch.lib"),
    ("lld-link: error: could not open 'nosuch.lib': no such file or directory", "nosuch.lib"),
    ("clang++: error: no such file or directory: '/opt/x/libnosuch.a'", "/opt/x/libnosuch.a")])
def test_a_library_that_is_not_there(line, name):
    text = f"[2/2] Linking CXX executable app\n{line}\nninja: build stopped: subcommand failed.\n"
    code, why, fixes, *_ = P.diagnose("build", "ninja", text)
    assert code == "PK601" and why.replace("\\", "/") == f"the linker finds no library {name}"
    assert "deps.json" in str(fixes[0])


def test_a_path_the_code_page_does_not_have():
    line = "C:/mingw/bin/ld.exe: cannot find C:/Users/???/.conan2/p/fmt/lib/libfmt.a: Invalid argument"
    code, why, fixes, *_ = P.diagnose("build", "ninja", line)
    assert code == "PK601" and "code page" in why and "CONAN_HOME" in str(fixes[0])


def test_two_compilers_that_do_not_go_together():
    code, why, fixes, *_ = P.diagnose("configure", "cmake", """\
CMake Error at C:/cmake/share/Modules/Platform/Windows-Clang.cmake:194 (message):
  The current configuration mixes Clang and MSVC or some other CL compatible
  compiler tool.  This is not supported.  Use either Clang or MSVC as the
  compiler for all of C, C++, and/or HIP.
""")
    assert code == "PK501" and "CC or CXX" in why and "--toolchain" in str(fixes[0])


BROKEN = """\
CMake Error at /usr/share/cmake/Modules/CMakeTestCXXCompiler.cmake:71 (message):
  The C++ compiler

    "/usr/bin/c++"

  is not able to compile a simple test program.

  It fails with the following output:

    Change Dir: '/p/build/native-debug/CMakeFiles/CMakeScratch/TryCompile-HLKzvx'

    Run Build Command(s): /usr/bin/ninja -v cmTC_774f4
    [1/2] /usr/bin/c++ -Werror -o CMakeFiles/cmTC_774f4.dir/testCXXCompiler.cxx.o -c /p/testCXXCompiler.cxx
    FAILED: [code=1] cmTC_774f4
    /usr/bin/c++ -Werror -o CMakeFiles/cmTC_774f4.dir/testCXXCompiler.cxx.o -c /p/testCXXCompiler.cxx
    {said}
    ninja: build stopped: subcommand failed.


  CMake will not be able to correctly generate this project.
Call Stack (most recent call first):
  CMakeLists.txt:2 (project)
"""


@pytest.mark.parametrize("said,flags,fix", [
    ("/usr/bin/ld: cannot find Scrt1.o: No such file or directory", "", "install the compiler again"),
    ("xcrun: error: invalid active developer path (/Library/Developer/CommandLineTools), missing xcrun", "",
     "xcode-select --install"),
    ("You have not agreed to the Xcode license agreements.", "", "xcodebuild -license"),
    ("c++: error: unrecognized command-line option '-fuse-ld=nosuch'", "-fuse-ld=nosuch", "LDFLAGS=-fuse-ld=nosuch")])
def test_a_compiler_that_compiles_nothing(said, flags, fix, monkeypatch):
    for name in ("CFLAGS", "CXXFLAGS", "CPPFLAGS", "LDFLAGS"):
        monkeypatch.delenv(name, raising=False)
    if flags:
        monkeypatch.setenv("LDFLAGS", flags)
    code, why, fixes, *_ = P.diagnose("configure", "cmake", BROKEN.replace("{said}", said))
    assert code == "PK501" and why.endswith(said) and "c++" in why and fix in str(fixes[0])


def test_a_toolchain_without_lto():
    code, why, fixes, *_ = P.diagnose("configure", "cmake", """\
-- The CXX compiler identification is Clang 18.1.3
CMake Error at cmake/projectkit/ProjectOptions.cmake:290 (message):
  ROCKET_LTO is on but this toolchain cannot do it: Change Dir:
  '/p/build/native-release/CMakeFiles/_CMakeLTOTest-CXX/bin'

  Run Build Command(s): /usr/bin/ninja -v

  [4/4] : && /usr/bin/clang++ -g -flto=thin CMakeFiles/boo.dir/main.cpp.o -o
  boo libfoo.a && :

  FAILED: [code=1] boo

  : && /usr/bin/clang++ -g -flto=thin CMakeFiles/boo.dir/main.cpp.o -o boo
  libfoo.a && :

  /usr/bin/ld: /usr/lib/llvm-18/bin/../lib/LLVMgold.so: error loading plugin:
  /usr/lib/llvm-18/bin/../lib/LLVMgold.so: cannot open shared object file

  clang++: error: linker command failed with exit code 1

Call Stack (most recent call first):
  CMakeLists.txt:23 (pk_project_setup)
""")
    assert code == "PK300" and "clang can't link with --lto" in why and why.endswith("open shared object file")
    assert "LLVMgold" in str(fixes[0]) and "--no-lto" in str(fixes[1])


# The same name twice, in every linker's words
@pytest.mark.parametrize("said, name, one, two", [
    ("/usr/bin/ld: apps/CMakeFiles/one.dir/one/b.cpp.o: in function `main':\n"
     "/p/apps/one/b.cpp:1: multiple definition of `main'; apps/CMakeFiles/one.dir/one/main.cpp.o:/p/apps/one/main.cpp"
     ":3: first defined here\ncollect2: error: ld returned 1 exit status\n", "main", "/p/apps/one/b.cpp:1",
     "/p/apps/one/main.cpp:3"),
    ("/usr/bin/ld: src/CMakeFiles/x.dir/b.cpp.o:(.data+0x0): multiple definition of `size'; "
     "src/CMakeFiles/x.dir/a.cpp.o:(.data+0x0): first defined here\n", "size", "b.cpp", "a.cpp"),
    ("ld.lld: error: duplicate symbol: twice()\n>>> defined at b.cpp:1 (/p/src/b.cpp:1)\n"
     ">>>            CMakeFiles/x.dir/b.cpp.o:(twice())\n>>> defined at a.cpp:4 (/p/src/a.cpp:4)\n", "twice()",
     "b.cpp:1", "a.cpp:4"),
    ("mold: error: duplicate symbol: CMakeFiles/x.dir/b.cpp.o: CMakeFiles/x.dir/a.cpp.o: twice()\n", "twice()",
     "b.cpp", "a.cpp"),
    ("duplicate symbol '_main' in:\n    CMakeFiles/x.dir/a.cpp.o\n    CMakeFiles/x.dir/b.cpp.o\n"
     "ld: 1 duplicate symbols for architecture arm64\n", "_main", "a.cpp", "b.cpp"),
    ("duplicate symbol _main in:\n    CMakeFiles/x.dir/a.cpp.o\n    CMakeFiles/x.dir/b.cpp.o\n"
     "ld: 1 duplicate symbol for architecture x86_64\n", "_main", "a.cpp", "b.cpp"),
    ("b.cpp.obj : error LNK2005: main already defined in a.cpp.obj\nx.exe : fatal error LNK1169: one or more multiply "
     "defined symbols found\n", "main", "b.cpp", "a.cpp"),
    ('b.cpp.obj : error LNK2005: "int __cdecl twice(void)" (?twice@@YAHXZ) already defined in a.cpp.obj\n',
     "int __cdecl twice(void)", "b.cpp", "a.cpp"),
    ('  b.obj : error LNK2005: "int __cdecl twice(void)" (?twice@@YAHXZ) already defined in x.lib(a.cpp.obj) '
     "[C:\\my projects\\demo\\build\\x.vcxproj]\n", "int __cdecl twice(void)", "b.obj", "a.cpp of x.lib"),
    ("duplicate symbol 'twice()' in:\n    /p/my projects/demo/lib/libx.a[3](b.cpp.o)\n    /p/lib/liby.a(a.cpp.o)\n",
     "twice()", "b.cpp of libx.a", "a.cpp of liby.a"),
    ("/usr/bin/ld: lib/libx.a(b.cpp.o): in function `twice()':\nb.cpp:(.text+0x0): multiple definition of `twice()'; "
     "src/CMakeFiles/y.dir/a.cpp.o:a.cpp:(.text+0x0): first defined here\n", "twice()", "b.cpp of libx.a", "a.cpp"),
    ("ld.lld: error: duplicate symbol: twice()\n>>> defined at b.cpp\n>>>            b.cpp.o:(twice()) in archive "
     "lib/libx.a\n>>> defined at a.cpp\n>>>            a.cpp.o:(.text+0x0) in archive lib/liby.a\n", "twice()",
     "b.cpp of libx.a", "a.cpp of liby.a")])
def test_defined_twice(said, name, one, two):
    code, why, fixes, *_ = P.diagnose("build", "ninja", f"[2/2] Linking CXX executable x\n{said}ninja: build stopped\n")
    assert code == "PK601" and why == f"{name} is defined twice: in {one} and in {two}", why
    assert ("one main()" in str(fixes[0])) is ("main" in name)


# std::sort on a list, or a header that fails when it is included: the error is in the library's file, and the line to
# correct is the project's. What GCC, Clang, clang-cl and MSVC print for it
IN_A_HEADER = {
    "gcc": """\
In file included from /usr/include/c++/13/algorithm:61,
                 from ROOT/src/demo/core.cpp:3:
/usr/include/c++/13/bits/stl_algo.h: In instantiation of 'constexpr void std::__sort(_Iter, _Iter, _Compare)':
/usr/include/c++/13/bits/stl_algo.h:4861:18:   required from 'constexpr void std::sort(_RAIter, _RAIter)'
ROOT/src/demo/core.cpp:12:14:   required from here
/usr/include/c++/13/bits/stl_algo.h:1948:50: error: no match for 'operator-'
 1948 |                                 std::__lg(__last - __first) * 2,
In file included from /usr/include/c++/13/bits/stl_algobase.h:67,
                 from ROOT/src/demo/other.cpp:1:
/usr/include/c++/13/bits/stl_iterator.h:625:5: note: candidate: 'operator-(const reverse_iterator&)'
""",
    "clang": """\
In file included from ROOT/src/demo/core.cpp:3:
In file included from /usr/include/c++/14/algorithm:61:
/usr/include/c++/14/bits/stl_algo.h:1948:22: error: no match for 'operator-'
 1948 |                                 std::__lg(__last - __first) * 2,
/usr/include/c++/14/bits/stl_algo.h:4771:12: note: in instantiation of function template 'std::__sort' requested here
ROOT/src/demo/core.cpp:12:10: note: in instantiation of function template specialization 'std::sort' requested here
   12 |     std::sort(all.begin(), all.end());
/usr/include/c++/14/bits/stl_algo.h:1815:18: error: another one
ROOT/src/demo/other.cpp:9:10: note: in instantiation of function template specialization 'std::sort' requested here
""",
    "clang-cl": """\
In file included from ROOT/src/demo/core.cpp:3:
C:\\VS\\include\\algorithm(1948,22): error: no match for 'operator-'
C:\\VS\\include\\algorithm(4771,12): note: in instantiation of function template 'std::_Sort' requested here
ROOT/src/demo/core.cpp(12,10): note: in instantiation of function template specialization 'std::sort' requested here
""",
    "msvc": """\
C:\\VS\\include\\algorithm(1948): error C2676: no match for 'operator-'
C:\\VS\\include\\algorithm(1948): note: the template instantiation context (the oldest one first) is
ROOT/src/demo/core.cpp(12): note: see reference to function template instantiation 'void std::sort<I>' being compiled
C:\\VS\\include\\algorithm(8634): note: see reference to function template instantiation 'std::sort' being compiled
C:\\VS\\include\\algorithm(1948): error C2672: another one
""",
    "msbuild": """\
  core.cpp
C:\\VS\\include\\algorithm(1948,28): error C2676: no match for 'operator-' [D:\\demo\\build\\demo.vcxproj]
  (compiling source file '../../src/demo/core.cpp')
      C:\\VS\\include\\algorithm(1948,28):
      the template instantiation context (the oldest one first) is
          ROOT/src/demo/core.cpp(12,10):
          see reference to function template instantiation 'void std::sort<I>(I,I)' being compiled
""",
}


@pytest.mark.parametrize("compiler", IN_A_HEADER)
def test_an_error_in_a_header_names_the_projects_line(compiler, tmp_path):
    said = "FAILED: [code=1] x.o\nc++ -c x.cpp\n" + IN_A_HEADER[compiler].replace("ROOT", tmp_path.as_posix())
    code, why, fixes, *_ = P.diagnose("build", "ninja", said, {"root": str(tmp_path), "tree": "build/native-debug"})
    assert code == "PK600" and why.startswith("src/demo/core.cpp:12: "), why
    assert "no match for 'operator-', in " in why and why.endswith(":1948") and "core.cpp line 12;" in str(fixes[0])


# No template: the line that includes it. Its own header is nearer than the source, a file the build made isn't its own
@pytest.mark.parametrize("compiler, chain", [
    ("gcc", "In file included from /usr/include/a.h:1,\n                 from {root}/include/demo/demo.hpp:7,\n"
            "                 from {root}/src/demo/core.cpp:3:\n"),
    ("clang", "In file included from {root}/src/demo/core.cpp:3:\n"
              "In file included from {root}/include/demo/demo.hpp:7:\nIn file included from /usr/include/a.h:1:\n"),
])
def test_an_error_in_an_included_header(compiler, chain, tmp_path):
    error = "/usr/include/b.h:5:1: error: unknown type name 'size_t'\n"
    context = {"root": str(tmp_path), "tree": "build/native-debug"}
    why = P.diagnose("build", "ninja", chain.format(root=tmp_path) + error, context)[1]
    assert why == "include/demo/demo.hpp:7: unknown type name 'size_t', in /usr/include/b.h:5"
    made = "In file included from {root}/build/native-debug/generated/x.cpp:3:\n".format(root=tmp_path)
    assert P.diagnose("build", "ninja", made + error, context)[1] == "/usr/include/b.h:5: unknown type name 'size_t'"
    assert P.diagnose("build", "ninja", error, context)[1] == "/usr/include/b.h:5: unknown type name 'size_t'"


# The line that includes it, not the one of an error before it
def test_a_missing_header_after_another_error():
    said = "src/a.cpp:1:5: error: expected ')'\nsrc/a.cpp:7:10: fatal error: 'no/such.hpp' file not found\n"
    code, why, *_ = P.diagnose("build", "ninja", said)
    assert code == "PK602" and why == "no header no/such.hpp on the include path (src/a.cpp:7)"


# clang-cl's errors have MSVC's form and no number
def test_clang_cl():
    code, why, fixes, *_ = P.diagnose("build", "ninja", "src/core.cpp(15,14): error: expected ')'\n")
    assert code == "PK600" and why == "src/core.cpp:15: expected ')'" and "core.cpp line 15" in str(fixes[0])
    assert P.diagnose("build", "msbuild", "src/core.cpp(15,14): error : expected ')' [D:\\x\\demo.vcxproj]\n")[1] == why
    assert P.diagnose("build", "ninja", "src/core.cpp(15): error C2143: syntax error\n")[1] == \
        "src/core.cpp:15: C2143: syntax error"


# What lld-link says through CMake's wrapper on Windows: \\r\\r\\n at the ends of its lines
LLD_LINK = {
    "no main()": ("lld-link: error: undefined symbol: main\n"
                  ">>> referenced by D:\\a\\_work\\1\\s\\src\\vctools\\crt\\startup\\exe_common.inl:78\n"
                  ">>>               msvcrtd.lib(exe_main.obj):(int __cdecl invoke_main(void))\n",
                  "PK606", "has no main()"),
    "undefined": ("lld-link: error: undefined symbol: int __cdecl nobody(void)\n"
                  ">>> referenced by ROOT\\apps\\demo\\main.cpp:0\n"
                  ">>>               apps\\CMakeFiles\\demo_app.dir\\demo\\main.cpp.obj:(void __cdecl `init'(void))\n",
                  "PK601", "nothing defines int __cdecl nobody(void) (used in apps/demo/main.cpp)"),
    "twice": ("lld-link: error: duplicate symbol: int __cdecl twice(void)\n"
              ">>> defined at ROOT\\apps\\demo\\more.cpp:2\n"
              ">>>            apps\\CMakeFiles\\demo_app.dir\\demo\\more.cpp.obj\n"
              ">>> defined at apps\\CMakeFiles\\demo_app.dir\\demo\\twin.cpp.obj\n",
              "PK601", "is defined twice: in apps/demo/more.cpp:2 and in apps/demo/twin.cpp"),
    "two mains": ("lld-link: error: duplicate symbol: main\n"
                  ">>> defined at ROOT\\apps\\demo\\main.cpp:5\n"
                  ">>>            apps\\CMakeFiles\\demo_app.dir\\demo\\main.cpp.obj\n"
                  ">>> defined at apps\\CMakeFiles\\demo_app.dir\\demo\\twin.cpp.obj\n",
                  "PK601", "main is defined twice: in apps/demo/main.cpp:5 and in apps/demo/twin.cpp"),
}


@pytest.mark.parametrize("end", ["\n", "\r\n", "\r\r\n"], ids=["lf", "crlf", "cmake"])
@pytest.mark.parametrize("mistake", LLD_LINK)
def test_lld_link(mistake, end, tmp_path, monkeypatch):
    project = tmp_path / "my projects" / "demo"
    (project / "apps" / "demo").mkdir(parents=True)
    for name in ("main", "more", "twin"):
        (project / "apps" / "demo" / f"{name}.cpp").write_text("")
    monkeypatch.chdir(project)
    said, code, words = LLD_LINK[mistake]
    root = str(project) if os.name == "nt" else project.as_posix().replace("/", "\\")
    said = "FAILED: bin/demo.exe\n" + said.replace("ROOT", root)
    found = P.diagnose("build", "ninja", said.replace("\n", end), {"root": str(project)})
    assert found[0] == code and found[1].endswith(words) and "\r" not in str(found), found
    if mistake == "two mains":
        assert "apps/demo/twin.cpp's belongs in an app of its own" in str(found[2][0]), found


# Every linker in a project folder with a space in its name: with debug information (it knows the line) and without,
# when it only names the objects. Ninja Multi-Config has a folder more for those
A_SPACE = {
    "GNU ld": ("/usr/bin/ld: OBJ/demo/twin.cpp.o: in function `twice()':\nROOT/apps/demo/twin.cpp:2: multiple "
               "definition of `twice()'; OBJ/demo/more.cpp.o:ROOT/apps/demo/more.cpp:7: first defined here\n",
               ":2", ":7"),
    "GNU ld, no debug": ("/usr/bin/ld: OBJ/demo/twin.cpp.o: in function `twice()':\ntwin.cpp:(.text._Z5twicev+0x0): "
                         "multiple definition of `twice()'; OBJ/demo/more.cpp.o:more.cpp:(.text._Z5twicev+0x0): first "
                         "defined here\n", "", ""),
    "GNU ld, a variable": ("/usr/bin/ld: OBJ/Release/demo/twin.cpp.o:(.data.x+0x0): multiple definition of `twice()'; "
                           "OBJ/Release/demo/more.cpp.o:(.data.x+0x0): first defined here\n", "", ""),
    "GNU ld 2.30": ("OBJ/demo/twin.cpp.o: In function `twice()':\ntwin.cpp:(.text+0x0): multiple definition of "
                    "`twice()'\nOBJ/demo/more.cpp.o:more.cpp:(.text+0x0): first defined here\n", "", ""),
    "MinGW": ("C:/Program Files/mingw64/bin/../lib/gcc/x86_64-w64-mingw32/16/../../../../bin/ld.exe: "
              "OBJ/demo/twin.cpp.obj:ROOT/apps/demo/twin.cpp:2: multiple definition of `twice()'; "
              "OBJ/demo/more.cpp.obj:ROOT/apps/demo/more.cpp:7: first defined here\n", ":2", ":7"),
    "gold": ("/usr/bin/ld.gold: error: OBJ/demo/twin.cpp.o: multiple definition of 'twice()'\n"
             "/usr/bin/ld.gold: OBJ/demo/more.cpp.o: previous definition here\n", "", ""),
    "lld": ("ld.lld: error: duplicate symbol: twice()\n>>> defined at twin.cpp:2 (ROOT/apps/demo/twin.cpp:2)\n"
            ">>>            OBJ/demo/twin.cpp.o:(twice())\n>>> defined at more.cpp:7 (ROOT/apps/demo/more.cpp:7)\n"
            ">>>            OBJ/demo/more.cpp.o:(.text+0x0)\n", ":2", ":7"),
    "lld, no debug": ("ld.lld: error: duplicate symbol: twice()\n>>> defined at twin.cpp\n"
                      ">>>            OBJ/Debug/demo/twin.cpp.o:(twice())\n>>> defined at more.cpp\n"
                      ">>>            OBJ/Debug/demo/more.cpp.o:(.text._Z5twicev+0x0)\n", "", ""),
    "lld on a Mac": ("ld64.lld: error: duplicate symbol: twice()\n>>> defined in ROOT/TREE/OBJ/demo/twin.cpp.o\n"
                     ">>> defined in ROOT/TREE/OBJ/demo/more.cpp.o\n", "", ""),
    "mold": ("mold: error: duplicate symbol: ROOT/TREE/OBJ/demo/twin.cpp.o: OBJ/demo/more.cpp.o: twice()\n", "", ""),
    "Apple's ld": ("duplicate symbol 'twice()' in:\n    ROOT/TREE/OBJ/demo/twin.cpp.o\n"
                   "    ROOT/TREE/OBJ/demo/more.cpp.o\nld: 1 duplicate symbols\n", "", ""),
    "Apple's ld, Multi-Config": ("duplicate symbol 'twice()' in:\n    ROOT/TREE/OBJ/Debug/demo/twin.cpp.o\n"
                                 "    ROOT/TREE/OBJ/Debug/demo/more.cpp.o\nld: 1 duplicate symbols\n", "", ""),
}


@pytest.fixture
def a_space(tmp_path, monkeypatch):
    project = tmp_path / "my projects" / "demo"
    for name in ("main.cpp", "apps/demo/main.cpp", "apps/demo/more.cpp", "apps/demo/twin.cpp", "apps/my tool/main.cpp"):
        (project / name).parent.mkdir(parents=True, exist_ok=True)
        (project / name).write_text("")
    monkeypatch.chdir(project)
    return project


def said_there(said, project):
    return said.replace("ROOT", project.as_posix()).replace("TREE", "build/native-debug").replace(
        "OBJ", "apps/CMakeFiles/demo_app.dir")


@pytest.mark.parametrize("linker", A_SPACE)
def test_a_linkers_place_with_a_space(linker, a_space):
    said, first, second = A_SPACE[linker]
    code, why, *_ = P.diagnose("build", "ninja", said_there(said, a_space),
                               {"root": str(a_space), "tree": "build/native-debug"})
    assert code == "PK601" and why == (f"twice() is defined twice: in apps/demo/twin.cpp{first} and in "
                                       f"apps/demo/more.cpp{second}"), why
    code, why, fixes, *_ = P.diagnose("build", "ninja", said_there(said, a_space).replace("twin", "main").replace(
        "twice()", "main"), {"root": str(a_space), "tree": "build/native-debug"})
    assert f"a program has one main(): apps/demo/more.cpp{second}'s belongs in" in str(fixes[0]), fixes


# Where something is used that nothing defines
@pytest.mark.parametrize("said, where", [
    ("ld.lld: error: undefined symbol: nobody()\n>>> referenced by main.cpp:3 (ROOT/apps/demo/main.cpp:3)\n"
     ">>>               OBJ/demo/main.cpp.o:(main)\n", "apps/demo/main.cpp:3"),
    ("ld.lld: error: undefined symbol: nobody()\n>>> referenced by main.cpp\n"
     ">>>               OBJ/demo/main.cpp.o:(_GLOBAL__sub_I_main)\n", "apps/demo/main.cpp"),
    ("ld.lld: error: undefined symbol: nobody()\n>>> referenced by x.c:12 (/home/conan/my x/x.c:12)\n"
     ">>>               x.c.o:(x) in archive /p/lib/libx.a\n", "x.c:12"),
    ('Undefined symbols for architecture x86_64:\n  "nobody()", referenced from:\n'
     "      ___cxx_global_var_init in main.cpp.o\nld: symbol(s) not found for architecture x86_64\n", "main.cpp"),
    ('Undefined symbols for architecture arm64:\n  "nobody()", referenced from:\n'
     "      demo::run(int) in libdemo.a[2](core.cpp.o)\n", "core.cpp of libdemo.a")])
def test_where_it_is_used(said, where, a_space):
    code, why, *_ = P.diagnose("build", "ninja", said_there(said, a_space), {"root": str(a_space)})
    assert code == "PK601" and why == f"nothing defines nobody() (used in {where})", why


# The file main() belongs in, also in a folder with a space and with Ninja Multi-Config
def test_no_main_names_the_file(a_space):
    said = ('FAILED: [code=1] bin/Debug/tool\n: && /usr/bin/c++ -g -Xlinker --dependency-file="apps/my tool/CMakeFiles/'
            'tool.dir/Debug/link.d" "apps/my tool/CMakeFiles/tool.dir/Debug/main.cpp.o" "apps/my tool/CMakeFiles/'
            'tool.dir/Debug/__/__/generated/tool/app_paths.cpp.o" -o bin/Debug/tool && :\n'
            "/usr/bin/ld: Scrt1.o: in function `_start':\n(.text+0x1b): undefined reference to `main'\n")
    code, why, fixes, *_ = P.diagnose("build", "ninja", said, {"root": str(a_space)})
    assert code == "PK606" and "define int main() in apps/my tool/main.cpp, outside" in str(fixes[0]), fixes
    said = said.replace("my tool/CMakeFiles/tool.dir", "CMakeFiles/demo.dir").replace("Debug/main", "Debug/demo/main")
    fixes = P.diagnose("build", "ninja", said.replace('"', ""), {"root": str(a_space)})[2]
    assert "define int main() in apps/demo/main.cpp, outside" in str(fixes[0]), fixes


# A project someone reaches through a link: the linker has one of its two names, pk the other
@pytest.mark.skipif(os.name == "nt", reason="links need a right on Windows")
def test_a_linkers_place_behind_a_link(a_space, tmp_path):
    link = tmp_path / "a link"
    link.symlink_to(a_space.parent)
    said = A_SPACE["GNU ld"][0].replace("ROOT", f"{link}/demo") + said_there(A_SPACE["Apple's ld"][0], link / "demo")
    context = {"root": str(a_space), "tree": "build/native-debug"}
    wanted = "in apps/demo/twin.cpp{} and in apps/demo/more.cpp{}"
    assert wanted.format(":2", ":7") in P.diagnose("build", "ninja", said, context)[1]
    assert wanted.format("", "") in P.diagnose("build", "ninja", said[said.index("duplicate"):], context)[1]


# Homebrew's GCC 13 on an Intel Mac with macOS 26
def test_gcc_and_a_header_of_apples(tmp_path):
    sdk = "/Library/Developer/CommandLineTools/SDKs/MacOSX26.sdk/usr/include"
    said = (f"In file included from {sdk}/mach/message.h:78,\n                 from {sdk}/mach/mach.h:3,\n"
            f"                 from {tmp_path}/src/demo/core.cpp:9:\n"
            f"{sdk}/mach/message.h:299:1: error: expected constructor, destructor, or type conversion before '('\n")
    context = {"root": str(tmp_path), "tree": "build/native-debug", "compiler": "/usr/local/bin/g++-13"}
    code, why, fixes, *_ = P.diagnose("build", "ninja", said, context)
    assert code == "PK600" and why.startswith("GCC 13 can't compile macOS' own mach/message.h, which "
                                              "src/demo/core.cpp:9 includes: line 299, expected constructor"), why
    assert fixes[0]["run"] == ["pk", "build", "--toolchain=clang"]
    context["compiler"] = "/usr/bin/c++"
    assert P.diagnose("build", "ninja", said, context)[1].startswith("src/demo/core.cpp:9: expected constructor")


# Visual Studio's library refuses an older Clang
def test_a_clang_older_than_visual_studio():
    said = ("C:\\VS\\include\\yvals_core.h(931,1): error: static assertion failed: error STL1000: Unexpected "
            "compiler version, expected Clang 19.0.0 or newer.\n")
    code, why, fixes, *_ = P.diagnose("build", "ninja", said)
    assert code == "PK401" and "needs Clang 19.0.0 or newer" in why and "LLVM" in str(fixes[0]), why


# An older ld says what it can't read of a newer Clang's debug information in the middle of a message
def test_defined_twice_with_a_dwarf_error():
    said = ("[2/2] Linking CXX executable x\n/usr/bin/ld: apps/CMakeFiles/x.dir/more.cpp.o: in function `main':\n"
            "more.cpp:(.text.main+0x0): multiple definition of `main'; /usr/bin/ld: DWARF error: invalid or unhandled "
            "FORM value: 0x23\napps/CMakeFiles/x.dir/main.cpp.o:main.cpp:(.text.main+0x0): first defined here\n")
    code, why, *_ = P.diagnose("build", "ninja", said)
    assert code == "PK601" and why == "main is defined twice: in more.cpp and in main.cpp", why


# samurai (Alpine's ninja) has the command on the line that says the job failed, and what it printed after it
def test_samurai():
    said = ("[1/9] c++ x.o\nninja: job failed with status 1: /usr/bin/g++ -DA=1 -o src/x.cpp.o -c src/x.cpp\n"
            "src/x.cpp:3:1: error: 'y' does not name a type\n"
            "ninja: job failed with status 1: /usr/bin/g++ -DA=1 -o src/z.cpp.o -c src/z.cpp\n"
            "src/z.cpp:1:1: error: 'z' does not name a type\nninja: subcommands failed\n")
    code, why, *_ = P.diagnose("build", "ninja", said)
    assert code == "PK600" and why == "src/x.cpp:3: 'y' does not name a type", why
    assert readers.read("build", "ninja", said, {})[1] == ["FAILED: src/x.cpp.o",
                                                           "src/x.cpp:3:1: error: 'y' does not name a type"]


# Two CMakes in a new build tree delete each other's files
def test_two_cmakes_at_once():
    said = ("CMake Error: This should not have happened. If you see this message, you are probably using a broken "
            "CMakeLists.txt file or a problematic release of CMake\n\nCMake Error at /usr/share/cmake/Modules/Internal/"
            "CheckSourceCompiles.cmake:84 (try_compile):\n  Failed to configure test project build system.\n"
            "Call Stack (most recent call first):\n  CMakeLists.txt:23 (pk_project_setup)\n")
    code, why, *_ = P.diagnose("configure", "cmake", said)
    assert code == "PK500" and "another CMake" in why, why


# A ninja that doesn't work in UTF-8 (WinLibs') can't go to a folder with letters Windows' code page doesn't have
@pytest.mark.parametrize("step, said", [
    ("configure", "CMake Error:\n  Running\n\n   'C:/w/ninja.exe' '-C' 'C:/\u65e5\u672c/b' '-t' 'recompact'\n\n"
                  "  failed with:\n\n   ninja: fatal: chdir to 'C:/??/b' - Invalid argument\n"),
    ("build", "ninja: Entering directory `C:/??/b'\nninja: fatal: chdir to 'C:/??/b' - Invalid argument\n"),
])
def test_a_ninja_without_utf8(step, said):
    code, why, fixes, *_ = P.diagnose(step, "ninja", said)
    assert code == "PK214" and "this ninja only knows" in why and "pip install ninja" in str(fixes[0]), why
    assert P.diagnose(step, "ninja", said.replace("??", "gone"))[0] != "PK214"


# An option the compiler doesn't have, or a macro defined twice: no file and line, and no 'pk build -v' either
@pytest.mark.parametrize("said, why", [
    ("cc1plus: error: '-Wno-error=nonsense': no option '-Wnonsense'\n", "'-Wno-error=nonsense': no option"),
    ("g++-13: error: unrecognized command-line option '-ffoo'\n", "unrecognized command-line option '-ffoo'"),
    ("/usr/bin/clang++: error: unknown argument: '-ffoo'\n", "unknown argument: '-ffoo'"),
    ("error: unknown warning option '-Wfoo' [-Werror,-Wunknown-warning-option]\n", "unknown warning option '-Wfoo'"),
    ("cl : Command line error D8021 : invalid numeric argument '/Wfoo'\n", "D8021 : invalid numeric argument"),
    ("<command-line>: error: \"_FORTIFY_SOURCE\" redefined [-Werror]\n", '"_FORTIFY_SOURCE" redefined'),
])
def test_an_option_the_compiler_refuses(said, why):
    code, found, fixes, *_ = P.diagnose("build", "ninja", f"FAILED: [code=1] x.o\ng++ -c x.cpp\n{said}")
    assert code == "PK600" and why in found and "CXXFLAGS" in str(fixes[0]), found


# clang's last line after every link error isn't about an option
def test_a_link_error_is_not_an_option():
    said = "FAILED: x\nclang: error: linker command failed with exit code 1 (use -v to see invocation)\n"
    assert P.diagnose("build", "ninja", said)[0] == "PK604"


# The compiler, ar or a program of the project that crashes
@pytest.mark.parametrize("tool, said, who", [
    ("ninja", "FAILED: [code=139] lib/libx.a\n: && ar qc lib/libx.a x.o && :\nSegmentation fault (core dumped)\n",
     "a program the build runs crashed making lib/libx.a"),
    ("ninja", "FAILED: x.o\ng++ -c x.cpp\nx.cpp:3:1: internal compiler error: in f, at cp/b.cc:12\n", "the compiler"),
    ("ninja", "FAILED: x.o\nclang++ -c x.cpp\nPLEASE submit a bug report to https://bugs.llvm.org/\n", "the compiler"),
    ("ninja", "ninja: job terminated due to signal 11: /usr/bin/ar qc x.a x.o\n", "a program"),
    ("make", "make[2]: *** [src/CMakeFiles/x.dir/build.make:97: lib/libx.a] Segmentation fault (core dumped)\n",
     "a program"),
    ("", "x.cpp(3): fatal error C1001: Internal compiler error.\n", "the compiler"),
])
def test_a_crash(tool, said, who):
    code, why, fixes, *_ = P.diagnose("build", tool, said)
    assert code == "PK609" and why.startswith(who), why
    assert fixes[0]["run"] == ["pk", "build", "-j1"]


# lld is the linker of FreeBSD and OpenBSD, and says it in its own way, as mold does
@pytest.mark.parametrize("linker", ["ld.lld: error", "ld: error", "mold: error", "lld-link: error"])
def test_undefined_with_lld(linker):
    said = f"[2/2] Linking CXX executable x\n{linker}: undefined symbol: f(int)\n" \
        ">>> referenced by main.cpp:3 (/p/main.cpp:3)\n"
    code, why, *_ = P.diagnose("build", "ninja", said)
    assert code == "PK601" and why == "nothing defines f(int) (used in main.cpp:3)"
    assert P.diagnose("build", "ninja", said.replace("f(int)", "main"))[0] == "PK606"


# link.exe's names without the mangled ones
def test_undefined_with_msvc():
    said = ('[2/2] Linking CXX executable x.exe\nmain.cpp.obj : error LNK2019: unresolved external symbol "int __cdecl '
            'nobody(void)" (?nobody@@YAHXZ) referenced in function main\nx.exe : fatal error LNK1120: 1 unresolved '
            "externals\n")
    code, why, *_ = P.diagnose("build", "ninja", said)
    assert code == "PK601" and why == "nothing defines int __cdecl nobody(void) (used in main.cpp)", why


# Mistakes in a CMakeLists.txt of yours: the line to correct, not another configure
@pytest.mark.parametrize("said, fix", [
    ('CMake Error at apps/CMakeLists.txt:5 (pk_create_ap):\n  Unknown CMake command "pk_create_ap".  Did you mean:\n'
     '  "pk_create_app"?\n', "correct apps/CMakeLists.txt line 5"),
    ('CMake Error at apps/CMakeLists.txt:7:\n  Parse error.  Function missing ending ")".  End of file reached.\n',
     "correct apps/CMakeLists.txt line 7"),
    ('CMake Error at apps/CMakeLists.txt:5:\n  Parse error.  Expected a command name, got unquoted argument with text\n'
     '  "<<<<<<<".\n', "settle the merge conflict in apps/CMakeLists.txt"),
    ("CMake Error at cmake/projectkit/ApplicationCreator.cmake:211 (message):\n  pk_create_app (func): No sources "
     "found for 'two' in its folders (it has no\n  'DEFAULT_DIRS' and no 'SOURCE_DIR') and none were given via "
     "'SOURCES'.\nCall Stack (most recent call first):\n  apps/CMakeLists.txt:5 (pk_create_app)\n",
     "NAME two DEFAULT_DIRS")])
def test_mistakes_in_cmakelists(said, fix):
    code, _why, fixes, *_ = P.diagnose("configure", "cmake", said)
    assert code in ("PK500", "PK506") and fix in str(fixes[0]) and "--reset" not in str(fixes), fixes


# What the kit says about packages is not a mistake in the line that uses them
@pytest.mark.parametrize("said, code, fix", [
    ("packages on xrepo need xmake, and it is not on PATH:\n  install it (https://xmake.io), or give it with "
     "-DXMAKE_CMD=/path/to/xmake.", "PK300", "xmake"),
    ("https://example.com/x.git is fetched with git, and git is not on\n  PATH: install git.", "PK300", "git"),
    ("/p/deps.json: package 'fmt': 'cmake.targets' must be an array of strings.", "PK500", "correct deps.json, or")])
def test_mistakes_with_packages(said, code, fix):
    text = (f"CMake Error at cmake/projectkit/Dependencies.cmake:500 (message):\n  {said}\nCall Stack (most recent "
            "call first):\n  tests/CMakeLists.txt:1 (pk_deps_find)\n")
    found, _why, fixes, *_ = P.diagnose("configure", "cmake", text)
    assert found == code and fix in str(fixes[0]), fixes


# No network, a proxy that is off, a proxy with a certificate of its own: PK402 with the server's name,
# not a mistake in deps.json
@pytest.mark.parametrize("step, tool, said, why, fix", [
    ("configure", "cmake", "CMake Error at cmake/projectkit/Dependencies.cmake:415 (message):\n  could not fetch "
     "https://github.com/cpm-cmake/CPM.cmake.git at v0.43.2 (git\n  fetch;origin):\n\n  fatal: unable to access "
     "'https://github.com/cpm-cmake/CPM.cmake.git/': Failed\n  to connect to 127.0.0.1 port 9 after 0 ms: Couldn't "
     "connect to server\n", "no connection to github.com", "HTTPS_PROXY"),
    ("configure", "cmake", "CMake Error at x.cmake:1 (message):\n  fatal: unable to access "
     "'https://example.com/a.git/': SSL certificate problem:\n  unable to get local issuer certificate\n",
     "example.com answered with a certificate this machine doesn't trust: a proxy between you and it has its own",
     "http.sslCAInfo"),
    ("deps", "conan", "ERROR: Package 'fmt/11.0.2' not resolved: Unable to connect to remote "
     "conancenter=https://center2.conan.io\nHTTPSConnectionPool(host='center2.conan.io', port=443): Max retries "
     "exceeded (Caused by SSLError(...))\n",
     "the remote conancenter answered with a certificate Conan doesn't trust: a proxy between you and it has its own",
     "cacert_path"),
    ("deps", "conan", "ERROR: Package 'fmt/11.0.2' not resolved: Unable to connect to remote "
     "conancenter=https://center2.conan.io\n", "Conan could not reach the remote conancenter", "check the network")])
def test_no_network(step, tool, said, why, fix):
    code, told, fixes, *_ = P.diagnose(step, tool, said)
    assert (code, told) == ("PK402", why) and fix in str(fixes[0]), fixes


# A download that failed with a warning isn't why the configure failed
def test_a_warning_about_the_network():
    said = ("-- fetching the sample data\nCMake Warning at data.cmake:4 (message):\n  no sample data: Couldn't resolve "
            "host name (https://example.com/data.zip)\nCall Stack (most recent call first):\n  CMakeLists.txt:9 "
            "(include)\n\n-- status: Could not connect to https://example.com\n")
    code, why, *_ = P.diagnose("configure", "cmake", said + "CMake Error at CMakeLists.txt:12 (add_subdirectory):\n  "
                               "add_subdirectory given source \"nosuch\" which is not an existing directory.\n")
    assert code != "PK402" and "example.com" not in why, why


# Windows' tools end their lines with \r\n: every reader finds the same in them
@pytest.mark.parametrize("step, tool, said", [
    ("build", "ninja", "FAILED: x\nld.lld: error: undefined symbol: WinMain\n>>> referenced by libmingw32.a(x.o)\n"),
    ("build", "ninja", "FAILED: x.exe\nC:/m/bin/ld.exe: cannot find -lnosuch: No such file or directory\n"),
    ("build", "ninja", "FAILED: x.exe\nb.cpp.obj : error LNK2005: main already defined in a.cpp.obj\n"),
    ("build", "ninja", "FAILED: a.obj\nas.exe: memory exhausted\n"), ("test", "ctest", CTEST),
    ("build", "ninja", NINJA_COMPILE), ("configure", "cmake", CMAKE_FIND_PACKAGE)])
def test_line_ends_of_windows(step, tool, said):
    assert P.diagnose(step, tool, said.replace("\n", "\r\n")) == P.diagnose(step, tool, said)


# musl's and the BSDs' own words for a machine in the way
@pytest.mark.parametrize("said, code", [
    ("cc1plus: error: a.o: Out of memory", "PK607"), ("ld: a.o: No file descriptors available", "PK215"),
    ("as: a.o: Quota exceeded", "PK215"), ("ld: error: a.o: Disc quota exceeded", "PK215")])
def test_the_machine_in_other_words(said, code):
    assert P.diagnose("build", "ninja", f"[1/2] Building CXX object a.o\nFAILED: a.o\n{said}\n")[0] == code


# GCC prints the whole source line of an error. With a picture as numbers in it (150 KB without a space) pk read that
# for minutes
def test_an_error_in_an_endless_line():
    numbers = ",".join(["0x1f"] * 30000)
    said = ("FAILED: [code=1] x.o\nc++ -c x.cpp\nx.cpp:2:9: error: narrowing conversion of '200' from 'int' to 'char'\n"
            f"    2 | char x[] = {{{numbers},200}};\n      |{' ' * 150000}^~~\n")
    start = time.monotonic()
    code, why, _fixes, details, _docs = P.diagnose("build", "ninja", said)
    assert time.monotonic() - start < 20
    assert code == "PK600" and why.startswith("x.cpp:2: narrowing conversion of '200'"), why
    assert details[-2].startswith("    2 | char x[] = {0x1f,0x1f,") and len(details[-2]) < 1100, details[-2][-100:]
    assert details[-2].endswith(" characters, all of them in the log)") and details[-1] == "      |"


@pytest.mark.parametrize("line", ["x" * 100000, "0x1f,0xa0," * 10000, " " * 100000, "a.b: error: c " * 7000,
                                  "cannot find x " * 7000, "/usr/bin/ld: " * 7000, "in function `f' " * 6000])
def test_no_reader_is_slow_with_an_endless_line(line, monkeypatch):
    monkeypatch.setattr(readers, "LONGEST", 10 ** 9)
    for step, tool in (("build", "ninja"), ("configure", "cmake"), ("deps", "conan"), ("test", "ctest")):
        start = time.monotonic()
        P.diagnose(step, tool, f"FAILED: [code=1] x.o\nc++ -c x.cpp\nx.cpp:2:9: error: it is here\n{line}\n")
        assert time.monotonic() - start < 10, (step, tool)


# The terminal gets such a line cut, the log all of it
def test_a_step_cuts_an_endless_line(tmp_path, capsys):
    run = steps.Runner(str(tmp_path), False, False).run
    run([sys.executable, "-c", "print('x' * 9000); print('y' * 4096)"], "a step", "a tool", "step")
    shown = capsys.readouterr().out
    assert "x ... (9000 characters, all of them in build/pk-logs/step.log)" in shown and "x" * 1001 not in shown
    assert "y" * 4096 in shown and "x" * 9000 in (tmp_path / "build" / "pk-logs" / "step.log").read_text()


# With make an error is on the terminal before make says that a step failed: which lines the problem still needs
@pytest.mark.parametrize("said, left", [
    ("x.cpp:1:5: error: no\n    1 | int\ngmake[2]: *** [x.make:9: x.o] Error 1\ngmake: *** [all] Error 2\n", []),
    ("gmake[2]: *** [x.make:9: x] Error 1\ngmake[1]: *** [Makefile2:1: all] Error 2\n",
     ["gmake[2]: *** [x.make:9: x] Error 1"]),
    ("a.cpp:1:5: error: no\nmake[2]: *** [x.make:9: a.o] Error 1\nmake[2]: *** Waiting for unfinished jobs....\n"
     "b.cpp:2:5: error: neither\nmake[2]: *** [x.make:9: b.o] Error 1\nmake: *** [all] Error 2\n",
     ["b.cpp:2:5: error: neither"]),
    ("The following files were removed:\n  -/p/x.cpp\n-- Generating done\nmake[1]: Entering directory '/p'\n"
     "make[1]: *** No rule to make target 'y.cpp', needed by 'y.o'.  Stop.\nmake: *** [all] Error 2\n",
     ["make[1]: *** No rule to make target 'y.cpp', needed by 'y.o'.  Stop."]),
    ("CMake Error at CMakeLists.txt:2 (nope):\n  Unknown CMake command \"nope\".\n\nmake: *** [all] Error 2\n",
     ["CMake Error at CMakeLists.txt:2 (nope):", '  Unknown CMake command "nope".'])])
def test_make_leaves_out_what_is_printed(said, left, tmp_path, capsys):
    runner = steps.Runner(str(tmp_path), False, False)
    done = runner.run([sys.executable, "-c", f"print({said!r}, end='')"], "a step", "make", "step")
    details = P.diagnose("build", "make", done.text)[3]
    assert [line for line in details if line not in done.printed] == left, details
