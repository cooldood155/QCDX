import json
import re
import shutil
import subprocess
import sys

import pytest

from conftest import ROOT, requires_cmake

sys.path.insert(0, str(ROOT / "cmake" / "projectkit" / "scripts"))

from pklib import generators  # noqa: E402

requires_ninja = pytest.mark.skipif(shutil.which("ninja") is None, reason="ninja not installed")
requires_make = pytest.mark.skipif(shutil.which("make") is None, reason="make not installed")


def read(path):
    return path.read_text(encoding="utf-8")


# CMake's names in any case, and the short aliases
def test_resolve():
    assert generators.resolve("ninja") == "Ninja"
    assert generators.resolve("unix makefiles") == "Unix Makefiles"
    assert generators.resolve("make") == "Unix Makefiles"
    assert generators.resolve("multi") == "Ninja Multi-Config"
    assert generators.resolve("Visual Studio 18 2026") == "Visual Studio 18 2026"
    assert generators.resolve("vs") == "Visual Studio 17 2022"
    assert generators.resolve("scons") is None


# Multi-config generators, the tool each needs, and what Conan builds with
def test_kinds():
    assert generators.is_multi("Ninja Multi-Config") and generators.is_multi("Visual Studio 17 2022")
    assert not generators.is_multi("Unix Makefiles")
    assert generators.tool("MinGW Makefiles") == "mingw32-make"
    assert generators.tool("Visual Studio 17 2022") == "msbuild"
    assert generators.conan_generator("Unix Makefiles") == "Unix Makefiles"
    assert generators.conan_generator("Ninja Multi-Config") == "Ninja"


# The template's presets inherit Ninja from "base"
def test_template_generator():
    assert generators.preset_generator(str(ROOT / "template"), "native-debug") == "Ninja"
    assert generators.preset_generator(str(ROOT / "template"), "no-such-preset") == ""


# pk new --generator sets the base preset and every profile's Conan generator
def test_new_with_generator(pk, tmp_path):
    code, out = pk("new", "rocket", "--no-git", "--generator=make")
    assert code == 0, out
    project = tmp_path / "rocket"
    assert generators.preset_generator(str(project), "native-release") == "Unix Makefiles"
    for profile in (project / "profiles").iterdir():
        text = read(profile)
        if "cmaketoolchain:generator" in text:
            assert "cmaketoolchain:generator=Unix Makefiles" in text, profile.name
    code, out = pk("generator", cwd=project)
    assert code == 0 and "Unix Makefiles" in out


# An unknown generator is refused before anything is created
def test_new_refuses_unknown_generator(pk, tmp_path):
    code, out = pk("new", "rocket", "--no-git", "--generator=scons")
    assert code == 1 and "unknown generator 'scons'" in out
    assert not (tmp_path / "rocket").exists()


# pk generator multi: Conan keeps building with Ninja
def test_generator_command_multi(pk, tmp_path):
    assert pk("new", "rocket", "--no-git")[0] == 0
    project = tmp_path / "rocket"
    code, out = pk("generator", "multi", cwd=project)
    assert code == 0 and "Ninja Multi-Config" in out, out
    assert generators.preset_generator(str(project), "native-debug") == "Ninja Multi-Config"
    assert "cmaketoolchain:generator=Ninja\n" in read(project / "profiles" / "native")
    code, out = pk("build", "-G", "bogus", cwd=project)
    assert code == 2 and "PK105" in out


# A multi-config generator's presets name the one type each tree builds, for plain CMake, IDEs and pk verify;
# back on a single-config one the file is what it was
def test_presets_of_a_multi_config_generator(tmp_path):
    presets = tmp_path / "CMakePresets.json"
    shutil.copy(ROOT / "template" / "CMakePresets.json", presets)
    original = read(presets)
    generators.set_project(str(tmp_path), str(tmp_path / "none"), "Visual Studio 17 2022")
    data = json.loads(read(presets))
    named = {item["name"]: item for item in data["configurePresets"]}
    assert named["release-base"]["cacheVariables"] == {"CMAKE_BUILD_TYPE": "Release",
                                                       "CMAKE_CONFIGURATION_TYPES": "Release"}
    assert named["aarch64-linux-gnu-debug"]["cacheVariables"]["CMAKE_CONFIGURATION_TYPES"] == "Debug"
    for item in data["buildPresets"] + data["testPresets"]:
        wanted = "Release" if item["name"] == "host-tools" else item["name"].rpartition("-")[2]
        assert item["configuration"].lower() == wanted.lower(), item
    assert generators.set_project(str(tmp_path), str(tmp_path / "none"), "Visual Studio 17 2022") == []
    # a configuration of yours stays
    presets.write_text(read(presets).replace('"configurePreset": "native-debug", "configuration": "Debug"',
                                             '"configurePreset": "native-debug", "configuration": "Mine"', 1),
                       encoding="utf-8")
    generators.set_project(str(tmp_path), str(tmp_path / "none"), "Ninja")
    assert read(presets).replace(', "configuration": "Mine"', "") == original


# The presets alone, and pk verify, build and test the type they are named for
@pytest.mark.slow
@requires_cmake
@requires_ninja
def test_multi_config_without_pk(pk, tmp_path):
    assert pk("new", "rocket", "--no-git", "--deps=none", "--generator=multi")[0] == 0
    project = tmp_path / "rocket"
    for command in (["cmake", "--preset"], ["cmake", "--build", "--preset"], ["ctest", "--preset"]):
        result = subprocess.run([*command, "native-release"], cwd=str(project), capture_output=True, text=True)
        assert result.returncode == 0, result.stdout + result.stderr
    assert "rocket_app.dir/Release" in "".join(
        path.as_posix() for path in (project / "build" / "native-release").rglob("*rocket_app.dir/*"))
    native = re.search(r" native +yes ", pk("verify", "list", cwd=project)[1])  # none on Windows without MSYS2's gcc
    if native and shutil.which("conan"):
        code, out = pk("verify", "run", "--native", "--build_type=Release", cwd=project)
        assert code == 0 and "FAIL " not in out, out


# One tree, three generators in turn: each switch configures fresh, builds,
# runs from bin/ and stages (fetch manager, no tests: nothing is downloaded)
@pytest.mark.slow
@requires_cmake
@requires_ninja
@requires_make
def test_generators_build_run_stage(pk, tmp_path):
    assert pk("new", "rocket", "--no-git", "--deps=fetch")[0] == 0
    project = tmp_path / "rocket"
    previous = ""
    makefiles = ("msys", "MSYS Makefiles") if sys.platform == "win32" else ("make", "Unix Makefiles")
    for alias, name in (makefiles, ("multi", "Ninja Multi-Config"), ("ninja", "Ninja")):
        code, out = pk("build", "--no-tests", "-G", alias, cwd=project)
        assert code == 0, out
        if previous:
            assert f"generator {previous} -> {name}" in out, out
        code, out = pk("run", cwd=project)
        assert code == 0 and "rocket 0.0.0" in out, f"{name}\n{out}"
        code, out = pk("stage", cwd=project)
        assert code == 0 and "failed: 0" in out, f"{name}\n{out}"
        previous = name
