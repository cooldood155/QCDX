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
