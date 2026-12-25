"""A QCDX project as a part of another CMake project: add_subdirectory(), which FetchContent and CPM end in too."""

import os
import shutil
import subprocess

import pytest

from conftest import ROOT, requires_cmake

pytestmark = [pytest.mark.slow, requires_cmake,
              pytest.mark.skipif(shutil.which("ninja") is None, reason="ninja not installed")]

LISTS = """\
cmake_minimum_required(VERSION 3.25)
project(super CXX C)
add_subdirectory(alpha)
add_subdirectory(beta)
add_executable(super main.cpp)
target_link_libraries(super PRIVATE alpha::alpha beta::beta)
"""
MAIN = """\
#include <alpha/core.hpp>
#include <beta.hpp>
#include <cstdio>
int main() { std::printf("%s and %s\\n", alpha::version(), beta::version()); }
"""
BOTH = [f"-D{name}_{option}=ON" for name in ("ALPHA", "BETA") for option in ("BUILD_TESTS", "BUILD_APPS", "INSTALL")]


def cmake(folder, *args):
    result = subprocess.run(["cmake", *args], cwd=str(folder), capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
    return result.stdout


# Two of them, on one shared kit or each with its own: the outer project says nothing about build types or Conan
@pytest.mark.parametrize("kit", ["shared", "vendored"])
def test_two_projects_in_one(pk, tmp_path, monkeypatch, kit):
    monkeypatch.setenv("PK_HOME", str(tmp_path / "pk-home"))
    folder = tmp_path / "super"
    folder.mkdir()
    deps = ["--deps=none"] if kit == "shared" else []  # Conan's are for the outer project to find
    assert pk("new", "alpha", "--no-git", f"--kit={kit}", *deps, cwd=folder)[0] == 0
    assert pk("new", "beta", "--no-git", f"--kit={kit}", "--deps=none", "--layout=flat", "--tree=minimal",
              cwd=folder)[0] == 0
    (folder / "CMakeLists.txt").write_text(LISTS)
    (folder / "main.cpp").write_text(MAIN)
    more = BOTH if kit == "shared" else []
    cmake(folder, "-S", ".", "-B", "build", "-G", "Ninja", *more)
    cmake(folder, "--build", "build")
    name = "super.exe" if os.name == "nt" else "super"
    said = subprocess.run([str(folder / "build" / name)], capture_output=True, text=True).stdout
    assert said.strip() == "0.0.0 and 0.0.0"


# Each module's lists are there for a second project that includes the kit from another folder's scope
def test_kit_included_twice(tmp_path):
    kit = (ROOT / "cmake/projectkit").as_posix()
    for name in ("one", "two"):
        (tmp_path / name).mkdir()
        (tmp_path / name / "CMakeLists.txt").write_text(
            f"project({name} NONE)\ninclude(\"{kit}/Constants.cmake\")\ninclude(\"{kit}/Layout.cmake\")\n"
            'pk_tree_dir(dir sources NAME x)\nmessage(STATUS "${PK_TEST_FRAMEWORKS} ${dir}")\n')
    (tmp_path / "CMakeLists.txt").write_text("cmake_minimum_required(VERSION 3.25)\nproject(outer NONE)\n"
                                             "add_subdirectory(one)\nadd_subdirectory(two)\n")
    said = cmake(tmp_path, "-S", ".", "-B", "build", "-G", "Ninja").replace("\\", "/")
    assert "one/src/x" in said and "two/src/x" in said and said.count("catch2;gtest;doctest") == 2
