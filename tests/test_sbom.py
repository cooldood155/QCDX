"""pk sbom: the libraries of others in what a project builds, their licenses, and where both end up."""

import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import textwrap

import pytest

from conftest import ROOT, requires_cmake, requires_git
from test_manager_builds import hello_config, hello_source, project_with
from test_managers import deps, read, requires_ninja

sys.path.insert(0, str(ROOT / "cmake" / "projectkit" / "scripts"))
from pklib import package, release, sbom  # noqa: E402

MIT = "MIT License\n\nCopyright (c) 2026 {0}\n\nPermission is hereby granted, free of charge, to any person " \
      "obtaining a copy of this\nsoftware and associated documentation files (the \"Software\"), to deal in the\n" \
      "Software without restriction, including ...\n"
BSD = "Copyright (c) 2026\n\nRedistribution and use in source and binary forms, with or without\nmodification, are " \
      "permitted provided that the following conditions are met:\n"


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as file:  # write_text's newline= is Python 3.10+
        file.write(text)


def sound(text):
    """An SBOM by CycloneDX's rules, those that show without its schema; returns {name: component}."""
    data = json.loads(text)
    assert (data["bomFormat"], data["specVersion"], data["version"]) == ("CycloneDX", "1.6", 1)
    assert re.fullmatch(r"urn:uuid:[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}", data["serialNumber"])
    refs = [data["metadata"]["component"]["bom-ref"], *(each["bom-ref"] for each in data["components"])]
    assert len(set(refs)) == len(refs) and [each["ref"] for each in data["dependencies"]] == refs
    assert all(set(each.get("dependsOn", [])) <= set(refs) for each in data["dependencies"])
    for each in [data["metadata"]["component"], *data["components"]]:
        items = each.get("licenses", [])
        assert len(items) == 1 or all(list(item) == ["license"] for item in items), items
        assert all(item["license"]["id"] in sbom.SPDX for item in items if "id" in item.get("license", {})), items
        assert all(key == "type" or value for key, value in each.items()), each
    return {each["name"]: each for each in data["components"]}


def names(libraries):
    return [library.label for library in libraries]


# A source has the text of its license, and nowhere the name of it
@pytest.mark.parametrize("text, name", [
    (MIT, ["MIT"]),
    (BSD, ["BSD-2-Clause"]),
    (BSD + "Neither the name of the author nor the names of its contributors may be used", ["BSD-3-Clause"]),
    ("Apache License\n                           Version 2.0, January 2004", ["Apache-2.0"]),
    ("Boost Software License - Version 1.0 - August 17th, 2003", ["BSL-1.0"]),
    ("  GNU LESSER GENERAL PUBLIC LICENSE\n  Version 2.1, February 1999", ["LGPL-2.1"]),
    ("Mozilla Public License Version 2.0\n" + "1. Definitions " * 40 + "\n\"Secondary License\" means either the GNU "
     "General Public License, Version 2.0, ...", ["MPL-2.0"]),
    ("Do what you like with it.", []),
])
def test_what_a_text_is(text, name):
    assert sbom.named([("LICENSE", text)]) == name


def test_licenses_in_an_sbom():
    items = sbom.license_items
    assert items(["MIT"]) == [{"license": {"id": "MIT"}}]
    assert items(["Zlib", "MIT"]) == [{"license": {"id": "Zlib"}}, {"license": {"id": "MIT"}}]
    assert items(["MIT OR Apache-2.0"]) == [{"expression": "MIT OR Apache-2.0"}]
    assert items(["Zlib", "MIT OR Apache-2.0"]) == [{"expression": "Zlib AND (MIT OR Apache-2.0)"}]
    assert items(["Apache-2.0 WITH LLVM-exception"]) == [{"expression": "Apache-2.0 WITH LLVM-exception"}]
    assert items(["Public domain"]) == [{"license": {"name": "Public domain"}}]


def test_files_with_a_license(tmp_path):
    for name in ("LICENSE", "COPYING.LESSER", "MIT-LICENSE.txt", "NOTICE", "license.cpp", "FindLicense.cmake",
                 "README.md"):
        (tmp_path / name).write_bytes(f"\ufeffthis is {name}\r\nand its end   \r\n".encode())
    (tmp_path / "LICENSE.bin").write_bytes(b"\0\1")
    (tmp_path / "LICENSE-again").write_text("this is LICENSE\nand its end\n", encoding="utf-8")
    write(tmp_path / "LICENSES" / "CC0-1.0.txt", "cc0")
    assert dict(sbom.texts_in(str(tmp_path))) == {
        **{name: f"this is {name}\nand its end" for name in ("COPYING.LESSER", "LICENSE", "MIT-LICENSE.txt", "NOTICE")},
        "LICENSES/CC0-1.0.txt": "cc0"}


# -- the managers' own records --------------------------------------------------

def vcpkg_tree(installed, triplet="x64-linux"):
    """What vcpkg leaves for libpng with zlib, doctest and its own helpers for portfiles."""
    status = []
    for name, version, needs, files, license_ in (
            ("vcpkg-cmake", "2026-12-15", "", (), "MIT"), ("zlib", "1.4", "vcpkg-cmake", ("lib/libz.a",), "Zlib"),
            ("libpng", "1.6.59#1", "vcpkg-cmake, zlib", ("include/png.h",), "libpng-2.0"),
            ("doctest", "2.5.3", "vcpkg-cmake", ("include/doctest.h",), "MIT")):
        share = installed / triplet / "share" / name
        if name != "zlib":
            write(share / "copyright", f"The license of {name}\n")
        write(share / "vcpkg.spdx.json", json.dumps({"packages": [
            {"SPDXID": "SPDXRef-port", "name": name, "versionInfo": version, "licenseConcluded": license_,
             "homepage": f"https://{name}.example"}, {"SPDXID": "SPDXRef-binary", "licenseConcluded": "NOASSERTION"}]}))
        write(installed / "vcpkg" / "info" / f"{name}_{version}_{triplet}.list", "".join(
            f"{triplet}/{path}\n" for path in ("", "include/", "share/", f"share/{name}/copyright", *files)))
        status.append(f"Package: {name}\nVersion: {version}\n" + (f"Depends: {needs}\n" if needs else "")
                      + f"Architecture: {triplet}\nMulti-Arch: same\nAbi: 0\nStatus: install ok installed\n")
    status.append(f"Package: libpng\nFeature: apng\nDepends: zlib[extra]\nArchitecture: {triplet}\nStatus: install ok "
                  "installed\n")
    status.append("Package: openssl\nVersion: 3.0\nArchitecture: x86-windows\nStatus: install ok installed\n")
    write(installed / "vcpkg" / "status", "\n".join(status))


def test_vcpkg(tmp_path):
    vcpkg_tree(tmp_path)
    found = sbom.from_vcpkg(str(tmp_path), "x64-linux", ["libpng"])
    assert names(found) == ["libpng 1.6.59", "zlib 1.4"]  # no helper, no other triplet, and no doctest
    assert [(each.license, each.url, bool(each.texts), each.needs, each.direct) for each in found] == [
        ("libpng-2.0", "https://libpng.example", True, {"zlib"}, True),
        ("Zlib", "https://zlib.example", False, set(), False)]
    assert found[1].missing == "vcpkg has no copyright file for it"


def test_conda(tmp_path):
    for name, version, needs in (("fmt", "11.0.2", ["__glibc >=2.17", "libstdcxx >=13"]), ("libstdcxx", "14.1", []),
                                 ("catch2", "3.8", [])):
        write(tmp_path / "pkgs" / name / "info" / "licenses" / "LICENSE", f"of {name}")
        write(tmp_path / "env" / "conda-meta" / f"{name}-{version}-0.json", json.dumps({
            "name": name, "version": version, "build": "h1_0", "subdir": "linux-64", "license": "MIT", "depends": needs,
            "extracted_package_dir": str(tmp_path / "pkgs" / name)}))
    found = sbom.from_conda(str(tmp_path / "env"), ["fmt"])
    assert names(found) == ["fmt 11.0.2", "libstdcxx 14.1"] and found[0].needs == {"libstdcxx"}
    assert found[0].purl == "pkg:conda/fmt@11.0.2?build=h1_0&subdir=linux-64"
    assert found[1].texts == [("LICENSE", "of libstdcxx")]


def test_spack(tmp_path):
    def needs(key, *kinds):
        return {"name": key, "hash": key, "parameters": {"deptypes": list(kinds)}}

    write(tmp_path / "spack.lock", json.dumps({"concrete_specs": {
        "f": {"name": "fmt", "version": "11.0.2", "dependencies": [needs("c", "build"), needs("z", "build", "link")]},
        "z": {"name": "zlib-ng", "version": "2.2"}, "c": {"name": "cmake", "version": "3.31"}}}))
    write(tmp_path / "view" / ".spack" / "fmt" / "repos" / "builtin" / "packages" / "fmt" / "package.py",
          'class Fmt(CMakePackage):\n    license("MIT", checked_by="somebody")\n')
    write(tmp_path / "view" / "share" / "doc" / "zlib-ng" / "LICENSE.md", "the text")
    found = {each.name: each for each in sbom.from_spack(str(tmp_path), ["fmt", "gone"])}
    assert set(found) == {"fmt", "zlib-ng", "gone"} and found["fmt"].license == "MIT" and not found["fmt"].texts
    assert found["zlib-ng"].texts == [("LICENSE.md", "the text")] and found["fmt"].needs == {"zlib-ng"}


def test_what_find_package_found(tmp_path):
    write(tmp_path / "usr" / "share" / "doc" / "libhello-dev" / "copyright", MIT)
    for folder in ("usr/include", "usr/lib/cmake/hello", "x/include", "x/lib/cmake/hello"):
        (tmp_path / folder).mkdir(parents=True, exist_ok=True)
    entry = {"ref": "hello/[>=1]"}
    seen = {"folder": str(tmp_path / "usr/lib/cmake/hello"), "found_version": "1.4"}
    found = sbom.from_prefix("hello", entry, "system", seen)
    assert (found.version, found.license, found.missing) == ("1.4", "MIT", "the system has none for it")
    write(tmp_path / "x" / "manifest.txt", '{\n    description = "x",\n    license = "Zlib",\n    version = "1.5"\n}\n')
    found = sbom.from_prefix("hello", entry, "xrepo", {"folder": str(tmp_path / "x/lib/cmake/hello")})
    assert (found.version, found.license, list(found.texts)) == ("1.5", "Zlib", [])
    assert sbom.from_prefix("hello", {"ref": "hello/2.0"}, "system", {}).label == "hello 2.0"


@pytest.mark.parametrize("entry, version, page, purl", [
    ({"fetch": {"git": "https://github.com/fmtlib/fmt.git", "tag": "11.0.2"}}, "11.0.2", "https://github.com/fmtlib/fmt",
     "pkg:github/fmtlib/fmt@11.0.2"),
    ({"fetch": {"git": "https://git.example/x.git", "tag": "a" * 40}}, "7.1", "https://git.example/x",
     f"pkg:generic/fmt@7.1?vcs_url=git%2Bhttps://git.example/x.git%40{'a' * 40}"),
    ({"fetch": {"url": "https://x.example/fmt.zip", "sha256": "0" * 64}}, "7.1", "https://x.example/fmt.zip",
     "pkg:generic/fmt@7.1?download_url=https://x.example/fmt.zip"),
    ({"cpm": {"source": "gh:fmtlib/fmt@11.0.2"}}, "11.0.2", "https://github.com/fmtlib/fmt",
     "pkg:github/fmtlib/fmt@v11.0.2"),
    ({"cpm": {"source": "gh:fmtlib/fmt#release-9_1_0"}}, "9.1.0", "https://github.com/fmtlib/fmt",
     "pkg:github/fmtlib/fmt@release-9_1_0"),
])
def test_where_a_source_is_from(entry, version, page, purl):
    found = sbom.from_source("fmt", entry, next(iter(entry)), "", "7.1")
    assert (found.version, found.url, found.purl) == (version, page, purl)


# Beside deps.json: a submodule, a copy, what a package fetched itself; and code of the project's own
def test_sources_in_the_tree(tmp_path):
    root = tmp_path / "rocket"
    write(root / "LICENSE", MIT)
    write(root / ".gitmodules", '[submodule "glad"]\n\tpath = external/glad\n\turl = https://example.com/glad\n')
    write(root / "third_party" / "stb" / "LICENSE", "public domain")
    write(root / "external" / "glad" / ".git", "gitdir: x\n")
    write(root / "libs" / "engine" / "engine.cpp", "")
    write(root / "apps" / "LICENSE", MIT)  # the project's own once more
    write(root / "build" / "x" / "_deps" / "deep-src" / "COPYING", BSD)
    write(root / "build" / "x" / "_deps" / "hello-src" / "LICENSE", MIT)
    for folder in ("third_party/stb/src", "build/x/_deps/deep-src/cmake", "src"):
        (root / folder).mkdir(parents=True, exist_ok=True)
    report = {"shipped_sources": [f"GLAD||{root}/external/glad", f"ENGINE|1.0|{root}/libs/engine",
                                  f"deep_sub|2.0|{root}/build/x/_deps/deep-src/cmake",
                                  f"hello|1.0|{root}/build/x/_deps/hello-src"],
              "shipped_folders": [f"{root}/third_party/stb/src", f"{root}/src", f"{root}/apps", f"{root}/gone"]}
    found = sbom.from_tree(report, str(root), {"hello": f"{root}/build/x/_deps/hello-src"})
    assert sorted((each.name, each.version, each.manager, each.license, bool(each.texts)) for each in found) == [
        ("GLAD", "", "submodule", "", False), ("deep", "2.0", "fetch", "BSD-2-Clause", True),
        ("stb", "", "source", "", True)]


def test_the_toolchains_own_libraries(tmp_path):
    for name in ("bin/rocket.exe", "bin/libstdc++-6.dll", "bin/libgcc_s_seh-1.dll", "bin/libwinpthread-1.dll",
                 "bin/VCRUNTIME140_1.dll", "lib/libstdc++fs.a", "bin/libcurl.dll"):
        write(tmp_path / "stage" / name, "")
    write(tmp_path / "ucrt64" / "bin" / "g++.exe", "")
    write(tmp_path / "ucrt64" / "share" / "licenses" / "gcc-libs" / "COPYING.RUNTIME", "the exception")
    write(tmp_path / "ucrt64" / "share" / "licenses" / "winpthreads" / "COPYING", MIT)
    found = sbom.from_stage(str(tmp_path / "stage"), str(tmp_path / "ucrt64" / "bin" / "g++.exe"))
    assert [(each.name, each.license, len(each.texts)) for each in found] == [
        ("GCC runtime library", "GPL-3.0-or-later WITH GCC-exception-3.1", 1), ("winpthreads", "MIT", 1),
        ("Microsoft Visual C++ Runtime", "Microsoft Software License Terms", 1)]
    sound(sbom.cyclonedx("rocket", "1.0", found, "0.8.0"))


def test_licenses_the_project_gives(tmp_path):
    write(tmp_path / "x" / "LICENSE", "text")
    assert sbom.given(str(tmp_path), "stb@2.30=x/LICENSE\n imgui=x/LICENSE") == [
        ("stb", "2.30", "x/LICENSE"), ("imgui", "", "x/LICENSE")]
    for wrong in ("x/LICENSE", "stb=", "stb=gone"):
        with pytest.raises(ValueError):
            sbom.given(str(tmp_path), wrong)


# -- the two files --------------------------------------------------------------

def test_the_same_twice(tmp_path, monkeypatch):
    """Nothing in them comes from this machine or this moment."""
    monkeypatch.setenv("SOURCE_DATE_EPOCH", "1700000000")
    assert sbom.date(str(tmp_path)) == 1700000000
    texts = []
    for turn in ("one", "other"):
        root = tmp_path / turn
        write(root / "tree" / "pk-deps-usage.json", json.dumps({
            "packages": {"hello": {"folder": str(root / "hello")}}, "shipped_packages": ["hello", "bye"],
            "targets": {"rocket": {"role": "APPLICATION", "unmanaged": ["Threads::Threads", "Qt6::Core"]}}}))
        write(root / "hello" / "LICENSE", MIT)
        write(root / "stb.txt", "stb's")
        data = {"manager": "fetch", "packages": {
            "hello": {"ref": "hello/1.0", "fetch": {"git": str(root / "hello"), "tag": "v1.2.0"}},
            "bye": {"ref": "bye/1.0", "manager": "system"}, "idle": {"ref": "idle/1.0"},
            "doctest": {"ref": "doctest/2.0", "kind": "test"}}}
        found = sbom.gather(str(root), str(root / "tree"), data, extra=[("stb", "2.30", "stb.txt")])
        assert names(found.libraries) == ["bye 1.0", "hello 1.2.0", "stb 2.30"]
        assert (found.idle, found.unknown) == (["idle"], ["Qt6::Core"])
        when = sbom.date(str(root))
        texts.append((sbom.licenses_text("rocket", "1.0", found.libraries),
                      sbom.cyclonedx("rocket", "1.0", found.libraries, "0.8.0", "application", ["MIT"], when)))
    assert texts[0] == texts[1] and str(tmp_path) not in "".join(texts[0])
    text, bom = texts[0]
    assert "  hello 1.2.0  MIT\n" in text and "  bye 1.0      license not known (no license text)\n" in text
    assert "\nNo license text: the system has none for it.\n" in text and "\nstb's\n" in text
    assert sound(bom)["hello"]["licenses"] == [{"license": {"id": "MIT"}}]
    assert json.loads(bom)["metadata"]["timestamp"] == "2023-11-14T22:13:20Z"
    assert "timestamp" not in json.loads(sbom.cyclonedx("rocket", "1.0", [], "0.8.0"))["metadata"]


# -- in a release ----------------------------------------------------------------

@pytest.fixture
def kit(pk, tmp_path, monkeypatch):
    """(a project's release, its settings file)."""
    for name in ("GITHUB_ACTIONS", "GITLAB_CI", "TF_BUILD", "SOURCE_DATE_EPOCH"):
        monkeypatch.delenv(name, raising=False)
    assert pk("new", "rocket", "--no-git", "--deps=none")[0] == 0
    conf = tmp_path / "rocket" / "scripts" / "helpers" / "release" / "release.conf"
    (tmp_path / "rocket" / "LICENSE").write_text(MIT, encoding="utf-8")

    def make(settings=""):
        conf.write_text(settings + "\n", encoding="utf-8")
        return release.Release(str(tmp_path / "rocket"))
    return make


def test_what_a_release_makes_of_them(kit, monkeypatch):
    for setting, wanted in (("", ["licenses", "sbom"]), ("on", ["licenses", "sbom"]), ("licenses", ["licenses"]),
                            ("sbom", ["sbom"]), ("OFF", [])):
        made = kit(f'PK_RELEASE_THIRD_PARTY="{setting}"' if setting else "")
        assert made.wanted() == wanted
    with pytest.raises(release.Failure):
        kit('PK_RELEASE_THIRD_PARTY="spdx"').wanted()

    asked = []
    monkeypatch.setattr(release.Release, "pk", lambda self, *args, env=None: asked.append(args))
    made = kit()
    stage = os.path.join(made.root, "build", "release", "cross-x86_64-mingw-w64", "stage")
    made.third_party("cross-x86_64-mingw-w64", "Release", stage, {})
    assert asked[0][:4] == ("sbom", "Release", "-x", "x86_64-mingw-w64")
    assert [word.split("=")[0] for word in asked[0][4:]] == ["--shipped", "--output", "--licenses"]
    kit('PK_RELEASE_THIRD_PARTY="OFF"').third_party("linux-x86_64", "Release", stage, {})
    assert len(asked) == 1
    kit('PK_RELEASE_FILES="LICENSE docs/THIRD_PARTY_LICENSES.txt"').third_party("linux-x86_64", "Release", stage, {})
    assert not any(word.startswith("--licenses") for word in asked[1])  # the project has written its own


def test_pack_puts_them_in(kit, tmp_path, capsys):
    made = kit()
    stage = tmp_path / "rocket" / "build" / "release" / "linux-x86_64" / "stage"
    write(stage / "bin" / "rocket", "x")
    write(stage / sbom.LICENSES, "theirs\n")
    write(stage.parent / "sbom.cdx.json", "{}\n")
    dist = tmp_path / "rocket" / "build" / "release" / "dist"
    assert made.cmd_pack(["linux-x86_64"]) == 0
    assert sorted(os.listdir(dist)) == ["rocket-0.0.0-linux-x86_64.cdx.json", "rocket-0.0.0-linux-x86_64.tar.gz"]
    with tarfile.open(dist / "rocket-0.0.0-linux-x86_64.tar.gz") as archive:
        assert "rocket-0.0.0-linux-x86_64/THIRD_PARTY_LICENSES.txt" in archive.getnames()
    shutil.rmtree(dist)
    # a program on its own has no archive they could be in
    made = kit('PK_RELEASE_ARCHIVE="OFF"\nPK_RELEASE_ASSETS="bin/rocket"\nPK_RELEASE_THIRD_PARTY="licenses"')
    assert made.cmd_pack(["linux-x86_64"]) == 0
    assert sorted(os.listdir(dist)) == ["THIRD_PARTY_LICENSES-linux-x86_64.txt", "rocket-linux-x86_64"]

    config = tmp_path / "CPackConfig.cmake"
    config.write_text('set(CPACK_PRE_BUILD_SCRIPTS "/mine.cmake")\n', encoding="utf-8")
    flags = made.with_licenses("linux-x86_64", "DEB", str(config))
    assert flags[0] == "-D" and flags[1].startswith("CPACK_PRE_BUILD_SCRIPTS=/mine.cmake;")
    assert "share/doc/rocket" in read(stage.parent / "licenses-DEB.cmake")
    assert made.with_licenses("macos-armv8", "DragNDrop", str(config)) == []


# -- builds ----------------------------------------------------------------------

def commit(folder, tag="v1.2.0"):
    for command in (["init", "-q"], ["add", "-A"], ["-c", "user.name=T", "-c", "user.email=t@example.com", "-c",
                                                    "commit.gpgsign=false", "commit", "-qm", "x"], ["tag", tag]):
        subprocess.run(["git", *command], cwd=str(folder), check=True)


# fetch: a package, what it fetches itself, a test framework, a copy in the project; all the way into the archive
@pytest.mark.slow
@requires_cmake
@requires_ninja
@requires_git
def test_a_release_of_fetched_sources(pk, tmp_path, monkeypatch):
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("SOURCE_DATE_EPOCH", raising=False)
    for name in ("deep", "hello", "checks", "unused"):
        source = hello_source(tmp_path / "from" / name, name)
        if name != "hello":
            write(source / "LICENSE.txt", MIT.format(name))
    lists = tmp_path / "from" / "hello" / "CMakeLists.txt"
    lists.write_text(read(lists).replace("project(hello", "project(hello VERSION 1.1") + textwrap.dedent(f"""\
        include(FetchContent)
        FetchContent_Declare(deep GIT_REPOSITORY "{(tmp_path / 'from' / 'deep').as_posix()}" GIT_TAG v1.2.0)
        FetchContent_MakeAvailable(deep)
        target_link_libraries(hello INTERFACE deep::deep)
        """), encoding="utf-8")
    for name in ("deep", "hello", "checks", "unused"):
        commit(tmp_path / "from" / name)
    entry = {name: {"fetch": {"git": (tmp_path / "from" / name).as_posix(), "tag": "v1.2.0"}} for name in (
        "hello", "checks", "unused")}
    project = project_with(pk, tmp_path, {"hello": entry["hello"]}, manager="fetch")
    data = deps(project)
    for name, kind in (("checks", "test"), ("unused", "requires")):
        data["packages"][name] = {**data["packages"]["hello"], **entry[name], "ref": f"{name}/1.0", "kind": kind,
                                  "cmake": {"package": name, "targets": [f"{name}::{name}"]}}
    (project / "deps.json").write_text(json.dumps(data, indent=2), encoding="utf-8")
    write(project / "third_party" / "tiny" / "LICENSE", "Tiny's own license\n")
    write(project / "third_party" / "tiny" / "tiny.hpp", "#pragma once\n")
    apps = project / "apps" / "CMakeLists.txt"
    apps.write_text(read(apps) + "target_include_directories(rocket_app PRIVATE\n"
                    '  "${PROJECT_SOURCE_DIR}/third_party/tiny")\n', encoding="utf-8")
    tests = project / "tests" / "CMakeLists.txt"
    tests.write_text(read(tests) + "\nadd_library(more_tests INTERFACE)\npk_deps_find(checks)\n"
                     "target_link_libraries(more_tests INTERFACE checks::checks)\n", encoding="utf-8")
    write(project / "LICENSE", MIT.format("me"))
    conf = project / "scripts" / "helpers" / "release" / "release.conf"
    write(project / "hello-license.txt", "hello's license, from its homepage\n")

    code, out = pk("sbom", "release", "--tests", cwd=project)
    assert code == 2 and "PK103" in out, out
    code, out = pk("sbom", "release", cwd=project)
    assert code == 0 and "warning: no license text for hello 1.2.0: its source has no LICENSE" in out, out
    assert "left out, nothing links them: unused" in out and "checks" not in out, out
    components = sound(read(project / "build" / "rocket-0.0.0.cdx.json"))
    assert sorted(components) == ["deep", "hello", "tiny"], out
    text = read(project / "build" / "THIRD_PARTY_LICENSES.txt")
    assert "Copyright (c) 2026 deep" in text and "Tiny's own license" in text and str(tmp_path) not in text, text
    assert "  hello 1.2.0  license not known (no license text)\n" in text, text

    target = next((record[0] for record in release.targets.RECORDS if record[1] == "native"
                   and release.targets.runnable(record[0], str(project))), "")
    if not target:
        return
    conf.write_text('PK_RELEASE_TESTS="OFF"\nPK_RELEASE_LICENSE_FILES="hello=hello-license.txt"\n', encoding="utf-8")
    for step in ("stage", "pack"):
        code, out = pk("release", step, target, cwd=project)
        assert code == 0, out
    dist = project / "build" / "release" / "dist"
    assert sorted(sound(read(dist / f"rocket-0.0.0-{target}.cdx.json"))) == ["deep", "hello", "tiny"]
    shipped = read(project / "build" / "release" / target / "stage" / "THIRD_PARTY_LICENSES.txt")
    assert "hello's license, from its homepage" in shipped and "No license text" not in shipped, shipped


# vcpkg: from the tree its toolchain installs into while CMake configures
@pytest.mark.slow
@requires_cmake
@requires_ninja
def test_a_build_with_vcpkg(pk, tmp_path, monkeypatch):
    root = tmp_path / "vcpkg"
    kept = tmp_path / "installed"
    vcpkg_tree(kept)
    for name in ("libpng", "doctest"):
        hello_config(kept / "x64-linux", name)
    write(root / "scripts" / "buildsystems" / "vcpkg.cmake", textwrap.dedent(f"""\
        set(VCPKG_TOOLCHAIN ON)
        set(VCPKG_TARGET_TRIPLET x64-linux CACHE STRING "")
        set(VCPKG_INSTALLED_DIR "${{CMAKE_BINARY_DIR}}/vcpkg_installed" CACHE PATH "")
        if(NOT CMAKE_BINARY_DIR MATCHES "CMakeScratch")
          file(COPY "{kept.as_posix()}/" DESTINATION "${{VCPKG_INSTALLED_DIR}}")
        endif()
        list(APPEND CMAKE_PREFIX_PATH "${{VCPKG_INSTALLED_DIR}}/x64-linux")
        """))
    (root / "ports").mkdir()
    monkeypatch.setenv("VCPKG_ROOT", str(root))
    monkeypatch.setenv("PK_VCPKG_BASELINE", "none")
    project = project_with(pk, tmp_path, {"libpng": {}}, manager="vcpkg")
    code, out = pk("sbom", "--licenses=here/theirs.txt", cwd=project)
    assert code == 0 and "warning: no license text for libpng: vcpkg has no copyright file for it" in out, out
    text = read(project / "here" / "theirs.txt")
    assert "  libpng  license not known (no license text)\n" in text, text
    assert "No license text: vcpkg has no copyright file for it." in text, text
    assert "doctest" not in text, text
    assert not (project / "build" / "rocket-0.0.0.cdx.json").exists()  # only what was asked for
    apps = project / "apps" / "CMakeLists.txt"
    apps.write_text(read(apps).replace("DEPS libpng", ""), encoding="utf-8")
    code, out = pk("sbom", "--licenses=here/theirs.txt", cwd=project)
    assert code == 0 and "rocket links no libraries of others" in out and "nothing links them: libpng" in out, out
    assert not (project / "here" / "theirs.txt").exists()


CONAN_PACKAGE = """\
import os
from conan import ConanFile
from conan.tools.files import save
class Recipe(ConanFile):
    name, version, license = "{name}", "1.0", {license}
    package_type = "header-library"
    homepage = "https://{name}.example"
    def requirements(self):
        for each in {needs}: self.requires(each + "/1.0", transitive_headers=True)
    def build_requirements(self):
        for each in {tools}: self.tool_requires(each + "/1.0")
    def package(self):
        save(self, os.path.join(self.package_folder, "include", self.name + ".hpp"),
             "constexpr int " + self.name + "_answer() {{ return 42; }}\\n")
        if self.name != "bye":
            save(self, os.path.join(self.package_folder, "licenses", "LICENSE"), "The license of " + self.name)
    def package_id(self): self.info.clear()
"""


# Conan: the graph and the packages' licenses/ folders, without a remote; and the project's own package
@pytest.mark.slow
@requires_cmake
@requires_ninja
@pytest.mark.skipif(shutil.which("conan") is None, reason="needs conan")
def test_a_build_with_conan(pk, tmp_path, monkeypatch):
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.setenv("CONAN_HOME", str(tmp_path / "conan home"))
    for command in (["profile", "detect"], ["remote", "disable", "*"]):
        subprocess.run(["conan", *command], check=True, capture_output=True)
    for name, license_, needs, tools in (("gen", '"GPL-3.0-only"', [], []), ("bye", '("Zlib", "MIT")', [], []),
                                         ("hello", '"BSL-1.0"', ["bye"], ["gen"]), ("checks", '"MIT"', [], [])):
        write(tmp_path / name / "conanfile.py", CONAN_PACKAGE.format(name=name, license=license_, needs=needs,
                                                                     tools=tools))
        subprocess.run(["conan", "export", str(tmp_path / name)], check=True, capture_output=True)
    project = project_with(pk, tmp_path, {"hello": {}}, manager="conan")
    data = deps(project)
    data["packages"]["checks"] = {"ref": "checks/1.0", "kind": "test", "cmake": {
        "package": "checks", "targets": ["checks::checks"]}}
    (project / "deps.json").write_text(json.dumps(data, indent=2), encoding="utf-8")
    write(project / "CMakeUserPresets.json", '{"version": 4}\n')
    write(project / "LICENSE", "Rocket's license\n")
    assert pk("dep", "lock", cwd=project)[0] == 0
    code, out = pk("sbom", cwd=project)
    assert code == 0 and "warning: no license text for bye 1.0: its Conan package has no licenses folder" in out, out
    components = sound(read(project / "build" / "rocket-0.0.0.cdx.json"))
    assert sorted(components) == ["bye", "hello"] and components["bye"]["purl"] == "pkg:conan/bye@1.0"
    assert components["hello"]["externalReferences"] == [{"type": "website", "url": "https://hello.example"}]
    assert "The license of hello" in read(project / "build" / "THIRD_PARTY_LICENSES.txt")
    assert read(project / "CMakeUserPresets.json") == '{"version": 4}\n'
    assert not (project / "build" / "pk-graph").exists()

    monkeypatch.setenv("PK_TEST_SOURCE", "")
    code, out = pk("package", "create", "--test-folder=", cwd=project)
    assert code == 0, out
    made = [path for path in (tmp_path / "conan home" / "p").rglob("licenses/THIRD_PARTY_LICENSES.txt")
            if (path.parent.parent / "conaninfo.txt").is_file()]
    assert len(made) == 1 and "  bye 1.0    Zlib, MIT (no license text)\n" in read(made[0]), out
    assert read(made[0].parent / "LICENSE") == "Rocket's license\n"
    assert not (project / "build" / "pk-licenses.json").exists()
    conf = project / "scripts" / "helpers" / "package" / "package.conf"
    conf.write_text(read(conf) + '\nPK_THIRD_PARTY="OFF"\n', encoding="utf-8")
    code, out = pk("package", "create", "--dry-run", cwd=project)
    assert code == 0 and "conan install" not in out, out


# A static library inside a shared one: Conan leaves it out, and its license is needed all the same
def test_a_package_conan_leaves_out(pk, tmp_path, monkeypatch):
    assert pk("new", "rocket", "--no-git", "--deps=none")[0] == 0
    inside = {"name": "ssl", "ref": "ssl/3.0#abc", "version": "3.0", "package_id": "1", "context": "host",
              "license": "Apache-2.0", "package_folder": None, "dependencies": {}}
    graph = {"graph": {"nodes": {
        "0": {"dependencies": {"1": {"direct": True}, "2": {"direct": False}, "3": {"direct": True, "test": True},
                               "4": {"direct": True, "build": True}}},
        "1": {"name": "curl", "version": "8.0", "license": ["curl"], "package_folder": str(tmp_path / "curl"),
              "dependencies": {"2": {"direct": True}, "4": {"direct": True, "build": True}}},
        "2": inside, "3": {"name": "catch2"}, "4": {"name": "cmake"}}}}
    write(tmp_path / "ssl" / "licenses" / "LICENSE", "ssl's")
    asked = []

    def ask(self, argv, cwd, live=False):
        asked.append(argv)
        if "--requires=ssl/3.0" in argv:
            return {"graph": {"nodes": {"0": {}, "1": {"name": "ssl", "package_folder": str(tmp_path / "ssl")}}}}, ""
        return json.loads(json.dumps(graph)), ""

    monkeypatch.setattr(package.Package, "ask", ask)
    monkeypatch.setattr(package, "capture", lambda argv: (1, ""))
    made = package.Package(str(tmp_path / "rocket"))
    argv = [*made.conan_args("install", "Release", ["-pr:a", "default"], []), "-s", "&:compiler.cstd=17", "-o",
            "shared=True"]
    found = sbom.from_conan(made.graph(argv))
    assert [(each.label, bool(each.texts), each.direct) for each in found] == [
        ("curl 8.0", False, True), ("ssl 3.0", True, False)]
    assert asked[1][2:7] == ["--requires=ssl/3.0", "-pr:a", "default", "-s", "build_type=Release"], asked[1]
    assert "-o" not in asked[1] and "--build=never" in asked[1]
