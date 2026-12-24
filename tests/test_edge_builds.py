"""Builds in the states projects get into: moved, copied, half written, in a
folder with odd signs, with a compiler cache that can't work. dev/stress.py
has the long version of this, for a machine to run on its own."""

import os
import re
import shutil

import pytest

from conftest import program, requires_cmake

requires_ninja = pytest.mark.skipif(shutil.which("ninja") is None, reason="ninja not installed")
posix = pytest.mark.skipif(os.name == "nt", reason="POSIX only")
pytestmark = [pytest.mark.slow, requires_cmake, requires_ninja]


@pytest.fixture
def project(pk, tmp_path):
    assert pk("new", "rocket", "--vcs=none", "--deps=none", "--tests=none")[0] == 0
    return tmp_path / "rocket"


def option(project, name):
    cache = (project / "build" / "native-debug" / "CMakeCache.txt").read_text(encoding="utf-8")
    found = re.search(rf"^{name}:[A-Z]+=(.*)$", cache, re.MULTILINE)
    return found.group(1) if found else None


# A project that was moved builds where it is now, and keeps the flags it had
def test_a_moved_project(pk, project, tmp_path):
    code, out = pk("build", "--lib=shared", cwd=project)
    assert code == 0, out
    moved = tmp_path / "moved [1] here"
    shutil.move(str(project), str(moved))
    code, out = pk("run", cwd=moved)
    assert code == 0 and "the project moved here from" in out and "rocket 0.0.0" in out, out
    assert option(moved, "ROCKET_LIBRARY_TYPE") == "SHARED"
    assert "==> configure" not in pk("build", cwd=moved)[1]


# A copy builds its own sources, not the original's
def test_a_copied_project(pk, project, tmp_path):
    assert pk("build", cwd=project)[0] == 0
    copy = tmp_path / "copy"
    shutil.copytree(project, copy, symlinks=True)
    source = copy / "src" / "rocket" / "core.cpp"
    source.write_text(source.read_text(encoding="utf-8") + "\n#error in the copy\n", encoding="utf-8")
    code, out = pk("build", cwd=copy)
    assert code == 1 and "in the copy" in out, out
    assert pk("build", cwd=project)[0] == 0


# Build files a crash left half written are made again, once
def test_broken_build_files(pk, project):
    assert pk("build", "--werror", cwd=project)[0] == 0
    (project / "build" / "native-debug" / "build.ninja").write_text("rule CXX_\n  comm")
    code, out = pk("build", cwd=project)
    assert code == 0 and "making them again" in out, out
    assert option(project, "ROCKET_WERROR") == "ON"
    (project / "build" / "native-debug" / "CMakeCache.txt").write_bytes(b"\0\1\2")
    code, out = pk("build", cwd=project)
    assert code == 0 and "CMakeCache.txt is broken" in out, out


# Ninja Multi-Config has more of them, with names of their own
@pytest.mark.parametrize("file", ["build-Debug.ninja", "CMakeFiles/impl-Debug.ninja", "CMakeFiles/common.ninja"])
def test_broken_build_files_of_multi_config(pk, project, file):
    assert pk("build", "--generator=multi", cwd=project)[0] == 0
    assert (project / "build" / "native-debug" / file).is_file()
    (project / "build" / "native-debug" / file).write_text("rule CXX_\n  comm")
    code, out = pk("build", cwd=project)
    assert code == 0 and "making them again" in out, out


# make only says that a step failed after the compiler's errors, which are on the terminal by then
@posix
@pytest.mark.skipif(shutil.which("make") is None, reason="make not installed")
def test_make_prints_an_error_once(pk, project, monkeypatch):
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)  # pk folds the whole output there, with the error in it
    (project / "apps" / "rocket" / "main.cpp").write_text("int broken( { return 1; }\n")
    code, out = pk("build", "--generator=Unix Makefiles", cwd=project)
    errors = [line for line in out.splitlines() if "main.cpp:1" in line and "error: " in line]
    assert code == 1 and errors and len(errors) == len(set(errors)), out
    assert "Error 1" not in out and "error[PK600]" in out, out


# rebuild deletes the tree, not the choices made for it; --reset forgets them
def test_rebuild_keeps_the_flags(pk, project):
    assert pk("build", "--lib=shared", "--no-apps", cwd=project)[0] == 0
    assert pk("rebuild", cwd=project)[0] == 0
    assert option(project, "ROCKET_LIBRARY_TYPE") == "SHARED" and option(project, "ROCKET_BUILD_APPS") == "OFF"
    assert pk("rebuild", "--reset", cwd=project)[0] == 0
    assert option(project, "ROCKET_LIBRARY_TYPE") != "SHARED"


# A compiler cache that can't compile here is left out, with a note, instead of failing every file. Another user's
# still has the answer for a file it saw before
@posix
@pytest.mark.parametrize("seen", ["", "grep -qsF 'int pk_check(void)' check.c* && exec \"$@\"\n"])
def test_a_compiler_cache_that_fails(pk, project, tmp_path, monkeypatch, seen):
    folder = tmp_path / "bin"
    folder.mkdir()
    for name in ("ccache", "sccache"):
        (folder / name).write_text(f"#!/bin/sh\n{seen}echo 'ccache: error: Permission denied' >&2\nexit 1\n")
        (folder / name).chmod(0o755)
    monkeypatch.setenv("PATH", os.pathsep.join([str(folder), os.environ["PATH"]]))
    code, out = pk("build", "--verbose", cwd=project)
    assert code == 0 and "it can't compile here" in out and "Permission denied" in out, out


# Alpine's and Gentoo's GCC define _FORTIFY_SOURCE by themselves, before the kit does
@posix
def test_a_compiler_with_a_fortify_source(pk, project, tmp_path, monkeypatch):
    for variable, name in (("CC", "gcc"), ("CXX", "g++")):
        real, stand_in = shutil.which(name), tmp_path / "bin" / name
        if not real:
            pytest.skip(f"no {name}")
        stand_in.parent.mkdir(exist_ok=True)
        stand_in.write_text(f'#!/bin/sh\nexec {real} -D_FORTIFY_SOURCE=2 "$@"\n')
        stand_in.chmod(0o755)
        monkeypatch.setenv(variable, str(stand_in))
    code, out = pk("build", "release", "--werror", cwd=project)
    assert code == 0, out


# pk stage checks the package it installed from any folder: with a space, a bracket, or an accent. MSYS2's shells
# set a UTF-8 locale, and MinGW's ld then found nothing in that last one
@pytest.mark.parametrize("name", ["my [first] project", "\u00fcn\u00efc\u00f6d\u00e9"])
def test_stage_in_an_odd_folder(pk, tmp_path, monkeypatch, name):
    for variable in ("LANG", "LC_ALL"):
        monkeypatch.setenv(variable, "en_US.UTF-8")
    folder = tmp_path / name
    folder.mkdir()
    assert pk("new", "rocket", "--vcs=none", "--deps=none", "--tests=none", cwd=folder)[0] == 0
    code, out = pk("stage", cwd=folder / "rocket")
    assert code == 0 and "failed: 0" in out, out


# Fedora, RHEL and openSUSE install into lib64 when Conan's toolchain doesn't say lib
def test_stage_finds_lib64(pk, project):
    code, out = pk("stage", "-D", "CMAKE_INSTALL_LIBDIR=lib64", cwd=project)
    assert code == 0 and "failed: 0" in out and "lib64/cmake/rocket/rocketConfig.cmake" in out, out


# --prefix=~/x is the home folder's (bash passes the ~ on), and ../x starts where pk was run
def test_install_prefix_as_typed(pk, project, tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    for name in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(name, str(home))
    code, out = pk("install", "--prefix=~/apps", cwd=project)
    assert code == 0 and (home / "apps" / "include" / "rocket").is_dir() and not (project / "~").exists(), out
    assert pk("install", "--prefix=../out", cwd=project / "src")[0] == 0
    assert (project / "out" / "include" / "rocket").is_dir()


# A first configure that failed leaves nothing behind but the flags: what it failed on can be put right
def test_after_a_failed_configure(pk, project, monkeypatch):
    monkeypatch.setenv("CMAKE_TOOLCHAIN_FILE", "/nowhere/toolchain.cmake")
    code, out = pk("build", "--werror", cwd=project)
    assert code == 1 and "error[PK202]" in out and "CMAKE_TOOLCHAIN_FILE names /nowhere/toolchain.cmake" in out, out
    monkeypatch.delenv("CMAKE_TOOLCHAIN_FILE")
    code, out = pk("build", cwd=project)
    assert code == 0, out
    assert option(project, "ROCKET_WERROR") == "ON"


def standards(project):
    commands = (project / "build" / "native-debug" / "compile_commands.json").read_text(encoding="utf-8")
    return set(re.findall(r"[-/]std[=:]c\+\+(\w+)", commands))


# 'pk std' reaches a tree that was configured before, also without Conan; a -D of your own stays
def test_std_reaches_an_old_tree(pk, project):
    assert pk("build", "--no-apps", cwd=project)[0] == 0
    before = standards(project)
    assert pk("std", "17", "11", cwd=project)[0] == 0
    assert pk("build", cwd=project)[0] == 0
    assert standards(project) == {"17"} != before
    assert pk("build", "-O", "CXX_STANDARD=20", cwd=project)[0] == 0
    assert pk("std", "23", cwd=project)[0] == 0
    assert pk("build", cwd=project)[0] == 0
    assert standards(project) == {"20"}


# --lib decides what a new project's library is, and says so where one is locked to a kind
def test_lib(pk, project):
    code, out = pk("build", "--lib=shared", cwd=project)
    assert code == 0 and "stays" not in out, out
    made = {path.suffix for path in (project / "build" / "native-debug").rglob("*rocket*")}
    assert made & {".so", ".dylib", ".dll"}, made
    for command in ("run", "test", "stage"):
        code, out = pk(command, cwd=project)
        assert code == 0, out
    sources = project / "src" / "CMakeLists.txt"
    text = sources.read_text(encoding="utf-8")
    assert "LOCKED" not in text
    sources.write_text(text.replace("  REQUIRE_SOURCES\n", "  LOCKED_STATIC\n  REQUIRE_SOURCES\n"), encoding="utf-8")
    code, out = pk("build", cwd=project)
    assert code == 0 and "'rocket' stays STATIC, not SHARED" in out and "LOCKED_STATIC" in out, out


# A failed test is exit code 1, whatever ctest ends with (8)
def test_exit_code_of_a_failed_test(pk, project):
    lists = project / "CMakeLists.txt"
    lists.write_text(lists.read_text(encoding="utf-8") + "\nenable_testing()\n"
                     "add_test(NAME fails COMMAND ${CMAKE_COMMAND} -E false)\n", encoding="utf-8")
    code, out = pk("test", cwd=project)
    assert code == 1 and "error[PK700]" in out and "fails" in out, out


# Python's own checks (a file nobody closes, an old way of doing something) find nothing
def test_no_warnings_of_python(pk, project, monkeypatch):
    monkeypatch.setenv("PYTHONWARNINGS", "error")
    monkeypatch.setenv("PYTHONDEVMODE", "1")
    for command in (["build"], ["test"], ["run"], ["clean"]):
        code, out = pk(*command, cwd=project)
        assert code == 0 and "Warning" not in out and "Traceback" not in out, out


# The sample program of 'pk stage' is the project's own: once the library changed, the error is in that file,
# also when another check failed before it
def test_stage_after_the_library_changed(pk, tmp_path, monkeypatch):
    assert pk("new", "rocket", "--no-git", "--deps=none", "--omit=apps,tests,tools")[0] == 0
    project = tmp_path / "rocket"
    (project / "include" / "rocket" / "core.hpp").rename(project / "include" / "rocket" / "engine.hpp")
    core = project / "src" / "rocket" / "core.cpp"
    core.write_text(core.read_text().replace("core.hpp", "engine.hpp"))
    program(tmp_path / "bin", "pkg-config", "import sys\nprint('2.3.0')\nsys.exit('--version' not in sys.argv)\n")
    with monkeypatch.context() as patch:
        patch.setenv("PATH", f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}")
        code, out = pk("stage", cwd=project)
    assert code == 1 and "error[PK702]: 2 of " in out and "pkg-config reads rocket.pc" in out, out
    assert "fix  make scripts/helpers/verify/consumer.cpp use what your library has now" in out, out
    assert re.search(r"scripts/helpers/verify/consumer\.cpp[:(]\d+", out), out
    consumer = project / "scripts" / "helpers" / "verify" / "consumer.cpp"
    consumer.write_text(consumer.read_text().replace("core.hpp", "engine.hpp"), encoding="utf-8-sig")  # Notepad's mark
    code, out = pk("stage", cwd=project)
    assert code == 0, out
