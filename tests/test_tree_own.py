"""Parts of the project's own in a tree: 'docs = documentation' in tree.conf
(or a '<docs>' folder line in a drawing) is a part pk moves with the tree and
CMake's pk_tree_dir() returns."""

import shutil
import subprocess
import sys

import pytest

from conftest import ROOT, requires_git
from test_tree_apply import project_pk

sys.path.insert(0, str(ROOT / "cmake" / "projectkit" / "scripts"))

from pklib import tree as T  # noqa: E402


# a part of your own round-trips through tree.conf and the drawing
def test_own_part_in_conf_and_drawing():
    tree = T.parse_conf("notes = docs/notes\nsamples = examples\n")
    assert tree.own() == ["notes", "samples"] and tree.rel("notes") == "docs/notes"
    conf = tree.to_conf()
    assert "# parts of this project's own" in conf and "notes" in conf.split("own")[-1]
    assert T.parse_conf(conf) == tree
    drawing = tree.draw("probe")
    assert "<notes> yours" in drawing and "<samples> yours" in drawing
    assert T.parse_drawing(drawing) == tree
    assert T.Tree().own() == [] and T.parse_conf(T.Tree().to_conf()) == T.Tree()


# a name close to one of pk's parts is a typo, not a part of your own
@pytest.mark.parametrize("conf, message", [
    ("header = include", "did you mean 'headers'"),
    ("profile = profiles", "did you mean 'profiles'"),
    ("9lives = x", "expected 'part = path'"),
    ("notes = cmake/projectkit/notes", "is inside the kit"),
    ("notes = include", "both are 'include'"),
    ("notes = build/notes", "inside a folder pk keeps"),
    ("notes = CMakePresets.json", "a file that stays at the root"),
    ("notes = conanfile.py", "both are 'conanfile.py'"),
    ("omit = notes\nnotes = x", "'notes' is not a part"),
])
def test_bad_own_parts(conf, message):
    with pytest.raises(T.TreeError) as error:
        T.parse_conf(conf)
    assert message in str(error.value), str(error.value)


# in a drawing, a part of your own is a folder line
def test_own_part_in_a_drawing_is_a_folder():
    drawing = T.Tree().draw("probe").replace("`-- README.md", "`-- NOTES.md   <notes>")
    with pytest.raises(T.TreeError) as error:
        T.parse_drawing(drawing)
    assert "<notes> of your own must be a folder" in str(error.value)


# pk tree apply records a part of your own, then moves it with the tree, in a commit
@requires_git
def test_apply_moves_your_own_part(pk, tmp_path):
    assert pk("new", "probe")[0] == 0
    project = tmp_path / "probe"
    (project / "notes").mkdir()
    (project / "notes" / "plan.md").write_text("the plan\n")
    git = {"cwd": project, "capture_output": True, "text": True}
    subprocess.run(["git", "add", "-A"], **git)
    subprocess.run(["git", "commit", "-qm", "notes"], **git)

    conf = tmp_path / "own.conf"
    conf.write_text("notes = notes\n")
    code, out = project_pk(project, "tree", "apply", str(conf), "--yes", env_dir=tmp_path)
    assert code == 0 and "committed" in out, out
    assert "notes" in (project / ".pk/tree.conf").read_text().split("own")[-1]

    conf.write_text("notes = docs/journal\n")
    code, out = project_pk(project, "tree", "apply", str(conf), "--yes", env_dir=tmp_path)
    assert code == 0 and "committed" in out, out
    assert (project / "docs/journal/plan.md").read_text() == "the plan\n"
    assert not (project / "notes").exists()
    assert subprocess.run(["git", "status", "--porcelain"], **git).stdout == ""
    code, out = project_pk(project, "tree", "check", env_dir=tmp_path)
    assert code == 0, out


# CMake's pk_tree_dir() returns a part of your own like one of pk's
@pytest.mark.skipif(shutil.which("cmake") is None, reason="cmake not installed")
def test_pk_tree_dir_returns_your_own_part(tmp_path):
    (tmp_path / ".pk").mkdir()
    (tmp_path / ".pk/tree.conf").write_text("notes = my/notes\n")
    layout = (ROOT / "cmake/projectkit/Layout.cmake").as_posix()
    (tmp_path / "CMakeLists.txt").write_text(
        "cmake_minimum_required(VERSION 3.25)\nproject(probe NONE)\n"
        f'include("{layout}")\npk_tree_dir(notes notes)\npk_tree_dir(headers headers)\n'
        'message(STATUS "notes=${notes} headers=${headers}")\n')
    # not CMake's own choice, which is nmake on a Windows without Visual Studio
    generator = ["-G", "Ninja"] if shutil.which("ninja") else []
    result = subprocess.run(["cmake", "-S", str(tmp_path), "-B", str(tmp_path / "build"), *generator],
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
    root = tmp_path.as_posix()
    assert f"notes={root}/my/notes headers={root}/include" in result.stdout.replace("\\", "/")
