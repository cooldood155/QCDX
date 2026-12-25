"""What a new project is made of (pk new --kind, --lang) and what 'pk add' puts in one: pklib/kinds.py, samples.py
and add.py."""

import json
import shutil
import subprocess
import sys

import pytest

from conftest import ROOT, requires_cmake

sys.path.insert(0, str(ROOT / "cmake" / "projectkit" / "scripts"))

from pklib import add, kinds, samples, treecmd  # noqa: E402
from pklib import package as pkpackage  # noqa: E402
from pklib import tree as T  # noqa: E402

requires_ninja = pytest.mark.skipif(shutil.which("ninja") is None, reason="ninja not installed")
KIT = {"cmake", "scripts", "build", "stage", "tools", ".git", ".github", "profiles", ".pk"}


def files_of(project):
    """The project's own files, without the kit's and the settings."""
    return {path.relative_to(project).as_posix() for path in project.rglob("*")
            if path.is_file() and path.relative_to(project).parts[0] not in KIT and "/" in
            path.relative_to(project).as_posix()}


# The template's sample is the C++ one of samples.py, and its AGENTS.md says what agents_text() makes
def test_the_template_is_the_first_sample():
    template = ROOT / "template"
    library = samples.Library("qcdx", "qcdx", "qcdx", "c++", "qcdx")
    for path, text in (("include/qcdx/core.hpp", samples.header(library)),
                       ("src/qcdx/core.cpp", samples.source(library)),
                       ("apps/qcdx/main.cpp", samples.app(library, "qcdx")),
                       ("scripts/helpers/verify/consumer.cpp", samples.consumer(library))):
        assert (template / path).read_text(encoding="utf-8") == text, path
    test = (template / "tests/qcdx/tests_core.cpp").read_text(encoding="utf-8")
    assert test.split("#include <qcdx")[1] == samples.test(library, "catch2").split("#include <qcdx")[1]
    agents = (template / "AGENTS.md").read_text(encoding="utf-8")
    for part in treecmd.agents_text(T.Tree(), "qcdx"):
        assert part in agents


@pytest.mark.parametrize("kind, files", [
    ("library", "src/CMakeLists.txt src/rocket/core.cpp include/rocket/core.hpp tests/CMakeLists.txt "
                "tests/rocket/tests_core.cpp"),
    ("header-only", "include/CMakeLists.txt include/rocket/core.hpp tests/CMakeLists.txt tests/rocket/tests_core.cpp"),
    ("app", "src/CMakeLists.txt src/main.cpp"),
])
def test_kinds(pk, tmp_path, kind, files):
    code, out = pk("new", "rocket", "--no-git", f"--kind={kind}")
    assert code == 0 and "bug" not in out, out
    project = tmp_path / "rocket"
    assert files_of(project) == set(files.split())
    recipe = (project / "conanfile.py").read_text()
    compile(recipe, "conanfile.py", "exec")
    assert f'package_type = "{dict(kinds.RECIPES).get(kind, ("library",))[0]}"' in recipe
    assert ("fPIC" in recipe) == (kind == "library")
    root = (project / "CMakeLists.txt").read_text()
    assert ("pk_install_package(" in root) == (kind != "app")
    # what isn't there isn't talked about
    agents, readme = (project / "AGENTS.md").read_text(), (project / "README.md").read_text()
    assert ("pk_create_library(" in agents) == (kind != "app") and ("pk_create_app(" in agents) == (kind == "app")
    assert ("pk run" in readme) == (kind == "app") and ("consumer.cpp" in agents) == (kind != "app")
    presets = json.loads((project / "CMakePresets.json").read_text())
    assert {test["execution"]["noTestsAction"] for test in presets["testPresets"]} == \
        {"ignore" if kind == "app" else "error"}


def test_kinds_and_places(pk, tmp_path):
    assert pk("new", "rocket", "--no-git", "--kind=app", "--layout=classic")[0] == 0
    assert (tmp_path / "rocket/apps/rocket/main.cpp").is_file()
    assert pk("new", "comet", "--no-git", "--kind=header-only", "--layout=merged")[0] == 0
    assert "pk_create_library(" in (tmp_path / "comet/src/CMakeLists.txt").read_text()
    # no package, so no template of its files, whose folder would be empty here
    assert pk("new", "tiny", "--no-git", "--kind=app", "--tree=minimal")[0] == 0
    code, out = pk("tree", "check", cwd=tmp_path / "tiny")
    assert code == 0 and not (tmp_path / "tiny/.pk/cmake").exists(), out
    assert pk("tree", "apply", "classic", "--omit=headers,sources,tests,tools,clangd,pre-commit", "--yes",
              cwd=tmp_path / "tiny")[0] == 0
    code, out = pk("new", "x1", "--no-git", "--kind=thing")
    assert code == 1 and "--kind is one of full, library, header-only, app" in out
    code, out = pk("new", "x1", "--no-git", "--lang=rust")
    assert code == 1 and "--lang is c++ or c" in out
    # a library's headers can't be left out while its sources are there
    code, out = pk("new", "x1", "--no-git", "--omit=headers")
    assert code == 1 and "together with 'sources'" in out and not (tmp_path / "x1").exists()


def test_a_project_in_c(pk, tmp_path):
    code, out = pk("new", "my-lib", "--no-git", "--lang=c", "--deps=none")
    assert code == 0, out
    project = tmp_path / "my-lib"
    assert files_of(project) >= {"include/my-lib/core.h", "src/my-lib/core.c", "apps/my-lib/main.c",
                                 "tests/my-lib/tests_core.c"}
    assert "MY_LIB_EXPORT const char *my_lib_version(void);" in (project / "include/my-lib/core.h").read_text()
    # with a framework the test is C++ and calls the C library
    assert pk("new", "engine", "--no-git", "--lang=c")[0] == 0
    test = (tmp_path / "engine/tests/engine/tests_core.cpp").read_text()
    assert "catch2" in test and "engine_version()" in test and "<engine/core.h>" in test


# Sources can only be left out of a tree when there are none
def test_leaving_out_what_is_needed(pk, tmp_path):
    assert pk("new", "rocket", "--no-git", "--deps=none")[0] == 0
    project = tmp_path / "rocket"
    code, out = pk("tree", "apply", "--omit=sources", "--yes", cwd=project)
    assert code == 1 and "a library without sources is only headers, and src/rocket/core.cpp is there" in out
    (project / "src/rocket/core.cpp").unlink()
    code, out = pk("tree", "apply", "--omit=sources", "--yes", cwd=project)
    assert code == 0, out
    assert not (project / "src").exists()
    assert "pk_create_library(" in (project / "include/CMakeLists.txt").read_text()


def made(pk, tmp_path, *flags):
    assert pk("new", "rocket", "--no-git", "--deps=none", *flags)[0] == 0
    return tmp_path / "rocket"


def test_add(pk, tmp_path):
    project = made(pk, tmp_path)
    before = files_of(project)
    code, out = pk("add", "lib", "engine", cwd=project)
    assert code == 0 and "next: " in out, out
    assert files_of(project) - before == {"include/engine/core.hpp", "src/engine/core.cpp",
                                          "tests/engine/tests_core.cpp"}
    assert "\npk_create_library(\n  NAME engine\n  REQUIRE_SOURCES\n  REQUIRE_PUBLIC_HEADERS)\n" in \
        (project / "src/CMakeLists.txt").read_text()
    assert (project / "tests/CMakeLists.txt").read_text().endswith("\npk_create_test(NAME engine)\n")
    recipe = (project / "conanfile.py").read_text()
    assert 'libs = ["rocket", "engine"]' in recipe and '"ENGINE_STATIC_DEFINE"' in recipe
    # the version is the project's, whichever library is asked
    assert "return ROCKET_VERSION_STRING;" in (project / "src/engine/core.cpp").read_text()

    assert pk("add", "app", "viewer", "--link=engine", cwd=project)[0] == 0
    assert "engine::version()" in (project / "apps/viewer/main.cpp").read_text()
    cmake = (project / "apps/CMakeLists.txt").read_text()
    assert "  NAME viewer\n  DEFAULT_DIRS\n  LINK_PRIVATE engine::engine)" in cmake

    for given, header, spelled in (("Camera", "include/rocket/camera.hpp", "<rocket/camera.hpp>"),
                                   ("engine/deep/HTTPServer", "include/engine/deep/http_server.hpp",
                                    "<engine/deep/http_server.hpp>")):
        assert pk("add", "class", given, cwd=project)[0] == 0
        assert "_EXPORT " in (project / header).read_text()
        source = project / header.replace("include", "src").replace(".hpp", ".cpp")
        assert source.read_text().startswith(f"#include {spelled}\n")
    assert pk("add", "class", "Secret", "--private", cwd=project)[0] == 0
    assert "EXPORT" not in (project / "src/rocket/secret.hpp").read_text()
    assert pk("add", "class", "Point", "--header-only", cwd=project)[0] == 0
    assert "Point() = default;" in (project / "include/rocket/point.hpp").read_text()
    assert not (project / "src/rocket/point.cpp").exists()

    # files with capitals around: this one has them too
    (project / "include/engine/Motor.hpp").write_text("#pragma once\n")
    assert pk("add", "class", "engine/GearBox", cwd=project)[0] == 0
    assert (project / "src/engine/GearBox.cpp").is_file()


# What can't be added says why, and nothing changes
@pytest.mark.parametrize("args, status, message", [
    (["lib", "rocket"], 1, "there is a library rocket already"), (["lib", "test"], 1, "CMake/CTest"),
    (["lib", "x1", "--link=rokcet"], 1, "did you mean rocket?"), (["test", "rocket"], 1, "rocket has tests already"),
    (["test", "nope"], 1, "there is no library nope"), (["class", "9x"], 1, "can't be the name of a class"),
    (["fmt"], 2, "dep add fmt"), (["app"], 2, "what is its name?"), (["lib", "a1", "b1"], 2, "one name at a time"),
    (["lib", "x1", "--lnik=y"], 2, "--link=, not --lnik"), (["lib", "x1", "--lang=go"], 2, "--lang is c++ or c"),
    (["class", "core"], 1, "is there already"),
])
def test_add_refuses(pk, tmp_path, args, status, message):
    project = made(pk, tmp_path)
    before = {path: (project / path).read_bytes() for path in files_of(project)}
    code, out = pk("add", *args, cwd=project)
    assert code == status and message in " ".join(out.split()), out
    assert {path: (project / path).read_bytes() for path in files_of(project)} == before


# A part the project left out comes back with the first thing that needs it, beside what is there
def test_add_brings_parts_back(pk, tmp_path):
    project = made(pk, tmp_path, "--kind=app")
    code, out = pk("add", "class", "Window", cwd=project)
    assert code == 0 and (project / "src/window.cpp").is_file(), out
    code, out = pk("add", "lib", "engine", cwd=project)
    assert code == 0, out
    # src/ is the app's: the library goes to libs/, and is only linked into the app
    assert (project / "libs/engine/include/engine/core.hpp").is_file()
    assert "  LOCKED_STATIC\n  NO_INSTALL\n" in (project / "libs/CMakeLists.txt").read_text()
    assert '"libs/*"' in (project / "conanfile.py").read_text()
    assert pk("add", "test", "engine", cwd=project)[0] == 0
    root = (project / "CMakeLists.txt").read_text()
    assert root.index("add_subdirectory(libs)") < root.index("add_subdirectory(src)") < \
        root.index("enable_testing()") < root.index("add_subdirectory(tests)")
    assert '"noTestsAction": "error"' in (project / "CMakePresets.json").read_text()
    assert pk("tree", "check", cwd=project)[0] == 0
    agents = (project / "AGENTS.md").read_text()
    assert "pk_create_test(NAME engine PRIVATE_INCLUDES libs/engine/src)" in agents and "consumer.cpp" not in agents


# Where the code has no folder per library, 'pk fix' makes them and adds it then
def test_add_makes_room(pk, tmp_path):
    project = made(pk, tmp_path, "--layout=flat")
    code, out = pk("add", "lib", "engine", cwd=project)
    assert code == 1 and "include/ has room for one library, and that is rocket" in out
    code, out = pk("fix", "--yes", cwd=project)
    assert code == 0, out
    assert files_of(project) >= {"include/rocket/rocket.hpp", "src/rocket/rocket.cpp", "src/engine/core.cpp",
                                 "tests/engine/tests_core.cpp", "src/main.cpp"}


def test_add_what(pk, tmp_path):
    project = made(pk, tmp_path)
    for args in ([], ["-n"], ["--lang=c"], ["-n", "engine"]):
        code, out = pk("add", *args, cwd=project)
        assert code == 2 and "add what?" in out, out


def test_add_in_c(pk, tmp_path):
    project = made(pk, tmp_path, "--lang=c")
    assert pk("add", "lib", "engine", cwd=project)[0] == 0
    assert (project / "src/engine/core.c").is_file()
    assert pk("add", "file", "engine/parser", cwd=project)[0] == 0
    header = (project / "include/engine/parser.h").read_text()
    assert "<engine/export.h>" in header and "\nENGINE_EXPORT void engine_parser(void);\n" in header
    assert "void engine_parser(void) {" in (project / "src/engine/parser.c").read_text()  # C has no empty source
    assert pk("add", "lib", "math", "--header-only", cwd=project)[0] == 0
    assert pk("add", "file", "math/half", cwd=project)[0] == 0
    assert "static inline void math_half(void) {" in (project / "include/math/half.h").read_text()
    assert pk("add", "fuzz", "math/half", cwd=project)[0] == 0
    assert (project / "tests/math/fuzz_half.c").is_file()
    code, out = pk("add", "class", "Widget", cwd=project)
    assert code == 1 and "rocket is written in C, which has no classes" in out


@pytest.mark.parametrize("name, file", [("HttpServer", "http_server"), ("HTTPServer", "http_server"), ("X", "x"),
                                        ("Vector3", "vector3"), ("my_class", "my_class"), ("IOError2x", "io_error2x")])
def test_file_of_a_class(name, file):
    assert add.snake(name) == file


# Everything builds without a warning: each kind, and what is added to it, in both languages
@pytest.mark.slow
@requires_cmake
@requires_ninja
@pytest.mark.parametrize("flags, additions", [
    (["--kind=header-only"], ["class Window", "lib engine", "app viewer", "class engine/Motor"]),
    (["--kind=header-only", "--lang=c"], ["lib engine --sources", "file engine/parser"]),
    (["--kind=app"], ["class Window", "lib engine", "test engine", "class engine/Motor"]),
    (["--layout=libs"], ["lib my-engine --namespace=acme::engine", "app viewer --link=my-engine", "class my-engine/A",
                         "class B --private", "file c --header-only", "file legacy --lang=c"]),
    (["--lang=c"], ["lib engine", "app viewer --link=engine", "app gui --lang=c++", "file engine/deep/parser"]),
], ids=["header-only", "header-only-c", "app", "libs", "c"])
def test_kinds_build(pk, tmp_path, flags, additions):
    project = made(pk, tmp_path, *flags)
    for line in additions:
        code, out = pk("add", *line.split(), cwd=project)
        assert code == 0, f"pk add {line}\n{out}"
    for command in (["test" if (project / "tests").is_dir() else "build", "--werror"], ["stage"]):
        code, out = pk(*command, cwd=project)
        assert code == 0, out
    for app in {line.split()[1] for line in additions if line.startswith("app ")} | \
            ({"rocket"} if (project / "src/main.cpp").is_file() else set()):
        code, out = pk("run", app, cwd=project)
        assert code == 0 and f"{app} 0.0.0" in out, out


# version.hpp of a library, and that a file of the project's own is never written over
@pytest.mark.slow
@requires_cmake
@requires_ninja
def test_version_header(pk, tmp_path):
    project = made(pk, tmp_path, "--kind=header-only", "--version=1.2.3")
    build = ["cmake", "--preset", "native-debug"]
    assert subprocess.run(build, cwd=str(project), capture_output=True).returncode == 0
    made_header = (project / "build/native-debug/generated/rocket/version.hpp").read_text()
    assert "#define ROCKET_VERSION_MINOR 2\n" in made_header and 'ROCKET_VERSION_STRING "1.2.3"' in made_header
    (project / "include/rocket/version.hpp").write_text("#pragma once\n")
    result = subprocess.run(build, cwd=str(project), capture_output=True, text=True)
    assert result.returncode != 0 and "a header of its own" in " ".join(result.stderr.split())


# Until 0.6 the recipe called a shared library NAME-shared, which nothing finds: 'pk package create -- -o shared=True'
def test_the_old_name_of_a_shared_library(pk, tmp_path, monkeypatch):
    from conftest import program

    project = made(pk, tmp_path)
    recipe = project / "conanfile.py"
    assert 'self.cpp_info.libs = ["rocket"]\n' in recipe.read_text()
    assert pkpackage.shared_name_problem(str(project)) is None
    recipe.write_text(recipe.read_text().replace(
        'libs = ["rocket"]', 'libs = ["rocket-shared"] if self.options.shared else ["rocket"]'))
    monkeypatch.setenv("PK_CONAN", str(program(
        tmp_path / "tools", "conan", "import sys\nprint('{\"name\": \"rocket\", \"version\": \"0.0.0\"}' "
                                     "if 'inspect' in sys.argv else '')\n")))
    code, out = pk("package", "create", "--", "-o", "&:shared=True", cwd=project)
    assert code == 1 and "conanfile.py calls the shared library rocket-shared, and it is rocket" in out, out
    assert pk("package", "create", cwd=project)[0] == 0  # a static one is fine
    # both at once are called -static and -shared
    cmake = project / "src/CMakeLists.txt"
    cmake.write_text(cmake.read_text().replace("REQUIRE_SOURCES", "LOCKED_STATIC_SHARED\n  REQUIRE_SOURCES"))
    assert pkpackage.shared_name_problem(str(project)) is None
