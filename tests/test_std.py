import re
import sys

import pytest

from conftest import ROOT, requires_cmake

sys.path.insert(0, str(ROOT / "cmake" / "projectkit" / "scripts"))

from pklib import standards  # noqa: E402

OLD_NATIVE = """include(default)

[settings]
compiler=gcc
compiler.cppstd=23
compiler.cstd=23

[conf]
tools.cmake.cmaketoolchain:generator=Ninja
"""

OLD_CROSS = """# cross
{% set compiler = "gcc" %}

[settings]
os=Linux
compiler.cppstd=gnu17
&:compiler.cppstd=23
build_type=Release
"""


def read(path):
    return path.read_text(encoding="utf-8")


# Every template profile but standards includes it, and the template's two
# places agree
def test_template_profiles_include_the_standards():
    profiles = ROOT / "template" / "profiles"
    for profile in profiles.iterdir():
        if profile.name != "standards":
            assert "include(standards)" in read(profile), profile.name
            assert not re.search(r"^&:compiler\.(cppstd|cstd)", read(profile), re.MULTILINE), profile.name
    assert standards.from_profile(str(profiles / "standards")) == ("23", "23")
    assert standards.from_cmake(str(ROOT / "template")) == ("23", "23")
    assert standards.disagreement(str(ROOT / "template"), str(profiles)) is None


# The native profile builds dependencies with the default profile's standard
# (MSVC-style compilers, which don't include it, with Conan's default for them)
def test_template_native_sets_no_standard_of_its_own():
    native = read(ROOT / "template" / "profiles" / "native")
    assert re.findall(r"^compiler\.(?:cppstd|cstd)=.*$", native, re.MULTILINE) == \
        ["compiler.cppstd={{ detect_api.default_cppstd(compiler, version) }}"]
    assert native.index("include(default)") < native.index("include(standards)")


# pk new --cxx-std/--c-std writes both places
def test_new_with_standards(pk, tmp_path):
    code, out = pk("new", "rocket", "--no-git", "--cxx-std=20", "--c-std=17")
    assert code == 0, out
    project = tmp_path / "rocket"
    assert standards.from_profile(str(project / "profiles" / "standards")) == ("20", "17")
    assert "pk_project_setup(CXX_STANDARD 20 C_STANDARD 17)" in read(project / "CMakeLists.txt")


# The standards follow the profiles wherever the tree puts them
def test_new_with_standards_minimal_tree(pk, tmp_path):
    code, out = pk("new", "rocket", "--no-git", "--tree=minimal", "--cxx-std=26")
    assert code == 0, out
    project = tmp_path / "rocket"
    found = list(project.rglob("standards"))
    assert len(found) == 1, found
    assert standards.from_profile(str(found[0])) == ("26", "23")


# A standard pk does not take is refused before anything is created
def test_new_refuses_unknown_standards(pk, tmp_path):
    code, out = pk("new", "rocket", "--no-git", "--cxx-std=21")
    assert code == 1
    assert "--cxx-std is one of 17, 20, 23, 26" in out
    assert not (tmp_path / "rocket").exists()


# pk std shows, sets and refuses
def test_std_command(pk, tmp_path):
    assert pk("new", "rocket", "--no-git")[0] == 0
    project = tmp_path / "rocket"
    code, out = pk("std", cwd=project)
    assert code == 0 and "C++23" in out and "C23" in out, out
    code, out = pk("std", "c++20", "c11", cwd=project)
    assert code == 0, out
    assert standards.from_profile(str(project / "profiles" / "standards")) == ("20", "11")
    assert "CXX_STANDARD 20 C_STANDARD 11" in read(project / "CMakeLists.txt")
    code, out = pk("std", "--c=17", "-n", cwd=project)
    assert code == 0 and "would set C++20 and C17" in out, out
    assert standards.from_profile(str(project / "profiles" / "standards")) == ("20", "11")
    # a line of yours in the profile stays
    path = project / "profiles" / "standards"
    path.write_text(read(path) + "&:compiler.libcxx=libstdc++11\n", encoding="utf-8")
    mine = read(path)
    assert pk("std", "17", "99", cwd=project)[0] == 0
    assert read(path) == mine.replace("cppstd=20", "cppstd=17").replace("cstd=11", "cstd=99")
    code, out = pk("std", "19", cwd=project)
    assert code == 2 and "PK105" in out, out
    code, out = pk("std", "--cx=20", cwd=project)
    assert code == 2 and "--cxx" in out, out


# An older project (standards in the native profile) is moved over by its first pk std
def test_std_adopts_an_older_project(tmp_path):
    root = tmp_path / "old"
    profiles = root / "profiles"
    profiles.mkdir(parents=True)
    (profiles / "native").write_text(OLD_NATIVE, encoding="utf-8")
    (profiles / "x86_64-linux-gnu").write_text(OLD_CROSS, encoding="utf-8")
    (root / "CMakeLists.txt").write_text("project(old)\npk_project_setup(CXX_STANDARD 23 C_STANDARD 23)\n",
                                         encoding="utf-8")
    assert standards.current(str(root), str(profiles), "native") == (("23", "23"), "native")

    changed = standards.write(str(root), str(profiles), standards.Standards("20", "17"))
    assert len(changed) == 4, changed
    native = read(profiles / "native")
    assert native.startswith("include(default)\ninclude(standards)\n")
    assert "compiler.cppstd" not in native and "compiler.cstd" not in native
    cross = read(profiles / "x86_64-linux-gnu")
    assert "compiler.cppstd=gnu17" in cross and "&:compiler" not in cross
    assert cross.index("include(standards)") < cross.index("[settings]")
    assert standards.current(str(root), str(profiles), "native") == (("20", "17"), "profile")
    assert standards.write(str(root), str(profiles), standards.Standards("20", "17")) == []


# The profile and pk_project_setup() disagreeing is reported
def test_disagreement(tmp_path):
    profiles = tmp_path / "profiles"
    profiles.mkdir()
    (profiles / "standards").write_text(standards.PROFILE.format(cxx="20", c="17"), encoding="utf-8")
    (tmp_path / "CMakeLists.txt").write_text("pk_project_setup(CXX_STANDARD 23)\n", encoding="utf-8")
    assert "C++20 / C17" in standards.disagreement(str(tmp_path), str(profiles))


# pk_project_setup() without standards gets them added
def test_set_cmake_adds_missing_arguments(tmp_path):
    (tmp_path / "CMakeLists.txt").write_text("pk_project_setup()\n", encoding="utf-8")
    assert standards.set_cmake(str(tmp_path), standards.Standards("17", "11"))
    assert read(tmp_path / "CMakeLists.txt") == "pk_project_setup(CXX_STANDARD 17 C_STANDARD 11)\n"


# The compiler floors pk doctor uses
def test_compiler_too_old():
    wanted = standards.Standards("23", "23")
    assert standards.compiler_too_old("gcc", 13, wanted) == []
    assert standards.compiler_too_old("gcc", 10, wanted) == ["C++23 needs gcc 11+"]
    assert standards.compiler_too_old("clang", 16, standards.Standards("26", "17")) == ["C++26 needs clang 17+"]
    assert standards.compiler_too_old("msvc", 19, wanted) == []
    assert standards.newest_for("gcc", 10, wanted) == ("20", "23")
    assert standards.newest_for("gcc", 13, standards.Standards("26", "23")) == ("23", "23")
    assert standards.newest_for("clang", 18, wanted) == wanted


# An adopted project sets its standards itself: pk std reads and writes those lines, line endings kept
def test_std_of_an_adopted_project(pk, tmp_path):
    cmake = tmp_path / "CMakeLists.txt"
    cmake.write_bytes(b"cmake_minimum_required(VERSION 3.20)\r\nproject(own)\r\nset(CMAKE_CXX_STANDARD 17)\r\n"
                      b"add_executable(own main.cpp)\r\n")
    (tmp_path / "main.cpp").write_text("int main() {}\n")
    assert pk("adopt", "--yes", "--kit=shared")[0] == 0
    before = cmake.read_bytes()
    code, out = pk("std")
    line = before.split(b"set(CMAKE_CXX")[0].count(b"\n") + 1
    assert code == 0 and out.strip() == f"C++17   from CMakeLists.txt line {line}", out
    code, out = pk("doctor")
    assert "C++17 in CMakeLists.txt" in out and "C++23" not in out, out
    code, out = pk("std", "20", "17")
    assert code == 0 and "C++20 and C17" in out, out
    assert cmake.read_bytes() == before.replace(b"set(CMAKE_CXX_STANDARD 17)",
                                                b"set(CMAKE_C_STANDARD 17)\r\nset(CMAKE_CXX_STANDARD 20)")
    assert "already C++20" in pk("std", "20")[1]
    cmake.write_bytes(before.replace(b"set(CMAKE_CXX_STANDARD 17)\r\n", b""))
    assert "sets no standard" in pk("std")[1]
    code, out = pk("std", "20")
    assert code == 2 and "put set(CMAKE_CXX_STANDARD 20) in it, after project()" in out, out


# -O in a new tree wins over pk_project_setup(), also when it says what an older kit's default was
@requires_cmake
@pytest.mark.slow
def test_a_standard_for_one_tree(pk, tmp_path):
    assert pk("new", "rocket", "--no-git", "--deps=none", "--cxx-std=17")[0] == 0
    project = tmp_path / "rocket"
    cache = project / "build" / "native-debug" / "CMakeCache.txt"
    for flags, value in ((("-O", "CXX_STANDARD=23"), "23"), ((), "23"), (("--reset",), "17")):
        code, out = pk("configure", *flags, cwd=project)
        assert code == 0, out
        assert f"ROCKET_CXX_STANDARD:STRING={value}\n" in cache.read_text(encoding="utf-8"), flags
