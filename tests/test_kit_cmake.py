"""The kit's creators, called directly from a small C-only project."""

import json
import re
import shutil
import subprocess
import sys

import pytest

from conftest import ROOT, requires_cmake

pytestmark = [requires_cmake, pytest.mark.slow]

KIT = (ROOT / "cmake" / "projectkit").as_posix()

HEADER = f"""cmake_minimum_required(VERSION 3.25)
project(kitprobe VERSION 1.2.3 LANGUAGES C)
list(APPEND CMAKE_MODULE_PATH "{KIT}")
include(ProjectKit)
pk_project_setup(C_STANDARD 11)
"""

MAIN = "int main(void) { return 0; }\n"

PROJECT = """
set(host_tools "${PROJECT_BINARY_DIR}/kitprobeHostToolsConfig.cmake")
pk_create_tool(NAME kitprobe_gen EXPORT_FILE "${host_tools}" SOURCES tool.c)
pk_create_tool(NAME kitprobe_pack EXPORT_FILE "${host_tools}" SOURCES tool.c)
pk_create_tool(NAME extra_one SOURCES tool.c)
pk_create_tool(NAME extra_two SOURCES tool.c)
pk_create_tool(NAME solo VERBATIM EXPORT_NAME solo
  EXPORT_FILE "${PROJECT_BINARY_DIR}/soloTargets.cmake" SOURCES tool.c)

if(WIN32)
  enable_language(RC)
endif()
pk_create_app(NAME demo SOURCE_DIR apps/demo
  GUI RC_FILE demo.rc OWN_MANIFEST STATIC_RUNTIME)
pk_create_app(NAME plain SOURCE_DIR apps/plain NO_APP_PATHS)

set(probe "WIN32=${WIN32}\\nMINGW=${MINGW}\\n")
foreach(target IN ITEMS demo_app plain_app)
  foreach(property IN ITEMS WIN32_EXECUTABLE SOURCES LINK_OPTIONS)
    get_target_property(value ${target} ${property})
    string(APPEND probe "${target}.${property}=${value}\\n")
  endforeach()
endforeach()
file(WRITE "${PROJECT_BINARY_DIR}/probe.txt" "${probe}")
"""

NO_COMPILER = re.compile(
    r"No CMAKE_C_COMPILER could be found"
    r"|could not find any instance of Visual Studio")


def configure(path, body, files):
    for relative, text in {"CMakeLists.txt": HEADER + body, **files}.items():
        (path / relative).parent.mkdir(parents=True, exist_ok=True)
        (path / relative).write_text(text, encoding="utf-8")
    command = ["cmake", "-S", str(path), "-B", str(path / "build")]
    if sys.platform != "win32" and shutil.which("ninja"):
        command += ["-G", "Ninja"]
    result = subprocess.run(command, capture_output=True, text=True)
    return result.returncode, result.stdout + result.stderr


def read(path):
    return path.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def build(tmp_path_factory):
    path = tmp_path_factory.mktemp("kitprobe")
    files = {"tool.c": MAIN, "apps/demo/main.c": MAIN,
             "apps/plain/main.c": MAIN, "demo.rc": ""}
    code, out = configure(path, PROJECT, files)
    if code and NO_COMPILER.search(out):
        pytest.skip("no C compiler")
    assert code == 0, out
    return path / "build"


@pytest.fixture(scope="module")
def probe(build):
    lines = read(build / "probe.txt").splitlines()
    return dict(line.split("=", 1) for line in lines)


# Tools given the same export file all end up in it
def test_tools_share_export_files(build):
    host_tools = read(build / "kitprobeHostToolsConfig.cmake")
    assert "add_executable(kitprobe::gen IMPORTED)" in host_tools
    assert "add_executable(kitprobe::pack IMPORTED)" in host_tools

    extra = read(build / "extraTargets.cmake")
    assert "add_executable(extra::one IMPORTED)" in extra
    assert "add_executable(extra::two IMPORTED)" in extra

    solo = read(build / "soloTargets.cmake")
    assert "add_executable(solo IMPORTED)" in solo


# Windows-only app options (.rc file, static runtime, own manifest) are only used on Windows
def test_app_windows_options(probe):
    windows = probe["WIN32"] not in ("", "0")
    mingw = probe["MINGW"] not in ("", "0")
    links = probe["demo_app.LINK_OPTIONS"].split(";")
    own_manifest = [link for link in links
                    if link.startswith("-B")
                    and link.endswith("_no_default_manifest/")]

    assert probe["demo_app.WIN32_EXECUTABLE"] == "TRUE"
    assert ("demo.rc" in probe["demo_app.SOURCES"]) == windows
    assert ("-static" in links) == mingw
    assert bool(own_manifest) == mingw

    assert probe["plain_app.WIN32_EXECUTABLE"] == "value-NOTFOUND"
    assert probe["plain_app.LINK_OPTIONS"] == "value-NOTFOUND"


# C files get generated, except for NO_APP_PATHS apps
def test_app_paths(build):
    assert (build / "generated" / "demo" / "app_paths.h").is_file()
    assert (build / "generated" / "demo" / "app_paths.c").is_file()
    assert not (build / "generated" / "plain").exists()


# A missing RC_FILE stops the configuration with a CLEAR error
def test_app_rc_file_must_exist(build, tmp_path):
    body = "pk_create_app(NAME demo SOURCE_DIR apps/demo RC_FILE x.rc)\n"
    code, out = configure(tmp_path, body, {"apps/demo/main.c": MAIN})
    assert code != 0
    assert "'RC_FILE' for 'demo' does not exist" in " ".join(out.split())


# pk_create_test PRIVATE_INCLUDES: a test reaches the library's private
# headers, by directory (from the project root) or by file (from tests/)
@pytest.mark.parametrize("include", ["src/probe", "../src/probe/detail.hpp"])
def test_private_includes(tmp_path, include):
    root = tmp_path / "probe"
    files = {
        "CMakeLists.txt": HEADER.replace("project(kitprobe VERSION 1.2.3 LANGUAGES C)",
                                         "project(probe VERSION 1.2.3 LANGUAGES C CXX)")
        .replace("pk_project_setup(C_STANDARD 11)", "pk_project_setup(CXX_STANDARD 17 C_STANDARD 11)")
        + "pk_create_library(NAME probe)\n"
          "add_library(fake_catch INTERFACE)\nadd_library(Catch2::Catch2WithMain ALIAS fake_catch)\n"
          "function(catch_discover_tests)\nendfunction()\n"
          "enable_testing()\nadd_subdirectory(tests)\n",
        "include/probe/probe.hpp": "#pragma once\nint probe_answer();\n",
        "src/probe/probe.cpp": ('#include "probe/probe.hpp"\n#include "detail.hpp"\n'
                                "int probe_answer() { return detail(); }\n"),
        "src/probe/detail.hpp": "#pragma once\ninline int detail() { return 42; }\n",
        "tests/CMakeLists.txt": f"pk_create_test(NAME probe PRIVATE_INCLUDES {include} NO_VALGRIND)\n",
        "tests/probe/tests_probe.cpp": '#include "detail.hpp"\nint main() { return detail() == 42 ? 0 : 1; }\n',
    }
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8")
    build = tmp_path / "build"
    configure = subprocess.run(["cmake", "-S", str(root), "-B", str(build), "-DCMAKE_BUILD_TYPE=Debug"],
                               capture_output=True, text=True)
    assert configure.returncode == 0, configure.stdout + configure.stderr
    built = subprocess.run(["cmake", "--build", str(build), "--target", "probe_tests"],
                           capture_output=True, text=True)
    assert built.returncode == 0, built.stdout + built.stderr


# JSON has no tab in a string (a folder can have one), and a CMake with a newer jsoncpp, Arch's say, refuses it
def test_json_quotes(tmp_path):
    out = tmp_path / "out.json"
    (tmp_path / "quote.cmake").write_text(f'include("{KIT}/Dependencies.cmake")\n'
                                          '_pk_json_quote(quoted "/a\\tb/c\\\\d \\"e\\"")\n'
                                          f'file(WRITE "{out.as_posix()}" "${{quoted}}")\n', encoding="utf-8")
    subprocess.run(["cmake", "-P", str(tmp_path / "quote.cmake")], check=True)
    assert json.loads(read(out)) == '/a\tb/c\\d "e"'


# Flags of the kit's own that made --werror fail. A GCC without a warning refuses its -Wno-error= (this one came
# with 13), Alpine's and Gentoo's define _FORTIFY_SOURCE by themselves, and glibc warns about it at coverage's -O0
# and about a 3 that GCC 11 can't do
@pytest.mark.parametrize("version, coverage", [("11.4", "OFF"), ("12.2", "OFF"), ("13", "OFF"), ("13", "ON")])
def test_werror_flags(tmp_path, version, coverage):
    (tmp_path / "apps" / "plain").mkdir(parents=True)
    (tmp_path / "apps" / "plain" / "main.cpp").write_text("int main() { return 0; }\n", encoding="utf-8")
    (tmp_path / "CMakeLists.txt").write_text(
        HEADER.replace("LANGUAGES C)", f"LANGUAGES CXX)\nset(CMAKE_CXX_COMPILER_VERSION {version})")
        .replace("C_STANDARD 11", "CXX_STANDARD 17")
        + "pk_create_app(NAME plain SOURCE_DIR apps/plain NO_APP_PATHS)\n"
          'message(STATUS "compiler: ${CMAKE_CXX_COMPILER_ID} ${CMAKE_CXX_COMPILER_FRONTEND_VARIANT}")\n',
        encoding="utf-8")
    result = subprocess.run(["cmake", "-S", str(tmp_path), "-B", str(tmp_path / "build"), "-G", "Ninja",
                             "-DCMAKE_BUILD_TYPE=MinSizeRel", "-DCMAKE_EXPORT_COMPILE_COMMANDS=ON",
                             "-DKITPROBE_WERROR=ON", f"-DKITPROBE_COVERAGE={coverage}"], capture_output=True, text=True)
    out = result.stdout + result.stderr
    if "compiler: MSVC" in out or (result.returncode and "CMAKE_CXX_COMPILER" in out):
        pytest.skip("no GCC or Clang")
    assert result.returncode == 0, out
    flags = json.loads(read(tmp_path / "build" / "compile_commands.json"))[0]["command"]
    gcc = "compiler: GNU" in out
    assert "-Werror" in flags
    assert ("-Wno-error=dangling-reference" in flags) == (gcc and version == "13"), flags
    if coverage == "ON":
        assert "_FORTIFY_SOURCE" not in flags, flags
    else:
        assert f"-U_FORTIFY_SOURCE -D_FORTIFY_SOURCE={2 if gcc and version == '11.4' else 3}" in flags, flags


# A PRIVATE_INCLUDES path that doesn't exist stops the configure and says where it looked
def test_private_includes_missing(tmp_path):
    root = tmp_path / "probe"
    (root / "tests" / "probe").mkdir(parents=True)
    (root / "include" / "probe").mkdir(parents=True)
    (root / "src" / "probe").mkdir(parents=True)
    (root / "include" / "probe" / "probe.hpp").write_text("#pragma once\n", encoding="utf-8")
    (root / "src" / "probe" / "probe.cpp").write_text('#include "probe/probe.hpp"\n', encoding="utf-8")
    (root / "tests" / "probe" / "t.cpp").write_text("int main() { return 0; }\n", encoding="utf-8")
    (root / "CMakeLists.txt").write_text(
        HEADER.replace("LANGUAGES C)", "LANGUAGES C CXX)").replace("project(kitprobe", "project(probe")
        + "pk_create_library(NAME probe)\nfunction(catch_discover_tests)\nendfunction()\n"
          "add_library(Catch2::Catch2WithMain INTERFACE IMPORTED)\n"
          "pk_create_test(NAME probe SOURCE_DIR tests/probe PRIVATE_INCLUDES nowhere)\n", encoding="utf-8")
    result = subprocess.run(["cmake", "-S", str(root), "-B", str(tmp_path / "build"), "-DCMAKE_BUILD_TYPE=Debug"],
                            capture_output=True, text=True)
    assert result.returncode != 0
    assert "'nowhere' is not a directory or file" in " ".join((result.stdout + result.stderr).split())
