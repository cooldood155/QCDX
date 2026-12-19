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


def program(folder, name):
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_text("#!/bin/sh\necho fake\n")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return str(path)


@pytest.fixture(autouse=True)
def fresh(monkeypatch, tmp_path):
    tools.lookup.cache_clear()
    monkeypatch.setenv("PATH", str(tmp_path / "path"))
    monkeypatch.setattr(tools, "known_places", lambda: [str(tmp_path / "known")])
    for name in list(os.environ):
        if name.startswith("PK_"):
            monkeypatch.delenv(name)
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
