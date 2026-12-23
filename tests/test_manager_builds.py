"""Builds with packages from vcpkg, cpm, xrepo, conda and spack, end to end
and offline: each manager's tool is a small stand-in that does what the real
one does for pk (installs a package CMake finds), so these test pk's side of
each manager. tests/test_managers_real.py runs the real tools in CI."""

import json
import os
import stat
import subprocess
import sys
import textwrap

import pytest

from conftest import requires_cmake, requires_git
from test_managers import deps, read, requires_ninja

pytestmark = [pytest.mark.slow, requires_cmake, requires_ninja]


def hello_config(prefix, name="hello", answer=42):
    """A CMake config package: <prefix>/include/<name>.hpp and <name>::<name>."""
    (prefix / "include").mkdir(parents=True, exist_ok=True)
    (prefix / "include" / f"{name}.hpp").write_text(
        f"constexpr int {name}_answer() {{ return {answer}; }}\n", encoding="utf-8")
    config = prefix / "lib" / "cmake" / name
    config.mkdir(parents=True, exist_ok=True)
    (config / f"{name}-config.cmake").write_text(textwrap.dedent(f"""\
        if(NOT TARGET {name}::{name})
          add_library({name}::{name} INTERFACE IMPORTED)
          set_target_properties({name}::{name} PROPERTIES
            INTERFACE_INCLUDE_DIRECTORIES "${{CMAKE_CURRENT_LIST_DIR}}/../../../include")
        endif()
        """), encoding="utf-8")


def hello_source(folder, name="hello", answer=42):
    """A CMake project that defines <name>::<name>, for fetch- and CPM-like managers."""
    (folder / "include").mkdir(parents=True)
    (folder / "include" / f"{name}.hpp").write_text(
        f"constexpr int {name}_answer() {{ return {answer}; }}\n", encoding="utf-8")
    (folder / "CMakeLists.txt").write_text(textwrap.dedent(f"""\
        cmake_minimum_required(VERSION 3.25)
        project({name} LANGUAGES CXX)
        add_library({name} INTERFACE)
        add_library({name}::{name} ALIAS {name})
        target_include_directories({name} INTERFACE ${{CMAKE_CURRENT_SOURCE_DIR}}/include)
        """), encoding="utf-8")
    return folder


def program(folder, name, code):
    """A Python program named `name` (name.cmd on Windows) running `code`."""
    folder.mkdir(parents=True, exist_ok=True)
    script = folder / f"{name}.py"
    script.write_text(code, encoding="utf-8")
    if os.name == "nt":
        launcher = folder / f"{name}.cmd"
        launcher.write_text(f'@"{sys.executable}" "{script}" %*\r\n', encoding="utf-8")
    else:
        launcher = folder / name
        launcher.write_text(f"#!/bin/sh\nexec '{sys.executable}' '{script}' \"$@\"\n", encoding="utf-8")
        launcher.chmod(launcher.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return launcher


def project_with(pk, tmp_path, packages, manager="system"):
    """A new project whose app links `packages` (name: deps.json entry) and
    checks their answers at compile time."""
    assert pk("new", "rocket", "--no-git", "--deps=none")[0] == 0
    project = tmp_path / "rocket"
    data = deps(project)
    data["manager"] = manager
    for name, entry in packages.items():
        data["packages"][name] = dict({"ref": f"{name}/1.0", "kind": "requires",
                                       "cmake": {"package": name, "targets": [f"{name}::{name}"]}}, **entry)
    (project / "deps.json").write_text(json.dumps(data, indent=2), encoding="utf-8")
    apps = project / "apps" / "CMakeLists.txt"
    apps.write_text(read(apps).replace("LINK_PRIVATE rocket::rocket)",
                                       "LINK_PRIVATE rocket::rocket\n  DEPS " + " ".join(packages) + ")"),
                    encoding="utf-8")
    main = project / "apps" / "rocket" / "main.cpp"
    checks = "".join(f"#include <{name}.hpp>\nstatic_assert({name}_answer() == 42);\n" for name in packages)
    main.write_text(checks + read(main), encoding="utf-8")
    assert pk("dep", "switch", cwd=project)[0] == 0
    return project


def build_and_run(pk, project, *flags):
    code, out = pk("build", "--no-tests", *flags, cwd=project)
    assert code == 0, out
    code, run_out = pk("run", cwd=project)
    assert code == 0 and "rocket 0.0.0" in run_out, run_out
    return out


FAKE_CONDA = """\
import json, os, sys
from pathlib import Path
args = sys.argv[1:]
prefix = Path(args[args.index("--prefix") + 1])
(prefix / "conda-meta").mkdir(parents=True)
(prefix.parent / "conda-calls.json").open("a").write(json.dumps(args) + "\\n")
sys.path.insert(0, os.environ["FAKE_HELPERS"])
from test_manager_builds import hello_config
for spec in args[args.index("--channel") + 2:]:
    hello_config(prefix, spec.split("=")[0].split(">")[0])
"""


# conda: pk makes build/conda with the tool, once; CMake finds the package there
def test_conda(pk, tmp_path, monkeypatch):
    tool = program(tmp_path / "bin", "micromamba", FAKE_CONDA)
    monkeypatch.setenv("PK_CONDA", str(tool))
    monkeypatch.setenv("FAKE_HELPERS", os.path.dirname(__file__))
    project = project_with(pk, tmp_path, {"hello": {}}, manager="conda")
    out = build_and_run(pk, project)
    assert "pk installs them into a conda environment" in out, out
    calls = [json.loads(line) for line in read(project / "build" / "conda-calls.json").splitlines()]
    assert len(calls) == 1 and calls[0][3].endswith(os.path.join("build", "conda")), calls
    assert calls[0][:3] + calls[0][4:] == ["create", "--yes", "--prefix", "--channel", "conda-forge", "hello=1.0"]
    code, out = pk("build", "--no-tests", cwd=project)
    assert code == 0 and "deps conda: up to date" in out, out
    assert len(read(project / "build" / "conda-calls.json").splitlines()) == 1

    data = deps(project)
    data["conda"] = {"channels": ["my-channel"]}
    (project / "deps.json").write_text(json.dumps(data, indent=2), encoding="utf-8")
    code, out = pk("build", "--no-tests", cwd=project)
    assert code == 0, out
    assert json.loads(read(project / "build" / "conda-calls.json").splitlines()[-1])[5] == "my-channel"


# vcpkg: vcpkg.json, the presets' toolchain from VCPKG_ROOT, the tests feature asked for or not
def test_vcpkg(pk, tmp_path, monkeypatch):
    root = tmp_path / "vcpkg"
    hello_config(root / "installed")
    (root / "scripts" / "buildsystems").mkdir(parents=True)
    (root / "scripts" / "buildsystems" / "vcpkg.cmake").write_text(textwrap.dedent("""\
        set(VCPKG_TOOLCHAIN ON)
        list(APPEND CMAKE_PREFIX_PATH "${CMAKE_CURRENT_LIST_DIR}/../../installed")
        if(NOT CMAKE_BINARY_DIR MATCHES "CMakeScratch")
          file(WRITE "${CMAKE_BINARY_DIR}/fake-vcpkg.txt" "features=${VCPKG_MANIFEST_FEATURES}")
        endif()
        """), encoding="utf-8")
    monkeypatch.setenv("VCPKG_ROOT", str(root))
    project = project_with(pk, tmp_path, {"hello": {"vcpkg": {"features": ["extra"]}}}, manager="vcpkg")

    # Visual Studio's vcpkg has no ports of its own: vcpkg.json needs a baseline first
    code, out = pk("build", "--no-tests", cwd=project)
    assert code != 0 and "PK413" in out and "needs a baseline" in out and "pk dep switch" in out, out
    monkeypatch.setenv("PK_VCPKG_BASELINE", "b" * 40)
    code, out = pk("dep", "switch", cwd=project)
    assert code == 0 and "vcpkg baseline bbbbbbbbbbbb (PK_VCPKG_BASELINE)" in out, out
    assert deps(project)["vcpkg"] == {"baseline": "b" * 40}
    assert json.loads(read(project / "vcpkg.json"))["builtin-baseline"] == "b" * 40
    data = deps(project)
    del data["vcpkg"]
    (project / "deps.json").write_text(json.dumps(data, indent=2), encoding="utf-8")
    monkeypatch.setenv("PK_VCPKG_BASELINE", "none")
    assert pk("dep", "switch", cwd=project)[0] == 0
    (root / "ports").mkdir()  # a clone, which has them
    assert json.loads(read(project / "vcpkg.json"))["dependencies"] == [{"name": "hello", "features": ["extra"]}]
    out = build_and_run(pk, project)
    assert "vcpkg installs them while CMake configures" in out, out
    assert read(project / "build" / "native-debug" / "fake-vcpkg.txt") == "features="

    data = deps(project)
    data["packages"]["hello"]["vcpkg"] = {"port": "hello-port"}
    (project / "deps.json").write_text(json.dumps(data, indent=2), encoding="utf-8")
    code, out = pk("build", "--no-tests", cwd=project)
    assert code == 0 and "wrote vcpkg.json from deps.json" in out, out
    assert json.loads(read(project / "vcpkg.json"))["dependencies"] == ["hello-port"]

    monkeypatch.delenv("VCPKG_ROOT")
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "home"))
    monkeypatch.setenv("PATH", os.path.dirname(sys.executable) + os.pathsep + os.environ["PATH"])
    monkeypatch.delenv("VCPKG_INSTALLATION_ROOT", raising=False)
    code, out = pk("build", "--no-tests", cwd=project)
    from pklib import managers, tools

    tools.lookup.cache_clear()
    found, _why = managers.find_vcpkg_root()  # a vcpkg of this machine's own (Visual Studio's, ...)
    if not found:
        assert code != 0 and "PK300" in out and "bootstrap-vcpkg" in out, out
    elif not managers.vcpkg_has_ports(found):
        # Visual Studio's, and deps.json has no baseline for it
        assert code != 0 and "PK413" in out and "needs a baseline" in out, out
    else:
        assert "PK300" not in out and "PK413" not in out, out


FAKE_SPACK = """\
import json, os, re, sys
from pathlib import Path
args = sys.argv[1:]
env = Path(args[args.index("-D") + 1])
(env.parent / "spack-calls.json").open("a").write(json.dumps(args[2:]) + "\\n")
if args[2] == "install":
    text = (env / "spack.yaml").read_text()
    view = Path(json.loads(re.search(r"view: (.*)", text).group(1)))
    sys.path.insert(0, os.environ["FAKE_HELPERS"])
    from test_manager_builds import hello_config
    for spec in re.findall(r'  - "([a-z0-9_-]+)@', text):
        hello_config(view, spec)
"""


# spack: build/spack/spack.yaml with the specs, concretize and install, the view found
def test_spack(pk, tmp_path, monkeypatch):
    tool = program(tmp_path / "bin", "spack", FAKE_SPACK)
    monkeypatch.setenv("PK_SPACK", str(tool))
    monkeypatch.setenv("FAKE_HELPERS", os.path.dirname(__file__))
    project = project_with(pk, tmp_path, {"hello": {}}, manager="spack")
    out = build_and_run(pk, project)
    assert "pk installs them with Spack first" in out, out
    text = read(project / "build" / "spack" / "spack.yaml")
    assert '  - "hello@1.0"' in text and "view: " in text
    calls = [json.loads(line) for line in read(project / "build" / "spack-calls.json").splitlines()]
    assert calls == [["concretize", "--force"], ["install"]]
    code, out = pk("build", "--no-tests", cwd=project)
    assert code == 0 and "deps spack: up to date" in out, out


# cpm: CPMAddPackage() named after the CMake package, from the "cpm" entry
def test_cpm(pk, tmp_path, monkeypatch):
    source = hello_source(tmp_path / "hello-src")
    fake = tmp_path / "CPM.cmake"
    fake.write_text(textwrap.dedent(f"""\
        function(CPMAddPackage)
          cmake_parse_arguments(A "" "NAME" "" ${{ARGN}})
          file(APPEND "${{CMAKE_BINARY_DIR}}/fake-cpm.txt" "${{ARGN}}\\n")
          add_subdirectory("{source.as_posix()}" "${{CMAKE_BINARY_DIR}}/_cpm/${{A_NAME}}" EXCLUDE_FROM_ALL SYSTEM)
          set(${{A_NAME}}_SOURCE_DIR "{source.as_posix()}" PARENT_SCOPE)
          string(TOLOWER "${{A_NAME}}" lower)
          file(WRITE "${{CMAKE_FIND_PACKAGE_REDIRECTS_DIR}}/${{lower}}-config.cmake" "")
          file(WRITE "${{CMAKE_FIND_PACKAGE_REDIRECTS_DIR}}/${{lower}}-config-version.cmake"
            "set(PACKAGE_VERSION_COMPATIBLE TRUE)\\nset(PACKAGE_VERSION_EXACT TRUE)\\n")
        endfunction()
        """), encoding="utf-8")
    monkeypatch.setenv("PK_CPM_FILE", str(fake))
    project = project_with(pk, tmp_path, {"hello": {"cpm": {"source": "gh:example/hello@1.0",
                                                            "options": ["HELLO_TESTS OFF"],
                                                            "module_path": "cmake"}}}, manager="cpm")
    out = build_and_run(pk, project)
    assert "CPM.cmake fetches their sources" in out, out
    assert read(project / "build" / "native-debug" / "fake-cpm.txt") == \
        "URI;gh:example/hello@1.0;NAME;hello;OPTIONS;HELLO_TESTS OFF\n"

    data = deps(project)
    data["packages"]["hello"]["cpm"] = {"source": "gh:example/hello"}
    (project / "deps.json").write_text(json.dumps(data, indent=2), encoding="utf-8")
    code, out = pk("build", "--no-tests", cwd=project)
    assert code != 0 and "needs a version or a tag to pin it" in out, out


# fetch: only what the project links is built, and nothing of the package is installed with it
# (CMake before 3.28 has no EXCLUDE_FROM_ALL for FetchContent)
@requires_git
def test_fetch_takes_what_it_needs(pk, tmp_path):
    source = hello_source(tmp_path / "hello-src")
    (source / "extra.cpp").write_text("int main() { return 0; }\n", encoding="utf-8")
    with open(source / "CMakeLists.txt", "a", encoding="utf-8") as file:
        file.write("add_executable(hello_extra extra.cpp)\ninstall(TARGETS hello_extra)\n")
    for command in (["init", "-q"], ["add", "-A"], ["-c", "user.name=T", "-c", "user.email=t@example.com", "commit",
                                                    "-qm", "hello"], ["tag", "v1.0"]):
        subprocess.run(["git", *command], cwd=str(source), check=True)
    project = project_with(pk, tmp_path, {"hello": {"fetch": {"git": source.as_posix(), "tag": "v1.0"}}},
                           manager="fetch")
    build_and_run(pk, project)
    code, out = pk("install", cwd=project)
    assert code == 0, out
    assert not [path for path in project.rglob("hello_extra*") if path.is_file()]


# xrepo: xrepo_package("<name> <version>" DEPS MODE ...), then find_package()
def test_xrepo(pk, tmp_path, monkeypatch):
    prefix = tmp_path / "xrepo-prefix"
    hello_config(prefix)
    xmake = program(tmp_path / "bin", "xmake", "")
    monkeypatch.setenv("PATH", str(xmake.parent) + os.pathsep + os.environ["PATH"])
    fake = tmp_path / "xrepo.cmake"
    fake.write_text(textwrap.dedent(f"""\
        set(XREPO_CMD "${{XMAKE_CMD}};lua;private.xrepo")
        set(XREPO_TOOLCHAIN "gcc")
        function(xrepo_package spec)
          file(APPEND "${{CMAKE_BINARY_DIR}}/fake-xrepo.txt" "${{spec}}|${{ARGN}}|${{XREPO_TOOLCHAIN}}\\n")
          list(PREPEND CMAKE_PREFIX_PATH "{prefix.as_posix()}")
          set(CMAKE_PREFIX_PATH ${{CMAKE_PREFIX_PATH}} PARENT_SCOPE)
        endfunction()
        """), encoding="utf-8")
    monkeypatch.setenv("PK_XREPO_CMAKE_FILE", str(fake))
    project = project_with(pk, tmp_path, {"hello": {"ref": "hello/[>=1 <2]"}}, manager="xrepo")
    out = build_and_run(pk, project)
    assert "xmake's xrepo installs them" in out, out
    assert read(project / "build" / "native-debug" / "fake-xrepo.txt") == "hello >=1 <2|DEPS;MODE;debug|gcc\n"


# Mixing: fetch's default, one package from conda, one from CPM, in one build
def test_mixed(pk, tmp_path, monkeypatch):
    tool = program(tmp_path / "bin", "micromamba", FAKE_CONDA)
    monkeypatch.setenv("PK_CONDA", str(tool))
    monkeypatch.setenv("FAKE_HELPERS", os.path.dirname(__file__))
    source = hello_source(tmp_path / "greet-src", "greet")
    fake = tmp_path / "CPM.cmake"
    fake.write_text(textwrap.dedent(f"""\
        function(CPMAddPackage)
          cmake_parse_arguments(A "" "NAME" "" ${{ARGN}})
          add_subdirectory("{source.as_posix()}" "${{CMAKE_BINARY_DIR}}/_cpm/${{A_NAME}}" EXCLUDE_FROM_ALL SYSTEM)
          string(TOLOWER "${{A_NAME}}" lower)
          file(WRITE "${{CMAKE_FIND_PACKAGE_REDIRECTS_DIR}}/${{lower}}-config.cmake" "")
        endfunction()
        """), encoding="utf-8")
    monkeypatch.setenv("PK_CPM_FILE", str(fake))
    project = project_with(pk, tmp_path, {
        "hello": {"manager": "conda"},
        "greet": {"manager": "cpm", "cpm": {"git": "https://example.com/greet.git", "tag": "v1.0"}},
    }, manager="fetch")
    code, out = pk("dep", "ls", cwd=project)
    assert code == 0 and "FROM" in out and "conda" in out and "cpm" in out, out
    out = build_and_run(pk, project)
    assert "pk installs them into a conda environment first (build/conda) (hello)" in out, out
    assert "CPM.cmake fetches their sources while configuring (greet)" in out, out
    usage = json.loads(read(project / "build" / "native-debug" / "pk-deps-usage.json"))
    assert usage["packages"]["hello"]["manager"] == "conda" and usage["packages"]["greet"]["manager"] == "cpm"
