import subprocess
import sys

import pytest
from conftest import ROOT, requires_cmake

sys.path.insert(0, str(ROOT / "cmake" / "projectkit" / "scripts"))
from pklib import names

from qcdx import new


# Valid project names are accepted: letters, digits and _ - . +
@pytest.mark.parametrize("name", ["rocket", "my_lib", "v2", "lib2_core", "qcdx", "my-lib", "My.Lib", "Notepad++",
                                  "2048", "SDL", "time", "class", "linux", "Test", "g++x", "a.b-c_d"])
def test_good_names(name):
    assert names.problem(name) == ""


# Each kind of bad name is refused with the right reason
@pytest.mark.parametrize("name, why", [
    ("a", "2-101"), ("x" * 102, "2-101"), ("_foo", "like foo"), ("-foo", "like foo"), ("my lib", "like my-lib"),
    ("gr\u00f6\u00dfe", "like grosse"), ("my__lib", "two signs in a row"), ("my_-lib", "like my_lib"),
    ("lib.", "ends with a '.'"), ("lib-", "ends with a '-'"), ("a/b", "like a-b"),
    ("test", "CMake/CTest"), ("install", "CMake/CTest"), ("off", "false in CMake"), ("False", "false in CMake"),
    ("x-NOTFOUND", "false in CMake"), ("con", "Windows"), ("com1", "Windows"), ("Aux.lib", "Windows"),
    ("debug", "target_link_libraries"), ("build", "git ignores"), ("Release", "git ignores"),
    ("options", "a target the kit makes"), ("static", "a target the kit makes"),
    ("pthread", "(-lpthread)"), ("util", "(-lutil)"), ("stdc++", "(-lstdc++)"),
])
def test_bad_names(name, why):
    assert why in names.problem(name)


# What a name is in C++: letters, digits and _, and no word that C++, C or a system has already
SPELLED = {
    "rocket": ("rocket", "rocket"), "my-lib": ("my_lib", "my_lib"), "My.Lib": ("My_Lib", "My_Lib"),
    "Notepad++": ("Notepadpp", "Notepadpp"), "2048": ("n2048", "n2048"), "a+b": ("a_b", "a_b"), "SDL": ("SDL", "SDL"),
    "time": ("time", "time_"), "class": ("class", "class_"), "linux": ("linux", "linux_"), "sinf": ("sinf", "sinf_"),
    "logf32x": ("logf32x", "logf32x_"), "std2": ("std2", "std2_"), "foo_t": ("foo_t", "foo_t_"),
    "pthread_x": ("pthread_x", "pthread_x_"), "main": ("main", "main_"), "timer": ("timer", "timer"),
    "string": ("string", "string"), "ab_": ("ab_", "ab_"), "small": ("small", "small_"), "Time": ("Time", "Time"),
}


def test_names_in_code():
    assert {name: (names.identifier(name), names.namespace(name)) for name in SPELLED} == SPELLED


# ... and CMake's pk_identifier() and pk_namespace() say the same
@requires_cmake
def test_cmake_spells_names_the_same(tmp_path):
    kit = (ROOT / "cmake" / "projectkit" / "ProjectSetup.cmake").as_posix()
    script = tmp_path / "names.cmake"
    script.write_text(f'cmake_minimum_required(VERSION 3.25)\ninclude("{kit}")\n' + "".join(
        f'pk_identifier(word "{name}")\npk_namespace(space "{name}")\nmessage(NOTICE "{name} ${{word}} ${{space}}")\n'
        for name in SPELLED))
    said = subprocess.run(["cmake", "-P", str(script)], capture_output=True, text=True).stderr
    assert said.splitlines() == [f"{name} {word} {space}" for name, (word, space) in SPELLED.items()]


@pytest.mark.parametrize("namespace, why", [
    ("acme", ""), ("acme::rocket", ""), ("acme::time", ""), ("time", "a 'time' already"), ("acme::class", "a 'class'"),
    ("acme::", "no C++ namespace"), ("9a", "no C++ namespace"), ("a b", "no C++ namespace"), ("_x", "the compiler"),
    ("a__b", "the compiler"),
])
def test_namespaces(namespace, why):
    problem = names.namespace_problem(namespace)
    assert why in problem if why else problem == ""


def renamed(old, new, path, text, old_space="", new_space=""):
    renamer = names.Renamer(names.Names(old, old_space), names.Names(new, new_space))
    return renamer.text(path, text.encode("utf-8")).decode("utf-8")


CODE = '''#include <rocket/core.hpp>
#include "rocket/a.hpp" // rocket::start() of rocket_app
#ifndef ROCKET_VERSION_STRING
#  define ROCKET_VERSION_STRING "rocket 1"
#endif
namespace rocket {
ROCKET_EXPORT int start(); /* in namespace rocket */
int rocket_count = 1'000; char c = 'r'; auto raw = R"(rocket "x")";
} // namespace rocket
int rockets = rocket::start() + ::rocket::start();
'''


# Each place in C++ code gets the form it can have
def test_rename_in_code():
    assert renamed("rocket", "my-lib", "a.cpp", CODE) == '''#include <my-lib/core.hpp>
#include "my-lib/a.hpp" // my_lib::start() of my-lib_app
#ifndef MY_LIB_VERSION_STRING
#  define MY_LIB_VERSION_STRING "my-lib 1"
#endif
namespace my_lib {
MY_LIB_EXPORT int start(); /* in namespace my_lib */
int my_lib_count = 1'000; char c = 'r'; auto raw = R"(my-lib "x")";
} // namespace my_lib
int rockets = my_lib::start() + ::my_lib::start();
'''
    clock = renamed("rocket", "time", "a.hpp.in", CODE)
    assert "namespace time_ {" in clock and "<time/core.hpp>" in clock and "time_::start()" in clock


# C's own time() is not the project time's
def test_rename_leaves_the_c_library():
    code = "namespace time_ {\ntime_t now() { return time(nullptr); }\n}\nauto t = time_::now(); // time_::now\n"
    assert renamed("time", "clock2", "a.cpp", code) == \
        code.replace("time_ {", "clock2 {").replace("time_::", "clock2::")


# From any name to any other and back, everywhere a project has it
FILES = {
    "conanfile.py": 'class RocketRecipe(ConanFile):\n  name = "rocket"\n  x = "rocket::rocket"\n  y = "ROCKET_BUILD"\n',
    "CMakeLists.txt": "project(rocket)\nif(ROCKET_INSTALL)\nset(_rocket_x ${rocket_SOURCE_DIR})\n"
                      "pk_create_app(NAME rocket)",
    "cmake/rocketConfig.cmake.in": "set(rocket_${_rocket_c}_FOUND TRUE)\nrocket_FOUND rocketTargets.cmake "
                                   "rocket::static",
    "README.md": "# rocket\n`rocket_codegen`\n```cpp\nrocket::start(); // ROCKET_EXPORT\n```\n",
    "src/a.cpp": CODE.replace("rocket_app", "it").replace(" of it", ""),
}


@pytest.mark.parametrize("name", ["my-lib", "Notepad++", "time", "SDL", "Rocket", "2048", "a.b.c", "x86", "MyLIB"])
def test_rename_and_back(name):
    for path, text in FILES.items():
        there = renamed("rocket", name, path, text)
        assert "rocket" not in there.replace("rockets", "").lower() or name == "Rocket", path
        assert renamed(name, "rocket", path, there) == text, path
    recipe = renamed("rocket", name, "conanfile.py", FILES["conanfile.py"])
    assert f'name = "{name.lower()}"' in recipe and f'"{name}::{name}"' in recipe
    compile(recipe, "conanfile.py", "exec")


# --namespace is only the code's
def test_rename_with_a_namespace():
    code = renamed("rocket", "rocket", "a.cpp", CODE, "", "acme::rocket")
    assert "namespace acme::rocket {" in code and "= acme::rocket::start() + ::acme::rocket::start()" in code
    assert "<rocket/core.hpp>" in code and "ROCKET_EXPORT" in code and '"rocket 1"' in code
    comet = renamed("rocket", "comet", "a.cpp", code, "acme::rocket", "acme::comet")
    assert comet == code.replace("rocket", "comet").replace("ROCKET", "COMET").replace("int comets", "int rockets")
    assert renamed("rocket", "comet", "CMakeLists.txt", "pk_create_app(NAME rocket NAMESPACE acme::rocket)", "",
                   "comet") == "pk_create_app(NAME comet NAMESPACE acme::comet)"


@pytest.mark.parametrize("text, name", [
    ("project(rocket)", "rocket"), ("PROJECT ( My-Lib VERSION 1)", "My-Lib"), ('project("My App" C)', "My App"),
    ("# project(no)\nproject(\n  c++x)", "c++x"), ("project(${NAME})", ""), ("", ""),
])
def test_project_name(text, name):
    assert names.project_name(text) == name


# pk new uses the kit's name rules
def test_pk_new_uses_kit_rules():
    assert new.kit_names().problem("test") == names.problem("test") != ""


# pk new refuses a reserved name before creating any files, and says which name would do
def test_pk_new_refuses_a_reserved_name_before_creating_anything(pk, tmp_path):
    code, out = pk("new", "test", "--no-git")
    assert code == 1 and "CMake/CTest" in out, out
    assert not (tmp_path / "test").exists()
    code, out = pk("new", "my rocket", "--no-git")
    assert code == 1 and "pk new my-rocket" in out and not list(tmp_path.glob("my*")), out
    code, out = pk("new", "rocket", "--no-git", "--namespace=class")
    assert code == 1 and "--namespace" in out and not (tmp_path / "rocket").exists(), out


# pk new warns about a name the kit uses itself (like core)
def test_pk_new_notes_a_word_of_the_kit(pk):
    code, out = pk("new", "core", "--no-git")
    assert code == 0, out
    assert "the kit uses 'core' as its own word" in out


# The name is on folders, files and targets, C++ has a namespace it can have
def test_pk_new_with_a_free_name(pk, tmp_path):
    code, out = pk("new", "My-Lib", "--no-git", "--tests=gtest")
    assert code == 0 and "namespace: My_Lib" in out, out
    project = tmp_path / "My-Lib"
    assert "My_Lib::version()" in (project / "tests/My-Lib/tests_core.cpp").read_text()
    assert "#include <My-Lib/core.hpp>" in (project / "src/My-Lib/core.cpp").read_text()
    assert "MY_LIB_BUILD_TESTS" in (project / "CMakeLists.txt").read_text()
    assert 'name = "my-lib"' in (project / "conanfile.py").read_text()
    assert "NAME My-Lib_codegen" in (project / "tools/CMakeLists.txt").read_text()
    code, out = pk("list")
    assert "My-Lib" in out


def test_pk_new_with_a_namespace(pk, tmp_path):
    assert pk("config", "set", "new.namespace", "acme::{name}")[0] == 0
    assert pk("config", "set", "new.namespace", "acme::")[0] != 0
    code, out = pk("new", "my-lib", "--no-git")
    assert code == 0 and "namespace: acme::my_lib" in out, out
    project = tmp_path / "my-lib"
    assert "namespace acme::my_lib {" in (project / "include/my-lib/core.hpp").read_text()
    # the generated app_paths() is in that namespace too
    assert "  NAME my-lib\n  NAMESPACE acme::my_lib\n" in (project / "apps/CMakeLists.txt").read_text()
