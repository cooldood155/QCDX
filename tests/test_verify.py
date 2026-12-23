"""pk verify: what verify.conf changes, and the checks 'pk stage' makes with it."""

import os
import re
import subprocess
import sys

import pytest

from conftest import ROOT, program, requires_cmake, requires_git

sys.path.insert(0, str(ROOT / "cmake" / "projectkit" / "scripts"))

from pklib import common, targets, tools, verify_base  # noqa: E402


@pytest.fixture
def project(pk, tmp_path):
    assert pk("new", "rocket", "--vcs=none", "--deps=none")[0] == 0
    return tmp_path / "rocket"


@pytest.fixture
def pkg_config(tmp_path, monkeypatch):
    """Puts a pkg-config that runs this Python code in front of the real one."""
    def put(code):
        program(tmp_path / "bin", "pkg-config", code)
        monkeypatch.setenv("PATH", f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}")
        monkeypatch.setattr(common, "_VERSIONS", {})
        tools.lookup.cache_clear()

    yield put
    tools.lookup.cache_clear()


def target(project, name):
    verify = verify_base.Verify(str(project))
    assert verify.apply_target(name)
    return verify


# verify.conf (or the environment) decides, where a target has a default of its own too
def test_settings(project, monkeypatch):
    (project / "scripts" / "helpers" / "verify" / "verify.conf").write_text(
        'PK_LIBRARY_TYPES="STATIC STATIC+SHARED"\nPK_TYPE_STAGES="workflow install"\nPK_REQUIRED_TOOLS="cmake"\n')
    monkeypatch.setenv("PK_FINAL_STAGES", "install reset")
    native, cross = target(project, "linux-x86_64"), target(project, "cross-x86_64-mingw-w64")
    assert native.library_types == ["STATIC", "STATIC+SHARED"] and native.type_stages == ["workflow", "install"]
    assert cross.library_types == ["STATIC"] and "cross_build" in cross.type_stages  # it runs nothing it builds
    assert cross.preset_prefix == "x86_64-mingw-w64" and cross.host_profile.endswith("x86_64-mingw-w64")
    for each in (native, cross):
        assert each.required_tools == ["cmake"] and each.final_stages == ["install", "reset"]


# PK_BUILD_TYPES is the default of --build_type
def test_build_types(pk, project, monkeypatch):
    every = ["environment", "clean_slate", *targets.DEFAULT_TYPE_STAGES, "reset"]
    monkeypatch.setenv("PK_SKIP_STAGES", " ".join(every))
    monkeypatch.setenv("PK_BUILD_TYPES", "MinSizeRel")
    code, out = pk("verify", "run", "linux-x86_64", cwd=project)
    assert code == 0 and "types:   MinSizeRel\n" in out, out
    code, out = pk("verify", "run", "--build_type=Debug,Release", "linux-x86_64", cwd=project)
    assert code == 0 and "types:   Debug Release\n" in out, out


# A tool that isn't there comes with how to get it
def test_a_missing_tool(project, monkeypatch, capsys):
    monkeypatch.setattr(verify_base, "have", lambda tool: tool != "conan")
    verify = target(project, "linux-x86_64")
    assert not verify.stage_environment()
    said = capsys.readouterr().out
    assert "missing conan" in said and re.search(r"get it: .+ conan$", said, re.MULTILINE), said


# git has to be there where the project uses it
@requires_git
def test_git_is_asked_for_in_a_repository(project):
    assert "git" not in target(project, "linux-x86_64").required_tools
    subprocess.run(["git", "init", "-q", str(project)], check=True)
    assert "git" in target(project, "linux-x86_64").required_tools


# Strawberry Perl's pkg-config, the first one on many a Windows PATH, takes a package's name and no file, and
# finds nothing in a folder whose letters Windows' code page doesn't have
@pytest.mark.parametrize("folder", ["a folder" if os.name == "nt" else "a:folder with", "\u65e5\u672c\u8a9e"])
def test_pkg_config_takes_a_name(project, tmp_path, pkg_config, folder):
    pkg_config("import os, sys\nname = sys.argv[-1] + '.pc'\n"
               "folders = os.environ['PKG_CONFIG_PATH'].split(os.pathsep) if os.getcwd().isascii() else []\n"
               "sys.exit(not any(os.path.isfile(os.path.join(folder, name)) for folder in folders))\n")
    folder = tmp_path / folder / "pkgconfig"
    folder.mkdir(parents=True)
    verify = verify_base.Verify(str(project))
    assert not verify.pkg_config_reads(str(folder))
    (folder / "rocket.pc").write_text("Name: rocket\n")
    assert verify.pkg_config_reads(str(folder))


# It is a Perl script there, and Git Bash's own perl can't run it: that says nothing about the package
NOT_FOUND = "import sys\nprint(\"Can't find pkg-config.BAT on PATH\", file=sys.stderr)\nsys.exit(%s)\n"


@pytest.mark.parametrize("code, said", [
    (NOT_FOUND % 0, "SKIP  pkg-config doesn't run here"), (NOT_FOUND % 2, "SKIP  pkg-config doesn't run here"),
    ("import sys\nprint('2.3.0')\nsys.exit('--version' not in sys.argv)\n", "FAIL  pkg-config reads rocket.pc")])
def test_pkg_config_that_does_not_run(project, tmp_path, pkg_config, capsys, code, said):
    pkg_config(code)
    verify_base.Verify(str(project)).check_pkg_config(str(tmp_path))
    assert said in capsys.readouterr().out


@requires_cmake
def test_stage_with_a_pkg_config_that_does_not_run(pk, project, pkg_config):
    pkg_config(NOT_FOUND % 0)
    status, out = pk("stage", "--no-consumer", cwd=project)
    assert status == 0 and "SKIP  pkg-config doesn't run here" in out, out
