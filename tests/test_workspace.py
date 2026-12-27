"""pk workspace: projects side by side. The quick tests have projects with a pk.py that only says what it was asked,
the slow ones build real ones that use each other."""

import json
import os
import shutil
import subprocess
import sys

import pytest

from conftest import ROOT, requires_cmake, requires_git

sys.path.insert(0, str(ROOT / "cmake/projectkit/scripts"))
from pklib import plainsync, workspace  # noqa: E402

SAYS = """\
import os, sys
print("RAN", os.path.basename(os.getcwd()), *sys.argv[1:])
sys.exit(1 if os.path.exists("broken") else 0)
"""


def uses(folder, name, ref="", manager="system", **more):
    path = folder / "deps.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["packages"][name] = {"ref": ref or f"{name}/[>=1 <2]", "kind": "requires", "manager": manager,
                              "cmake": {"package": name, "targets": [f"{name}::{name}"]}, **more}
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")


@pytest.fixture
def three(pk, tmp_path):
    """rocket uses my-lib, which uses core, and they are listed the other way round."""
    def project(place, name, version="1.2.0"):
        folder = tmp_path.joinpath(*place.split("/"))
        (folder / "scripts").mkdir(parents=True)
        (folder / "scripts" / "pk.py").write_text(SAYS)
        (folder / "CMakePresets.json").write_text("{}")
        (folder / "CMakeLists.txt").write_text(f"project({name}\n  VERSION {version})\n")
        (folder / "deps.json").write_text('{"schema": 1, "manager": "system", "packages": {}}')
        return folder

    made = {name: project(place, name) for place, name in (("my apps/rocket", "rocket"), ("libs/my-lib", "my-lib"),
                                                           ("core", "core"))}
    uses(made["rocket"], "my-lib")
    uses(made["my-lib"], "core")
    code, out = pk("workspace", "init", "acme")
    assert code == 0 and "3 projects in it: core, libs/my-lib, my apps/rocket" in out, out
    return made


def ran(out):
    return [line.split()[1] for line in out.splitlines() if line.startswith("RAN ")]


def conf(tmp_path):
    return (tmp_path / ".pk" / "workspace.conf").read_text(encoding="utf-8")


@pytest.mark.parametrize("version,ref,fit", [
    ("1.2.3", "core/1.2.3", True), ("1.2", "core/1.2.0", True), ("1.2.4", "core/1.2.3", False),
    ("1.10.0", "core/[>=1.9 <2]", True), ("2.0.0", "core/[>=1 <2]", False), ("1.5.0", "core/[^1.2]", True),
    ("3.1", "core/[>=1 <2 || ^3]", True), ("0.9", "core/[>=1, include_prerelease]", False), ("1.0", "core/[*]", True),
    ("1.0", "core/1.0@me/stable", True)])
def test_which_versions_fit(version, ref, fit):
    assert workspace.fits(version, ref) is fit


# The order is the one they need each other in, whatever workspace.conf says, from any folder in it
def test_commands_run_in_order(pk, three, tmp_path):
    code, out = pk("workspace", "build", "release", "--", "-k0", cwd=three["my-lib"])
    assert code == 0 and ran(out) == ["core", "my-lib", "rocket"], out
    assert "RAN core build release -- -k0" in out
    table = [line.split() for line in out.splitlines()[-3:]]
    assert [row[:2] for row in table] == [["core", "ok"], ["my-lib", "ok"], ["rocket", "ok"]] and \
        all(row[2].replace(".", "").isdigit() for row in table), out
    assert ran(pk("workspace", "t", "--only=rocket,core")[1]) == ["core", "rocket"]


def test_a_failure_stops(pk, three):
    (three["my-lib"] / "broken").write_text("")
    code, out = pk("workspace", "build")
    assert code == 1 and ran(out) == ["core", "my-lib"] and "error[PK912]: pk build failed in my-lib" in out, out
    assert "rocket   not run" in out and "--keep-going" in out
    (three["core"] / "broken").write_text("")
    code, out = pk("workspace", "build", "--keep-going")  # what needs a failed one is left out
    assert code == 1 and ran(out) == ["core"] and "rocket   not run: core failed" in out, out
    code, out = pk("workspace", "--keep-going", "clean")
    assert code == 1 and ran(out) == ["core", "my-lib", "rocket"], out


def test_list(pk, three):
    uses(three["rocket"], "core", "core/[>=2]")
    uses(three["core"], "zlib")
    code, out = pk("workspace", "list")
    assert code == 0, out
    rows = {line.split()[0]: line for line in out.splitlines() if "  " in line}
    assert "libs/my-lib" in rows["my-lib"] and "(core)" in rows["my-lib"], out  # its kit takes no projects
    assert "rocket: core 1.2.0 in ../../core is not the core/[>=2] this project asks for" in out
    uses(three["my-lib"], "core", manager="vcpkg")
    assert "core comes from vcpkg, which only has released packages" in pk("workspace")[1]


def test_projects_that_use_each_other(pk, three):
    uses(three["core"], "rocket")
    code, out = pk("workspace", "build")
    assert code == 1 and "error[PK218]" in out and "these projects use each other" in out and not ran(out), out


def test_a_missing_member(pk, three, tmp_path):
    shutil.rmtree(three["core"])
    code, out = pk("workspace", "build")
    assert code == 1 and "error[PK218]: core is a member of acme, and there is no such folder" in out, out
    three["core"].mkdir()
    assert "no project is in that folder" in pk("workspace", "list")[1]
    assert pk("workspace", "remove", "core")[0] == 0
    assert pk("workspace", "build")[0] == 0


def test_two_of_one_name(pk, three, tmp_path):
    shutil.copytree(three["core"], tmp_path / "libs" / "old core")
    code, out = pk("workspace", "add", "libs/old core")
    assert code == 1 and "error[PK218]: two projects are called core: core and libs/old core" in out, out
    assert "old core" not in conf(tmp_path)
    (tmp_path / ".pk" / "workspace.conf").write_text(conf(tmp_path) + "member = libs/old core\n")
    assert pk("workspace", "build")[0] == 1
    assert pk("workspace", "remove", "libs/old core")[0] == 0 and pk("workspace", "build")[0] == 0
    code, out = pk("new", "core", "libs/again", "--no-git", "--deps=none")
    assert code == 1 and "error[PK904]" in out and not (tmp_path / "libs" / "again").exists(), out


# A pattern has the projects that come later too, and one of them can be left out
def test_add_and_remove(pk, three, tmp_path):
    assert pk("workspace", "remove", "my-lib", "core")[0] == 0
    code, out = pk("workspace", "add", "libs/*", "core")
    assert code == 0 and "libs/*: libs/my-lib" in out, out
    assert "core is in it already" in pk("workspace", "add", "../core", cwd=three["my-lib"].parent)[1]
    assert "member = libs/*\nmember = core\n" in conf(tmp_path)
    shutil.copytree(three["core"], tmp_path / "libs" / "extra")
    (tmp_path / "libs" / "extra" / "CMakeLists.txt").write_text("project(extra)\n")
    assert ran(pk("workspace", "status")[1]).count("extra") == 1
    assert pk("workspace", "remove", "extra")[0] == 0 and "exclude = libs/extra\n" in conf(tmp_path)
    assert "extra" not in ran(pk("workspace", "status")[1])
    assert pk("workspace", "add", "libs/extra")[0] == 0 and "exclude =" not in conf(tmp_path)
    assert "extra" in ran(pk("workspace", "status")[1])


def test_what_it_refuses(pk, three, tmp_path):
    (tmp_path / "empty").mkdir()
    for args, code, said in (
            (("add", "empty"), "PK912", "empty is no project made with pk"), (("add", "nowhere"), "PK912", "no folder"),
            (("add",), "PK106", "which folders"), (("add", str(tmp_path.parent)), "PK218", "no folder below"),
            (("remove", "nope"), "PK912", "no member of acme"), (("init",), "PK912", "is a workspace already"),
            (("watch",), "PK106", "for one project"), (("biuld",), "PK100", "pk workspace build"),
            (("--only=cor", "build"), "PK912", "--only=core"), (("sync", "--nope"), "PK102", "--nope")):
        status, out = pk("workspace", *args)
        assert status in (1, 2) and f"error[{code}]" in out and said in out, (args, out)
    assert "error[PK912]" in pk("workspace", "init", cwd=three["core"])[1]
    (tmp_path / ".pk" / "workspace.conf").write_text("members = core\n")
    assert "workspace.conf:1: 'members = core'" in pk("workspace", "build")[1]
    assert "error[PK217]" in pk("workspace", "list", cwd=tmp_path.parent)[1]
    assert "pk workspace init [NAME]" in pk("workspace", "--help")[1] == pk("help", "workspace")[1]


# Saved by Notepad or PowerShell, with a comment and quotes
def test_a_file_by_hand(pk, three, tmp_path):
    (tmp_path / ".pk" / "workspace.conf").write_text(
        '# ours\r\nname = "by hand"\r\nmember = my apps\\rocket   # the app\r\nmember = ./core/\r\n', encoding="utf-16")
    code, out = pk("workspace")
    assert code == 0 and out.startswith("by hand") and "my apps/rocket" in out and "my-lib" not in out, out


def test_new_and_adopt_join(pk, tmp_path):
    assert pk("workspace", "init", "acme")[0] == 0
    code, out = pk("new", "core", "libs/core", "--no-git", "--deps=none")
    assert code == 0 and "added to the workspace acme" in out and "member = libs/core\n" in conf(tmp_path), out
    assert pk("workspace", "add", "apps/*")[0] == 0
    code, out = pk("new", "rocket", "apps/rocket", "--no-git", "--deps=none")
    assert code == 0 and "workspace acme has it" in out and "rocket" not in conf(tmp_path), out
    (tmp_path / "plain").mkdir()
    (tmp_path / "plain" / "CMakeLists.txt").write_text("cmake_minimum_required(VERSION 3.25)\nproject(plain CXX)\n"
                                                       "add_executable(plain main.cpp)\n")
    (tmp_path / "plain" / "main.cpp").write_text("int main() { return 0; }\n")
    code, out = pk("adopt", "plain", "--deps=system", "--yes")
    assert code == 0 and "added to the workspace acme" in out, out
    code, out = pk("workspace", "list")
    assert code == 0 and all(name in out for name in ("core", "rocket", "plain")), out


# pk dep knows what a project of the workspace is called and which version it has
def test_dep_add(pk, tmp_path):
    assert pk("workspace", "init")[0] == 0
    assert pk("new", "Core-Lib", "--no-git", "--deps=none", "--version=1.4.2")[0] == 0
    assert pk("new", "rocket", "--no-git", "--deps=none")[0] == 0
    code, out = pk("dep", "add", "core-lib", cwd=tmp_path / "rocket")
    assert code == 0, out
    entry = json.loads((tmp_path / "rocket" / "deps.json").read_text())["packages"]["core-lib"]
    assert entry == {"ref": "core-lib/[>=1.4.2 <2]", "kind": "requires",
                     "cmake": {"package": "Core-Lib", "targets": ["Core-Lib::Core-Lib"]}}
    assert "1.4.2 in ../Core-Lib" in pk("dep", "ls", cwd=tmp_path / "rocket")[1]
    assert "Core-Lib 1.4.2 is ../Core-Lib" in pk("status", cwd=tmp_path / "rocket")[1]
    assert "Core-Lib" in pk("workspace", "list")[1]


# Only what QCDX changed since the project's version, so your own change of the kit stays
@pytest.mark.parametrize("vcs", ["none", pytest.param("git", marks=requires_git)])
def test_sync(pk, tmp_path, vcs):
    assert pk("workspace", "init")[0] == 0
    assert pk("new", "core", "--deps=none", f"--vcs={vcs}")[0] == 0
    project = tmp_path / "core"
    kit = project / "cmake" / "projectkit"
    old = {f"cmake/projectkit/{name}": text for name, text in (("VERSION", b"0.1.0\n"), ("Tooling.cmake", b"# old\n"))}
    for name, text in old.items():
        (project / name).write_bytes(text)
    (kit / "Options.cmake").write_text("# mine\n")
    pairs = [(path, path) for path in plainsync.DEFAULT_PATHS]
    if vcs == "none":
        plainsync.write_base(str(project), {**plainsync.read_base(str(project)), **old})
    else:  # the kit of that version, as 'pk kit install 0.1.0' has it
        stock = tmp_path / "pk-home" / "kits" / "stock" / "0.1.0"
        for name, text in {**plainsync.read_files(plainsync.files_of(str(ROOT), pairs, False)), **old}.items():
            path = stock.joinpath(*name.split("/"))
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(text)
        (stock / "kit.json").write_text('{"format": 1, "kind": "stock", "version": "0.1.0"}')
        assert "error[PK800]" in pk("workspace", "sync")[1]  # not committed yet
        for args in (("add", "-A"), ("commit", "-qm", "old")):
            subprocess.run(["git", *args], cwd=project, check=True,
                           env=dict(os.environ, GIT_CONFIG_GLOBAL=str(tmp_path / "gitconfig")))
    code, out = pk("workspace", "sync", "-n")
    assert code == 0 and "M cmake/projectkit/Tooling.cmake" in out and (kit / "Tooling.cmake").read_text() == "# old\n"
    code, out = pk("workspace", "sync")
    assert code == 0 and ("committed" in out) == (vcs == "git"), out
    assert (kit / "Tooling.cmake").read_bytes() == (ROOT / "cmake/projectkit/Tooling.cmake").read_bytes()
    assert (kit / "Options.cmake").read_text() == "# mine\n"
    assert "0 files to change" in pk("workspace", "sync")[1]


# -- built -------------------------------------------------------------------------------

ninja = pytest.mark.skipif(shutil.which("ninja") is None, reason="ninja not installed")
conan = pytest.mark.skipif(shutil.which("conan") is None, reason="conan not installed")


def says(folder, name, *others):
    """The library's version() says those of the others, which it links."""
    lists = folder / "src" / "CMakeLists.txt"
    lists.write_text(lists.read_text().replace("REQUIRE_PUBLIC_HEADERS",
                                               "REQUIRE_PUBLIC_HEADERS\n  DEPS_PRIVATE " + " ".join(others)))
    core = folder / "src" / name / "core.cpp"
    text = "".join(f"#include <{other}/core.hpp>\n" for other in others) + "#include <string>\n" + core.read_text()
    said = ' + "+" + '.join(f"{other.replace('-', '_')}::version()" for other in others)
    core.write_text(text.replace(f"return {name.upper().replace('-', '_')}_VERSION_STRING;",
                                 f'static const std::string all = std::string({name.upper().replace("-", "_")}'
                                 f'_VERSION_STRING) + "(" + {said} + ")";\n    return all.c_str();'))


@pytest.fixture
def real(pk, tmp_path):
    folder = tmp_path / "with space"
    folder.mkdir()
    assert pk("workspace", "init", "acme", cwd=folder)[0] == 0

    def new(name, version, *flags):
        code, out = pk("new", name, "--no-git", "--tests=none", f"--version={version}", *(flags or ["--deps=none"]),
                       cwd=folder)
        assert code == 0, out
        return folder / name

    return new


def tracked(folder):
    """What a commit would have, to see that a build changes none of it."""
    return {path.relative_to(folder).as_posix(): path.read_bytes() for path in folder.rglob("*")
            if path.is_file() and not {"build", "stage", "__pycache__"} & set(path.relative_to(folder).parts)
            and path.name != "compile_commands.json"}


@pytest.mark.slow
@requires_cmake
@ninja
def test_builds_with_the_others(pk, real, tmp_path):
    """rocket fetches my-lib, and finds gears, which finds core: all of them from here."""
    core, lib, gears, rocket = (real(name, version) for name, version in (
        ("core", "1.0.0"), ("my-lib", "1.1.0"), ("gears", "1.2.0"), ("rocket", "1.3.0")))
    uses(gears, "core")
    says(gears, "gears", "core")
    source = {"git": "https://example.invalid/my-lib.git", "tag": "v1.0.0"}
    uses(rocket, "my-lib", manager="fetch", fetch=source)
    uses(rocket, "gears")
    says(rocket, "rocket", "my-lib", "gears")
    before = tracked(rocket)
    code, out = pk("run", cwd=rocket)  # no other one was ever built
    assert code == 0 and "rocket 1.3.0(1.1.0+1.2.0(1.0.0))" in out, out
    assert out.count("workspace acme: ") == 1 and "gears 1.2.0 is ../gears" in out
    assert tracked(rocket) == before
    (core / "CMakeLists.txt").write_text((core / "CMakeLists.txt").read_text().replace("1.0.0", "1.0.1"))
    out = pk("run", "--verbose", cwd=rocket)[1]
    assert "1.2.0(1.0.1)" in out, out
    code, out = pk("workspace", "build", cwd=rocket)
    assert code == 0 and out.count(" ok ") == 4, out
    code, out = pk("install", cwd=rocket)  # a library that links a fetched one is exported
    assert code == 0 and not (rocket / "stage" / "lib" / "cmake" / "my-lib").exists(), out

    code, out = pk("build", "--no-workspace", cwd=rocket)
    assert code == 1 and "workspace acme" not in out, out  # nobody released them
    (core / "src" / "core" / "core.cpp").write_text("int broken( {\n")
    code, out = pk("build", cwd=rocket)
    assert code == 1 and "error[PK600]" in out and "error[PK407]: core, which rocket uses" in out, out


@pytest.mark.slow
@requires_cmake
@ninja
@conan
def test_conan_takes_the_others(pk, real, tmp_path, monkeypatch):
    """An editable package, which nobody but this build sees, although no remote has a release of it."""
    home = tmp_path / "conan-home"
    monkeypatch.setenv("CONAN_HOME", str(home))
    for args in (("profile", "detect"), ("remote", "disable", "*")):
        subprocess.run(["conan", *args], check=True, capture_output=True)
    core, rocket = real("core", "1.0.0", "--deps=conan"), real("rocket", "1.3.0", "--deps=conan")
    for folder in (core, rocket):  # the cmake it pins is ConanCenter's
        data = json.loads((folder / "deps.json").read_text())
        del data["packages"]["cmake"]
        (folder / "deps.json").write_text(json.dumps(data))
        (folder / "conan.lock").write_text('{"version": "0.5", "requires": [], "build_requires": []}')
    code, out = pk("dep", "add", "core", cwd=rocket)
    assert code == 0 and "found find_package(core) providing core::core" in out, out
    assert "core/" not in (rocket / "conan.lock").read_text()
    says(rocket, "rocket", "core")
    before = tracked(rocket)
    code, out = pk("run", cwd=rocket)
    assert code == 0 and "rocket 1.3.0(1.0.0)" in out, out
    assert tracked(rocket) == before and not (home / "editable_packages.json").exists()
    code, out = pk("build", cwd=rocket)
    assert code == 0 and "deps Debug (native): up to date" in out, out
    header = core / "include" / "core" / "gone.hpp"
    header.write_text("#pragma once\n")
    assert pk("build", cwd=rocket)[0] == 0
    assert (core / "build/pk-workspace/debug/include/core/gone.hpp").is_file()
    header.unlink()
    assert pk("build", cwd=rocket)[0] == 0
    assert not (core / "build/pk-workspace/debug/include/core/gone.hpp").exists()
