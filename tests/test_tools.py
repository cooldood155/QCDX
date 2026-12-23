"""Where pk finds its tools (pklib/tools.py): PK_<TOOL>, next to cmake, PATH,
versioned names and the places installers use."""

import os
import stat
import sys

import pytest

from conftest import ROOT

sys.path.insert(0, str(ROOT / "cmake" / "projectkit" / "scripts"))

from pklib import tools  # noqa: E402

REAL_KNOWN_PLACES = tools.known_places

pytestmark = pytest.mark.skipif(os.name == "nt", reason="fake tools are shell scripts")


def program(folder, name, says="fake"):
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_text(f"#!/bin/sh\necho {says}\n")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return str(path)


@pytest.fixture(autouse=True)
def fresh(monkeypatch, tmp_path):
    tools.lookup.cache_clear()
    monkeypatch.setattr(tools, "NEEDED", {})
    monkeypatch.setattr(tools, "_asked", {})
    monkeypatch.setenv("PATH", str(tmp_path / "path"))
    monkeypatch.setattr(tools, "known_places", lambda: [str(tmp_path / "known")])
    for name in list(os.environ):
        if name.startswith("PK_"):
            monkeypatch.delenv(name)
    monkeypatch.setenv("PK_HOME", str(tmp_path / "pk-home"))
    yield
    tools.lookup.cache_clear()


# PK_<TOOL> wins over PATH; one that names nothing is reported, never a fallback
def test_override(monkeypatch, tmp_path):
    program(tmp_path / "path", "cmake")
    mine = program(tmp_path / "mine", "cmake")
    monkeypatch.setenv("PK_CMAKE", mine)
    assert tools.find("cmake") == mine and tools.where("cmake") == "PK_CMAKE"
    tools.lookup.cache_clear()
    monkeypatch.setenv("PK_CMAKE", str(tmp_path / "nothing"))
    assert tools.find("cmake") is None
    assert tools.bad_overrides() == [f"PK_CMAKE={tmp_path / 'nothing'} is not a program"]
    assert tools.variable("clang-format") == "PK_CLANG_FORMAT" and tools.variable("c++") == "PK_CXX"


# ctest comes from cmake's folder, even when another ctest is first on PATH
def test_ctest_next_to_cmake(monkeypatch, tmp_path):
    program(tmp_path / "path", "ctest")
    cmake = program(tmp_path / "cmake-4", "cmake")
    ctest = program(tmp_path / "cmake-4", "ctest")
    monkeypatch.setenv("PK_CMAKE", cmake)
    assert tools.find("ctest") == ctest and tools.where("ctest") == "next to cmake"


# clang-format-NN on PATH counts for clang-format, the newest one
def test_versioned_names(tmp_path):
    program(tmp_path / "path", "clang-format-17")
    newest = program(tmp_path / "path", "clang-format-19")
    assert tools.find("clang-format") == newest and tools.where("clang-format") == "PATH, versioned"


# Ubuntu 22.04's clang-format 14 next to an installed clang-format-18: the one that is new enough
def test_an_old_clang_format_next_to_a_versioned_one(tmp_path):
    old = program(tmp_path / "path", "clang-format", "Ubuntu clang-format version 14.0.0-1ubuntu1.1")
    tools.need("clang-format", (16,))
    assert tools.find("clang-format") == old and tools.too_old("clang-format") == (14, 0, 0)
    newer = program(tmp_path / "path", "clang-format-18", "Ubuntu clang-format version 18.1.3")
    tools.lookup.cache_clear()
    assert tools.find("clang-format") == newer and tools.too_old("clang-format") == ()


# A tool only where its installer put it is found, and its folder goes on PATH
def test_known_places_and_path(tmp_path):
    ninja = program(tmp_path / "known", "ninja")
    assert tools.find("ninja") == ninja
    env = {"PATH": str(tmp_path / "path")}
    added = tools.setup_path(env)
    assert added == [str(tmp_path / "known")]
    assert env["PATH"].split(os.pathsep) == [str(tmp_path / "path"), str(tmp_path / "known")]
    assert tools.setup_path(env) == []  # already there


# An override's folder goes first: what pk runs uses the same tool
def test_override_folder_first(monkeypatch, tmp_path):
    program(tmp_path / "path", "cmake")
    mine = program(tmp_path / "mine", "cmake")
    monkeypatch.setenv("PK_CMAKE", mine)
    env = {"PATH": str(tmp_path / "path")}
    tools.setup_path(env)
    assert env["PATH"].split(os.pathsep)[0] == str(tmp_path / "mine")


# The real known places are folders that exist, each once, the running Python's first
def test_known_places_are_folders():
    places = REAL_KNOWN_PLACES()
    assert places[0] == os.path.dirname(os.path.abspath(sys.executable))
    assert all(os.path.isdir(place) for place in places)
    assert len({os.path.normcase(place) for place in places}) == len(places)


# An old cmake first on PATH is passed over for one that is new enough
def test_an_old_tool_is_passed_over(monkeypatch, tmp_path):
    old = program(tmp_path / "path", "cmake", "cmake version 3.22.1")
    assert tools.find("cmake") == old
    tools.need("cmake", (3, 25))
    assert tools.find("cmake") == old and tools.too_old("cmake") == (3, 22, 1)
    newer = program(tmp_path / "known", "cmake", "cmake version 4.0.3")
    tools.lookup.cache_clear()
    assert tools.find("cmake") == newer and tools.too_old("cmake") == ()
    monkeypatch.setenv("PK_CMAKE", old)  # what you name is what you get, and pk says it is too old
    tools.lookup.cache_clear()
    assert tools.find("cmake") == old and tools.too_old("cmake") == (3, 22, 1)


# A tool that doesn't say its version is taken as it is; its version is asked once
def test_versions(monkeypatch, tmp_path):
    silent = program(tmp_path / "path", "conan")
    tools.need("conan", (2, 4))
    assert tools.find("conan") == silent and tools.too_old("conan") == ()
    cmake = program(tmp_path / "path", "cmake", "cmake version 3.31.6-msvc1")
    assert tools.version_of(cmake) == (3, 31, 6)
    tools._asked.clear()
    monkeypatch.setattr(tools.subprocess, "run", lambda *_args, **_more: pytest.fail("asked again"))
    assert tools.version_of(cmake) == (3, 31, 6)
    assert tools.version_of(str(tmp_path / "nothing")) == ()


# Scoop starts cmake through a shim, which stays the same file when cmake is updated
@pytest.mark.skipif(os.name == "nt", reason="a shell script for a shim")
def test_an_updated_tool_behind_a_shim(monkeypatch, tmp_path):
    monkeypatch.setenv("PK_HOME", str(tmp_path / "pk-home"))
    monkeypatch.setattr(tools, "NEEDED", {"cmake": (3, 25, 0)})
    monkeypatch.setattr(tools, "_asked", {})
    shim, version = tmp_path / "bin" / "cmake", tmp_path / "version.txt"
    shim.parent.mkdir()
    shim.write_text(f"#!/bin/sh\ncat '{version}'\n")
    shim.chmod(0o755)
    monkeypatch.setenv("PATH", f"{shim.parent}{os.pathsep}/usr/bin{os.pathsep}/bin")
    for says, old in (("3.22.1", (3, 22, 1)), ("4.1.0", ())):
        version.write_text(f"cmake version {says}\n")
        tools.lookup.cache_clear()
        if tools.find("cmake") == str(shim):
            assert tools.too_old("cmake") == old
    assert tools.version_of(str(shim)) == (4, 1, 0)
    tools.lookup.cache_clear()


# Git Bash calls itself MINGW64 as MSYS2's shell does, and has no pacman
def test_git_bash_is_not_msys2(monkeypatch, tmp_path):
    monkeypatch.setattr(tools.os, "name", "nt")
    monkeypatch.setattr(tools, "PK_TOOLS", ())
    for programs, kept in ((set(), False), ({"pacman"}, True)):
        monkeypatch.setattr(tools.shutil, "which", lambda name, path=None, there=programs: name in there or None)
        env = {"MSYSTEM": "MINGW64", "PATH": str(tmp_path)}
        tools.setup_path(env)
        assert ("MSYSTEM" in env) is kept
