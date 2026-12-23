import json
import re
import shutil
import sys

import pytest

from conftest import ROOT, requires_cmake

sys.path.insert(0, str(ROOT / "cmake" / "projectkit" / "scripts"))

from pklib import frameworks  # noqa: E402

requires_ninja = pytest.mark.skipif(shutil.which("ninja") is None, reason="ninja not installed")


def read(path):
    return path.read_text(encoding="utf-8")


# The template's Catch2 entry is the one frameworks.py would write
def test_catch2_entry_matches_template():
    template = json.loads(read(ROOT / "template" / "deps.json"))
    assert template["packages"]["catch2"] == frameworks.PACKAGES["catch2"]


# pk new --tests=FRAMEWORK: deps.json, conan.lock, tests/CMakeLists.txt and the sample test
@pytest.mark.parametrize("framework, include", [("gtest", "gtest/gtest.h"), ("doctest", "doctest/doctest.h"),
                                                ("boost", "boost/test/included/unit_test.hpp")])
def test_new_with_framework(pk, tmp_path, framework, include):
    code, out = pk("new", "rocket", "--no-git", f"--tests={framework}")
    assert code == 0, out
    project = tmp_path / "rocket"
    packages = json.loads(read(project / "deps.json"))["packages"]
    assert framework in packages and "catch2" not in packages
    assert not any(ref.startswith("catch2/") for ref in json.loads(read(project / "conan.lock"))["requires"])
    cmake = read(project / "tests" / "CMakeLists.txt")
    assert f"pk_create_test(NAME rocket FRAMEWORK {framework})" in cmake and "include(Catch)" not in cmake
    assert f"#include <{include}>" in read(project / "tests" / "rocket" / "tests_core.cpp")


# --tests=none and --deps=none: no test package, no packages at all
def test_new_without_packages(pk, tmp_path):
    code, out = pk("new", "rocket", "--no-git", "--deps=none")
    assert code == 0, out
    project = tmp_path / "rocket"
    data = json.loads(read(project / "deps.json"))
    assert data["manager"] == "system" and data["packages"] == {}
    assert "FRAMEWORK none" in read(project / "tests" / "CMakeLists.txt")
    assert "int main()" in read(project / "tests" / "rocket" / "tests_core.cpp")


# An unknown framework is refused before anything is created
def test_new_refuses_unknown_framework(pk, tmp_path):
    code, out = pk("new", "rocket", "--no-git", "--tests=jest")
    assert code == 1 and "--tests is one of catch2, gtest, doctest, boost, none" in out
    assert not (tmp_path / "rocket").exists()


# --deps=none builds and tests with only CMake, Ninja and a compiler
@pytest.mark.slow
@requires_cmake
@requires_ninja
def test_no_packages_builds_and_tests(pk, tmp_path):
    assert pk("new", "rocket", "--no-git", "--deps=none")[0] == 0
    project = tmp_path / "rocket"
    code, out = pk("test", cwd=project)
    assert code == 0 and "100% tests passed" in out, out
    code, out = pk("stage", cwd=project)
    assert code == 0 and "failed: 0" in out, out


# A test that names no framework takes the project's own, not always Catch2
@requires_cmake
@requires_ninja
@pytest.mark.slow
def test_a_second_test_takes_the_same_framework(pk, tmp_path):
    assert pk("new", "rocket", "--no-git", "--deps=none", "--omit=apps,tools")[0] == 0
    project = tmp_path / "rocket"
    for path, text in (("src/more/more.cpp", "int more() { return 1; }\n"), ("include/more/more.hpp", "int more();\n"),
                       ("tests/more/tests.cpp", "int main() { return 0; }\n")):
        (project / path).parent.mkdir(parents=True)
        (project / path).write_text(text, encoding="utf-8")
    for lists, call in (("src", "pk_create_library(NAME more)"), ("tests", "pk_create_test(NAME more)")):
        with open(project / lists / "CMakeLists.txt", "a", encoding="utf-8") as file:
            file.write(f"\n{call}\n")
    code, out = pk("test", cwd=project)
    assert code == 0 and re.search(r"100% tests passed\b.* out of 2", out), out  # CMake 3's CTest: ', 0 tests failed'
