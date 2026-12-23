"""pk adopt (an existing CMake project becomes a QCDX project) and pk eject
(a QCDX project becomes a plain CMake project)."""

import json
import os
import subprocess

import pytest

from conftest import requires_cmake, requires_git

PLAIN = """\
cmake_minimum_required(VERSION 3.20)
project(My-Plain VERSION 1.2.3 LANGUAGES CXX)
add_executable(plain src/main.cpp)
enable_testing()
add_test(NAME runs COMMAND plain)
"""


def plain_project(tmp_path, newline="\n"):
    root = tmp_path / "plain"
    (root / "src").mkdir(parents=True)
    (root / "CMakeLists.txt").write_bytes(PLAIN.replace("\n", newline).encode())
    (root / "src" / "main.cpp").write_bytes(b'#include <cstdio>\nint main() { std::puts("plain ok"); }\n')
    return root


def snapshot(root):
    return {path.relative_to(root).as_posix(): path.read_bytes() for path in root.rglob("*")
            if path.is_file() and "build" not in path.relative_to(root).parts}


# adopt adds pk's files next to the project's, and two lines after project()
def test_adopt(pk, tmp_path):
    root = plain_project(tmp_path)
    code, out = pk("adopt", "--dry-run", cwd=root)
    assert code == 0 and "dry run: nothing changed" in out and not (root / "CMakePresets.json").exists()
    code, out = pk("adopt", "--yes", cwd=root)
    assert code == 0, out
    assert "'my_plain'" in out
    for relative in ("CMakePresets.json", "deps.json", "scripts/pk.py", "scripts/helpers/verify/verify.conf",
                     "profiles/native", "cmake/toolchains/x86_64-mingw-w64.cmake", "cmake/projectkit/ProjectKit.cmake",
                     "cmake/my_plainConfig.cmake.in", "include/.gitkeep", "tests/.gitkeep", ".pk/adopted.json"):
        assert (root / relative).is_file(), relative
    assert json.loads((root / "deps.json").read_text()) == {"schema": 1, "manager": "system", "packages": {}}
    cmake = (root / "CMakeLists.txt").read_text()
    assert cmake.startswith(PLAIN.split("add_executable")[0].rstrip("\n") + "\n\n# Added by 'pk adopt'")
    assert 'list(APPEND CMAKE_MODULE_PATH "${CMAKE_CURRENT_LIST_DIR}/cmake/projectkit")\ninclude(ProjectKit)\n' \
        in cmake
    tree = (root / ".pk" / "tree.conf").read_text()
    assert "omit" in tree and "apps" in tree and "tests" not in tree.split("omit", 1)[1].split("\n")[0]
    assert "MY_PLAIN_BUILD_APPS" in (root / "CMakePresets.json").read_text()
    code, out = pk("adopt", "--yes", cwd=root)
    assert code == 1 and "QCDX project already" in out


# adopt refuses what it would overwrite, and needs a project() name or --name
def test_adopt_refusals(pk, tmp_path):
    code, out = pk("adopt", str(tmp_path))
    assert code == 1 and "no CMakeLists.txt" in out
    root = plain_project(tmp_path)
    (root / "CMakePresets.json").write_text("{}")
    code, out = pk("adopt", "--yes", cwd=root)
    assert code == 1 and "CMakeUserPresets.json" in out
    (root / "CMakePresets.json").unlink()
    (root / "CMakeLists.txt").write_text("cmake_minimum_required(VERSION 3.20)\nproject(${NAME_FROM_VAR})\n")
    code, out = pk("adopt", "--yes", cwd=root)
    assert code == 1 and "--name" in out
    code, out = pk("adopt", "--yes", "--name=good_name", "--deps=nope", cwd=root)
    assert code == 2 and "--deps" in out


def everything(root):
    return {path.relative_to(root).as_posix(): path.read_bytes() if path.is_file() else None
            for path in root.rglob("*")}


# eject on an adopted project takes back exactly what adopt added: every byte,
# CRLF line endings and a .gitignore of the project's own included
@pytest.mark.parametrize("newline", ["\n", "\r\n"])
def test_eject_undoes_adopt(pk, tmp_path, newline):
    root = plain_project(tmp_path, newline)
    (root / ".gitignore").write_bytes(f"out/{newline}*.tmp".encode())  # no newline at its end
    before = everything(root)
    assert pk("adopt", "--yes", cwd=root)[0] == 0
    adopted = (root / "CMakeLists.txt").read_bytes()
    assert b"pk adopt" in adopted and adopted.count(b"\n") == adopted.count(newline.encode())  # its own line endings
    code, out = pk("eject", "--yes", cwd=root)
    assert code == 0 and "as it was before 'pk adopt'" in out, out
    assert everything(root) == before


# What pk's commands made since adopt (build trees, stage/, Conan's presets) goes too;
# what the project had before stays
def test_eject_removes_what_pk_made(pk, tmp_path):
    root = plain_project(tmp_path)
    (root / "build" / "mine").mkdir(parents=True)
    (root / "build" / "mine" / "keep.txt").write_text("mine\n")
    before = everything(root)
    assert pk("adopt", "--yes", cwd=root)[0] == 0
    for made in ("build/native-debug/CMakeCache.txt", "build/pk-logs/build.log", "stage/lib/x.a",
                 "CMakeUserPresets.json", ".cache/clangd/index/x", "scripts/__pycache__/pk.cpython.pyc"):
        (root / made).parent.mkdir(parents=True, exist_ok=True)
        (root / made).write_text("x")
    code, out = pk("eject", "--yes", cwd=root)
    assert code == 0, out
    assert everything(root) == before


# Once the project's own CMake calls pk_* functions, only the kit's CMake modules stay for them
def test_eject_after_adopt_keeps_modules_for_pk_calls(pk, tmp_path):
    root = plain_project(tmp_path)
    assert pk("adopt", "--yes", cwd=root)[0] == 0
    lists = root / "CMakeLists.txt"
    lists.write_text(lists.read_text() + "pk_create_app(NAME other)\n")
    code, out = pk("eject", "--yes", cwd=root)
    assert code == 0 and "1 pk_* calls" in out, out
    assert (root / "cmake" / "modules" / "ProjectKit.cmake").is_file()
    left = sorted(name for name in everything(root) if not name.startswith("cmake/modules"))
    assert left == ["CMakeLists.txt", "cmake", "src", "src/main.cpp"]
    text = lists.read_text()
    assert '"${CMAKE_CURRENT_LIST_DIR}/cmake/modules")\ninclude(ProjectKit)' in text and "projectkit" not in text


# adopt --kit=shared keeps no kit in the project
def test_adopt_shared(pk, tmp_path):
    root = plain_project(tmp_path)
    code, out = pk("adopt", "--yes", "--kit=shared", cwd=root)
    assert code == 0, out
    assert not (root / "cmake" / "projectkit").exists() and (root / ".pk" / "kit.conf").is_file()
    assert 'include("${CMAKE_CURRENT_LIST_DIR}/.pk/kit.cmake")' in (root / "CMakeLists.txt").read_text()
    before_eject = (root / "CMakeLists.txt").read_text()
    assert pk("eject", "--yes", cwd=root)[0] == 0
    assert (root / "CMakeLists.txt").read_text() == PLAIN != before_eject


# eject on a pk new project: the CMake modules stay, pk's scripts and settings go
def test_eject_a_new_project(pk, tmp_path):
    assert pk("new", "probe", "--no-git")[0] == 0
    root = tmp_path / "probe"
    code, out = pk("eject", "--yes", cwd=root)
    assert code == 0, out
    for gone in ("scripts", "cmake/projectkit", ".github/actions/pk-setup", ".github/workflows/verify.yml",
                 "AGENTS.md", ".pk"):
        assert not (root / gone).exists(), gone
    modules = root / "cmake" / "modules"
    assert (modules / "ProjectKit.cmake").is_file() and (modules / "LICENSE").is_file()
    assert (modules / "templates" / "PackageConfig.cmake.in").is_file()
    assert (modules / "scripts" / "analyser_launcher.py").is_file()
    assert not (modules / "scripts" / "pklib").exists() and not (modules / "docs").exists()
    cmake = (root / "CMakeLists.txt").read_text()
    assert '"${CMAKE_CURRENT_LIST_DIR}/cmake/modules"' in cmake and "projectkit" not in cmake
    readme = (root / "README.md").read_text()
    assert "## Building" in readme and "conan install . -pr:a profiles/native" in readme
    assert not [word for word in ("pk build", "pk dep", "pk sync", "projectkit", "release.conf", "## Build\n")
                if word in readme]
    assert "| `cmake/modules/` |" in readme and "Created with [QCDX]" in readme
    code, out = pk("build", cwd=root)
    assert code == 2 and "needs a project" in out  # pk is gone


# eject stops on uncommitted changes (git is how to undo it) and a used --into folder
@requires_git
def test_eject_refusals(pk, tmp_path):
    assert pk("new", "probe")[0] == 0
    root = tmp_path / "probe"
    (root / "src" / "probe" / "core.cpp").write_text("// changed\n")
    code, out = pk("eject", "--yes", cwd=root)
    assert code == 1 and "uncommitted" in out
    (root / "cmake" / "modules").mkdir()
    (root / "cmake" / "modules" / "x.cmake").write_text("")
    code, out = pk("eject", "--yes", "--force", cwd=root)
    assert code == 1 and "--into" in out
    code, out = pk("eject", "--yes", "--force", "--into=cmake/qcdx", cwd=root)
    assert code == 0, out
    assert (root / "cmake" / "qcdx" / "ProjectKit.cmake").is_file()


# eject from a tree with everything in .pk/: the parts move out first
def test_eject_minimal_tree(pk, tmp_path):
    assert pk("new", "probe", "--no-git", "--tree=minimal")[0] == 0
    root = tmp_path / "probe"
    code, out = pk("eject", "--yes", cwd=root)
    assert code == 0, out
    assert not (root / ".pk").exists()
    assert (root / "profiles" / "native").is_file() and (root / "cmake" / "modules" / "ProjectKit.cmake").is_file()
    assert (root / "cmake" / "probeConfig.cmake.in").is_file()


@requires_cmake
@pytest.mark.slow
def test_adopted_project_builds_and_tests(pk, tmp_path):
    root = plain_project(tmp_path)
    assert pk("adopt", "--yes", cwd=root)[0] == 0
    code, out = pk("test", cwd=root)
    assert code == 0 and "100% tests passed" in out, out
    code, out = pk("run", "plain", cwd=root)
    assert code == 0 and "plain ok" in out, out


@requires_cmake
@pytest.mark.slow
def test_ejected_project_builds_with_cmake_alone(pk, tmp_path):
    assert pk("new", "probe", "--no-git", "--deps=none")[0] == 0
    root = tmp_path / "probe"
    assert pk("eject", "--yes", cwd=root)[0] == 0
    env = dict(os.environ, PK_HOME=str(tmp_path / "pk-home"))
    for step in (["cmake", "--preset", "native-debug"], ["cmake", "--build", "--preset", "native-debug"],
                 ["ctest", "--preset", "native-debug"]):
        result = subprocess.run(step, cwd=str(root), env=env, capture_output=True, text=True)
        assert result.returncode == 0, result.stdout + result.stderr


# adopt takes every manager; eject removes the vcpkg.json pk wrote, and the project is as it was
def test_adopt_vcpkg_and_eject(pk, tmp_path):
    root = plain_project(tmp_path)
    before = snapshot(root)
    code, out = pk("adopt", "--yes", "--deps=vcpkg", cwd=root)
    assert code == 0, out
    assert json.loads((root / "deps.json").read_text())["manager"] == "vcpkg"
    assert "$env{VCPKG_ROOT}/scripts/buildsystems/vcpkg.cmake" in (root / "CMakePresets.json").read_text()
    code, out = pk("dep", "add", "fmt/11.0.2", "--cmake-package", "fmt", "--target", "fmt::fmt", cwd=root)
    assert code == 0, out
    assert json.loads((root / "vcpkg.json").read_text())["dependencies"] == ["fmt"]
    code, out = pk("dep", "rm", "fmt", cwd=root)
    assert code == 0 and not (root / "vcpkg.json").exists(), out
    assert pk("dep", "add", "fmt/11.0.2", "--cmake-package", "fmt", "--target", "fmt::fmt", cwd=root)[0] == 0
    code, out = pk("eject", "--yes", cwd=root)
    assert code == 0 and "vcpkg.json" in out, out
    assert snapshot(root) == before
    code, out = pk("adopt", "--yes", "--deps=npm", cwd=root)
    assert code != 0 and "--deps is system, conan, vcpkg" in out, out


# pk run without a name: the program an adopted project's build makes, wherever it puts it
@requires_cmake
@pytest.mark.slow
def test_run_the_only_executable(pk, tmp_path):
    root = plain_project(tmp_path)
    assert pk("adopt", "--yes", "--kit=shared", cwd=root)[0] == 0
    code, out = pk("run", cwd=root)
    assert code == 0 and "plain ok" in out, out
    with open(root / "CMakeLists.txt", "a") as file:
        file.write("add_executable(second src/main.cpp)\n")
    code, out = pk("run", cwd=root)
    assert code == 2 and "PK107" in out and "several executables: plain second" in out, out
    code, out = pk("run", "second", cwd=root)
    assert code == 0 and "plain ok" in out, out
