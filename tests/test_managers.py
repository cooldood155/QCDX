import hashlib
import json
import shutil
import sys
import tarfile

import pytest

from conftest import ROOT, requires_cmake

sys.path.insert(0, str(ROOT / "cmake" / "projectkit" / "scripts"))

from pklib import managers  # noqa: E402

requires_ninja = pytest.mark.skipif(shutil.which("ninja") is None, reason="ninja not installed")


def read(path):
    return path.read_text(encoding="utf-8")


def deps(project):
    return json.loads(read(project / "deps.json"))


# The template is on Conan, and its native presets have Conan's toolchain
def test_template_is_conan():
    assert managers.read(str(ROOT / "template")) == "conan"
    assert read(ROOT / "template" / "CMakePresets.json").count("generators/conan_toolchain.cmake") == 20


# Dropping and adding back the native presets' toolchain gives the same file
def test_presets_round_trip(tmp_path):
    presets = tmp_path / "CMakePresets.json"
    shutil.copy(ROOT / "template" / "CMakePresets.json", presets)
    assert managers.set_presets(str(presets), conan=False)
    assert read(presets).count("conan_toolchain.cmake") == 16
    assert not managers.set_presets(str(presets), conan=False)
    assert managers.set_presets(str(presets), conan=True)
    assert read(presets) == read(ROOT / "template" / "CMakePresets.json")


# pk new --deps=fetch: manager, Catch2's fetch entry, presets without Conan's toolchain
def test_new_with_fetch(pk, tmp_path):
    code, out = pk("new", "rocket", "--no-git", "--deps=fetch")
    assert code == 0, out
    project = tmp_path / "rocket"
    data = deps(project)
    assert data["manager"] == "fetch"
    assert data["packages"]["catch2"]["fetch"]["tag"] == "v3.8.1"
    assert "fetch" not in data["packages"]["cmake"]
    assert read(project / "CMakePresets.json").count("conan_toolchain.cmake") == 16


# pk new refuses a manager it doesn't know, before creating anything
def test_new_refuses_unknown_manager(pk, tmp_path):
    code, out = pk("new", "rocket", "--no-git", "--deps=npm")
    assert code == 1 and "--deps is one of conan, fetch, system" in out
    assert not (tmp_path / "rocket").exists()


# pk dep switch moves a project there and back
def test_switch_there_and_back(pk, tmp_path):
    assert pk("new", "rocket", "--no-git")[0] == 0
    project = tmp_path / "rocket"
    presets = read(project / "CMakePresets.json")
    code, out = pk("dep", "switch", "system", cwd=project)
    assert code == 0 and "system" in out, out
    assert deps(project)["manager"] == "system"
    code, out = pk("dep", "switch", "conan", cwd=project)
    assert code == 0, out
    assert "manager" not in deps(project)
    assert read(project / "CMakePresets.json") == presets
    code, out = pk("dep", "switch", "nope", cwd=project)
    assert code == 2 and "PK105" in out


# A package QCDX doesn't know gets a warning: it needs a fetch entry by hand
def test_switch_warns_about_unknown_packages(pk, tmp_path):
    assert pk("new", "rocket", "--no-git")[0] == 0
    project = tmp_path / "rocket"
    data = deps(project)
    data["packages"]["zlib"] = {"ref": "zlib/[>=1.3 <2]", "kind": "requires",
                                "cmake": {"package": "ZLIB", "targets": ["ZLIB::ZLIB"]}}
    (project / "deps.json").write_text(json.dumps(data, indent=2), encoding="utf-8")
    code, out = pk("dep", "switch", "fetch", cwd=project)
    assert code == 0 and "'zlib' has no \"fetch\" entry" in out, out


# Commands that need Conan stop with PK301 and the way back
def test_conan_only_commands_refuse(pk, tmp_path):
    assert pk("new", "rocket", "--no-git", "--deps=fetch")[0] == 0
    project = tmp_path / "rocket"
    for args in (("verify", "list"), ("package", "create"), ("dep", "add", "zlib/1.3"),
                 ("build", "-x", "x86_64-mingw-w64")):
        code, out = pk(*args, cwd=project)
        assert code == 2 and "PK301" in out and "pk dep switch conan" in out, (args, out)


# pk config new.deps
def test_config_new_deps(pk, tmp_path):
    assert pk("config", "set", "new.deps", "system")[0] == 0
    assert pk("new", "rocket", "--no-git")[0] == 0
    assert deps(tmp_path / "rocket")["manager"] == "system"
    assert pk("config", "set", "new.deps", "npm")[0] == 2


# fetch, end to end and offline: an archive pinned by its sha256, built and run;
# a changed archive stops the configure with PK507
@pytest.mark.slow
@requires_cmake
@requires_ninja
def test_fetch_archive_builds(pk, tmp_path):
    source = tmp_path / "hello"
    (source / "include").mkdir(parents=True)
    (source / "CMakeLists.txt").write_text(
        "cmake_minimum_required(VERSION 3.25)\nproject(hello LANGUAGES CXX)\nadd_library(hello INTERFACE)\n"
        "add_library(hello::hello ALIAS hello)\n"
        "target_include_directories(hello INTERFACE ${CMAKE_CURRENT_SOURCE_DIR}/include)\n", encoding="utf-8")
    (source / "include" / "hello.hpp").write_text("inline int hello_answer() { return 42; }\n", encoding="utf-8")
    archive = tmp_path / "hello.tar.gz"
    with tarfile.open(archive, "w:gz") as tar:
        tar.add(source, arcname="hello")
    sha256 = hashlib.sha256(archive.read_bytes()).hexdigest()

    assert pk("new", "rocket", "--no-git", "--deps=fetch")[0] == 0
    project = tmp_path / "rocket"
    data = deps(project)
    data["packages"]["hello"] = {"ref": "hello/1.0", "kind": "requires",
                                 "cmake": {"package": "hello", "targets": ["hello::hello"]},
                                 "fetch": {"url": archive.as_posix(), "sha256": sha256}}
    (project / "deps.json").write_text(json.dumps(data, indent=2), encoding="utf-8")
    apps = project / "apps" / "CMakeLists.txt"
    apps.write_text(read(apps).replace("LINK_PRIVATE rocket::rocket)", "LINK_PRIVATE rocket::rocket\n  DEPS hello)"),
                    encoding="utf-8")
    main = project / "apps" / "rocket" / "main.cpp"
    main.write_text("#include <hello.hpp>\n" + read(main), encoding="utf-8")

    code, out = pk("build", "--no-tests", cwd=project)
    assert code == 0, out
    assert "CMake fetches their sources" in out
    cached = tmp_path / "pk-home" / "fetch" / f"hello_{sha256[:16]}"
    assert (cached / ".pk-fetched").is_file() and (cached / "include" / "hello.hpp").is_file()
    assert not (project / "build" / "native-debug" / "_deps" / "hello-src").exists()
    code, out = pk("run", cwd=project)
    assert code == 0 and "rocket 0.0.0" in out, out

    data["packages"]["hello"]["fetch"]["sha256"] = "0" * 64
    (project / "deps.json").write_text(json.dumps(data, indent=2), encoding="utf-8")
    code, out = pk("build", "--reset", "--no-tests", cwd=project)
    assert code != 0 and "PK507" in out and sha256 in out, out


# A second project reuses the fetched source instead of downloading it again
@pytest.mark.slow
@requires_cmake
@requires_ninja
def test_fetch_cache_is_shared(pk, tmp_path):
    source = tmp_path / "hello"
    (source / "include").mkdir(parents=True)
    (source / "CMakeLists.txt").write_text(
        "cmake_minimum_required(VERSION 3.25)\nproject(hello LANGUAGES CXX)\nadd_library(hello INTERFACE)\n"
        "add_library(hello::hello ALIAS hello)\n"
        "target_include_directories(hello INTERFACE ${CMAKE_CURRENT_SOURCE_DIR}/include)\n", encoding="utf-8")
    (source / "include" / "hello.hpp").write_text("inline int hello_answer() { return 42; }\n", encoding="utf-8")
    archive = tmp_path / "hello.tar.gz"
    with tarfile.open(archive, "w:gz") as tar:
        tar.add(source, arcname="hello")
    sha256 = hashlib.sha256(archive.read_bytes()).hexdigest()
    for name in ("one", "two"):
        assert pk("new", name, "--no-git", "--deps=none")[0] == 0
        project = tmp_path / name
        data = deps(project)
        data["manager"] = "fetch"
        data["packages"]["hello"] = {"ref": "hello/1.0", "kind": "requires",
                                     "cmake": {"package": "hello", "targets": ["hello::hello"]},
                                     "fetch": {"url": archive.as_posix(), "sha256": sha256}}
        (project / "deps.json").write_text(json.dumps(data, indent=2), encoding="utf-8")
        apps = project / "apps" / "CMakeLists.txt"
        linked = f"LINK_PRIVATE {name}::{name}"
        apps.write_text(read(apps).replace(linked + ")", linked + "\n  DEPS hello)"), encoding="utf-8")
        if name == "two":
            archive.unlink()  # from the cache now, or not at all
        code, out = pk("build", "--no-tests", cwd=project)
        assert code == 0, out


# The archive check is read even when the path has spaces (Windows user folders)
def test_pk507_with_spaces():
    from pklib import readers

    text = ("CMake Error at build/x/CMakeFiles/fc-stamp/hello/verify-hello.cmake:29 (message):\n"
            "  error: SHA256 hash of\n\n    C:/Users/Some One/tmp/hello.tar.gz\n\n  does not match expected value\n\n"
            "    expected: '00ff'\n      actual: 'abcd'\n\n")
    found, _lines = readers.read("configure", "cmake", text, {"root": "."})
    assert found is not None and found.code == "PK507" and "abcd" in str(found.fixes)
