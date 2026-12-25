"""Where a project's code goes: the paths a tree can have for headers, sources, apps and tests (pklib/tree.py), the
same rules in CMake (Layout.cmake), 'pk new --layout --place', and 'pk tree layout' and 'move' on a project that is
there."""

import filecmp
import shutil
import subprocess
import sys

import pytest

from conftest import ROOT, requires_cmake, requires_git

sys.path.insert(0, str(ROOT / "cmake" / "projectkit" / "scripts"))

from pklib import tree as T  # noqa: E402
from pklib import treecmd  # noqa: E402

LAYOUTS = ("classic", "single", "flat", "merged", "libs", "tiny")
requires_ninja = pytest.mark.skipif(shutil.which("ninja") is None, reason="ninja not installed")
builds = [pytest.mark.slow, requires_cmake, requires_ninja]


def tree(**paths):
    return T.Tree(paths).check()


ALONE = tree(headers="include/.", sources="src/.", apps="src/.", tests="src/tests/.")
BESIDE = tree(headers="src/{name}", sources="src", tests="src")
ROOTED = tree(headers=".", sources=".", apps=".", tests=".")
LIBS = T.arranged(T.Tree(), "libs")
LITERAL = tree(sources="src/{name}", apps="src/app/.", tests="src/tests/.")


# src is a folder per library in it, {name} says where that is, and src/. has none
def test_what_a_path_means():
    assert T.Tree().folder("sources", "rocket") == "src/rocket"
    assert tree(sources="src/{name}").folder("sources", "rocket") == "src/rocket"
    assert tree(sources="src/{name}") == T.Tree() and tree(sources="src/{name}").is_classic()
    assert LIBS.folder("headers", "rocket") == "libs/rocket/include/rocket" and LIBS.rel("headers") == "libs"
    assert ALONE.folder("sources", "rocket") == "src" and ROOTED.folder("sources", "rocket") == ""
    # what <...> starts from: the folder above the one with the library's name
    assert [layout.base("headers", "rocket") for layout in (T.Tree(), LIBS, ALONE, BESIDE, ROOTED)] == \
        ["include", "libs/rocket/include", "include", "src", ""]
    assert tree(headers="api/{name}/v1").base("headers", "rocket") == "api/rocket/v1"
    assert T.parse_conf("sources = ./code/\nheaders = lib/{name}/.").paths["sources"] == "code"


# Every layout reads back from its conf and its drawing
@pytest.mark.parametrize("layout", [*(T.arranged(T.resolve("minimal"), name) for name in LAYOUTS), ALONE, BESIDE,
                                    ROOTED, tree(headers="Header Files", sources="Quellen/f\u00fcr alle/{name}")],
                         ids=lambda layout: layout.origin)
def test_layouts_round_trip(layout):
    assert T.parse_conf(layout.to_conf()) == layout
    assert T.parse(layout.draw("demo"), "drawing") == layout


FILES = {
    "classic": (T.Tree(), ["src/CMakeLists.txt sources - -", "src/a/x.cpp sources a own",
                           "include/a/b/x.hpp headers a own",
                           "cmake/projectkit/VERSION kit - -", "cmake/aConfig.cmake.in cmake - -", "README.md",
                           "tools/codegen.cpp tools - -"]),
    "libs": (LIBS, ["libs/CMakeLists.txt sources - -", "libs/a/include/a/x.hpp headers a own",
                    "libs/a/include/b/x.hpp sources - -", "libs/a/src/x.cpp sources a own",
                    "libs/a/tests/x.cpp tests a own"]),
    "alone": (ALONE, ["src/CMakeLists.txt sources - -", "src/main.cpp apps - own", "src/x.cpp sources - own",
                      "src/x.hpp sources - own", "src/tests/x.cpp tests - own", "include/x.hpp headers - own"]),
    "beside": (BESIDE, ["src/a/x.hpp headers a own", "src/a/private/x.hpp sources a own",
                        "src/a/x_test.cpp tests a own", "src/a/test_x.hpp tests a own", "src/a/x.cpp sources a own",
                        "src/a/main.cpp sources a own"]),
    "rooted": (ROOTED, ["main.cpp apps - own", "x.hpp headers - own", "x.cpp sources - own", "XTest.cc tests - own",
                        "CMakeLists.txt", "docs/x.cpp"]),
    "literal": (LITERAL, ["src/app/x.cpp apps - own", "src/a/x.cpp sources a own", "src/tests/x.cpp tests - own",
                          "src/app/deep/x.cpp apps - own", "src/CMakeLists.txt sources - -"]),
}


# A file belongs to the part with the deepest folder; in a shared one its name decides
@pytest.mark.parametrize("which", FILES)
def test_whose_a_file_is(which):
    layout, lines = FILES[which]
    for line in lines:
        path, *expected = line.split()
        place = layout.place(path)
        found = [place.part, place.name or "-", "own" if place.own else "-"] if place else []
        assert found == expected, path


@pytest.mark.parametrize("conf, message", [
    ("kit = {name}/kit", "is for headers, sources, apps and tests"),
    ("sources = src/{nam}", "not a relative path"),
    ("sources = a|b", "not a relative path"),
    ("docs = src", "both are 'src'"),
    ("profiles = my profiles", "not a relative path"),
    ("kit = libs/kit\nsources = libs/{name}/src", "inside sources"),
])
def test_paths_that_cannot_be(conf, message):
    with pytest.raises(T.TreeError) as error:
        T.parse_conf(conf)
    assert message in str(error.value)


# The folders of the libraries on disk; not the ones that are another part's
def test_names_on_disk(tmp_path):
    for path in ("src/a/x.cpp", "src/b/x.cpp", "src/app/main.cpp", "src/tests/x.cpp"):
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / path).write_text("")
    assert LITERAL.names(str(tmp_path), "sources") == ["a", "b"]
    assert T.Tree().names(str(tmp_path), "sources") == ["a", "app", "b", "tests"]
    assert T.Tree().names(str(tmp_path), "apps") == []


# A layout is only for code; PART=PATH says which part it isn't
def test_layouts_and_places(tmp_path, monkeypatch):
    monkeypatch.setenv("PK_HOME", str(tmp_path))
    (tmp_path / "layouts").mkdir()
    (tmp_path / "layouts" / "mine.conf").write_text("headers = api\nsources = impl\n")
    (tmp_path / "layouts" / "wrong.conf").write_text("kit = other/kit\n")
    assert set(T.layout_names()) == {*LAYOUTS, "mine", "wrong"}
    mine = T.arranged(T.Tree(), "mine", ["tests=test/.", "docs=documentation"], ["tools"])
    assert mine.paths["sources"] == "impl" and mine.flat("tests") and mine.own() == ["docs"] and mine.omit == {"tools"}
    for layout, places, message in (("wrong", [], "only places"), ("nope", [], "no layout 'nope'"),
                                    ("", ["sources"], "not PART=PATH"), ("", ["source=x"], "did you mean 'sources'")):
        with pytest.raises(T.TreeError) as error:
            T.arranged(T.Tree(), layout, places)
        assert message in str(error.value)


# CMake finds the same files for a library, its app and its tests as tree.py says
@requires_cmake
@pytest.mark.parametrize("layout", [T.arranged(T.Tree(), name) for name in LAYOUTS] + [
    ALONE, BESIDE, ROOTED, tree(headers="src/{name}", sources="src/{name}", tests="src/{name}/tests", apps="src/apps"),
    tree(headers="{name}", sources="{name}"), tree(sources="Source Files", headers="k+opf.d/lib{name}/api"), LITERAL],
    ids=lambda layout: layout.origin)
def test_cmake_agrees(tmp_path, layout):
    root = tmp_path / "private" / "a (project) [1]"  # the folder's own name decides nothing
    (root / ".pk").mkdir(parents=True)
    (root / ".pk" / "tree.conf").write_text(layout.to_conf(), encoding="utf-8")
    names = ("x.cpp", "x.hpp", "x.ipp", "main.cpp", "x_test.cpp", "deep/y.cc", "private/z.h", "note.txt")
    code = set()
    for key in T.ITEMS:
        for name in names:
            path = "/".join(filter(None, [layout.folder(key, "a"), name]))
            code.add(path)
            root.joinpath(*path.split("/")).parent.mkdir(parents=True, exist_ok=True)
            root.joinpath(*path.split("/")).write_text("")
    kit = (ROOT / "cmake/projectkit").as_posix()
    (root / "CMakeLists.txt").write_text(f'''cmake_minimum_required(VERSION 3.25)
project(probe NONE)
include("{kit}/Layout.cmake")
include("{kit}/FileCollection.cmake")
foreach(part IN ITEMS sources apps tests)
  pk_tree_dir(dir ${{part}} NAME a)
  set(headers "")
  if(part STREQUAL "sources")
    pk_tree_dir(headers headers NAME a)
    set(include INCLUDE_DIR "${{headers}}" INCLUDE_PART headers)
  else()
    set(include "")
  endif()
  pk_collect_components(a SOURCE_DIR "${{dir}}" SOURCE_PART ${{part}} ${{include}}
    OUT_SOURCES s OUT_PUBLIC_HEADERS p OUT_PRIVATE_HEADERS h)
  foreach(file IN LISTS s h)
    message(NOTICE "found ${{part}} ${{file}}")
  endforeach()
  foreach(file IN LISTS p)
    message(NOTICE "found headers ${{file}}")
  endforeach()
endforeach()
pk_tree_dir(headers headers NAME a)
pk_tree_base_dir(base headers "${{headers}}" NAME a)
message(NOTICE "base ${{base}}")
''')
    generator = ["-G", "Ninja"] if shutil.which("ninja") else []
    result = subprocess.run(["cmake", "-S", str(root), "-B", str(tmp_path / "build"), *generator], capture_output=True,
                            text=True, encoding="utf-8")
    assert result.returncode == 0, result.stdout + result.stderr
    said = result.stderr.splitlines()
    found = {tuple(line.split(" ", 2)[1:]) for line in said if line.startswith("found ")}
    found = {(part, path[len(root.as_posix()) + 1:]) for part, path in found}
    expected = {(place.part, path) for path in code for place in [layout.place(path)]
                if place and place.own and T.is_code(path) and place.name in ("", "a")
                and not (place.part == "headers" and path.endswith((".cpp", ".cc")))}  # no source is built from there
    assert found == expected
    base = "/".join(filter(None, [root.as_posix(), layout.base("headers", "a")]))
    assert f"base {base}" in said


def files_of(project):
    skip = {"build", "stage", "projectkit", "__pycache__", ".git"}
    return {path.relative_to(project).as_posix() for path in project.rglob("*")
            if path.is_file() and not skip & set(path.relative_to(project).parts)}


# pk new --layout puts the sample's files there; without a folder of its own a header has the project's name
@pytest.mark.parametrize("layout, files", [
    ("single", "include/rocket/core.hpp src/core.cpp app/main.cpp tests/tests_core.cpp"),
    ("flat", "include/rocket.hpp src/rocket.cpp src/main.cpp tests/tests_rocket.cpp"),
    ("merged", "src/rocket/core.hpp src/rocket/core.cpp apps/rocket/main.cpp tests/rocket/tests_core.cpp"),
    ("libs", "libs/rocket/include/rocket/core.hpp libs/rocket/src/core.cpp libs/rocket/tests/tests_core.cpp "
             "apps/rocket/main.cpp"),
    ("tiny", "rocket.hpp rocket.cpp main.cpp tests/tests_rocket.cpp"),
])
def test_new_with_a_layout(pk, tmp_path, layout, files):
    code, out = pk("new", "rocket", "--no-git", f"--layout={layout}")
    assert code == 0, out
    project = tmp_path / "rocket"
    made = files_of(project)
    assert set(files.split()) <= made
    assert {path for path in made if path.endswith((".cpp", ".hpp"))} == \
        {*files.split(), "tools/codegen.cpp", "scripts/helpers/verify/consumer.cpp"}
    header = "<rocket.hpp>" if layout in ("flat", "tiny") else "<rocket/core.hpp>"
    assert header in (project / "scripts/helpers/verify/consumer.cpp").read_text()
    code, out = pk("tree", "check", cwd=project)
    assert code == 0, out
    assert "still name" not in out


def test_new_with_places(pk, tmp_path):
    code, out = pk("new", "rocket", "--no-git", "--tree=minimal", "--layout=merged", "--place=tests=src/{name}",
                   "--place=apps=programs,docs=manual")
    assert code == 0, out
    project = tmp_path / "rocket"
    assert {"src/rocket/core.hpp", "src/rocket/tests_core.cpp", "programs/rocket/main.cpp"} <= files_of(project)
    assert "docs         = manual" in (project / ".pk/tree.conf").read_text()
    cmake = (project / "src/CMakeLists.txt").read_text()
    assert "pk_create_library(" in cmake and "if(ROCKET_BUILD_TESTS)\n  pk_deps_find(catch2)" in cmake
    # enable_testing() counts for the folders after it
    root = (project / "CMakeLists.txt").read_text()
    assert root.index("enable_testing()") < root.index("add_subdirectory(src)")
    assert "add_subdirectory(tests)" not in root


@pytest.mark.parametrize("flag, message", [
    ("--layout=nope", "--layout: no layout 'nope'"),
    ("--place=tests", "--place: 'tests' is not PART=PATH"),
    ("--place=kit=build/x", "--place: kit=build/x"),
    ("--place=sources=a|b", "not a relative path"),
])
def test_new_refuses_wrong_places(pk, tmp_path, flag, message):
    code, out = pk("new", "rocket", "--no-git", flag)
    assert code == 1 and message in out and not (tmp_path / "rocket").exists()


@pytest.fixture(scope="session")
def rocket(tmp_path_factory):
    """A classic project that needs no package, to copy."""
    import os

    folder = tmp_path_factory.mktemp("layouts")
    env = dict(os.environ, PYTHONPATH=str(ROOT / "src"), PK_HOME=str(folder / "home"), PK_VCPKG_BASELINE="none")
    made = subprocess.run([sys.executable, "-m", "qcdx", "new", "rocket", "--no-git", "--deps=none"], cwd=str(folder),
                          env=env, capture_output=True, text=True)
    assert made.returncode == 0, made.stdout + made.stderr
    return folder / "rocket"


# From any layout to any other and back: the same files with the same text (libs groups its CMake code another way)
@pytest.mark.parametrize("first", LAYOUTS[1:])
def test_any_layout_and_back(pk, tmp_path, rocket, first):
    for second in LAYOUTS:
        if second == first:
            continue
        project = tmp_path / second
        shutil.copytree(rocket, project)
        for layout in dict.fromkeys((first, second, "classic")):
            code, out = pk("tree", "layout", layout, "--yes", cwd=project)
            assert code == 0, out
        assert files_of(project) == files_of(rocket)
        changed = {path for path in files_of(rocket) if not filecmp.cmp(project / path, rocket / path, shallow=False)}
        assert changed <= ({"CMakeLists.txt", "conanfile.py"} if "libs" in (first, second) else set()), second


# The kit is QCDX's: no path in it changes, or 'pk sync' would find it edited. Nor does what release.conf says about
# the installed tree
def test_moving_leaves_the_kit_and_the_installed_tree(pk, tmp_path, rocket):
    project = tmp_path / "rocket"
    shutil.copytree(rocket, project)
    conf = project / "scripts/helpers/release/release.conf"
    conf.write_text(conf.read_text() + 'PK_RELEASE_EXCLUDE="include/* lib/*.a"\n')
    assert pk("tree", "apply", "--layout=libs", "--place=profiles=conan/profiles", "--yes", cwd=project)[0] == 0
    kit = filecmp.dircmp(project / "cmake/projectkit", rocket / "cmake/projectkit", ignore=["__pycache__"])
    assert not kit.diff_files and not kit.left_only
    assert 'PK_RELEASE_EXCLUDE="include/* lib/*.a"' in conf.read_text()


def grown(project):
    """A second library with a private header its test includes, a second app, and data that is no library's."""
    files = {
        "include/engine/engine.hpp": "#pragma once\n#include <engine/export.hpp>\n#include <engine/value.ipp>\n"
                                     "namespace engine {\nENGINE_EXPORT int start();\n}\n",
        "include/engine/value.ipp": "inline int engine_value() { return 41; }\n",
        "src/engine/detail/one.hpp": "#pragma once\nnamespace engine::detail {\nint one();\n}\n",
        "src/engine/detail/one.cpp": '#include "one.hpp"\nnamespace engine::detail {\nint one() { return 1; }\n}\n',
        "src/engine/engine.cpp": '#include <engine/engine.hpp>\n#include "detail/one.hpp"\n'
                                 "namespace engine {\nint start() { return engine_value() + detail::one(); }\n}\n",
        "tests/engine/start_test.cpp": '#include "engine/detail/one.hpp"\n#include <engine/engine.hpp>\n'
                                       "#include <fstream>\n"
                                       'int main() {\n  std::ifstream in{DATA "/answer.txt"};\n  int answer = 0;\n'
                                       "  in >> answer;\n  return answer == engine::start() ? 0 : 1;\n}\n",
        "tests/data/answer.txt": "42\n",
        "apps/tool/main.cpp": "#include <engine/engine.hpp>\n#include <cstdio>\n"
                              'int main() { std::printf("tool %d\\n", engine::start()); }\n',
    }
    for path, text in files.items():
        (project / path).parent.mkdir(parents=True, exist_ok=True)
        (project / path).write_text(text, encoding="utf-8")
    for path, text in {
        "src/CMakeLists.txt": "\n# the engine\npk_create_library(NAME engine LOCKED_STATIC)\n",
        "apps/CMakeLists.txt": "\npk_create_app(NAME tool DEFAULT_DIRS LINK_PRIVATE engine::engine)\n",
        "tests/CMakeLists.txt": "\npk_create_test(NAME engine FRAMEWORK none PRIVATE_INCLUDES src)\n"
                                "target_compile_definitions(engine_tests PRIVATE "
                                '"DATA=\\"${PROJECT_SOURCE_DIR}/tests/data\\"")\n',
    }.items():
        with open(project / path, "a", encoding="utf-8") as file:
            file.write(text)
    return project


# What is no library's own (tests/data/) stays, a private header is named from its library's new folder
def test_moving_a_grown_project(pk, tmp_path, rocket):
    project = grown(shutil.copytree(rocket, tmp_path / "rocket"))
    code, out = pk("tree", "layout", "libs", "--yes", cwd=project)
    assert code == 0, out
    made = files_of(project)
    assert {"libs/engine/include/engine/engine.hpp", "libs/engine/src/detail/one.hpp", "tests/data/answer.txt",
            "libs/engine/tests/start_test.cpp", "apps/tool/main.cpp"} <= made
    cmake = (project / "libs/CMakeLists.txt").read_text()
    assert "PRIVATE_INCLUDES libs/engine/src)" in cmake and "/tests/data" in cmake and "# the engine\n" in cmake
    assert '"detail/one.hpp"' in (project / "libs/engine/tests/start_test.cpp").read_text()

    code, out = pk("tree", "layout", "merged", "--yes", cwd=project)
    assert code == 0 and "public now" in out and "src/engine/detail/one.hpp" in out, out
    before = files_of(project)
    code, out = pk("tree", "layout", "flat", "--yes", cwd=project)
    assert code == 1 and "sources: src/ has room for one library, and this project has 2 (engine, rocket)" in out
    assert files_of(project) == before


# Two parts can change places, and one goes with 'pk tree move'
def test_moving_parts(pk, tmp_path, rocket):
    project = shutil.copytree(rocket, tmp_path / "rocket")
    (project / "src/rocket/core.hpp").write_text("// private\n")
    code, out = pk("tree", "apply", "--place=headers=src,sources=include", "--yes", cwd=project)
    assert code == 0, out
    assert "// private" in (project / "include/rocket/core.hpp").read_text()
    assert "version" in (project / "src/rocket/core.hpp").read_text()
    code, out = pk("tree", "move", "tests", "test/.", "--yes", cwd=project)
    assert code == 0 and (project / "test/tests_core.cpp").is_file() and not (project / "tests").exists(), out
    assert pk("tree", "move", "tests", cwd=project)[0] == 2
    code, out = pk("tree", "layout", cwd=project)
    assert code == 0 and "libs/NAME/src/" in out


# CMake code that is relative to its folder is the user's to change first
def test_moving_stops_at_relative_cmake(pk, tmp_path, rocket):
    project = shutil.copytree(rocket, tmp_path / "rocket")
    with open(project / "tests/CMakeLists.txt", "a") as file:
        file.write("\ninclude(${CMAKE_CURRENT_SOURCE_DIR}/more.cmake)\n")
    before = files_of(project)
    code, out = pk("tree", "layout", "libs", "--yes", cwd=project)
    assert code == 1 and "tests/CMakeLists.txt line 3 depends on the folder" in out, out
    assert files_of(project) == before


def test_statements_of_a_cmake_file():
    text = '# a\nif(X) # (\n  f("(")\nendif()\n\ng(\n  a\n  b)\n# end\n'
    assert treecmd.statements(text) == ['# a\nif(X) # (\n  f("(")\nendif()\n', "\ng(\n  a\n  b)\n", "# end\n"]
    calls = treecmd.create_calls('pk_create_app(NAME a)\n# pk_create_app(NAME b)\npk_create_test(\n'
                                 '  FRAMEWORK none NAME "c")')
    assert [call[:2] for call in calls] == [("app", "a"), ("test", "c")]


# Each layout builds, tests, runs, and installs what a consumer can use
@pytest.mark.parametrize("layout", ["flat", "merged", "libs", "tiny"], ids=str)
@pytest.mark.slow
@requires_cmake
@requires_ninja
def test_layout_builds(pk, tmp_path, rocket, layout):
    project = shutil.copytree(rocket, tmp_path / "rocket")
    assert pk("tree", "layout", layout, "--yes", cwd=project)[0] == 0
    for command in (["test"], ["stage"]):
        code, out = pk(*command, cwd=project)
        assert code == 0, out
    code, out = pk("run", cwd=project)
    assert code == 0 and "rocket 0.0.0" in out, out


@pytest.mark.slow
@requires_cmake
@requires_ninja
def test_grown_project_builds_after_moving(pk, tmp_path, rocket):
    project = grown(shutil.copytree(rocket, tmp_path / "rocket"))
    for layout in ("libs", "merged"):
        assert pk("tree", "layout", layout, "--yes", cwd=project)[0] == 0
        pk("full-clean", "--yes", cwd=project)
        code, out = pk("test", cwd=project)
        assert code == 0, out
        code, out = pk("run", "tool", cwd=project)
        assert code == 0 and "tool 42" in out, out


# pk eject leaves the code where it is: the CMake modules it keeps know the project's folders
@pytest.mark.slow
@requires_git
@requires_cmake
@requires_ninja
def test_eject_keeps_the_layout(pk, tmp_path):
    assert pk("new", "rocket", "--deps=none", "--tree=minimal", "--layout=libs", "--omit=apps")[0] == 0
    project = tmp_path / "rocket"
    code, out = pk("eject", "--yes", cwd=project)
    assert code == 0, out
    assert (project / "libs/rocket/src/core.cpp").is_file() and not (project / ".pk").exists()
    constants = (project / "cmake/modules/Constants.cmake").read_text()
    assert '"sources=libs/{name}/src"' in constants and 'set(PK_TREE_OMITTED "apps;' in constants
    for command in (["cmake", "--preset", "native-debug", "-DROCKET_BUILD_TESTS=ON"],
                    ["cmake", "--build", "--preset", "native-debug"]):
        built = subprocess.run(command, cwd=str(project), capture_output=True, text=True)
        assert built.returncode == 0, built.stdout + built.stderr
