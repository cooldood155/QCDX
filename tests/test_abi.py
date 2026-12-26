"""pk abi: whether programs built with an older version run with this one's shared libraries."""

import os
import shutil
import subprocess
import sys

import pytest

from conftest import ROOT, requires_cmake, requires_git

sys.path.insert(0, str(ROOT / "cmake" / "projectkit" / "scripts"))

from pklib import abi, systems  # noqa: E402

requires_ninja = pytest.mark.skipif(shutil.which("ninja") is None, reason="ninja not installed")
linux = pytest.mark.skipif(sys.platform != "linux", reason="Linux's libraries and tools")


@pytest.mark.parametrize("old, new, expected", [
    ("1.2.0", "1.3.0", False), ("1.2.0", "2.0.0", True), ("0.2.0", "0.2.1", False), ("0.2.0", "0.3.0", True),
    ("0.9", "1.0", True), ("1.2.0", "1.2.0", False), ("", "1.0.0", False), ("1.0.0", "", False)])
def test_the_version_says_so(old, new, expected):
    assert abi.says_so(old, new) is expected


def test_versions():
    assert abi.numbers("v1.4") == (1, 4, 0) and abi.numbers("") == ()
    assert abi.following("1.4.2") == ("major", "2.0.0") and abi.following("0.4.2") == ("minor", "0.5.0")
    assert abi.version_in("cmake_minimum_required(VERSION 3.25)\nproject(x\n  VERSION 1.2.3 LANGUAGES C)") == "1.2.3"


# The newest version before this one, or itself when there is no other; not one of another branch
def test_the_older_version(monkeypatch):
    tags = {"--list": ["v1.2.0", "v1.10.0", "v1.9.0", "nightly", "v2.0.0", "v1.3.0-rc1"],
            "--merged": ["v1.2.0", "v1.9.0", "v1.10.0"]}
    monkeypatch.setattr(abi, "lines", lambda argv: tags[argv[2]])
    assert abi.default_ref("1.11.0") == "v1.10.0" and abi.default_ref("1.10.0") == "v1.9.0"
    tags["--merged"] = []  # a clone without the history
    assert abi.default_ref("1.11.0") == "v2.0.0"
    tags["--list"] = ["v1.2.0"]
    assert abi.default_ref("1.2.0") == "v1.2.0"
    tags["--list"] = ["nightly"]
    assert abi.default_ref("1.2.0") == ""


def test_the_flags_both_get():
    argv = ["v1.0.0", "--report", "a.txt", "--toolchain=gcc", "-O", "LTO=ON", "--report=b.txt", "-n", "-j2"]
    assert abi.flags_for_both(argv, ["v1.0.0"]) == ["--toolchain=gcc", "-O", "LTO=ON", "-j2"]


def test_the_libraries_of_an_install(tmp_path):
    for name in ("librocket.so.1.4.0", "libmy-lib.2.1.0.dylib", "rocket.dll", "libgui-1.dll", "librocket.a", "x.txt"):
        (tmp_path / name).write_text("")
    if os.name != "nt":
        os.symlink("librocket.so.1.4.0", tmp_path / "librocket.so")
    assert sorted(abi.libraries(str(tmp_path))) == ["libgui.dll", "libmy-lib.dylib", "librocket.so", "rocket.dll"]


REPORT = """ELF SONAME changed
Leaf changes summary: 3 artifacts changed
Changed leaf types summary: 1 leaf type changed
Removed/Changed/Added functions summary: 1 Removed, 0 Changed, 1 Added function

SONAME changed from 'libx.so.1' to 'libx.so.2'

1 Removed function:

  [D] 'function int x::half(int)'    {_ZN1x4halfEi}

1 Added function:

  [A] 'method virtual void x::Camera::turn(int)'    {_ZN1x6Camera4turnEi}
    note that this adds a new entry to the vtable of class x::Camera

'struct x::Point at x.hpp:7:1' changed:
  type size changed from 64 to 96 (in bits)
"""


def test_what_abidiff_says():
    assert abi.short(REPORT) == [
        "SONAME changed from 'libx.so.1' to 'libx.so.2'", "", "- int x::half(int)", "",
        "+ virtual void x::Camera::turn(int)", "", "'struct x::Point at x.hpp:7:1' changed:",
        "  type size changed from 64 to 96 (in bits)"]


# The names of each system's tools, without the C++ library's own
@pytest.mark.parametrize("file, tool, text, expected", [
    ("a.so", "nm", "0000000000001450 T _ZN1x4halfEi\n0000000000001460 T old@@V1\n"
     "0000000000001290 W _ZNSt6vectorIiE1xEv\n", ["_ZN1x4halfEi", "old"]),
    ("a.dylib", "llvm-nm", "0000000000003f60 T __ZN1x4halfEi\n0000000000003f70 T _plain\n"
     "0000000000003f80 T __ZNSt3__16vectorEv\n", ["_ZN1x4halfEi", "plain"]),
    ("a.dll", "llvm-readobj", "Export {\n  Ordinal: 1\n  Name: ?half@x@@YAHH@Z\n  RVA: 0x1000\n}\n",
     ["?half@x@@YAHH@Z"]),
    ("a.dll", "dumpbin", "    ordinal hint RVA      name\n\n"
     "          1    0 00001000 ?half@x@@YAHH@Z = ?half@x@@YAHH@Z\n"
     "          2    1 00001010 plain\n\n  Summary\n", ["?half@x@@YAHH@Z", "plain"]),
    ("a.dll", "objdump", "[Ordinal/Name Pointer] Table -- Ordinal Base 1\n\t[   0] +base[   1]  0000 _ZN1x4halfEi\n"
     "\t[   1] +base[   2]  0001 plain\n\t[   2] third\n", ["_ZN1x4halfEi", "plain", "third"])])
def test_exported_names(monkeypatch, file, tool, text, expected):
    monkeypatch.setattr(abi.tools, "find", lambda name: name if name == tool else None)
    monkeypatch.setattr(abi, "capture", lambda argv: (0, text))
    assert abi.exports(file) == expected
    monkeypatch.setattr(abi.tools, "find", lambda name: None)
    assert abi.exports(file) is None


def test_where_abidiff_comes_from(monkeypatch):
    monkeypatch.setattr(systems, "host_platform", lambda: "linux")
    for family, package in (("debian", "abigail-tools"), ("fedora", "libabigail"), ("suse", "libabigail-tools"),
                            ("gentoo", "dev-util/libabigail"), ("arch", "libabigail")):
        monkeypatch.setattr(systems, "linux_distro", lambda family=family: family)
        assert systems.hint("abidiff").split("    (")[0].endswith(f" {package}")


@pytest.fixture
def rocket(pk, tmp_path, monkeypatch):
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    for name in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{name}_NAME", "Test")
        monkeypatch.setenv(f"GIT_{name}_EMAIL", "test@example.com")

    def make(*flags):
        assert pk("new", "rocket", "--no-git", "--deps=none", "--tests=none", *flags)[0] == 0
        return tmp_path / "rocket"
    return make


def git(project, *args):
    subprocess.run(["git", "-c", "commit.gpgsign=false", "-c", "tag.gpgsign=false", *args], cwd=str(project),
                   check=True, capture_output=True)


@requires_git
def test_nothing_to_compare_with(pk, rocket):
    project = rocket()
    code, out = pk("abi", cwd=project)
    assert code == 1 and "error[PK707]: this project isn't in git" in out, out
    git(project, "init", "-q")
    git(project, "add", "-A")
    git(project, "commit", "-q", "-m", "one")
    code, out = pk("abi", cwd=project)
    assert code == 1 and "error[PK707]" in out and "no tag vX.Y.Z" in out and "pk abi COMMIT" in out, out
    git(project, "tag", "v0.0.0")
    code, out = pk("abi", cwd=project)
    assert code == 0 and "this is v0.0.0 itself" in out, out
    code, out = pk("abi", "v0.0.1", cwd=project)
    assert code == 1 and "git knows no 'v0.0.1'" in out and "pk abi v0.0.0" in out, out
    assert pk("abi", "one", "two", cwd=project)[0] == 2 and pk("abi", "--report=", cwd=project)[0] == 2
    assert pk("__words", ":abi", ":", cwd=project)[1].split() == ["v0.0.0"]
    (project / "new.txt").write_text("")
    code, out = pk("abi", "-n", cwd=project)
    assert code == 0 and "worktree add" in out and "--lib=shared" in out, out
    assert not (project / "build" / "abi").exists()


EXPORTED = """
#ifdef __cplusplus
extern "C" {
#endif
struct rocket_size { int w; int h; };
ROCKET_EXPORT int rocket_area(const struct rocket_size *size);
ROCKET_EXPORT int rocket_half(int number);
#ifdef __cplusplus
}
#endif
"""
CODE = """
int rocket_area(const struct rocket_size *size) { return size->w * size->h; }
int rocket_half(int number) { return number / 2; }
"""


# Both versions built, with a tag, a report, and the worktree gone afterwards
@pytest.mark.slow
@linux
@requires_git
@requires_cmake
@requires_ninja
@pytest.mark.parametrize("flags", [("--lang=c",), ("--layout=single",)])
def test_abi(pk, rocket, monkeypatch, flags):
    project = rocket(*flags)
    header = next(path for path in (project / "include").rglob("core.h*"))
    source = next(path for path in (project / "src").rglob("core.c*"))
    header.write_text(header.read_text() + EXPORTED)
    source.write_text(source.read_text() + CODE)
    git(project, "init", "-q")
    git(project, "add", "-A")
    git(project, "commit", "-q", "-m", "one")
    git(project, "tag", "v0.0.0")
    header.write_text(header.read_text().replace(
        "int number);\n", "int number);\nROCKET_EXPORT int rocket_new(void);\n"))
    source.write_text(source.read_text() + "int rocket_new(void) { return 1; }\n")
    code, out = pk("abi", cwd=project)
    assert code == 0 and "librocket.so  only additions" in out and "rocket_new" in out, out
    assert "what isn't committed is compared too" in out
    trees = subprocess.run(["git", "worktree", "list"], cwd=str(project), capture_output=True, text=True).stdout
    assert len(trees.splitlines()) == 1 and not (project / "build" / "abi" / "v0.0.0").exists(), trees
    # a function that is gone: seen without abidiff too, which says that it sees less
    monkeypatch.setenv("PK_ABIDIFF", "/nowhere")
    header.write_text(header.read_text().replace("ROCKET_EXPORT int rocket_half", "int rocket_half"))
    code, out = pk("abi", "--report=abi.txt", cwd=project)
    assert code == 1 and "error[PK706]" in out and "  - rocket_half" in out and "built before" in out, out
    assert "only the names a library exports were compared" in out and "the version is still 0.0.0" in out
    assert "- rocket_half" in (project / "abi.txt").read_text() and "+ rocket_new" in (project / "abi.txt").read_text()
    # a type that changed takes abidiff
    monkeypatch.delenv("PK_ABIDIFF")
    header.write_text(header.read_text().replace("\nint rocket_half", "\nROCKET_EXPORT int rocket_half").replace(
        "int w; int h;", "int w; int d; int h;"))
    if shutil.which("abidiff"):
        code, out = pk("abi", cwd=project)
        assert code == 1 and "rocket_size" in out and "type size changed from 64 to 96" in out, out
        assert pk("bump", "minor", cwd=project)[0] == 0
        code, out = pk("abi", cwd=project)
        assert code == 0 and "0.0.0 -> 0.1.0 says so" in out, out


# No library a program loads; and an older version from before the project had pk
@pytest.mark.slow
@requires_git
@requires_cmake
@requires_ninja
def test_no_shared_library(pk, rocket):
    project = rocket("--kind=header-only")
    git(project, "init", "-q")
    git(project, "add", "-A")
    git(project, "rm", "-q", "--cached", "scripts/pk.py")
    git(project, "commit", "-q", "-m", "one")
    git(project, "add", "-A")
    git(project, "commit", "-q", "-m", "two")
    code, out = pk("abi", "HEAD~1", cwd=project)
    assert code == 0 and "which has no pk" in out and "installs no shared library" in out, out
