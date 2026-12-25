import hashlib
import json
import shutil
import sys
import tarfile

import pytest

from conftest import ROOT, program, requires_cmake

sys.path.insert(0, str(ROOT / "cmake" / "projectkit" / "scripts"))

from pklib import managers  # noqa: E402

requires_ninja = pytest.mark.skipif(shutil.which("ninja") is None, reason="ninja not installed")
# Conan's toolchain in the template's presets: 4 native build types and 4 for every cross target
CONAN_LINES = 4 * (1 + sum(1 for path in (ROOT / "template" / "profiles").iterdir()
                           if (ROOT / "template" / "cmake" / "toolchains" / f"{path.name}.cmake").is_file()))


def read(path):
    return path.read_text(encoding="utf-8")


def deps(project):
    return json.loads(read(project / "deps.json"))


# The template is on Conan, and its native presets have Conan's toolchain
def test_template_is_conan():
    assert managers.read(str(ROOT / "template")) == "conan"
    assert read(ROOT / "template" / "CMakePresets.json").count("generators/conan_toolchain.cmake") == CONAN_LINES


# Dropping and adding back the native presets' toolchain gives the same file
def test_presets_round_trip(tmp_path):
    presets = tmp_path / "CMakePresets.json"
    shutil.copy(ROOT / "template" / "CMakePresets.json", presets)
    assert managers.set_presets(str(presets), conan=False)
    assert read(presets).count("conan_toolchain.cmake") == CONAN_LINES - 4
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
    assert read(project / "CMakePresets.json").count("conan_toolchain.cmake") == CONAN_LINES - 4


# pk new refuses a manager it doesn't know, before creating anything
def test_new_refuses_unknown_manager(pk, tmp_path):
    code, out = pk("new", "rocket", "--no-git", "--deps=npm")
    assert code == 1 and "--deps is one of conan, vcpkg, fetch, cpm, xrepo, system, conda, spack" in out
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
    assert pk("verify", "list", cwd=project)[0] == 0  # Conan builds the project itself, whoever has its packages
    code, out = pk("dep", "add", "zlib/1.3.1", "--manager", "conda", "--cmake-package", "ZLIB",
                   "--target", "ZLIB::ZLIB", cwd=project)
    assert code == 0, out
    for args in (("verify", "list"), ("package", "create"), ("build", "-x", "x86_64-mingw-w64")):
        code, out = pk(*args, cwd=project)
        assert code == 2 and "PK301" in out and "pk dep switch conan" in out, f"{args}\n{out}"


# A cross build takes Conan's toolchain, wherever the packages are from, and the tools for this machine take none
@pytest.mark.parametrize("manager", ["system", "fetch", "cpm", "none"])
def test_cross_builds_without_conan_packages(pk, tmp_path, monkeypatch, manager):
    monkeypatch.setenv("PK_CONAN", str(program(tmp_path / "tools", "conan", "print('Conan version 2.33.0')\n")))
    assert pk("new", "rocket", "--no-git", f"--deps={manager}")[0] == 0
    project = tmp_path / "rocket"
    code, out = pk("build", "-x", "x86_64-mingw-w64", "-n", cwd=project)
    assert code == 0, out
    install = next(line.replace("\\", "/").replace('"', "").replace("'", "")
                   for line in out.splitlines() if " -pr:h " in line)
    assert "/profiles/x86_64-mingw-w64 " in install and "--preset x86_64-mingw-w64-debug" in out, out
    host_tools = next(line for line in out.splitlines() if "--preset host-tools" in line)
    assert "CMAKE_TOOLCHAIN_FILE" not in host_tools, host_tools
    (project / "conanfile.py").unlink()
    code, out = pk("build", "-x", "x86_64-mingw-w64", "-n", cwd=project)
    assert code == 2 and "this project has no conanfile.py it comes from" in " ".join(out.split()), out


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


# Conan's versions and ranges, as each manager says them
def test_versions_in_each_managers_words():
    assert managers.conditions("1.2.3") == [("==", "1.2.3")]
    assert managers.conditions("[>=3 <4]") == [(">=", "3"), ("<", "4")]
    assert managers.conditions("[~1.2]") == [(">=", "1.2"), ("<", "1.3")]
    assert managers.conditions("[^1.2.3]") == [(">=", "1.2.3"), ("<", "2")]
    assert managers.conditions("[^0.2.3]") == [(">=", "0.2.3"), ("<", "0.3")]
    assert managers.conditions("[*]") == []
    assert managers.conditions("[>=1 <2 || >=3]") is None
    assert managers.conditions("[>=1, include_prerelease]") is None

    catch2 = {"ref": "catch2/[>=3 <4]"}
    assert managers.conda_spec("catch2", catch2) == "catch2>=3,<4"
    assert managers.conda_spec("fmt", {"ref": "fmt/11.0.2"}) == "fmt=11.0.2"
    assert managers.conda_spec("sqlite3", {"ref": "sqlite3/[>=3]", "conda": {"package": "libsqlite"}}) == \
        "libsqlite>=3"
    assert managers.conda_spec("x", {"ref": "x/1", "conda": {"spec": ">=1,<2"}}) == "x >=1,<2"
    assert managers.spack_spec("catch2", catch2) == "catch2@3:3"
    assert managers.spack_spec("fmt", {"ref": "fmt/11.0.2"}) == "fmt@11.0.2"
    assert managers.spack_spec("zlib", {"ref": "zlib/[>=1.3]"}) == "zlib@1.3:"
    assert managers.spack_spec("gtest", {"ref": "gtest/1", "spack": {"spec": "googletest@1.17"}}) == \
        "googletest@1.17"
    with pytest.raises(managers.ManagerError, match="Spack can't use the range"):
        managers.spack_spec("zlib", {"ref": "zlib/[>=1.3 <1.4]"})
    with pytest.raises(managers.ManagerError, match="conda can't use the range"):
        managers.conda_spec("zlib", {"ref": "zlib/[>=1 || >=3]"})
    assert managers.vcpkg_minimum(catch2) == "3"
    assert managers.vcpkg_minimum({"ref": "x/[<4]"}) == ""


def mixed():
    return {"schema": 1, "manager": "fetch", "vcpkg": {"baseline": "a" * 40}, "packages": {
        "catch2": {"ref": "catch2/[>=3 <4]", "kind": "test", "manager": "vcpkg",
                   "cmake": {"package": "Catch2", "targets": ["Catch2::Catch2WithMain"]}},
        "sqlite3": {"ref": "sqlite3/3.46.0", "manager": "vcpkg", "vcpkg": {"features": ["fts5"]},
                    "cmake": {"package": "unofficial-sqlite3", "targets": ["unofficial::sqlite3::sqlite3"]}},
        "zlib": {"ref": "zlib/[>=1.3 <2]", "cmake": {"package": "ZLIB", "targets": ["ZLIB::ZLIB"]}},
        "cmake": {"ref": "cmake/[>=3.30 <5]", "kind": "tool"},
    }}


# Every package's manager; tools only count on Conan; conan and vcpkg don't mix
def test_plan():
    plan = managers.Plan(mixed())
    assert plan.of == {"catch2": "vcpkg", "sqlite3": "vcpkg", "zlib": "fetch"}
    assert plan.managers == ["vcpkg", "fetch"] and plan.toolchain == "vcpkg"
    assert plan.label() == "vcpkg (catch2, sqlite3) + fetch"
    data = mixed()
    data["packages"]["zlib"]["manager"] = "conan"
    with pytest.raises(managers.ManagerError, match="conan: zlib; vcpkg: catch2, sqlite3"):
        managers.Plan(data).toolchain
    assert managers.Plan({"schema": 1, "packages": {}}).toolchain == "conan"
    assert managers.Plan({"schema": 1, "manager": "system", "packages": {}}).toolchain == ""


# vcpkg.json: ports, features, test packages in the 'tests' feature, minimums with a baseline
def test_vcpkg_manifest():
    manifest = managers.vcpkg_manifest(mixed())
    assert manifest == {
        "$comment": managers.VCPKG_COMMENT,
        "builtin-baseline": "a" * 40,
        "dependencies": [{"name": "sqlite3", "features": ["fts5"], "version>=": "3.46.0"}],
        "features": {"tests": {"description": "the packages the tests use",
                               "dependencies": [{"name": "catch2", "version>=": "3"}]}},
    }
    data = mixed()
    del data["vcpkg"]
    assert managers.vcpkg_manifest(data)["dependencies"] == [{"name": "sqlite3", "features": ["fts5"]}]
    data["manager"] = "conan"
    for entry in data["packages"].values():
        entry.pop("manager", None)
    assert managers.vcpkg_manifest(data) is None


# The presets' toolchain: Conan's, vcpkg's or none, either way round, CRLF kept
@pytest.mark.parametrize("newline", ["\n", "\r\n"])
def test_presets_toolchains(tmp_path, newline):
    presets = tmp_path / "CMakePresets.json"
    original = read(ROOT / "template" / "CMakePresets.json").replace("\n", newline)
    presets.write_bytes(original.encode())
    assert managers.presets_toolchain(str(presets)) == "conan"
    assert managers.set_presets(str(presets), toolchain="vcpkg")
    text = presets.read_bytes().decode()
    assert text.count("$env{VCPKG_ROOT}/scripts/buildsystems/vcpkg.cmake") == 4
    assert text.count("conan_toolchain.cmake") == CONAN_LINES - 4
    assert managers.presets_toolchain(str(presets)) == "vcpkg"
    assert "\n" not in text.replace("\r\n", "") if newline == "\r\n" else "\r" not in text
    assert managers.set_presets(str(presets), toolchain="")
    assert managers.presets_toolchain(str(presets)) == ""
    assert managers.set_presets(str(presets), toolchain="conan")
    assert presets.read_bytes().decode() == original


# Switching to vcpkg writes vcpkg.json and vcpkg's toolchain; back to Conan removes both
def test_switch_to_vcpkg_and_back(pk, tmp_path):
    assert pk("new", "rocket", "--no-git")[0] == 0
    project = tmp_path / "rocket"
    presets = read(project / "CMakePresets.json")
    code, out = pk("dep", "switch", "vcpkg", cwd=project)
    assert code == 0, out
    assert json.loads(read(project / "vcpkg.json"))["features"]["tests"]["dependencies"] == ["catch2"]
    assert managers.presets_toolchain(str(project / "CMakePresets.json")) == "vcpkg"
    code, out = pk("dep", "check", cwd=project)
    assert "package managers" in out and "vcpkg.json" not in out.split("package managers")[1].split("note")[0] \
        or code == 0, out
    code, out = pk("dep", "switch", "conan", cwd=project)
    assert code == 0, out
    assert not (project / "vcpkg.json").exists()
    assert read(project / "CMakePresets.json") == presets


# vcpkg.json with something of yours in it isn't written over: a port you added, one you took out, a setting;
# deps.json's own changes still reach it, with build/ gone too
def test_vcpkg_json_edits(pk, tmp_path):
    assert pk("new", "rocket", "--no-git", "--deps=vcpkg", "--tests=catch2")[0] == 0
    project = tmp_path / "rocket"
    path = project / "vcpkg.json"

    def add(ref, target):
        return pk("dep", "add", ref, "--cmake-package", target.split("::")[0], "--target", target, cwd=project)

    assert add("fmt/[>=11]", "fmt::fmt")[0] == 0
    written = json.loads(read(path))
    assert written["dependencies"] == ["fmt"]

    def edited(change):
        manifest = json.loads(json.dumps(written))
        change(manifest)
        path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        return read(path)

    kept = deps(project)
    mine = edited(lambda manifest: manifest["dependencies"].append("zlib"))
    code, out = add("spdlog/1.14.1", "spdlog::spdlog")
    assert code == 1 and "PK413" in out and "vcpkg.json has zlib, and deps.json" in out, out
    assert "pk dep add zlib/VERSION --manager vcpkg" in out and read(path) == mine and "spdlog" not in deps(
        project)["packages"], out
    code, out = pk("dep", "switch", "fetch", cwd=project)
    assert code == 2 and "PK413" in out and deps(project)["manager"] == "vcpkg" and read(path) == mine, out
    code, out = pk("dep", "check", cwd=project)
    assert code == 1 and "vcpkg.json has zlib" in out, out

    assert add("zlib/1.3.1", "ZLIB::ZLIB")[0] == 0
    assert json.loads(read(path))["dependencies"] == ["fmt", "zlib"]
    assert pk("dep", "remove", "zlib", cwd=project)[0] == 0
    assert read(path) == json.dumps(written, indent=2) + "\n"

    mine = edited(lambda manifest: manifest["dependencies"].remove("fmt"))
    code, out = add("spdlog/1.14.1", "spdlog::spdlog")
    assert code == 1 and "doesn't have fmt any more" in out and "pk dep remove fmt" in out and read(path) == mine, out
    edited(lambda manifest: manifest.update(overrides=[]))
    code, out = add("spdlog/1.14.1", "spdlog::spdlog")
    assert code == 1 and 'vcpkg.json has "overrides"' in out, out
    assert pk("dep", "switch", cwd=project)[0] == 0
    assert read(path) == json.dumps(written, indent=2) + "\n"

    # one that isn't pk's stays, whatever the command
    foreign = '{ "dependencies": ["boost-asio"] }\n'
    path.write_text(foreign, encoding="utf-8")
    for command in (["switch"], ["remove", "fmt"], ["switch", "fetch"], ["switch", "vcpkg"]):
        code, out = pk("dep", *command, cwd=project)
        assert read(path) == foreign, out
        if command[-1] != "fetch":  # which has no use for the file
            assert code != 0 and "was not written by pk" in out, out
    assert deps(project)["manager"] == "fetch"
    path.unlink()
    (project / "deps.json").write_text(json.dumps(kept, indent=2) + "\n", encoding="utf-8")
    assert pk("dep", "switch", cwd=project)[0] == 0

    # without build/ only what the file has more than deps.json counts
    shutil.rmtree(project / "build", ignore_errors=True)
    edited(lambda manifest: manifest["dependencies"].remove("fmt"))
    managers.check_vcpkg_json(str(project), managers.vcpkg_text(deps(project)))
    edited(lambda manifest: manifest["dependencies"].append("zlib"))
    with pytest.raises(managers.EditedError):
        managers.check_vcpkg_json(str(project), managers.vcpkg_text(deps(project)))
    path.write_text(json.dumps(written, indent=2) + "\n", encoding="utf-8")
    assert pk("dep", "switch", "fetch", cwd=project)[0] == 0 and not path.exists()


# cpm and spack get the entries QCDX knows; a package nothing knows is named
def test_switch_fills_known_entries(pk, tmp_path):
    assert pk("new", "rocket", "--no-git", "--tests=gtest")[0] == 0
    project = tmp_path / "rocket"
    assert pk("dep", "switch", "cpm", cwd=project)[0] == 0
    assert deps(project)["packages"]["gtest"]["cpm"] == {"source": "gh:google/googletest@1.17.0"}
    assert pk("dep", "switch", "spack", cwd=project)[0] == 0
    assert deps(project)["packages"]["gtest"]["spack"] == {"spec": "googletest@1.17"}
    assert managers.presets_toolchain(str(project / "CMakePresets.json")) == ""


# A hand edit that puts packages on vcpkg: 'pk dep switch' alone follows it
def test_switch_without_manager_follows_deps_json(pk, tmp_path):
    assert pk("new", "rocket", "--no-git", "--deps=fetch")[0] == 0
    project = tmp_path / "rocket"
    data = deps(project)
    data["packages"]["catch2"]["manager"] = "vcpkg"
    (project / "deps.json").write_text(json.dumps(data, indent=2), encoding="utf-8")
    code, out = pk("dep", "check", cwd=project)
    assert code == 1 and "native presets have no toolchain" in out and "vcpkg.json is missing" in out, out
    code, out = pk("build", cwd=project)
    assert code != 0 and "PK204" in out and "pk dep switch" in out, out
    code, out = pk("dep", "switch", cwd=project)
    assert code == 0 and "follow deps.json now" in out, out
    assert (project / "vcpkg.json").is_file()
    assert managers.presets_toolchain(str(project / "CMakePresets.json")) == "vcpkg"


# Conan and vcpkg in one deps.json: PK412, naming the packages on each
def test_conan_and_vcpkg_refuse(pk, tmp_path):
    assert pk("new", "rocket", "--no-git")[0] == 0
    project = tmp_path / "rocket"
    data = deps(project)
    data["packages"]["catch2"]["manager"] = "vcpkg"
    (project / "deps.json").write_text(json.dumps(data, indent=2), encoding="utf-8")
    code, out = pk("build", cwd=project)
    assert code != 0 and "PK412" in out and "conan: cmake; vcpkg: catch2" in out, out
    code, out = pk("dep", "switch", cwd=project)
    assert code == 2 and "PK412" in out, out


# pk dep add/set/ls/rm on other managers, with no Conan anywhere
def test_dep_commands_without_conan(pk, tmp_path):
    assert pk("new", "rocket", "--no-git", "--deps=fetch")[0] == 0
    project = tmp_path / "rocket"
    code, out = pk("dep", "add", "fmt/11.0.2", "--manager", "cpm", cwd=project)
    assert code == 1 and "give --cmake-package and --target" in out, out
    code, out = pk("dep", "add", "fmt/11.0.2", "--manager", "cpm", "--cmake-package", "fmt",
                   "--target", "fmt::fmt", cwd=project)
    assert code == 1 and "--entry source=gh:OWNER/REPO@VERSION" in out, out
    code, out = pk("dep", "add", "fmt/11.0.2", "--manager", "cpm", "--entry", "source=gh:fmtlib/fmt@11.0.2",
                   "--entry", "options=FMT_DOC OFF,FMT_TEST OFF", "--cmake-package", "fmt", "--target", "fmt::fmt",
                   cwd=project)
    assert code == 0, out
    fmt = deps(project)["packages"]["fmt"]
    assert fmt["manager"] == "cpm" and fmt["cpm"] == {"source": "gh:fmtlib/fmt@11.0.2",
                                                     "options": ["FMT_DOC OFF", "FMT_TEST OFF"]}
    code, out = pk("dep", "ls", cwd=project)
    assert code == 0 and "FROM" in out and "gh:fmtlib/fmt@11.0.2" in out and "v3.8.1" in out, out
    assert "conan.lock" not in out, out
    code, out = pk("dep", "set", "fmt", "--manager", "conda", cwd=project)
    assert code == 0, out
    fmt = deps(project)["packages"]["fmt"]
    assert fmt["manager"] == "conda" and "cpm" in fmt
    code, out = pk("dep", "set", "fmt", "--manager", "default", "--entry", "git=https://example.com/fmt.git",
                   "--entry", "tag=11.0.2", cwd=project)
    assert code == 0, out
    assert "manager" not in deps(project)["packages"]["fmt"]
    assert deps(project)["packages"]["fmt"]["fetch"] == {"git": "https://example.com/fmt.git", "tag": "11.0.2"}
    for args in (("lock",), ("update",)):
        code, out = pk("dep", *args, cwd=project)
        assert code == 0 and "no package is on Conan" in out, f"{args}\n{out}"
    code, out = pk("dep", "why", "fmt", cwd=project)
    assert code == 1 and "read Conan's graph" in out, out
    code, out = pk("dep", "rm", "fmt", cwd=project)
    assert code == 0 and "fmt" not in deps(project)["packages"], out


# deps.json's own checks for the managers' entries and settings
def test_manifest_validation(pk, tmp_path):
    assert pk("new", "rocket", "--no-git", "--deps=fetch")[0] == 0
    project = tmp_path / "rocket"
    data = deps(project)
    data["vcpkg"] = {"baseline": "nope"}
    data["conda"] = {"channels": "conda-forge"}
    data["packages"]["catch2"]["cpm"] = {"source": 3, "nope": "x"}
    data["packages"]["catch2"]["manager"] = "npm"
    data["packages"]["cmake"]["manager"] = "fetch"
    (project / "deps.json").write_text(json.dumps(data, indent=2), encoding="utf-8")
    code, out = pk("dep", "check", cwd=project)
    assert code == 1, out
    for text in ("'vcpkg.baseline' is a commit", "'conda.channels' must be a list", "unknown cpm key 'nope'",
                 "'cpm.source' must be a string", "'manager' must be one of", "tool packages run from Conan"):
        assert text in out, f"{text}\n{out}"


# verify, package and release build inside Conan: packages from vcpkg/conda/spack/xrepo can't go
def test_verify_refuses_other_managers(pk, tmp_path):
    assert pk("new", "rocket", "--no-git")[0] == 0
    project = tmp_path / "rocket"
    data = deps(project)
    data["packages"]["catch2"]["manager"] = "conda"
    (project / "deps.json").write_text(json.dumps(data, indent=2), encoding="utf-8")
    code, out = pk("verify", "list", cwd=project)
    assert code == 2 and "PK301" in out and "catch2 (conda)" in out, out
    code, out = pk("build", "-x", "x86_64-mingw-w64", cwd=project)
    assert code == 2 and "PK301" in out and "catch2 (conda)" in out, out


# An old conanfile.py installs every package with Conan: pk warns
def test_old_conanfile_is_noticed(tmp_path):
    (tmp_path / "conanfile.py").write_text("def _pk_deps(self):\n  return data.get('packages', {})\n")
    assert not managers.conanfile_filters(str(tmp_path))
    shutil.copy(ROOT / "template" / "conanfile.py", tmp_path / "conanfile.py")
    assert managers.conanfile_filters(str(tmp_path))


# The template's conanfile asks Conan for the packages on Conan only
def test_template_conanfile_filters():
    text = read(ROOT / "template" / "conanfile.py")
    namespace = {}
    start = text.index("  def _pk_deps(self):")
    end = text.index("  def requirements(self):")
    body = "\n".join(line[2:] for line in text[start:end].splitlines())
    exec("from json import load as json_load\nfrom os import path\n" + body, namespace)

    class Recipe:
        recipe_folder = ""

    import tempfile
    with tempfile.TemporaryDirectory() as folder:
        data = mixed()
        data["manager"] = "conan"
        (__import__("pathlib").Path(folder) / "deps.json").write_text(json.dumps(data))
        Recipe.recipe_folder = folder
        assert sorted(namespace["_pk_deps"](Recipe())) == ["cmake", "zlib"]


# A project on Conan with no package at all still gets Conan's install: the
# presets' toolchain comes from it (pk adopt --deps=conan makes one)
@pytest.mark.slow
@requires_cmake
@requires_ninja
@pytest.mark.skipif(shutil.which("conan") is None, reason="needs conan")
def test_conan_with_no_packages(pk, tmp_path, monkeypatch):
    import subprocess

    monkeypatch.setenv("CONAN_HOME", str(tmp_path / "conan-home"))
    subprocess.run(["conan", "profile", "detect", "--force"], capture_output=True, check=True)
    assert pk("new", "rocket", "--no-git", "--tests=none")[0] == 0
    project = tmp_path / "rocket"
    data = deps(project)
    data["packages"] = {}
    (project / "deps.json").write_text(json.dumps(data, indent=2), encoding="utf-8")
    (project / "conan.lock").unlink()
    code, out = pk("build", cwd=project)
    assert code == 0 and "deps Debug (native)" in out, out
    assert (project / "build" / "Debug" / "generators" / "conan_toolchain.cmake").is_file()


# spack.yaml takes pk's CMake, Ninja and GNU make as externals: Spack doesn't build its own
@pytest.mark.skipif(sys.platform == "win32", reason="the stand-in tools are shell scripts")
def test_spack_externals(tmp_path, monkeypatch):
    from pklib import common, tools

    def tool(where, name, says):
        where.mkdir(parents=True, exist_ok=True)
        (where / name).write_text(f"#!/bin/sh\necho '{says}'\n", encoding="utf-8")
        (where / name).chmod(0o755)
        return str(where / name)

    monkeypatch.setenv("PK_CMAKE", tool(tmp_path / "kitware" / "bin", "cmake", "cmake version 4.5.1"))
    monkeypatch.setenv("PK_NINJA", tool(tmp_path / "loose", "ninja", "1.13.2"))  # in no bin/
    monkeypatch.setenv("PK_MAKE", tool(tmp_path / "usr" / "bin", "make", "GNU Make 4.4.1"))
    tools.lookup.cache_clear()
    monkeypatch.setattr(common, "_VERSIONS", {})
    found = managers.spack_externals()
    tools.lookup.cache_clear()
    prefix = str(tmp_path).replace("\\", "/")
    assert found == [("cmake", "4.5.1", f"{prefix}/kitware"), ("gmake", "4.4.1", f"{prefix}/usr")]

    data = {"manager": "spack", "packages": {"fmt": {"ref": "fmt/[>=10]"}}}
    text = managers.spack_yaml(data, "/p/build/spack/view", found)
    assert text.endswith('  - "fmt@10:"\n  view: "/p/build/spack/view"\n  packages:\n    cmake:\n      externals:\n'
                         f'      - spec: "cmake@4.5.1"\n        prefix: "{prefix}/kitware"\n    gmake:\n'
                         f'      externals:\n      - spec: "gmake@4.4.1"\n        prefix: "{prefix}/usr"\n'), text
    assert "packages:" not in managers.spack_yaml(data, "/p/build/spack/view")


# On Windows 'conan profile detect' picks Visual Studio, and MSYS2's gcc and
# clang can't take that default profile's runtime settings
@pytest.mark.skipif(shutil.which("conan") is None or shutil.which("gcc") is None, reason="needs conan and gcc")
def test_native_profile_over_msvc_default(tmp_path, monkeypatch):
    import subprocess

    home = tmp_path / "conan-home"
    (home / "profiles").mkdir(parents=True)
    (home / "profiles" / "default").write_text("[settings]\narch=x86_64\nbuild_type=Release\nos=Windows\n"
                                               "compiler=msvc\ncompiler.version=194\ncompiler.cppstd=14\n"
                                               "compiler.runtime=dynamic\ncompiler.runtime_type=Release\n",
                                               encoding="utf-8")
    profiles = tmp_path / "profiles"
    profiles.mkdir()
    shutil.copy(ROOT / "template" / "profiles" / "standards", profiles)
    native = read(ROOT / "template" / "profiles" / "native")
    assert 'platform.system() == "Windows"' in native
    (profiles / "native").write_text(native.replace('platform.system() == "Windows"', "True"), encoding="utf-8")
    monkeypatch.setenv("CONAN_HOME", str(home))
    for msystem, libcxx in (("UCRT64", "libstdc++11"), ("CLANG64", "libc++")):
        if msystem == "CLANG64" and shutil.which("clang") is None:
            continue
        monkeypatch.setenv("MSYSTEM", msystem)
        done = subprocess.run(["conan", "profile", "show", "-pr:a", str(profiles / "native")],
                              capture_output=True, text=True)
        host = done.stdout.split("Build profile")[0]
        assert done.returncode == 0, done.stderr
        assert "os=Windows" in host and f"compiler.libcxx={libcxx}" in host and "runtime" not in host, host
