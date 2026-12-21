"""Version control is a choice: a 'pk new --vcs=none' project renames, syncs
(a 3-way merge against .pk/sync-base.zip), applies a tree, formats and
releases without git."""

import importlib.util
import os
import shutil
import tarfile
import zipfile

import pytest

from conftest import ROOT
from test_tree_apply import project_pk

spec = importlib.util.spec_from_file_location("plainsync", ROOT / "cmake/projectkit/scripts/pklib/plainsync.py")
plainsync = importlib.util.module_from_spec(spec)
spec.loader.exec_module(plainsync)


def new_qcdx(folder, version="9.9.9"):
    """A copy of this QCDX's kit at another version, laid out like QCDX."""
    for path in plainsync.DEFAULT_PATHS:
        source, target = ROOT / path, folder / path
        if source.is_dir():
            shutil.copytree(source, target, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
    write(folder / "cmake/projectkit/VERSION", f"{version}\n")
    return folder


def write(path, text, newline="\n"):
    """Path.write_text with newline= (Python 3.10+), on 3.9 too."""
    with open(path, "w", encoding="utf-8", newline=newline) as file:
        file.write(text)


def edit_line(path, number, text, newline="\n"):
    lines = path.read_text().split("\n")
    lines[number] = text
    write(path, "\n".join(lines), newline)


# --vcs=none: no repository, and the kit as it came in .pk/sync-base.zip
def test_new_vcs_none(pk, tmp_path):
    code, out = pk("new", "probe", "--vcs=none")
    assert code == 0, out
    project = tmp_path / "probe"
    assert not (project / ".git").exists()
    assert "no version control" in out
    with zipfile.ZipFile(project / ".pk/sync-base.zip") as archive:
        names = archive.namelist()
        assert archive.read("cmake/projectkit/VERSION") == (ROOT / "cmake/projectkit/VERSION").read_bytes()
    assert "scripts/pk.py" in names and not any("__pycache__" in name for name in names)

    code, out = pk("new", "other", "--vcs=svn")
    assert code != 0 and "--vcs is git or none" in out, out


# pk.py's default PK_SYNC_PATHS is plainsync's, and every one is in QCDX
def test_default_paths_match():
    text = (ROOT / "cmake/projectkit/scripts/pklib/pk.py").read_text()
    assert '"PK_SYNC_PATHS", " ".join(plainsync.DEFAULT_PATHS)' in text
    assert all((ROOT / path).exists() for path in plainsync.DEFAULT_PATHS)


# the merge: one side's change is taken, both sides' same change once, a clash marked
def test_merge3():
    base = b"a\nb\nc\nd\ne\n"
    assert plainsync.merge3(base, base, b"a\nB\nc\nd\ne\n", "here", "QCDX")[0] == b"a\nB\nc\nd\ne\n"
    assert plainsync.merge3(base, b"a\nb\nc\nd\nE\n", base, "here", "QCDX")[0] == b"a\nb\nc\nd\nE\n"
    merged, count = plainsync.merge3(base, b"A\nb\nc\nd\ne\n", b"a\nb\nc\nd\nE\n", "here", "QCDX")
    assert (merged, count) == (b"A\nb\nc\nd\nE\n", 0)
    merged, count = plainsync.merge3(base, b"a\nX\nc\nd\ne\n", b"a\nY\nc\nd\ne\n", "here", "QCDX")
    assert count == 1
    assert merged == b"a\n<<<<<<< here\nX\n=======\nY\n>>>>>>> QCDX\nc\nd\ne\n"
    assert plainsync.merge3(base, b"a\nZ\nc\nd\ne\n", b"a\nZ\nc\nd\ne\n", "here", "QCDX") == (b"a\nZ\nc\nd\ne\n", 0)
    merged, count = plainsync.merge3(b"a\nb", b"a\nx", b"a\ny", "here", "QCDX")
    assert count == 1 and merged == b"a\n<<<<<<< here\nx\n=======\ny\n>>>>>>> QCDX\n"


# pk sync without git: QCDX's changes come in, the project's stay, a clash is marked
def test_sync_without_git(pk, tmp_path):
    assert pk("new", "probe", "--vcs=none")[0] == 0
    project = tmp_path / "probe"
    upstream = new_qcdx(tmp_path / "qcdx")
    kit, theirs = project / "cmake/projectkit", upstream / "cmake/projectkit"
    edit_line(theirs / "Layout.cmake", 0, "# QCDX's first line")
    write(theirs / "NewModule.cmake", "# new in QCDX\n")
    (theirs / "docs/ANALYSER_LAUNCHER.md").unlink()
    edit_line(theirs / "Dependencies.cmake", 2, "# QCDX's third line")
    # the project's edits saved with Windows line ends, as an editor there may
    layout = (kit / "Layout.cmake").read_text()
    write(kit / "Layout.cmake", layout + "# the project's last line\n", "\r\n")
    edit_line(kit / "Dependencies.cmake", 2, "# the project's third line", newline="\r\n")
    before = (kit / "Dependencies.cmake").read_text()

    code, out = project_pk(project, "sync", "-n", f"--from={upstream}")
    assert code == 0, out
    for line in ("C cmake/projectkit/Dependencies.cmake  (1 conflict)", "M cmake/projectkit/Layout.cmake",
                 "A cmake/projectkit/NewModule.cmake", "D cmake/projectkit/docs/ANALYSER_LAUNCHER.md",
                 "dry run: nothing changed"):
        assert line in out, line
    assert (kit / "Dependencies.cmake").read_text() == before and not (kit / "NewModule.cmake").exists()

    code, out = project_pk(project, "sync", f"--from={upstream}")
    assert code == 1 and "conflicts" in out, out
    text = (kit / "Layout.cmake").read_text()
    assert text.startswith("# QCDX's first line\n") and text.endswith("# the project's last line\n")
    raw = (kit / "Layout.cmake").read_bytes()
    assert raw.count(b"\r\n") == raw.count(b"\n")  # the project's line ends kept
    clash = (kit / "Dependencies.cmake").read_text()
    assert "<<<<<<< here\n# the project's third line\n=======\n# QCDX's third line\n>>>>>>> QCDX 9.9.9" in clash
    assert (kit / "NewModule.cmake").read_text() == "# new in QCDX\n"
    assert not (kit / "docs/ANALYSER_LAUNCHER.md").exists()
    assert (kit / "VERSION").read_text() == "9.9.9\n"
    assert "commit=v9.9.9" in (project / "scripts/helpers/pk/upstream.conf").read_text()
    with zipfile.ZipFile(project / ".pk/sync-base.zip") as archive:
        assert archive.read("cmake/projectkit/VERSION") == b"9.9.9\n"

    code, out = project_pk(project, "sync", f"--from={upstream}")
    assert code == 0 and "up to date" in out, out


# a release archive works as the source too, with its top folder; one that escapes is refused
def test_sync_from_archive(pk, tmp_path):
    assert pk("new", "probe", "--vcs=none", "--tree=minimal")[0] == 0
    project = tmp_path / "probe"
    upstream = new_qcdx(tmp_path / "unpacked" / "qcdx-9.9.9")
    edit_line(upstream / "cmake/projectkit/Layout.cmake", 0, "# QCDX's first line")
    archive = tmp_path / "qcdx-9.9.9.tar.gz"
    with tarfile.open(archive, "w:gz") as tar:
        tar.add(upstream, arcname="qcdx-9.9.9")
    code, out = project_pk(project, "sync", f"--from={archive}", scripts=".pk/scripts")
    assert code == 0 and "M .pk/projectkit/Layout.cmake" in out, out
    assert (project / ".pk/projectkit/Layout.cmake").read_text().startswith("# QCDX's first line\n")
    assert project_pk(project, "tree", "check", scripts=".pk/scripts")[0] == 0

    evil = tmp_path / "evil.zip"
    with zipfile.ZipFile(evil, "w") as bad:
        bad.writestr("../outside.txt", "no")
    code, out = project_pk(project, "sync", f"--from={evil}", scripts=".pk/scripts")
    assert code != 0 and "would land outside" in out, out
    assert not (tmp_path / "outside.txt").exists()


# no base: the same QCDX as the kit records one; another needs --base
def test_sync_without_a_base(pk, tmp_path, monkeypatch):
    assert pk("new", "probe", "--no-git")[0] == 0
    project = tmp_path / "probe"
    (project / ".pk/sync-base.zip").unlink()
    upstream = new_qcdx(tmp_path / "qcdx")
    code, out = project_pk(project, "sync", f"--from={upstream}")
    assert code == 2 and "PK802" in out and "--base=qcdx-" in out, out

    monkeypatch.setenv("PK_QCDX_KIT", str(ROOT))
    code, out = project_pk(project, "sync")
    assert code == 0 and "recorded QCDX" in out and "up to date" in out, out
    assert (project / ".pk/sync-base.zip").is_file()

    (project / ".pk/sync-base.zip").unlink()
    code, out = project_pk(project, "sync", f"--from={upstream}", f"--base={ROOT}")
    assert code == 0 and "M cmake/projectkit/VERSION" in out, out


# rename, tree apply, release and format work with no git
@pytest.mark.skipif(shutil.which("clang-format") is None, reason="clang-format not installed")
def test_other_commands_without_git(pk, tmp_path):
    assert pk("new", "rocket", "--vcs=none")[0] == 0
    project = tmp_path / "rocket"
    code, out = project_pk(project, "format", "--check")
    assert "no C or C++ files" not in out and "files" in out, out
    code, out = project_pk(project, "rename", "comet", "--yes")
    assert code == 0, out
    assert (project / "src" / "comet").is_dir()
    code, out = project_pk(project, "tree", "apply", "minimal", "--yes")
    assert code == 0 and "committed" not in out, out
    code, out = project_pk(project, "release", "plan", scripts=".pk/scripts")
    assert code == 0 and "comet" in out, out
    assert not (project / ".git").exists() and os.path.isfile(project / ".pk/sync-base.zip")
