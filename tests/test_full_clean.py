import os
import subprocess
import sys

import pytest

from conftest import ROOT, requires_cmake

sys.path.insert(0, str(ROOT / "cmake" / "projectkit" / "scripts"))
from pklib import common, verify_base  # noqa: E402


def full_clean(project, *args):
    result = subprocess.run([sys.executable, str(project / "scripts" / "pk.py"), "full-clean", *args, "--yes"],
                            cwd=str(project), capture_output=True, text=True)
    return result.returncode, result.stdout + result.stderr


def fake_build(project):
    """A build tree, a Conan output folder and the files Conan writes, without building anything."""
    for folder in ("build/Debug/generators", "build/native-debug/bin", "stage"):
        (project / folder).mkdir(parents=True)
    (project / "build/Debug/generators/conan_toolchain.cmake").write_text("")
    (project / "build/Debug/pk-deps.stamp").write_text("key=x\n")
    (project / "build/native-debug/bin/rocket").write_text("")
    (project / "build/compile_commands.json").write_text("[]")
    (project / "CMakeUserPresets.json").write_text("{}")
    (project / "ConanPresets.json").write_text("{}")


# full-clean deletes all of build/, along with Conan's output
def test_full_clean_deletes_conan_output(pk, tmp_path):
    assert pk("new", "rocket", "--no-git")[0] == 0
    project = tmp_path / "rocket"
    fake_build(project)
    code, out = full_clean(project)
    assert code == 0, out
    for relative in ("build", "stage", "CMakeUserPresets.json", "ConanPresets.json"):
        assert not (project / relative).exists(), relative


# full-clean --keep-deps deletes everything else BUT keeps Conan's output and presets,
# so the next build doesn't reinstall the dependencies
def test_full_clean_keep_deps_keeps_conan_output(pk, tmp_path):
    assert pk("new", "rocket", "--no-git")[0] == 0
    project = tmp_path / "rocket"
    fake_build(project)
    code, out = full_clean(project, "--keep-deps")
    assert code == 0, out
    for relative in ("build/Debug/generators/conan_toolchain.cmake", "build/Debug/pk-deps.stamp",
                     "CMakeUserPresets.json", "ConanPresets.json"):
        assert (project / relative).is_file(), relative
    for relative in ("build/native-debug", "build/compile_commands.json", "stage"):
        assert not (project / relative).exists(), relative


# Only full-clean takes --keep-deps ('clean' already keeps Conan's output)
def test_keep_deps_is_only_for_full_clean(pk, tmp_path):
    assert pk("new", "rocket", "--no-git")[0] == 0
    project = tmp_path / "rocket"
    result = subprocess.run([sys.executable, str(project / "scripts" / "pk.py"), "build", "--keep-deps"],
                            cwd=str(project), capture_output=True, text=True)
    assert result.returncode == 2 and "--keep-deps" in result.stdout + result.stderr


def files(folder):
    return sorted(path.relative_to(folder).as_posix() for path in folder.rglob("*")
                  if path.is_file() and "__pycache__" not in path.parts)


# PK_STAGE_DIR is install's default prefix, so it can well be /usr/local, and 'pk stage' empties it. A path without a
# drive isn't absolute for Python 3.13 and newer on Windows
@pytest.mark.parametrize("stage", [".", "src", "SRC", "stage/../src", "cmake", "..", "../elsewhere", "absolute",
                                   "no drive"])
def test_a_wrong_stage_folder_is_left_alone(pk, tmp_path, monkeypatch, stage):
    assert pk("new", "rocket", "--no-git")[0] == 0
    project, elsewhere = tmp_path / "rocket", tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "mine.txt").write_text("mine")
    before = files(project)
    names = {"absolute": str(elsewhere), "no drive": os.path.splitdrive(str(elsewhere))[1]}
    monkeypatch.setenv("PK_STAGE_DIR", names.get(stage, stage))
    code, out = full_clean(project)
    assert code == 0 and files(project) == before and files(elsewhere) == ["mine.txt"], out
    result = subprocess.run([sys.executable, str(project / "scripts" / "pk.py"), "stage", "-n"], cwd=str(project),
                            capture_output=True, text=True)
    assert result.returncode == 1 and "error[PK202]" in result.stdout + result.stderr, result.stdout + result.stderr


def test_a_stage_folder_of_its_own(pk, tmp_path, monkeypatch):
    assert pk("new", "rocket", "--no-git")[0] == 0
    project = tmp_path / "rocket"
    (project / "out" / "stage" / "lib").mkdir(parents=True)
    monkeypatch.setenv("PK_STAGE_DIR", "out/stage")
    code, out = full_clean(project)
    assert code == 0 and not (project / "out" / "stage").exists(), out


# A folder can be called build-something and be no build tree
def test_full_clean_knows_a_build_tree(pk, tmp_path):
    assert pk("new", "rocket", "--no-git")[0] == 0
    project = tmp_path / "rocket"
    for name in ("build-tools/make.py", "build-asan/CMakeCache.txt", "cmake-build-debug/CMakeCache.txt"):
        (project / name).parent.mkdir()
        (project / name).write_text("")
    code, out = full_clean(project)
    assert code == 0 and (project / "build-tools" / "make.py").is_file(), out
    assert not (project / "build-asan").exists() and not (project / "cmake-build-debug").exists(), out


# A preset that builds in the project's own folder: its build tree is the project
@requires_cmake
@pytest.mark.parametrize("binary", ["${sourceDir}", "${sourceDir}/src", "${sourceDir}/.."])
def test_clean_never_deletes_the_project(pk, tmp_path, binary):
    assert pk("new", "rocket", "--no-git", "--deps=system")[0] == 0
    project = tmp_path / "rocket"
    presets = project / "CMakePresets.json"
    text = presets.read_text(encoding="utf-8")
    assert '"binaryDir": "${sourceDir}/build/${presetName}"' in text
    presets.write_text(text.replace("${sourceDir}/build/${presetName}", binary), encoding="utf-8")
    before = files(project)
    result = subprocess.run([sys.executable, str(project / "scripts" / "pk.py"), "clean"], cwd=str(project),
                            capture_output=True, text=True)
    assert "error[PK202]" in result.stdout + result.stderr, result.stdout + result.stderr
    assert set(before) <= set(files(project))


# PK_SCRATCH_DIR is a folder the library's sources are in, PK_CONSUMER_DIR any: only what verify made goes
def test_verify_only_deletes_its_own(tmp_path):
    made = tmp_path / "made"
    assert verify_base.Verify.made_here(str(made))
    made.mkdir()
    (made / "pk_probe.cpp").write_text("")
    assert verify_base.Verify.made_here(str(made))
    (made / "core.cpp").write_text("")
    assert not verify_base.Verify.made_here(str(made))
    consumer = tmp_path / "consumer"
    (consumer / "b").mkdir(parents=True)
    (consumer / "main.cpp").write_text("")
    (consumer / "CMakeLists.txt").write_text("cmake_minimum_required(VERSION 3.25)\nproject(consumer LANGUAGES CXX)\n")
    assert verify_base.Verify.made_here(str(consumer))
    (consumer / "CMakeLists.txt").write_text("project(mine)\n")
    assert not verify_base.Verify.made_here(str(consumer))


def test_kit_remove_takes_names_only(pk, tmp_path):
    kit = tmp_path / "pk-home" / "kits" / "saved" / "mine" / "cmake"
    kit.mkdir(parents=True)
    for name in ("..", ".", "../..", "mine/.."):
        code, out = pk("kit", "remove", name, "--yes")
        assert code == 1 and "error[PK208]" in out and kit.is_dir(), out
    code, out = pk("kit", "remove", "mine", "--yes")
    assert code == 0 and not kit.exists(), out


def test_is_relative():
    assert common.is_relative("a/b") and common.is_relative("../a") and not common.is_relative("/usr")
    if os.name == "nt":
        assert not any(map(common.is_relative, ("\\\\server\\share", "\\a", "C:/a", "C:a", "/usr/include/a.h")))
    assert common.below("a/b", "A") and common.below("a", "a/") and common.below("a", ".")
    assert not common.below("ab", "a") and not common.below("..", ".")
