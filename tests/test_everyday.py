"""What makes the day shorter: pk watch, coverage, debug, bump, 'pk dep add' without a version, pk new --ext."""

import os
import re
import shutil
import signal
import subprocess
import sys
import time

import pytest

from conftest import ROOT, program, requires_cmake

sys.path.insert(0, str(ROOT / "cmake" / "projectkit" / "scripts"))

from pklib import coverage, crash, watch  # noqa: E402

requires_ninja = pytest.mark.skipif(shutil.which("ninja") is None, reason="ninja not installed")

# -- pk bump ----------------------------------------------------------------------


def test_bump(pk, tmp_path):
    assert pk("new", "rocket", "--no-git", "--deps=none", "--version=1.4.9")[0] == 0
    project = tmp_path / "rocket"
    cmake = project / "CMakeLists.txt"
    text = cmake.read_bytes().replace(b"\n", b"\r\n")
    cmake.write_bytes(text)
    assert pk("bump", cwd=project) == (0, "rocket 1.4.9\n")
    now = "1.4.9"
    for wanted, new in (("patch", "1.4.10"), ("minor", "1.5.0"), ("major", "2.0.0"), ("v2.1.0", "2.1.0"),
                        ("0.3", "0.3"), ("patch", "0.3.1")):
        code, out = pk("bump", wanted, cwd=project)
        assert code == 0 and f"rocket {now} -> {new}" in out and f"git tag -s v{new} " in out, out
        assert cmake.read_bytes() == text.replace(b"1.4.9", new.encode()), wanted
        now = new
    before = cmake.read_bytes()
    assert pk("bump", "major", "-n", cwd=project)[1] == "rocket 0.3.1 -> 1.0.0\n" and cmake.read_bytes() == before
    code, out = pk("bump", "mayor", cwd=project)
    assert code == 2 and "pk bump major" in out
    cmake.write_text("cmake_minimum_required(VERSION 3.25)\nproject(rocket CXX)\n")
    code, out = pk("bump", "minor", cwd=project)
    assert code == 1 and "has no VERSION" in out


# -- pk run --with, pk debug ---------------------------------------------------------

@requires_cmake
def test_the_debugger_in_front(pk, tmp_path, monkeypatch):
    assert pk("new", "rocket", "--no-git", "--deps=none")[0] == 0
    project = tmp_path / "rocket"
    for name in ("gdb", "lldb"):
        monkeypatch.setenv(f"PK_{name.upper()}", str(program(tmp_path / "tools", name, "import sys; print(sys.argv)")))
    app = re.escape("bin" + os.sep + "rocket" + (".exe" if os.name == "nt" else ""))
    for typed, expected in ((["debug", "--with=lldb"], rf"lldb -- .*{app}"),
                            (["debug", "--with=gdb", "--", "--fast"], rf"gdb --args .*{app} --fast"),
                            (["run", "--with=gdb -q", "--", "x"], rf"gdb -q --args .*{app} x"),
                            (["run", "--with=time -v"], rf"time -v .*{app}")):
        code, out = pk(*typed[:1], "-n", *typed[1:], cwd=project)
        said = out.replace('"', "").replace("'", "")
        assert (code == 0 and re.search(expected, said)) or "needs time" in out, out
    code, out = pk("build", "--with=gdb", cwd=project)
    assert code == 2 and "'build' does not take --with=PROGRAM" in out


def test_exit_code_of_what_ran_it(monkeypatch):
    assert crash.exit_status(3) == 3  # valgrind's --error-exitcode is pk's


# -- pk watch ------------------------------------------------------------------------

def test_what_is_watched(tmp_path):
    for name in ("src/a.cpp", "build/x.o", ".git/index", "src/.#a.cpp", "src/a.cpp~", "build-other/y", ".pk/tree.conf",
                 "deps.json", "compile_commands.json", ".cache/z"):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x")
    found = watch.snapshot(str(tmp_path))
    names = {os.path.relpath(path, tmp_path).replace(os.sep, "/") for path in found}
    assert names == {"src/a.cpp", ".pk/tree.conf", "deps.json"}
    (tmp_path / "src/a.cpp").write_text("xy")
    (tmp_path / "deps.json").unlink()
    (tmp_path / "src/b.cpp").write_text("x")
    assert watch.named(watch.changes(found, watch.snapshot(str(tmp_path))), str(tmp_path)) == \
        "deps.json, src/a.cpp, src/b.cpp"


def until(condition, seconds=60):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if condition():
            return True
        time.sleep(0.1)
    return False


@pytest.mark.slow
@pytest.mark.skipif(os.name == "nt", reason="Ctrl+C can't be sent to one program there")
@requires_cmake
@requires_ninja
def test_watch(pk, tmp_path):
    assert pk("new", "rocket", "--no-git", "--deps=none", "--kind=app")[0] == 0
    project, log = tmp_path / "rocket", tmp_path / "log"
    main = project / "src/main.cpp"
    # a program that runs until it is stopped, as a server or a window does
    text = '#include <cstdio>\n#include <unistd.h>\nint main() {\n  std::puts("up 1");\n  std::fflush(stdout);\n' \
           "  for (;;) {\n    sleep(1);\n  }\n}\n"
    main.write_text(text)
    with open(log, "w") as out:
        running = subprocess.Popen([sys.executable, "scripts/pk.py", "watch", "run"], cwd=project, stdout=out,
                                   stderr=subprocess.STDOUT, start_new_session=True,
                                   env={**os.environ, "NO_COLOR": "1", "PK_HOME": str(tmp_path / "home")})
    try:
        assert until(lambda: "up 1" in log.read_text()), log.read_text()
        main.write_text(text.replace("up 1", "up 2"))
        assert until(lambda: "up 2" in log.read_text()), log.read_text()
        assert "changed: src/main.cpp" in log.read_text()
        main.write_text(text.replace("int main", "int nothing"))  # doesn't link: waits for the next change
        assert until(lambda: "exit code 1, watching" in log.read_text()), log.read_text()
        main.write_text(text.replace("up 1", "up 3"))
        assert until(lambda: "up 3" in log.read_text()), log.read_text()
        running.send_signal(signal.SIGINT)
        assert running.wait(20) == 0, log.read_text()
    finally:
        if running.poll() is None:
            os.killpg(running.pid, signal.SIGKILL)
    # nothing it started is left
    exe = str(project / "build/native-debug/bin/rocket")
    assert until(lambda: exe not in subprocess.run(["ps", "-Ao", "args"], capture_output=True, text=True).stdout, 10)


# -- pk coverage ----------------------------------------------------------------------

GCC = """\
        -:    0:Source:/home/me/rocket/src/core.cpp
        -:    0:Graph:/tmp/x.gcno
        -:    0:Runs:1
        -:    1:#include <core.hpp>
        2:    3:int twice(int a) {
       2*:    4:  if (a > 100)
    #####:    5:    return 0;
    =====:    6:  throw a;
        -:    7:}
    1.5k:     8:  loop();
------------------
_ZN4half:
        1:    9:T half(T value) {
------------------
        0:    9:T half(T value) {
"""


def test_the_counts(tmp_path):
    (tmp_path / "x.gcov").write_text(GCC)
    source, lines = coverage.parse(str(tmp_path / "x.gcov"))
    assert source == "/home/me/rocket/src/core.cpp"
    assert [line for line, count in lines.items() if count] == [3, 4, 8, 9] and sorted(lines) == [3, 4, 5, 6, 8, 9]
    assert coverage.ranges([9, 3, 4, 5, 12, 13]) == "3-5, 9, 12-13"
    report = coverage.lcov({"src/core.cpp": lines}, str(tmp_path))
    assert "DA:5,0\n" in report and "LF:6\nLH:4\nend_of_record\n" in report


def test_what_reads_the_counts(tmp_path, monkeypatch):
    for name in ("gcov", "gcov-14", "llvm-cov-18", "x86_64-linux-gnu-gcov-13"):
        (tmp_path / name).write_text("")
    monkeypatch.setattr(coverage, "have", lambda name: False)
    monkeypatch.setattr(coverage, "host_platform", lambda: "linux")
    if os.name != "nt":
        for compiler, kind, expected in (("g++-14", "gnu", ["gcov-14"]), ("c++", "gnu", ["gcov"]),
                                         ("x86_64-linux-gnu-g++-13", "gnu", ["x86_64-linux-gnu-gcov-13"]),
                                         ("clang++-18", "clang", ["llvm-cov-18", "gcov"])):
            argv = coverage.reader(str(tmp_path / compiler), kind).argv
            assert [os.path.basename(word) for word in argv] == expected, compiler
    with pytest.raises(coverage.CoverageError) as error:
        coverage.reader("/nowhere/clang++-19", "clang")
    assert str(error.value) == "llvm-cov-19"


@pytest.mark.slow
@pytest.mark.skipif(shutil.which("gcov") is None or shutil.which("g++") is None or sys.platform in ("win32", "darwin"),
                    reason="needs GCC itself, and gcov")
@requires_cmake
@requires_ninja
@pytest.mark.parametrize("generator", ["ninja", "multi"])
def test_coverage(pk, tmp_path, monkeypatch, generator):
    monkeypatch.setenv("PK_TOOLCHAIN", "gcc")
    assert pk("new", "rocket", "--no-git", "--deps=none", f"--generator={generator}")[0] == 0
    project = tmp_path / "rocket"
    with open(project / "src/rocket/core.cpp", "a", encoding="utf-8") as file:
        file.write("\nint untested(int a) {\n  return a;\n}\n")
    code, out = pk("coverage", cwd=project)
    assert code == 0, out
    rows = dict(re.findall(r"^(\S+) +[0-9]+ +([0-9.]+)%", out, re.MULTILINE))
    assert float(rows["src/rocket/core.cpp"]) == 50.0 and float(rows["apps/rocket/main.cpp"]) == 0.0
    assert "tests/" not in out.split("FILE")[1] and "tools/" not in out.split("FILE")[1]
    tree = "build/native-debug-coverage" if generator == "ninja" else next(project.glob("build/*coverage"))
    report = (project / tree / "lcov.info").read_text()
    assert f"SF:{project.resolve()}/src/rocket/core.cpp" in report
    # the counts start again, the app is out of them with --no-apps, and --min is a limit
    code, out = pk("coverage", "--no-apps", "--min=60", cwd=project)
    assert code == 1 and "[PK704]" in out and "the tests run 50.0% of the lines, and --min is 60%" in out, out
    assert "apps/" not in out.split("FILE")[1]
    assert pk("coverage", "--min=50%", cwd=project)[0] == 0
    assert pk("coverage", "--min=many", cwd=project)[0] == 2


# -- pk dep add NAME, pk dep search ------------------------------------------------------

CONAN = """
import json, os, sys
with open(os.environ["CONAN_LOG"], "a") as log:
    log.write(" ".join(sys.argv[1:]) + "\\n")
known = {"fmt": ["9.1.0", "10.2.1", "11.0.2", "12.0.0-rc1"], "zlib": ["1.2.13", "1.3.1"], "zlib-ng": ["2.1.6"],
         "json-c": ["0.9", "0.17", "0.18"], "libcbor": ["cci.20230101", "cci.20240501"],
         "calver": ["2024.1", "2024.10"]}
if sys.argv[1] == "search":
    if os.environ.get("NO_REMOTE"):
        print(json.dumps({"conancenter": {"error": "Unable to connect to conancenter"}}))
        sys.exit(0)
    import fnmatch
    pattern = sys.argv[2] if "/" in sys.argv[2] else sys.argv[2] + "/*"
    found = {f"{name}/{version}": {} for name in known for version in known[name]
             if fnmatch.fnmatch(f"{name}/{version}", pattern)}
    print(json.dumps({"private": {}, "conancenter": found}))
elif sys.argv[1:3] == ["lock", "create"]:
    path = sys.argv[-1].split("=", 1)[1] if "--lockfile-out" in sys.argv[-1] else None
    for word in sys.argv:
        if word.startswith("--lockfile-out="):
            open(word.split("=", 1)[1], "w").write('{"version": "0.5", "requires": [], "build_requires": []}')
"""


@pytest.fixture
def conan(tmp_path, monkeypatch):
    monkeypatch.setenv("PK_CONAN", str(program(tmp_path / "tools", "conan", CONAN)))
    monkeypatch.setenv("CONAN_LOG", str(tmp_path / "conan.log"))


def test_add_the_newest(pk, tmp_path, conan):
    assert pk("new", "rocket", "--no-git")[0] == 0
    project = tmp_path / "rocket"
    for name, ref in (("fmt", "fmt/[>=11.0.2 <12]"), ("json-c", "json-c/[>=0.18 <0.19]"), ("calver", "calver/2024.10"),
                      ("libcbor", "libcbor/cci.20240501")):
        code, out = pk("dep", "add", name, "--no-cmake", cwd=project)
        assert code == 0 and f'"ref": "{ref}"' in (project / "deps.json").read_text(), out
    code, out = pk("dep", "add", "fmt", cwd=project)
    assert code == 1 and "'fmt' is already in deps.json" in out
    code, out = pk("dep", "add", "zlb", cwd=project)
    assert code == 1 and "[PK403]" in out and "pk dep search zlb" in out, out
    code, out = pk("dep", "add", "Fmt/11", "--no-cmake", cwd=project)
    assert code == 1 and "[PK410]" in out


def test_search(pk, tmp_path, conan, monkeypatch):
    assert pk("new", "rocket", "--no-git")[0] == 0
    project = tmp_path / "rocket"
    code, out = pk("dep", "search", "zlib", cwd=project)
    assert code == 0 and re.search(r"^ *zlib +1\.3\.1 +2$", out, re.MULTILINE) and "zlib-ng" in out, out
    code, out = pk("dep", "search", "fmt", cwd=project)
    assert "fmt  12.0.0-rc1 11.0.2 10.2.1 9.1.0" in out and "pk dep add fmt    (the newest: 11.0.2)" in out, out
    code, out = pk("dep", "search", "nosuch", cwd=project)
    assert code == 1 and "no package's name has 'nosuch' in it" in out
    monkeypatch.setenv("NO_REMOTE", "1")
    code, out = pk("dep", "search", "fmt", cwd=project)
    assert code == 1 and "[PK402]" in out and "Unable to connect" in out, out


# -- pk new --ext ------------------------------------------------------------------------

@pytest.mark.parametrize("ext, header, source", [("cc", "hh", "cc"), ("h/cpp", "h", "cpp"),
                                                 (".hxx/.cxx", "hxx", "cxx")])
def test_extensions(pk, tmp_path, ext, header, source):
    assert pk("new", "rocket", "--no-git", f"--ext={ext}", "--layout=merged")[0] == 0
    project = tmp_path / "rocket"
    assert (project / f"src/rocket/core.{header}").is_file() and (project / f"src/rocket/core.{source}").is_file()
    for path in (f"src/rocket/core.{source}", f"apps/rocket/main.{source}", f"tests/rocket/tests_core.{source}",
                 "scripts/helpers/verify/consumer.cpp"):
        assert f"#include <rocket/core.{header}>" in (project / path).read_text(), path
    assert f'SOURCES "codegen.{source}"' in (project / "tools/CMakeLists.txt").read_text()
    assert "#include <rocket/export.hpp>" in (project / f"src/rocket/core.{header}").read_text()
    left = [path for folder in ("src", "apps", "tests", "tools") for path in (project / folder).rglob("*")
            if path.suffix in {".hpp", ".cpp"} - {f".{header}", f".{source}"}]
    assert not left
    # and what comes later
    assert pk("add", "class", "Engine", cwd=project)[0] == 0
    assert (project / f"src/rocket/engine.{header}").is_file() and (project / f"src/rocket/engine.{source}").is_file()


@pytest.mark.slow
@requires_cmake
@requires_ninja
def test_extensions_build(pk, tmp_path):
    assert pk("new", "rocket", "--no-git", "--deps=none", "--ext=hh/cc", "--layout=tiny")[0] == 0
    project = tmp_path / "rocket"
    assert (project / "rocket.hh").is_file() and (project / "main.cc").is_file()
    code, out = pk("test", cwd=project)
    assert code == 0, out


def test_wrong_extensions(pk, tmp_path):
    for ext in ("txt", "cpp/hpp", "hh/py"):
        code, out = pk("new", "rocket", "--no-git", f"--ext={ext}")
        assert code == 1 and "--ext is HEADER/SOURCE" in " ".join(out.split()), out
    assert pk("new", "rocket", "--no-git", "--lang=c", "--ext=h/cc")[0] == 1
    assert pk("config", "set", "new.ext", "h/cpp")[0] == 0 and pk("config", "set", "new.ext", "x")[0] == 2
