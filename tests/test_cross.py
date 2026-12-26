"""'pk cross' and 'pk presets': the cross targets a project has, what runs their programs here, and
what the CMake presets are called."""

import json
import re
import shutil
import subprocess
import sys

import pytest

from conftest import ROOT, requires_cmake

sys.path.insert(0, str(ROOT / "cmake" / "projectkit" / "scripts"))

from pklib import ci, crosses, emulators, presets, targets  # noqa: E402

TEMPLATE = (ROOT / "template" / "CMakePresets.json").read_text(encoding="utf-8")
PATTERNS = ("[{target}-]{type}", "{os}-{arch}-{compiler}-{type}", "{os}-{arch}-{type}", "{type}.{target}",
            "{project}-{target}-{type}", "{os}_{arch}[_{compiler}]_{type}")


def named(pattern=presets.DEFAULT):
    return presets.Names(pattern, "rocket", crosses.find)


def names(text, kind="configurePresets"):
    return [preset["name"] for preset in json.loads(text)[kind]]


# The template's files are what 'pk cross add' writes
@pytest.mark.parametrize("name", crosses.STANDARD)
def test_template_is_what_pk_cross_writes(name):
    cross = crosses.find(name)
    profile = (ROOT / "template" / "profiles" / name).read_text(encoding="utf-8")
    toolchain = (ROOT / "template" / "cmake" / "toolchains" / f"{name}.cmake").read_text(encoding="utf-8")
    assert crosses.profile(cross, "QCDX") == profile
    assert crosses.toolchain(cross, "QCDX") == toolchain


# Every target taken out and put back: the same file
def test_presets_of_cross_targets_come_and_go():
    text = TEMPLATE
    for name in crosses.STANDARD:
        text = presets.remove_cross(text, name, named())
    assert not [name for name in names(text) if name.startswith(crosses.STANDARD)]
    for name in crosses.STANDARD:
        text = presets.add_cross(text, crosses.find(name), named())
    assert text == TEMPLATE


@pytest.mark.parametrize("name", crosses.MORE)
def test_the_others_are_complete(name):
    cross = crosses.find(name)
    profile, toolchain = crosses.profile(cross, "ROCKET"), crosses.toolchain(cross, "ROCKET")
    assert "@" not in re.sub(r"^#.*", "", profile, flags=re.MULTILINE), profile
    assert "@" not in re.sub(r"^#.*", "", toolchain, flags=re.MULTILINE), toolchain
    assert f"os={cross.system}\n" in profile and f"arch={cross.arch}\n" in profile
    text = presets.add_cross(TEMPLATE, cross, named())
    release = next(each for each in json.loads(text)["configurePresets"] if each["name"] == f"{name}-release")
    assert f"/build/{cross.folder}-release/generators/" in release["toolchainFile"]
    assert f"build/{cross.folder}-release/generators" in profile
    assert targets.record(f"cross-{name}")[1] == "cross"


# Two targets with one folder would overwrite each other's packages
def test_no_two_targets_share_a_folder():
    folders = [crosses.find(name).folder for name in crosses.KNOWN]
    assert len(set(folders)) == len(folders)


@pytest.mark.parametrize("name", ["arm-linux-gnu", "sparc-linux-gnu", "x86_64-linux-gnueabihf", "aarch64-mingw-w64",
                                  "armv7a-linux-android", "x86_64-linux-androideabi", "native", ""])
def test_names_that_are_none(name):
    assert crosses.find(name) is None


@pytest.mark.parametrize("word, name", [("win32", "i686-mingw-w64"), ("raspberry-pi", "arm-linux-gnueabihf"),
                                        ("aarch64", "aarch64-linux-gnu"), ("aarch64-linux-gun", "aarch64-linux-gnu")])
def test_a_name_that_was_meant(word, name):
    assert crosses.suggestions(word)[0] == name


# -- the presets' names ---------------------------------------------------------------

def check(text):
    data = json.loads(text)
    configure = {preset["name"]: preset for preset in data["configurePresets"]}
    for kind in presets.SECTIONS:
        assert len(set(names(text, kind))) == len(names(text, kind)), kind
    for kind in ("buildPresets", "testPresets"):
        for preset in data[kind]:
            assert not configure[preset["configurePreset"]].get("hidden"), preset
    for preset in data["workflowPresets"]:
        assert {step["name"] for step in preset["steps"]} == {preset["name"]}, preset


# Any pattern, by way of any other, and back: not one character differs
@pytest.mark.parametrize("pattern", PATTERNS)
def test_presets_get_their_old_names_back(pattern):
    folders = crosses.conan_folders()
    text = presets.rename(TEMPLATE, named(), named(pattern), crosses.STANDARD, folders)
    check(text)
    assert presets.pattern_of(text) == pattern
    for other in PATTERNS:
        between = presets.rename(text, named(pattern), named(other), crosses.STANDARD, folders)
        check(between)
        assert presets.rename(between, named(other), named(), crosses.STANDARD, folders) == TEMPLATE, other


@pytest.mark.parametrize("pattern, why", [
    ("{x}-{type}", "{x} is not one of"), ("{os}-{type}", "it needs {target}"), ("{target}", "it needs {type}"),
    ("a b{target}{type}", "letters, digits"), ("{target}[-{type}]", "it needs {type}"), ("[{target}{type}", "[ ]")])
def test_patterns_that_are_none(pattern, why):
    assert why in presets.problem(pattern)


# Conan writes to build/Debug, and Windows and macOS don't tell it from build/debug
def test_a_preset_called_like_conans_folder():
    text = presets.rename(TEMPLATE, named(), named("[{target}-]{type}"), crosses.STANDARD, crosses.conan_folders())
    debug = next(each for each in json.loads(text)["configurePresets"] if each["name"] == "debug")
    assert debug["binaryDir"] == "${sourceDir}/build/cmake-${presetName}"
    for pattern in PATTERNS:
        text = presets.rename(TEMPLATE, named(), named(pattern), crosses.STANDARD, crosses.conan_folders())
        taken = {folder.lower() for folder in crosses.conan_folders()} | {
            "debug", "release", "relwithdebinfo", "minsizerel"}
        for preset in json.loads(text)["configurePresets"]:
            if preset["name"].lower() in taken and not preset.get("hidden"):
                assert "cmake-" in preset.get("binaryDir", ""), (pattern, preset["name"])


# -- the commands -----------------------------------------------------------------------

def test_new_with_targets_and_names_of_its_own(pk, tmp_path):
    code, out = pk("new", "rocket", "--vcs=none", "--deps=none", "--ci=github,gitlab,azure", "--ide=vscode",
                   "--cross=arm-linux-gnueabihf,x86_64-linux-musl", "--presets={os}-{arch}-{compiler}-{type}")
    assert code == 0, out
    project = tmp_path / "rocket"
    text = (project / "CMakePresets.json").read_text(encoding="utf-8")
    check(text)
    assert {"linux-x86_64-gcc-debug", "windows-x86_64-gcc-release", "linux-x86_64-musl-debug"} <= set(names(text))
    assert (project / "profiles" / "arm-linux-gnueabihf").is_file()
    assert (project / "cmake" / "toolchains" / "x86_64-linux-musl.cmake").is_file()
    assert not (project / "profiles" / "x86_64-mingw-w64").exists()
    for path, native in ((".github/workflows/verify.yml", "{ target: linux-x86_64, "),
                         (".gitlab-ci.yml", "[linux-x86_64]"),
                         ("azure-pipelines.yml", "linux: { image: ubuntu-24.04, target: native }")):
        text = (project / path).read_text(encoding="utf-8")
        assert native in text and "cross-x86_64-mingw-w64" not in text, path
    launch = (project / ".vscode" / "launch.json").read_text(encoding="utf-8")
    assert "native-debug" not in launch

    code, out = pk("cross", cwd=project)
    assert code == 0 and re.search(r"^  arm-linux-gnueabihf ", out, re.MULTILINE) and "wasm32" not in out, out
    code, out = pk("cross", "add", "i686-mingw-w64", "my-board", "--like=arm-linux-gnueabihf", cwd=project)
    assert code == 2 and "'i686-mingw-w64' is one of pk's own targets" in out, out
    code, out = pk("cross", "add", "my-board", "--like=arm-linux-gnueabihf", cwd=project)
    assert code == 0, out
    assert '"const.my-board"' in (project / "profiles" / "my-board").read_text(encoding="utf-8")
    assert "cross-my-board" in pk("verify", "list-possible", cwd=project)[1]

    code, out = pk("cross", "remove", "my-board", cwd=project)
    assert code == 1 and "--force" in out and (project / "profiles" / "my-board").is_file(), out
    assert pk("cross", "remove", "my-board", "--force", cwd=project)[0] == 0
    assert not (project / "profiles" / "my-board").exists()

    assert pk("presets", "names", "[{target}-]{type}", cwd=project)[0] == 0
    text = (project / "CMakePresets.json").read_text(encoding="utf-8")
    check(text)
    assert {"debug", "release", "arm-linux-gnueabihf-debug"} <= set(names(text))
    assert "build/cmake-debug" in (project / ".vscode" / "launch.json").read_text(encoding="utf-8")


@pytest.mark.parametrize("args, code, says", [
    (("cross", "add", "armhf"), "PK105", "pk cross add arm-linux-gnueabihf"),
    (("cross", "add"), "PK106", "which target?"),
    (("cross", "remove", "x86_64-linux-gun"), "PK203", "pk cross remove x86_64-linux-gnu"),
    (("cross", "wasm32-emscripten"), "PK106", "is a target"),
    (("cross", "add", "a/b", "--like=aarch64-linux-gnu"), "PK105", "can't be called 'a/b'"),
    (("presets", "names", "{os}"), "PK105", "it needs {type}"),
    (("presets", "names"), "PK106", "one pattern"),
    (("presets", "--cross"), "PK102", "unknown flag"),
    (("build", "-x", "armhf"), "PK203", "pk cross add arm-linux-gnueabihf"),
    (("build", "-x", "riscv64-linux-gnu"), "PK203", "pk cross add riscv64-linux-gnu"),
])
def test_mistakes(pk, tmp_path, args, code, says):
    assert pk("new", "rocket", "--vcs=none", "--deps=none")[0] == 0
    before = (tmp_path / "rocket" / "CMakePresets.json").read_bytes()
    status, out = pk(*args, cwd=tmp_path / "rocket")
    assert status and f"error[{code}]" in out and says in out, out
    assert (tmp_path / "rocket" / "CMakePresets.json").read_bytes() == before


@pytest.mark.parametrize("flag, says", [("--cross=armhf", "did you mean arm-linux-gnueabihf"),
                                        ("--presets={os}", "it needs {type}")])
def test_new_with_a_wrong_one(pk, tmp_path, flag, says):
    code, out = pk("new", "rocket", "--no-git", flag)
    assert code and says in out and not (tmp_path / "rocket").exists(), out


# A target's line goes out of each CI's file, and nothing else does
def test_ci_files_without_a_target():
    text = ("          - { target: cross-x86_64-mingw-w64,       os: ubuntu-24.04 }\n"
            "          - { target: cross-aarch64-mingw-llvm-w64, os: ubuntu-24.04 }\n"
            "      - TARGET: [linux-x86_64, cross-x86_64-mingw-w64, cross-aarch64-mingw-llvm-w64]\n"
            "                linux_to_windows: { image: ubuntu-24.04, target: cross-x86_64-mingw-w64 }\n"
            "          case cross-x86_64-mingw-w64)  # stays\n")
    assert ci.without(text, ["x86_64-mingw-w64"]) == (
        "          - { target: cross-aarch64-mingw-llvm-w64, os: ubuntu-24.04 }\n"
        "      - TARGET: [linux-x86_64, cross-aarch64-mingw-llvm-w64]\n"
        "          case cross-x86_64-mingw-w64)  # stays\n")


# -- what runs a cross target's programs --------------------------------------------------

def machine(monkeypatch, system, arch, programs):
    monkeypatch.setattr(emulators, "host_platform", lambda: system)
    monkeypatch.setattr(emulators, "host_arch", lambda: arch)
    monkeypatch.setattr(emulators, "have", lambda name: name in programs)
    monkeypatch.setattr(emulators, "capture", lambda argv, **_kwargs: (1, ""))
    monkeypatch.setattr(emulators.glob, "glob", lambda path: [])
    monkeypatch.setattr(emulators.os.path, "exists", lambda path: False)


@pytest.mark.parametrize("name, programs, argv", [
    ("aarch64-linux-gnu", {"qemu-aarch64"}, ["qemu-aarch64"]),
    ("arm-linux-gnueabihf", {"qemu-arm-static"}, ["qemu-arm-static"]),
    ("i686-linux-gnu", {"qemu-i386"}, ["qemu-i386"]),
    ("powerpc64le-linux-gnu", {"qemu-ppc64le"}, ["qemu-ppc64le"]),
    ("wasm32-emscripten", {"node"}, ["node"]),
])
def test_what_runs_it_on_linux(monkeypatch, tmp_path, name, programs, argv):
    machine(monkeypatch, "linux", "x86_64", programs)
    found = emulators.find(crosses.find(name), "", str(tmp_path))
    assert found.works and found.argv == argv
    machine(monkeypatch, "linux", "x86_64", set())
    found = emulators.find(crosses.find(name), "", str(tmp_path))
    assert not found.works and found.why and found.fixes


def test_wine_runs_windows_programs(monkeypatch, tmp_path):
    machine(monkeypatch, "linux", "x86_64", {"wine"})
    found = emulators.find(crosses.find("x86_64-mingw-w64"), "", str(tmp_path / "it's here"))
    assert found.works and found.argv[0] == "sh"
    script = (tmp_path / "it's here" / "wine-x86_64-mingw-w64.sh").read_text(encoding="utf-8")
    assert "unset TMPDIR" in script and 'exec wine "$@"' in script
    assert not emulators.find(crosses.find("aarch64-mingw-llvm-w64"), "", str(tmp_path)).works


def test_where_nothing_runs_it(monkeypatch, tmp_path):
    machine(monkeypatch, "macos", "armv8", {"qemu-aarch64", "node", "wine"})
    for name in ("aarch64-linux-gnu", "aarch64-linux-android", "arm64-apple-ios"):
        assert not emulators.find(crosses.find(name), "", str(tmp_path)).works, name


def test_pk_emulator_names_it(monkeypatch, tmp_path):
    machine(monkeypatch, "linux", "x86_64", {"qemu-aarch64", "my-runner"})
    cross = crosses.find("aarch64-linux-gnu")
    assert emulators.find(cross, "my-runner --root /opt/a", str(tmp_path)).argv == ["my-runner", "--root", "/opt/a"]
    assert not emulators.find(cross, "none", str(tmp_path)).works
    assert "there is no nothing-here" in emulators.find(cross, "nothing-here", str(tmp_path)).why


# A target of the project's own is what its profile says
@pytest.mark.parametrize("profile, system, arch, compiler", [
    ("[settings]\nos=Linux\narch=armv7hf\n[conf]\ntools.build:compiler_executables={'c': 'arm-buildroot-linux-gcc'}\n",
     "Linux", "armv7hf", "arm-buildroot-linux-gcc"),
    ("# aarch64-poky-linux-gcc\n[settings]\nos=Linux\narch=armv8\ncompiler=clang\n", "Linux", "armv8", "-"),
])
def test_a_profile_of_its_own(tmp_path, profile, system, arch, compiler):
    (tmp_path / "profiles").mkdir()
    (tmp_path / "CMakeLists.txt").write_text("project(rocket)\n")
    (tmp_path / "profiles" / "my-board").write_text(profile)
    known = targets.cross("my-board", str(tmp_path))
    assert (known.system, known.arch) == (system, arch)
    assert targets.record("cross-my-board", str(tmp_path))[5] == compiler
    assert targets.record("cross-my-board") is None and targets.record("cross-other", str(tmp_path)) is None


@pytest.mark.slow
@requires_cmake
@pytest.mark.skipif(shutil.which("ninja") is None or shutil.which("conan") is None, reason="needs ninja and conan")
@pytest.mark.parametrize("name", ["aarch64-linux-gnu", "arm-linux-gnueabihf", "i686-linux-gnu", "riscv64-linux-gnu",
                                  "x86_64-mingw-w64"])
def test_cross_built_tests_run_here(pk, tmp_path, name):
    cross = crosses.find(name)
    if not shutil.which(cross.compiler) or not emulators.find(cross, "", str(tmp_path)).works:
        pytest.skip("no compiler for it, or nothing here runs its programs")
    code, out = pk("new", "rocket", "--no-git", "--deps=none", f"--cross={name}")
    assert code == 0, out
    code, out = pk("test", "-x", name, cwd=tmp_path / "rocket")
    assert code == 0 and "100% tests passed" in out, out
    code, out = pk("run", "-x", name, cwd=tmp_path / "rocket")
    assert code == 0 and "rocket 0.0.0" in out, out


# -- C23 and C++26 with Visual Studio ----------------------------------------------------

LATE = """\
cmake_minimum_required(VERSION 3.25)
project(late LANGUAGES NONE)
include("{kit}/ProjectSetup.cmake")
set(PK_PREFIX LATE)
foreach(language C CXX)
  set(CMAKE_${{language}}_COMPILER_ID "{id}")
  set(CMAKE_${{language}}_COMPILER_VERSION 19.44)
endforeach()
set(CMAKE_C23_STANDARD_COMPILE_OPTION "{flag}")
set(LATE_C_STANDARD {c})
set(LATE_CXX_STANDARD {cxx})
set(CMAKE_C_STANDARD {conan_c})
set(CMAKE_CXX_STANDARD {conan_cxx})
set(PK_STANDARDS_NOTE "" CACHE INTERNAL "")
_pk_late_standard(CXX 26 23)
_pk_late_standard(C 23 17)
message(STATUS "got C++${{CMAKE_CXX_STANDARD}} C${{CMAKE_C_STANDARD}} [$CACHE{{PK_STANDARDS_NOTE}}]")
"""


# Conan knows no C23 for MSVC and is told C17: the project's C23 counts where CMake has a flag for it
@requires_cmake
@pytest.mark.parametrize("compiler, flag, c, cxx, conan_c, conan_cxx, got", [
    ("MSVC", "", 23, 23, 17, 23, r"C\+\+23 C17 \[C23 is built as C17: CMake \S+ has no flag for it with MSVC 19.44\]"),
    ("MSVC", "-std:clatest", 23, 23, 17, 23, r"C\+\+23 C23 \[\]"),
    ("MSVC", "", 23, 26, '""', '""', r"C\+\+23 C17 \[C\+\+26 is built as C\+\+23: .*;C23 is built as C17: .*\]"),
    ("MSVC", "", 17, 20, 17, 20, r"C\+\+20 C17 \[\]"),
    ("GNU", "", 23, 26, '""', '""', r"C\+\+ C \[\]"),
])
def test_a_standard_that_comes_late(tmp_path, compiler, flag, c, cxx, conan_c, conan_cxx, got):
    (tmp_path / "CMakeLists.txt").write_text(LATE.format(
        kit=(ROOT / "cmake" / "projectkit").as_posix(), id=compiler, flag=flag, c=c, cxx=cxx, conan_c=conan_c,
        conan_cxx=conan_cxx), encoding="utf-8")
    generator = ["-G", "Ninja"] if shutil.which("ninja") else []
    result = subprocess.run(["cmake", *generator, "-S", str(tmp_path), "-B", str(tmp_path / "build")],
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
    assert re.search(f"got {got}", result.stdout), result.stdout
