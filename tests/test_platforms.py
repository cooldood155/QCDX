"""Area of the newer platforms and of packaging: the cross targets for musl,
WebAssembly, Android and iOS, FreeBSD and Alpine as build machines, CPack's
installers in 'release.py pack', and the Homebrew and winget manifests."""

import hashlib
import json
import os
import shutil
import sys
import tarfile
import zipfile

import pytest

from conftest import ROOT, requires_cmake
from test_managers import read, requires_ninja

sys.path.insert(0, str(ROOT / "cmake" / "projectkit" / "scripts"))

from pklib import common, release, targets, tools  # noqa: E402

NEW = ("x86_64-linux-musl", "aarch64-linux-musl", "wasm32-emscripten", "aarch64-linux-android", "arm64-apple-ios")


# Each new cross target: a profile, its toolchain file, 4 presets of each kind, and a verify/release record
@pytest.mark.parametrize("name", NEW)
def test_cross_target_is_complete(name):
    profile = read(ROOT / "template" / "profiles" / name)
    assert f'"{name}.cmake"' in profile and "include(standards)" in profile
    assert (ROOT / "template" / "cmake" / "toolchains" / f"{name}.cmake").is_file()
    presets = json.loads(read(ROOT / "template" / "CMakePresets.json"))
    for kind in ("configurePresets", "buildPresets", "workflowPresets"):
        names = [preset["name"] for preset in presets[kind]]
        assert all(f"{name}-{t}" in names for t in ("debug", "release", "relwithdebinfo", "minsizerel")), kind
    configure = next(p for p in presets["configurePresets"] if p["name"] == f"{name}-release")
    assert configure["inherits"] == "cross-base" and configure["toolchainFile"].endswith(
        "-release/generators/conan_toolchain.cmake")
    assert targets.record(f"cross-{name}") is not None and f"cross-{name}" in release.RUNNERS


# The folder each profile's build_folder_vars makes is the one its presets point at
@pytest.mark.parametrize("name, folder", [
    ("x86_64-linux-musl", "linux-x86_64-musl"), ("aarch64-linux-musl", "linux-armv8-musl"),
    ("wasm32-emscripten", "emscripten-wasm"), ("aarch64-linux-android", "android-armv8"),
    ("arm64-apple-ios", "ios-armv8"),
])
def test_cross_folders_match(name, folder):
    presets = read(ROOT / "template" / "CMakePresets.json")
    assert f"/build/{folder}-debug/generators/conan_toolchain.cmake" in presets
    assert f"build/{folder}-release/generators" in read(ROOT / "template" / "profiles" / name)


# musl: user.pk:libc in every package ID, natively (Alpine) too
def test_musl_keeps_glibc_binaries_out():
    for name in ("x86_64-linux-musl", "aarch64-linux-musl"):
        text = read(ROOT / "template" / "profiles" / name)
        assert 'user.pk:libc=musl\ntools.info.package_id:confs=["user.pk:libc"]' in text
        assert '"const.musl"' in text
    native = read(ROOT / "template" / "profiles" / "native")
    assert 'detect_api.detect_libc()[0] == "musl"' in native and "user.pk:libc=musl" in native


# FreeBSD is a host of its own; install hints follow the Linux distribution
def test_hosts_and_distros(tmp_path, monkeypatch):
    monkeypatch.setattr(common.platform, "system", lambda: "FreeBSD")
    assert common.host_platform() == "freebsd"
    for text, family in (('ID=alpine\n', "alpine"), ('ID="rocky"\nID_LIKE="rhel centos fedora"\n', "rhel"),
                         ('ID=linuxmint\nID_LIKE="ubuntu debian"\n', "debian"), ('ID=endeavouros\nID_LIKE=arch\n',
                                                                                   "arch"),
                         ('ID="opensuse-tumbleweed"\n', "suse"), ('ID=nixos\n', "nixos"), ('ID=slackware\n', "")):
        path = tmp_path / "os-release"
        path.write_text(text, encoding="utf-8")
        assert common.linux_distro(str(path)) == family, text
    assert common.linux_distro(str(tmp_path / "missing")) == ""


# A Homebrew formula per OS and CPU, from the release's .tar.gz archives
def test_homebrew_formula():
    text = release.homebrew_formula("my_rocket", "1.2.0", 'A "fast" rocket', "https://example.com", "MIT", {
        "my_rocket-1.2.0-macos-armv8.tar.gz": ("https://dl/m.tar.gz", "a" * 64),
        "my_rocket-1.2.0-linux-x86_64.tar.gz": ("https://dl/l.tar.gz", "b" * 64),
        "my_rocket-1.2.0-windows-ucrt64.zip": ("https://dl/w.zip", "c" * 64),
    })
    assert text.startswith("class MyRocket < Formula\n") and release.formula_name("my_rocket") == "my-rocket"
    assert "desc \"A 'fast' rocket\"" in text and 'license "MIT"' in text and 'version "1.2.0"' in text
    assert "  on_macos do\n    on_arm do\n      url \"https://dl/m.tar.gz\"\n      sha256 \"" + "a" * 64 in text
    assert "  on_linux do\n    on_intel do\n      url \"https://dl/l.tar.gz\"" in text
    assert "w.zip" not in text and 'prefix.install Dir["*"]' in text
    assert release.homebrew_formula("x", "1", "", "", "", {"x-1-windows-ucrt64.zip": ("u", "d")}) == ""


# winget's three manifests: portable programs from the zip's bin/, one installer per architecture
def test_winget_manifests(tmp_path):
    archive = tmp_path / "rocket-1.2.0-windows-ucrt64.zip"
    with zipfile.ZipFile(archive, "w") as handle:
        handle.writestr("rocket-1.2.0-windows-ucrt64/bin/rocket.exe", b"MZ")
        handle.writestr("rocket-1.2.0-windows-ucrt64/bin/librocket.dll", b"MZ")
        handle.writestr("rocket-1.2.0-windows-ucrt64/share/doc.txt", b"x")
    programs = release.zip_programs(str(archive))
    assert programs == ["rocket-1.2.0-windows-ucrt64\\bin\\rocket.exe"]
    files = release.winget_manifests("rocket", "1.2.0", "Evan R", "It's a rocket", "MIT", "https://example.com", {
        archive.name: ("https://dl/x64.zip", "ab" * 32, programs),
        "rocket-1.2.0-windows-clangarm64.zip": ("https://dl/arm.zip", "cd" * 32, programs),
    })
    folder = "e/EvanR/rocket/1.2.0"
    assert sorted(files) == [f"{folder}/EvanR.rocket.installer.yaml", f"{folder}/EvanR.rocket.locale.en-US.yaml",
                             f"{folder}/EvanR.rocket.yaml"]
    installer = files[f"{folder}/EvanR.rocket.installer.yaml"]
    assert "PackageIdentifier: EvanR.rocket\nPackageVersion: 1.2.0\n" in installer
    assert "InstallerType: zip\nNestedInstallerType: portable\n" in installer
    assert "  - RelativeFilePath: rocket-1.2.0-windows-ucrt64\\bin\\rocket.exe\n    PortableCommandAlias: rocket\n" \
        in installer
    assert "  - Architecture: x64\n    InstallerUrl: https://dl/x64.zip\n    InstallerSha256: " + "AB" * 32 in installer
    assert "  - Architecture: arm64\n" in installer and installer.endswith("ManifestVersion: 1.9.0\n")
    locale = files[f"{folder}/EvanR.rocket.locale.en-US.yaml"]
    assert "Publisher: Evan R\n" in locale and "ShortDescription: 'It''s a rocket'\n" in locale
    assert "# yaml-language-server: $schema=https://aka.ms/winget-manifest.defaultLocale.1.9.0.schema.json" in locale
    assert release.winget_manifests("r", "1", "p", "d", "MIT", "h", {}) == {}


# release.py manifests: from build/release/dist, for the release on OWNER/NAME
def test_manifests_command(pk, tmp_path):
    assert pk("new", "rocket", "--no-git", "--deps=none")[0] == 0
    project = tmp_path / "rocket"
    dist = project / "build" / "release" / "dist"
    dist.mkdir(parents=True)
    with tarfile.open(dist / "rocket-0.0.0-linux-x86_64.tar.gz", "w:gz") as handle:
        handle.add(str(project / "README.md"), arcname="rocket-0.0.0-linux-x86_64/README.md")
    digest = hashlib.sha256((dist / "rocket-0.0.0-linux-x86_64.tar.gz").read_bytes()).hexdigest()
    script = project / "scripts" / "release.py"
    import subprocess

    env = dict(os.environ, PK_REPO_ROOT=str(project), NO_COLOR="1", GITHUB_REPOSITORY="", PK_RELEASES_REPO="")
    result = subprocess.run([sys.executable, str(script), "manifests", "--tag=v0.0.0"], cwd=str(project), env=env,
                            capture_output=True, text=True)
    assert result.returncode != 0 and "--repository=OWNER/NAME" in result.stdout + result.stderr
    result = subprocess.run([sys.executable, str(script), "manifests", "--tag=v0.0.0", "--repository=me/rocket"],
                            cwd=str(project), env=env, capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
    formula = read(project / "build" / "release" / "manifests" / "homebrew" / "rocket.rb")
    assert "https://github.com/me/rocket/releases/download/v0.0.0/rocket-0.0.0-linux-x86_64.tar.gz" in formula
    assert digest in formula


# pk_enable_cpack's installer defaults, and a DEB from 'release.py pack' named like the archive
@pytest.mark.slow
@requires_cmake
@requires_ninja
def test_pack_makes_a_deb(pk, tmp_path):
    assert pk("new", "rocket", "--no-git", "--deps=none")[0] == 0
    project = tmp_path / "rocket"
    (project / "LICENSE").write_text("MIT License\n", encoding="utf-8")
    conf = project / "scripts" / "helpers" / "release" / "release.conf"
    conf.write_text(read(conf) + 'PK_RELEASE_INSTALLERS="DEB RPM WIX"\nPK_RELEASE_TESTS="OFF"\n', encoding="utf-8")
    import subprocess

    env = dict(os.environ, PK_REPO_ROOT=str(project), NO_COLOR="1", PK_HOME=str(tmp_path / "pk-home"))
    script = str(project / "scripts" / "release.py")
    target = "linux-x86_64" if sys.platform.startswith("linux") else None
    if target is None or common.host_arch() != "x86_64":
        pytest.skip("a DEB from a Linux x86_64 build")
    result = subprocess.run([sys.executable, script, "stage", target], cwd=str(project), env=env,
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
    result = subprocess.run([sys.executable, script, "pack", target], cwd=str(project), env=env,
                            capture_output=True, text=True)
    out = result.stdout + result.stderr
    if shutil.which("rpmbuild"):
        assert result.returncode == 0, out
        assert (project / "build" / "release" / "dist" / f"rocket-0.0.0-{target}.rpm").is_file()
    else:
        assert result.returncode != 0 and "RPM, which needs rpmbuild" in out, out
    conf.write_text(read(conf).replace('"DEB RPM WIX"', '"DEB WIX"'), encoding="utf-8")
    result = subprocess.run([sys.executable, script, "pack", target], cwd=str(project), env=env,
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
    deb = project / "build" / "release" / "dist" / f"rocket-0.0.0-{target}.deb"
    assert deb.is_file() and deb.read_bytes().startswith(b"!<arch>\n")
    assert not list((project / "build" / "release" / "dist").glob("*.msi"))  # WIX is for Windows targets
    cache = read(project / "build" / "native-release" / "CPackConfig.cmake")
    assert 'set(CPACK_DEBIAN_PACKAGE_ARCHITECTURE "amd64")' in cache
    assert 'set(CPACK_PACKAGE_CONTACT "rocket maintainers")' in cache
    assert "CPACK_WIX_UPGRADE_GUID" in cache and "pk-cpack/LICENSE.txt" in cache


# While macOS scans the files hdiutil packs, that fails with 'Resource busy'
@pytest.mark.parametrize("failures", [0, 2, 3])
def test_a_dmg_gets_three_tries(pk, tmp_path, monkeypatch, failures):
    assert pk("new", "rocket", "--no-git", "--deps=none")[0] == 0
    conf = tmp_path / "rocket" / "scripts" / "helpers" / "release" / "release.conf"
    conf.write_text(read(conf) + 'PK_RELEASE_INSTALLERS="DragNDrop"\n', encoding="utf-8")
    tree, dist = tmp_path / "tree", tmp_path / "dist"
    tree.mkdir()
    dist.mkdir()
    (tree / "CPackConfig.cmake").touch()
    runs = []

    def cpack(argv, cwd):
        runs.append(argv)
        if len(runs) <= failures:
            return 1
        open(os.path.join(argv[-1], "rocket.dmg"), "wb").close()
        return 0

    monkeypatch.setattr(release, "run", cpack)
    monkeypatch.setattr(release, "have", lambda program: True)
    monkeypatch.setattr(release.Release, "build_tree", lambda self, target, build_type: str(tree))
    kit = release.Release(str(tmp_path / "rocket"))
    if failures == 3:
        with pytest.raises(release.Failure):
            kit.installers("macos-armv8", str(dist))
    else:
        assert kit.installers("macos-armv8", str(dist)) == [str(dist / "rocket-0.0.0-macos-armv8.dmg")]
    assert len(runs) == min(failures + 1, 3)


# ConanCenter's cmake recipe downloads Kitware's builds, which FreeBSD has none of:
# the template's recipe leaves it out there, the CMake on PATH builds the packages
def test_template_recipe_skips_cmake_tool_on_freebsd(monkeypatch):
    import importlib.util
    import types

    # the recipe only needs these names to load, not Conan itself
    for name, names in (("conan", ["ConanFile"]), ("conan.tools", []),
                        ("conan.tools.cmake", ["cmake_layout", "CMake", "CMakeDeps", "CMakeToolchain"]),
                        ("conan.tools.files", ["save", "load"])):
        module = types.ModuleType(name)
        for attribute in names:
            setattr(module, attribute, type(attribute, (), {}))
        monkeypatch.setitem(sys.modules, name, module)
    spec = importlib.util.spec_from_file_location("pk_template_recipe", ROOT / "template" / "conanfile.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    recipe = module.QcdxRecipe
    packages = json.loads(read(ROOT / "template" / "deps.json"))["packages"]
    assert packages["cmake"] == {**packages["cmake"], "ref": "cmake/[>=3.30 <5]", "kind": "tool"}
    want_tests = [dep["ref"] for dep in packages.values() if dep.get("kind") == "test"]
    for system, want_tools in (("Linux", ["cmake/[>=3.30 <5]"]), ("Macos", ["cmake/[>=3.30 <5]"]),
                               ("Windows", ["cmake/[>=3.30 <5]"]), ("FreeBSD", [])):
        tools, tests = [], []
        fake = types.SimpleNamespace(recipe_folder=str(ROOT / "template"),
                                     settings_build=types.SimpleNamespace(os=system),
                                     tool_requires=tools.append, test_requires=tests.append)
        fake._pk_deps = lambda fake=fake: recipe._pk_deps(fake)
        recipe.build_requirements(fake)
        assert (tools, tests) == (want_tools, want_tests), system


# FreeBSD: every recipe's tool_requires on cmake (catch2's too) takes the CMake pk uses, through the
# profile's [platform_tool_requires]; conan.lock keeps pinning the rest
@pytest.mark.skipif(sys.platform == "win32", reason="the stand-in cmake is a shell script")
def test_platform_cmake_on_freebsd_only(tmp_path, monkeypatch):
    from pklib import pk as pkmod
    from pklib import tools

    (tmp_path / "bin").mkdir()
    (tmp_path / "bin" / "cmake").write_text("#!/bin/sh\necho 'cmake version 3.31.12'\n", encoding="utf-8")
    (tmp_path / "bin" / "cmake").chmod(0o755)
    monkeypatch.setenv("PK_CMAKE", str(tmp_path / "bin" / "cmake"))
    monkeypatch.setattr(common, "_VERSIONS", {})
    tools.lookup.cache_clear()
    try:
        for system, want in (("freebsd", "3.31.12"), ("linux", ""), ("macos", ""), ("windows", "")):
            monkeypatch.setattr(pkmod, "host_platform", lambda system=system: system)
            assert pkmod.platform_cmake() == want, system
    finally:
        tools.lookup.cache_clear()


@pytest.mark.skipif(shutil.which("conan") is None, reason="needs conan")
def test_native_profile_platform_cmake(tmp_path, monkeypatch):
    import subprocess

    monkeypatch.setenv("CONAN_HOME", str(tmp_path / "conan-home"))
    subprocess.run(["conan", "profile", "detect", "--force"], capture_output=True, check=True)
    native = str(ROOT / "template" / "profiles" / "native")
    monkeypatch.delenv("PK_CMAKE_VERSION", raising=False)
    shown = subprocess.run(["conan", "profile", "show", "-pr:a", native], capture_output=True, text=True)
    assert shown.returncode == 0 and "platform_tool_requires" not in shown.stdout, shown.stdout + shown.stderr
    monkeypatch.setenv("PK_CMAKE_VERSION", "3.31.12")
    shown = subprocess.run(["conan", "profile", "show", "-pr:a", native], capture_output=True, text=True)
    host = shown.stdout.split("Build profile")[0]
    assert shown.returncode == 0 and "[platform_tool_requires]\ncmake/3.31.12" in host, shown.stdout + shown.stderr


@pytest.mark.skipif(shutil.which("conan") is None, reason="needs conan")
def test_conan_install_partial_lock_with_platform_cmake(pk, tmp_path, monkeypatch):
    from pklib import package

    assert pk("new", "rocket", "--no-git", "--tests=none")[0] == 0
    project = str(tmp_path / "rocket")
    for name in ("PK_REPO_ROOT", "PK_TEST_SOURCE"):  # package.main sets them for its own run: put back after
        monkeypatch.setenv(name, "")
    for version, partial in (("", False), ("3.31.12", True)):
        seen = []
        if version:
            monkeypatch.setenv("PK_CMAKE_VERSION", version)
        else:
            monkeypatch.delenv("PK_CMAKE_VERSION", raising=False)
        assert package.main(["install"], project, runner=lambda argv: seen.append(argv) or 0) == 0
        assert seen and all(("--lockfile-partial" in argv) == partial for argv in seen), seen


# A cross target is ready when all of its toolchain is here: the C++ compiler too, an NDK, an iOS SDK
def test_cross_targets_that_are_ready(tmp_path, monkeypatch):
    programs = tmp_path / "bin"
    programs.mkdir()
    monkeypatch.setenv("PATH", str(programs))
    for name in targets.NDK:
        monkeypatch.delenv(name, raising=False)
    suffix = ".exe" if os.name == "nt" else ""

    def program(name):
        (programs / (name + suffix)).write_text("#!/bin/sh\nexit 1\n")
        (programs / (name + suffix)).chmod(0o755)

    def missing(name):
        tools.lookup.cache_clear()
        return targets.missing_compiler(f"cross-{name}", next(entry[5] for entry in targets.RECORDS
                                                              if entry[0] == f"cross-{name}"))

    assert missing("x86_64-linux-musl") == "x86_64-linux-musl-gcc not on PATH"
    program("x86_64-linux-musl-gcc")
    assert missing("x86_64-linux-musl") == "x86_64-linux-musl-g++ not on PATH (x86_64-linux-musl-gcc is there)"
    program("x86_64-linux-musl-g++")
    assert missing("x86_64-linux-musl") == ""
    program("aarch64-alpine-linux-musl-gcc")
    program("aarch64-alpine-linux-musl-g++")
    assert missing("aarch64-linux-musl") == ""
    program("aarch64-w64-mingw32-clang")
    assert missing("aarch64-mingw-llvm-w64").startswith("aarch64-w64-mingw32-clang++ not on PATH")
    assert missing("aarch64-linux-android") == "no Android NDK (ANDROID_NDK_HOME names its folder)"
    monkeypatch.setenv("ANDROID_NDK_ROOT", str(tmp_path))
    assert missing("aarch64-linux-android") == f"no Android NDK in {tmp_path} (ANDROID_NDK_ROOT)"
    (tmp_path / "build" / "cmake").mkdir(parents=True)
    (tmp_path / "build" / "cmake" / "android.toolchain.cmake").write_text("")
    assert missing("aarch64-linux-android") == ""
    program("xcrun")  # the Command Line Tools' own, without the SDK
    assert missing("arm64-apple-ios") == "no iOS SDK: it comes with Xcode"
