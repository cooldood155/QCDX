"""C++ modules: which files are ones, what pk add and pk new make of them, and packages with some."""

import os
import re
import shutil
import subprocess
import sys

import pytest

from conftest import ROOT, requires_cmake

sys.path.insert(0, str(ROOT / "cmake" / "projectkit" / "scripts"))

from pklib import samples, tree  # noqa: E402

COMPILERS = [("gcc-14", "g++-14"), ("clang-18", "clang++-18")]


def read(path):
    return path.read_text(encoding="utf-8")


def test_pk_and_cmake_mean_the_same_files():
    constants = read(ROOT / "cmake" / "projectkit" / "Constants.cmake")
    extensions = re.search(r"set\(PK_MODULE_EXTENSIONS ([^)]+)\)", constants).group(1).split()
    assert set(extensions) == {extension.lstrip(".") for extension in tree.MODULE_EXTS}
    pattern = re.search(r'set\(PK_MODULE_REGEX "(.+)"\)', constants).group(1).replace("\\\\", "\\")
    assert all(re.search(pattern, f"core.{extension}") for extension in extensions)
    assert not re.search(pattern, "core.cpp")


def test_an_import_comes_after_the_includes():
    text = "#include <vector>\n\n#include <@NAME@/@HEADER@>\n\n#include <string>\n\nint main() {}\n"
    assert samples.imported(text, "rocket") == (
        "#include <vector>\n\n#include <string>\n\nimport rocket;\n\nint main() {}\n")


@pytest.mark.parametrize("tree_flags", [[], ["--tree=minimal"], ["--layout=flat"], ["--layout=single"]])
def test_new_and_add(pk, tmp_path, tree_flags):
    code, out = pk("new", "my-lib", "--no-git", "--deps=none", "--modules", *tree_flags)
    assert code == 0, out
    project = tmp_path / "my-lib"
    code, out = pk("add", "lib", "net", "--modules", cwd=project)
    if "--layout=flat" not in tree_flags and "--layout=single" not in tree_flags:
        assert code == 0, out
        code, out = pk("add", "module", "net/text", cwd=project)
        assert code == 0, out
    found = {path.name: read(path) for path in project.rglob("*.cppm") if "build" not in path.parts}
    assert found and all(re.search(r"^export module [\w.]+;$", text, re.MULTILINE) for text in found.values())
    code, out = pk("tree", "check", cwd=project)
    assert code == 0, out


def test_the_name_goes_along(pk, tmp_path):
    code, out = pk("new", "rocket", "--no-git", "--deps=none", "--modules")
    assert code == 0, out
    project = tmp_path / "rocket"
    code, out = pk("rename", "comet", "--yes", cwd=project)
    assert code == 0, out
    texts = [read(path) for path in project.rglob("*.c*pp*") if path.is_file()]
    assert any("export module comet;" in text for text in texts) and any("import comet;" in text for text in texts)
    assert not any("rocket" in text for text in texts)


@pytest.mark.parametrize("args, says", [
    (["add", "app", "viewer", "--modules"], "--modules is for a library"),
    (["add", "class", "Camera", "--modules"], "module Camera"),
    (["add", "lib", "net", "--modules", "--lang=c"], "modules are C++'s"),
])
def test_mistakes(pk, tmp_path, args, says):
    code, out = pk("new", "rocket", "--no-git", "--deps=none")
    assert code == 0, out
    code, out = pk(*args, cwd=tmp_path / "rocket")
    assert code != 0 and says in out, out


@pytest.mark.parametrize("flags, says", [(["--lang=c"], "C has none"), (["--cxx-std=17"], "C++20"),
                                         (["--kind=header-only"], "only headers")])
def test_new_without_a_place_for_them(pk, flags, says):
    code, out = pk("new", "rocket", "--no-git", "--modules", *flags)
    assert code != 0 and says in out, out


def test_the_settings_of_new(pk, tmp_path):
    for key, value in (("new.modules", "on"), ("new.cross", "riscv64-linux-gnu"), ("new.presets", "{type}-{target}"),
                       ("new.deps", "none")):
        code, out = pk("config", "set", key, value)
        assert code == 0, out
    code, out = pk("new", "rocket", "--no-git")
    assert code == 0, out
    project = tmp_path / "rocket"
    assert list((project / "include").rglob("*.cppm"))
    assert (project / "profiles" / "riscv64-linux-gnu").is_file()
    assert not (project / "profiles" / "x86_64-mingw-w64").exists()
    assert '"debug-native"' in read(project / "CMakePresets.json")
    code, out = pk("new", "comet", "--no-git", "--modules=off", "--cross=none", "--presets={target}-{type}")
    assert code == 0 and not list((tmp_path / "comet").rglob("*.cppm")), out
    for key, value in (("new.modules", "maybe"), ("new.cross", "armhf"), ("new.presets", "all-the-same")):
        code, out = pk("config", "set", key, value)
        assert code != 0, out


@requires_cmake
@pytest.mark.skipif(os.name == "nt" or shutil.which("make") is None, reason="needs make")
def test_what_is_missing_is_named(pk, tmp_path):
    code, out = pk("new", "rocket", "--no-git", "--deps=none", "--modules", "--cross=none")
    assert code == 0, out
    code, out = pk("build", "--generator=make", cwd=tmp_path / "rocket")
    assert code != 0 and "PK508" in out and "Ninja or Visual Studio 2022" in out, out


CONSUMER = """\
cmake_minimum_required(VERSION 3.28)
project(consumer LANGUAGES CXX)
set(CMAKE_CXX_STANDARD 23)
set(CMAKE_CXX_EXTENSIONS OFF)
set(CMAKE_CXX_SCAN_FOR_MODULES ON)
find_package(rocket CONFIG REQUIRED)
add_executable(consumer main.cpp)
target_link_libraries(consumer PRIVATE rocket::rocket)
"""


@pytest.mark.slow
@requires_cmake
@pytest.mark.skipif(shutil.which("ninja") is None, reason="needs ninja")
@pytest.mark.parametrize("linked", ["static", "shared"])
@pytest.mark.parametrize("toolchain, compiler", COMPILERS)
def test_build_test_install_and_use(pk, tmp_path, toolchain, compiler, linked):
    if not shutil.which(compiler):
        pytest.skip(f"no {compiler}")
    code, out = pk("new", "rocket", "--no-git", "--deps=none", "--modules", "--cross=none")
    assert code == 0, out
    project = tmp_path / "rocket"
    code, out = pk("test", f"--toolchain={toolchain}", f"--lib={linked}", "--werror", cwd=project)
    if "PK508" in out:
        pytest.skip("this CMake or Ninja has no modules")
    assert code == 0 and "100% tests passed" in out, out
    code, out = pk("stage", f"--toolchain={toolchain}", f"--lib={linked}", cwd=project)
    assert code == 0, out
    main = read(next((project / "apps").rglob("main.cpp")))
    use = tmp_path / "use"
    use.mkdir()
    (use / "CMakeLists.txt").write_text(CONSUMER, encoding="utf-8")
    call = re.search(r"rocket::\w+\(\)", main).group(0)
    (use / "main.cpp").write_text(f"import rocket;\n\nint main() {{ return {call}[0] == '\\0'; }}\n", encoding="utf-8")
    env = dict(os.environ, CXX=compiler)
    for argv in (["cmake", "-G", "Ninja", "-S", ".", "-B", "b", f"-DCMAKE_PREFIX_PATH={project / 'stage'}"],
                 ["cmake", "--build", "b"], [str(use / "b" / "consumer")]):
        done = subprocess.run(argv, cwd=use, env=env, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        assert done.returncode == 0, done.stdout
