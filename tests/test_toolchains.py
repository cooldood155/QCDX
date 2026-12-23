import ntpath
import os
import shutil
import sys

import pytest

from conftest import ROOT, requires_cmake

sys.path.insert(0, str(ROOT / "cmake" / "projectkit" / "scripts"))

from pklib import toolchains  # noqa: E402

requires_ninja = pytest.mark.skipif(shutil.which("ninja") is None, reason="ninja not installed")
# On Windows a clang on PATH is often LLVM's, for the MSVC ABI, next to MinGW's gcc: not a pair to switch between.
requires_both = pytest.mark.skipif(shutil.which("gcc") is None or shutil.which("clang") is None
                                   or sys.platform == "win32", reason="needs gcc and clang, not on Windows")


# The C++ compiler is the C compiler's sibling
def test_cxx_for():
    assert toolchains.cxx_for("gcc") == "g++"
    assert toolchains.cxx_for("clang-18") == "clang++-18"
    assert toolchains.cxx_for("x86_64-w64-mingw32-gcc") == "x86_64-w64-mingw32-g++"
    assert toolchains.cxx_for("C:/msys64/ucrt64/bin/gcc.exe") == "C:/msys64/ucrt64/bin/g++.exe"
    assert toolchains.cxx_for("/usr/bin/cc") == "/usr/bin/c++"
    assert toolchains.cxx_for("C:\\msys64\\clang64\\bin\\clang.exe") == "C:\\msys64\\clang64\\bin\\clang++.exe"
    with pytest.raises(toolchains.ToolchainError):
        toolchains.cxx_for("icx")


# Same as CMake sees it: the spelling, not the file it points to
def test_same_compiler():
    assert toolchains.same_compiler("/usr/bin/clang++", "/usr/bin/clang++")
    assert toolchains.same_compiler("/usr/bin//clang++", "/usr/bin/clang++")
    assert not toolchains.same_compiler("/usr/bin/c++", "/usr/bin/clang++")
    assert not toolchains.same_compiler("", "/usr/bin/clang++")


# Windows' PATHEXT says .EXE, CMake .exe; and which() took a path without it for nothing until Python 3.12
def test_windows_program_names(monkeypatch):
    there = {"g++": "C:\\ucrt64\\bin\\g++.EXE", "gcc": "C:\\ucrt64\\bin\\gcc.EXE",
             "C:\\llvm\\clang.exe": "C:\\llvm\\clang.exe", "C:\\llvm\\clang++.exe": "C:\\llvm\\clang++.exe"}
    monkeypatch.setattr(toolchains.shutil, "which", there.get)
    monkeypatch.setattr(toolchains.os, "name", "nt")
    monkeypatch.setattr(toolchains.os.path, "basename", ntpath.basename)
    assert toolchains.resolve("gcc")[1:3] == ("C:/ucrt64/bin/gcc.exe", "C:/ucrt64/bin/g++.exe")
    assert toolchains.resolve("C:\\llvm\\clang")[1:3] == ("C:/llvm/clang.exe", "C:/llvm/clang++.exe")
    assert not toolchains.same_compiler("C:/ucrt64/bin/g++.EXE", "C:/ucrt64/bin/g++.exe")


# A compiler that isn't there is an error naming it
def test_resolve_missing():
    with pytest.raises(toolchains.ToolchainError, match="no C compiler 'gcc-99'"):
        toolchains.resolve("gcc-99")


# build.toolchain in ~/.pk/config
def test_user_default(tmp_path):
    assert toolchains.user_default(str(tmp_path)) == ""
    (tmp_path / "config").write_text("new.tree=minimal\nbuild.toolchain=clang\n", encoding="utf-8")
    assert toolchains.user_default(str(tmp_path)) == "clang"


# The native profile follows PK_CC/PK_CXX
def test_native_profile_reads_pk_cc():
    native = (ROOT / "template" / "profiles" / "native").read_text(encoding="utf-8")
    assert 'os.getenv("PK_CC", "")' in native and "tools.build:compiler_executables" in native


# One tree: detected compiler, then clang (remembered), then auto again
@pytest.mark.slow
@requires_cmake
@requires_ninja
@requires_both
def test_toolchain_switch(pk, tmp_path):
    assert pk("new", "rocket", "--no-git", "--deps=none")[0] == 0
    project = tmp_path / "rocket"
    commands = project / "build" / "native-debug" / "compile_commands.json"
    assert pk("build", cwd=project)[0] == 0
    code, out = pk("build", "--toolchain=clang", cwd=project)
    assert code == 0 and "compiler ->" in out, out
    assert "clang++" in commands.read_text(encoding="utf-8")
    code, out = pk("test", cwd=project)
    assert code == 0 and "[clang]" in out and "compiler ->" not in out, out
    code, out = pk("status", cwd=project)
    assert "clang++" in out
    code, out = pk("build", "--toolchain=auto", cwd=project)
    assert code == 0 and "compiler -> detected" in out, out
    code, out = pk("build", "--toolchain=gcc-99", cwd=project)
    assert code != 0 and "PK300" in out


def fake_program(folder, name):
    """An executable `name` (name.cmd on Windows) that prints nothing."""
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / (f"{name}.cmd" if sys.platform == "win32" else name)
    path.write_text("@exit /b 0\r\n" if sys.platform == "win32" else "#!/bin/sh\n", encoding="utf-8")
    path.chmod(0o755)
    return path


# MSVC-style compilers: one program for C and C++ (icx's C++ is icpx off Windows)
def test_msvc_family(tmp_path, monkeypatch):
    assert [toolchains.msvc_family(name) for name in ("msvc", "cl", "C:/VS/bin/cl.exe", "clang-cl", "clang-cl-18",
                                                     "gcc", "clang", "cc")] == \
        ["msvc", "msvc", "msvc", "clang-cl", "clang-cl", "", "", ""]
    assert toolchains.msvc_family("icx") == ("intel-cl" if sys.platform == "win32" else "intel")
    for name in ("cl", "clang-cl", "icx", "icpx"):
        fake_program(tmp_path, name)
    monkeypatch.setenv("PATH", str(tmp_path))
    picked = toolchains.resolve("msvc")
    assert picked.cc == picked.cxx and picked.cc.lower().startswith(tmp_path.as_posix().lower())
    assert picked.kind == "msvc" and toolchains.kind_of(picked, "") == "msvc"
    assert toolchains.resolve("clang-cl").kind == "clang-cl"
    intel = toolchains.resolve("icx")
    if sys.platform == "win32":
        assert intel.cc == intel.cxx and intel.kind == "intel-cl"
    else:
        assert intel.cxx.endswith("icpx") and intel.kind == "intel"
    monkeypatch.setenv("PATH", str(tmp_path / "nothing"))
    with pytest.raises(toolchains.ToolchainError, match="Visual Studio's environment"):
        toolchains.resolve("msvc")


# vcvarsall's 'set' output, read and merged; the environment kept until vcvarsall changes
def test_msvc_environment(tmp_path, monkeypatch):
    from pklib import msvc

    assert msvc.parse_set("INCLUDE=C:\\VS\\include\nPath=C:\\VS\\bin;C:\\Windows\n=C:=C:\\\nnot a line\n") == \
        {"INCLUDE": "C:\\VS\\include", "Path": "C:\\VS\\bin;C:\\Windows"}
    target = {"PATH": "/usr/bin" + os.pathsep + "/vs/bin"}
    msvc.apply({"PATH": "/vs/bin", "INCLUDE": "/vs/include"}, target)
    assert target == {"PATH": "/vs/bin" + os.pathsep + "/usr/bin", "INCLUDE": "/vs/include"}
    assert msvc.toolset_version({"VCToolsVersion": "14.44.35207"}) == "v144"
    assert msvc.toolset_version({"VCToolsVersion": "14.50.35717"}) == "v145"
    assert msvc.toolset_version({}) == ""

    batch = tmp_path / "VS" / "VC" / "Auxiliary" / "Build" / "vcvarsall.bat"
    batch.parent.mkdir(parents=True)
    batch.write_text("rem", encoding="utf-8")
    calls = []

    def capture(path, target):
        calls.append((path, target))
        return {"Include": "X", "Path": os.pathsep.join(["P", "/of/today"]), "VSCMD_VER": "17.14", "Unrelated": "u"}

    monkeypatch.setenv("PATH", "/of/today")  # not kept: tomorrow's PATH can have another ninja first
    monkeypatch.delenv("VSCMD_VER", raising=False)
    monkeypatch.setattr(msvc, "installations", lambda: [str(tmp_path / "VS")])
    monkeypatch.setattr(msvc, "capture", capture)
    env, used = msvc.environment(str(tmp_path))
    assert used == str(batch) and env == {"INCLUDE": "X", "VSCMD_VER": "17.14", "PATH": "P"}
    assert msvc.environment(str(tmp_path))[0] == env and len(calls) == 1
    monkeypatch.setattr(msvc, "installations", lambda: [])
    monkeypatch.setattr(msvc, "vswhere", lambda: "")
    with pytest.raises(msvc.MsvcError, match="vswhere.exe"):
        msvc.environment(str(tmp_path / "other"))


# Generators that pick their own compiler refuse one they can't use, before anything runs
@pytest.mark.parametrize("generator, toolchain, text", [
    ("xcode", "gcc", "builds with Xcode's clang"),
    ("vs", "gcc", "builds with MSVC or clang-cl"),
    ("nmake", "gcc", "NMake builds with MSVC-style compilers"),
])
def test_generators_refuse_compilers(pk, tmp_path, generator, toolchain, text):
    assert pk("new", "rocket", "--no-git", "--deps=none")[0] == 0
    code, out = pk("build", "-G", generator, f"--toolchain={toolchain}", cwd=tmp_path / "rocket")
    assert code != 0 and "PK300" in out and text in out, out


# Conan's msvc has no C23 (or C++26), Intel's no C standard: pk says so before Conan does
def test_standards_conan_has_no_setting_for():
    from pklib import standards

    wanted = standards.Standards("23", "23")
    assert standards.unsupported("msvc", wanted) == ["C23 (msvc takes C11, C17)"]
    assert standards.fitting("msvc", wanted) == ("23", "17")
    assert standards.fitting("msvc", standards.Standards("26", "99")) == ("23", "11")
    assert standards.unsupported("intel", standards.Standards("26", "23")) == \
        ["C++26 (intel takes C++17, C++20, C++23)"]
    assert standards.unsupported("clang-cl", wanted) == [] and standards.unsupported("gcc", wanted) == []


# The native profile: on Windows, settings of its own without the default profile; MSVC-style
# compilers get MSVC's runtime
def test_native_profile_msvc_branches():
    text = (ROOT / "template" / "profiles" / "native").read_text(encoding="utf-8")
    assert '{% set windows_abi = kind in ("msvc", "clang-cl", "intel-cl") %}' in text
    assert '{% set windows = platform.system() == "Windows" %}' in text
    assert text.index("{% if not windows %}") < text.index("include(default)")
    for needed in ("detect_api.detect_cl_compiler(wanted)", "detect_api.detect_msvc_compiler()",
                   "detect_api.detect_intel_compiler(wanted)", "compiler.runtime=dynamic",
                   'compiler.runtime_version={{ os.getenv("PK_MSVC_TOOLSET", "v144") }}', "compiler.mode=icx"):
        assert needed in text, needed


# Rendered by Conan itself, with stand-ins for cl, clang-cl and icx
@pytest.mark.skipif(shutil.which("conan") is None or sys.platform == "win32", reason="needs conan, not Windows")
@pytest.mark.parametrize("kind, program, line, expected", [
    ("msvc", "cl", "Microsoft (R) C/C++ Optimizing Compiler Version 19.44.35207 for x64",
     ["compiler=msvc", "compiler.version=194", "compiler.runtime=dynamic", "os=Windows"]),
    ("clang-cl", "clang-cl", "clang version 19.1.5", ["compiler=clang", "compiler.runtime_version=v144"]),
    ("intel-cl", "icx", "Intel(R) oneAPI DPC++/C++ Compiler 2025.0.4 (2025.0.4.20241205)",
     ["compiler=intel-cc", "compiler.version=2025.0", "compiler.mode=icx"]),
])
def test_native_profile_renders(tmp_path, kind, program, line, expected):
    import os
    import subprocess

    fake = tmp_path / program
    fake.write_text(f"#!/bin/sh\necho '{line}'\n", encoding="utf-8")
    fake.chmod(0o755)
    env = dict(os.environ, CONAN_HOME=str(tmp_path / "conan"), PK_CC_KIND=kind, PK_CC=str(fake), PK_CXX=str(fake),
               PK_MSVC_TOOLSET="v144")
    # as on Windows, where the profile leaves the default one out
    profiles = tmp_path / "profiles"
    profiles.mkdir()
    shutil.copy(ROOT / "template" / "profiles" / "standards", profiles)
    native = (ROOT / "template" / "profiles" / "native").read_text(encoding="utf-8")
    (profiles / "native").write_text(native.replace('platform.system() == "Windows"', "True"), encoding="utf-8")
    result = subprocess.run(["conan", "profile", "show", "-pr:a", str(profiles / "native")],
                            env=env, capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
    host = result.stdout.split("[conf]")[0]  # the host profile comes first
    for setting in expected:
        assert setting in host.splitlines(), (setting, host)
    assert "compiler.libcxx" not in host


# PowerShell or cmd on Windows, no --toolchain: the gcc (or clang) on PATH that
# CMake takes, named for Conan too, whose detection would take Visual Studio's
# MSVC (a C23 project then failed with "Invalid setting '23' ... cstd")
@pytest.mark.parametrize("nt, env, on_path, expected", [
    (True, {}, {"gcc", "clang"}, "gcc"),
    (True, {}, {"clang"}, "clang"),
    (True, {}, set(), ""),
    (True, {"MSYSTEM": "UCRT64"}, {"gcc"}, ""),
    (True, {"CC": "clang"}, {"gcc"}, ""),
    (True, {"CXX": "clang++"}, {"gcc"}, ""),
    (True, {}, {"cl", "gcc"}, ""),
    (False, {}, {"gcc"}, ""),
])
def test_windows_default(nt, env, on_path, expected):
    assert toolchains.windows_default(nt, env, lambda name: name in on_path) == expected


# LLVM's folder, which pk adds behind PATH for its clang-format, doesn't make its clang your compiler
def test_yours(tmp_path, monkeypatch):
    from pklib import tools

    for folder, program in (("mine", "clang"), ("llvm", "clang"), ("llvm", "clang-format")):
        (tmp_path / folder).mkdir(exist_ok=True)
        path = tmp_path / folder / (program + (".exe" if os.name == "nt" else ""))
        path.write_text("#!/bin/sh\n")
        path.chmod(0o755)
    monkeypatch.setattr(tools, "known_places", lambda: [str(tmp_path / "llvm")])
    monkeypatch.setattr(tools, "_added", [])
    for path, expected in ((str(tmp_path), False), (os.pathsep.join([str(tmp_path), str(tmp_path / "mine")]), True)):
        monkeypatch.setenv("PATH", path)
        tools.lookup.cache_clear()
        assert tools.setup_path() == [str(tmp_path / "llvm")]
        assert tools.yours("clang") is expected and tools.find("clang")
    tools.lookup.cache_clear()


# A PC with Visual Studio and nothing else: its cl is not on PATH, and pk takes it by itself
@pytest.mark.parametrize("on_path, env, installed, expected", [
    (set(), {}, True, True), (set(), {}, False, False), ({"gcc"}, {}, True, False), ({"cl"}, {}, True, False),
    (set(), {"CC": "tcc"}, True, False), (set(), {"MSYSTEM": "UCRT64"}, True, False)])
def test_only_visual_studio(monkeypatch, on_path, env, installed, expected):
    from pklib import pk

    for name in ("MSYSTEM", "CC", "CXX"):
        monkeypatch.delenv(name, raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(pk.tools, "yours", lambda name: name in on_path)
    monkeypatch.setattr(pk.msvc, "installations", lambda: ["C:/VS"] if installed else [])
    monkeypatch.setattr(pk.os, "name", "nt")
    assert pk.Pk.only_visual_studio() is expected
