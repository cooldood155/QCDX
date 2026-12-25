"""deps.json, conan.lock and conanfile.py in another folder than the project's (.pk/tree.conf: deps, lock, recipe), and
what has to follow them: the recipe itself (pklib/recipe.py), Conan's command lines, CMake, the files that name them."""

import filecmp
import os
import shutil
import subprocess
import sys

import pytest

from conftest import ROOT, program, requires_cmake

sys.path.insert(0, str(ROOT / "cmake" / "projectkit" / "scripts"))

from pklib import recipe  # noqa: E402
from pklib import tree as T  # noqa: E402
from pklib import treecmd  # noqa: E402

TEMPLATE = (ROOT / "template" / "conanfile.py").read_text(encoding="utf-8")


def test_paths():
    tree = T.parse_conf("deps = conan\nlock = conan/conan.lock\nrecipe = .pk/conan\n")
    assert [tree.rel(key) for key in T.FILES] == ["conan/deps.json", "conan/conan.lock", ".pk/conan/conanfile.py"]
    assert T.parse_conf("deps = .") == T.Tree() == T.parse_conf(T.Tree().to_conf())
    assert T.parse(tree.draw("demo"), "d") == tree
    # a drawing from before these could move has no names on their lines
    old = T.Tree().draw("demo")
    for key in T.FILES:
        old = old.replace(f"<{key}>", "")
    assert T.parse(old, "d") == T.Tree()
    for conf, message in (("deps = build", "keeps for itself"), ("lock = my conan", "not a relative path"),
                          ("deps = cmake/projectkit/x", "inside the kit")):
        with pytest.raises(T.TreeError) as error:
            T.parse_conf(conf)
        assert message in str(error.value)


# The recipe somewhere else and back is the same text, and Python in between
@pytest.mark.parametrize("place, deps", [("conan/conanfile.py", "deps.json"), ("a/b/conanfile.py", "a/deps.json")])
def test_the_recipe_and_back(place, deps):
    text = TEMPLATE.replace('"deps.json"', f'"{deps}"').replace('    "tests/*")', '    "tests/*",\n    "!build/*")')
    moved = recipe.from_root(text, place, deps)
    compile(moved, "conanfile.py", "exec")
    up = recipe.up(place)
    assert f'self.folders.root = "{up}"' in moved
    assert f'path.join(self.recipe_folder, "{up}", "CMakeLists.txt")' in moved
    assert 'excludes=("build/*")' in moved and "exports_sources" not in moved
    assert recipe.to_root(moved, place, deps) == text
    assert recipe.from_root(text, "conanfile.py", deps) == text


# A recipe that was rewritten can't be moved, and says which line is missing
def test_a_recipe_of_your_own(pk, tmp_path):
    assert pk("new", "rocket", "--no-git", "--deps=none")[0] == 0
    project = tmp_path / "rocket"
    file = project / "conanfile.py"
    file.write_text(file.read_text().replace("cmake_layout(self)", "cmake_layout(self, src_folder='.')"))
    code, out = pk("tree", "move", "recipe", "conan", "--yes", cwd=project)
    assert code == 1 and "conanfile.py has no line 'def layout(self):' any more" in " ".join(out.split()), out
    assert file.is_file() and not (project / "conan").exists()
    # the other two are fine
    code, out = pk("tree", "apply", "--place=deps=conan,lock=conan", "--yes", cwd=project)
    assert code == 0, out
    assert '"conan/deps.json"' in file.read_text()


# Every reference follows, and all of it comes back as it was
def test_moving_the_three(pk, tmp_path):
    assert pk("new", "rocket", "--no-git", "--deps=none")[0] == 0
    project = tmp_path / "rocket"
    shutil.copytree(project, tmp_path / "before")
    code, out = pk("tree", "apply", "--place=deps=conan,lock=conan,recipe=conan,kit=.pk/projectkit", "--yes",
                   cwd=project)
    assert code == 0 and "still name" not in out, out
    assert sorted(path.name for path in (project / "conan").iterdir()) == ["conan.lock", "conanfile.py", "deps.json"]
    assert "`conan/deps.json`, `conan/conan.lock`" in (project / "README.md").read_text()
    # paths in there are regular expressions, but not in its comments
    hooks = (project / ".pre-commit-config.yaml").read_text()
    assert r"^(\.pk/projectkit/" in hooks and "# CMakePresets.json, conan/deps.json, conan/conan.lock" in hooks
    assert pk("dep", "ls", cwd=project)[0] == 0
    code, out = pk("dep", "add", "fmt/11.0.2", "--cmake-package=fmt", "--target=fmt::fmt", cwd=project)
    assert code == 0 and '"fmt"' in (project / "conan/deps.json").read_text(), out
    (project / "conan/deps.json").write_bytes((tmp_path / "before/deps.json").read_bytes())
    code, out = pk("rename", "comet", "--yes", "--description=A comet", cwd=project)
    assert code == 0 and 'description = "A comet"' in (project / "conan/conanfile.py").read_text(), out
    assert pk("rename", "rocket", "--yes", "--description=rocket", cwd=project)[0] == 0
    code, out = pk("tree", "apply", "classic", "--yes", cwd=project)
    assert code == 0, out
    before = tmp_path / "before"
    for path in before.rglob("*"):
        if path.is_file() and "__pycache__" not in path.parts and "build" not in path.relative_to(before).parts:
            assert filecmp.cmp(path, project / path.relative_to(before), shallow=False), path


# Conan gets the recipe's folder, and the lockfile that isn't next to it
def test_conans_command_lines(pk, tmp_path, monkeypatch):
    assert pk("new", "rocket", "--no-git", "--place=recipe=conan,lock=.pk")[0] == 0
    project = tmp_path / "rocket"
    code = """
import os, sys
with open(os.environ["CONAN_LOG"], "a") as log:
    log.write(" ".join(sys.argv[1:]).replace(os.sep, "/") + "\\n")
if sys.argv[1] == "inspect":
    print('{"name": "rocket", "version": "0.0.0"}')
"""
    monkeypatch.setenv("PK_CONAN", str(program(tmp_path / "tools", "conan", code)))
    monkeypatch.setenv("CONAN_LOG", str(tmp_path / "conan.log"))
    monkeypatch.setenv("CONAN_DEFAULT_PROFILE", "x")
    here = str(project.resolve()).replace(os.sep, "/")
    for command in ("create", "install", "export"):
        assert pk("package", command, cwd=project)[0] == 0
    said = (tmp_path / "conan.log").read_text().splitlines()
    commands = {line.split()[0]: line for line in said if line.split()[0] in ("create", "install", "export")}
    assert all(f"{command} {here}/conan " in line + " " for command, line in commands.items()), said
    assert all((f"--lockfile={here}/.pk/conan.lock" in line) == (command != "export")
               for command, line in commands.items()), said
    pk("dep", "lock", cwd=project)
    lock = next(line for line in (tmp_path / "conan.log").read_text().splitlines() if line.startswith("lock create"))
    assert lock.startswith("lock create conan ") and "--lockfile-out=.pk/conan.lock" in lock


# CMake finds deps.json there, for the package manager and the packages
@requires_cmake
def test_cmake_finds_deps(tmp_path):
    kit = (ROOT / "cmake/projectkit").as_posix()
    (tmp_path / ".pk").mkdir()
    (tmp_path / "conan").mkdir()
    (tmp_path / ".pk/tree.conf").write_text("deps = conan\n")
    (tmp_path / "conan/deps.json").write_text('{"schema": 1, "manager": "vcpkg", "packages": {}}')
    (tmp_path / "CMakeLists.txt").write_text(
        f'cmake_minimum_required(VERSION 3.25)\ninclude("{kit}/ConanBuildDir.cmake")\npk_deps_manager(manager)\n'
        'message(STATUS "from ${manager}")\nproject(x NONE)\n')
    said = subprocess.run(["cmake", "-S", str(tmp_path), "-B", str(tmp_path / "build")], capture_output=True, text=True)
    assert "from vcpkg" in said.stdout, said.stdout + said.stderr


def test_regular_expressions_of_paths():
    moves = {"cmake/projectkit": ".pk/projectkit", "scripts": ".pk/scripts"}
    text = r"^(cmake/projectkit/|scripts/(a|b)\.py$)"
    there = treecmd.rewrite_references(text, moves, escape=True)
    assert there == r"^(\.pk/projectkit/|\.pk/scripts/(a|b)\.py$)"
    assert treecmd.rewrite_references(there, {new: old for old, new in moves.items()}, escape=True) == text
