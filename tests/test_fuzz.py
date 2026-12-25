"""Fuzz tests: files of a library's tests with libFuzzer's entry point."""

import fnmatch
import shutil
import subprocess
import sys
from types import SimpleNamespace

import pytest

from conftest import ROOT, requires_cmake

sys.path.insert(0, str(ROOT / "cmake" / "projectkit" / "scripts"))

from pklib import pk as pk_module  # noqa: E402

requires_ninja = pytest.mark.skipif(shutil.which("ninja") is None, reason="ninja not installed")

BREAKS = """\
#include <cstddef>
#include <cstdint>
#include <cstdlib>

#include <rocket/core.hpp>

extern "C" int LLVMFuzzerTestOneInput(const std::uint8_t* data, std::size_t size);

int LLVMFuzzerTestOneInput(const std::uint8_t* data, std::size_t size) {
    if (size > 2 && data[0] == 'P' && data[1] == 'K' && data[2] == '!') {
        std::abort();
    }
    return rocket::version() == nullptr;
}
"""


def rocket(pk, tmp_path, *flags):
    assert pk("new", "rocket", "--no-git", "--deps=none", "--tests=none", *flags)[0] == 0
    return tmp_path / "rocket"


def has_libfuzzer(folder):
    if sys.platform != "linux" or not shutil.which("clang") or not shutil.which("clang++"):
        return False
    (folder / "probe.c").write_text("int LLVMFuzzerTestOneInput(const char *d, unsigned long n) { return !d && n; }\n")
    return subprocess.run(["clang", "-fsanitize=fuzzer,address,undefined", "probe.c", "-o", "probe"], cwd=str(folder),
                          capture_output=True).returncode == 0


# A program of its own, which any compiler can run on the inputs that are there
@pytest.mark.slow
@requires_cmake
@requires_ninja
def test_fuzz_tests_run_with_any_compiler(pk, tmp_path):
    project = rocket(pk, tmp_path)
    tests = project / "tests" / "rocket"
    assert pk("add", "fuzz", "text", cwd=project)[0] == 0
    (tests / "parse_fuzz.cpp").write_text(BREAKS)
    # named like one, and a unit test's
    (tests / "fuzz_buzz.cpp").write_text("int buzz();\nint buzz() { return 0; }\n")
    core = tests / "tests_core.cpp"
    begins = "int main() {\n"
    core.write_text("int buzz();\n" + core.read_text().replace(begins, f"{begins}    if (buzz()) return 1;\n"))
    corpus = tests / "corpus" / "parse_fuzz"
    corpus.mkdir(parents=True)
    (corpus / "a program.cpp").write_text("int main( ){}")  # an input, not a source
    # a folder of that name that is no fuzz test's has tests like any other
    (tests / "corpus" / "tests_words.cpp").write_text("int words();\nint words() { return buzz_is_missing; }\n")
    assert "buzz_is_missing" in pk("test", cwd=project)[1]
    (tests / "corpus" / "tests_words.cpp").unlink()
    code, out = pk("test", cwd=project)
    assert code == 0 and "out of 3" in out, out
    (corpus / "bad").write_text("PK!!")
    code, out = pk("test", cwd=project)
    lines = [line.strip() for line in out.splitlines()]
    assert code == 1 and "1 failed: rocket_parse_fuzz" in out, out
    assert "corpus/parse_fuzz/a program.cpp" in lines and "corpus/parse_fuzz/bad" in lines, out
    code, out = pk("test", "-L", "unit", cwd=project)
    assert "No tests were found" not in out and "rocket_parse_fuzz" not in out
    git = shutil.which("git")
    if git:
        subprocess.run([git, "init", "-q"], cwd=str(project), check=True)
    out = pk("format", "-n", cwd=project)[1] if shutil.which("clang-format") else "parse_fuzz.cpp"
    assert "parse_fuzz.cpp" in out and "corpus" not in out, out


# libFuzzer finds the input that breaks it; it is kept, and tested from then on
@pytest.mark.slow
@requires_cmake
@requires_ninja
def test_libfuzzer_finds_and_keeps(pk, tmp_path):
    if not has_libfuzzer(tmp_path):
        pytest.skip("no Clang with libFuzzer")
    project = rocket(pk, tmp_path)
    code, out = pk("fuzz", cwd=project)
    assert code == 1 and "no fuzz tests" in out and "pk add fuzz NAME" in out, out
    assert pk("add", "fuzz", "text", cwd=project)[0] == 0
    code, out = pk("fuzz", "--time=1", cwd=project)
    assert code == 0 and "rocket_fuzz_text: " in out and "none broke it" in out, out
    (project / "tests" / "rocket" / "fuzz_parse.cpp").write_text(BREAKS)
    code, out = pk("fuzz", "parse", "--time=60", cwd=project)
    assert code == 1 and "rocket_fuzz_parse: libFuzzer found an input that breaks it" in out, out
    kept = list((project / "tests" / "rocket" / "corpus" / "fuzz_parse").iterdir())
    assert len(kept) == 1 and kept[0].read_bytes()[:3] == b"PK!" and f"corpus/fuzz_parse/{kept[0].name}" in out, out
    code, out = pk("fuzz", "nothing", cwd=project)
    assert code == 1 and "no fuzz test is called nothing" in out and "rocket_fuzz_parse, rocket_fuzz_text" in out, out


# What pk fuzz runs, and pk add fuzz writes
def test_fuzz_commands(pk, tmp_path):
    project = rocket(pk, tmp_path)
    if sys.platform == "linux" and shutil.which("clang"):
        code, out = pk("fuzz", "-n", "--time=5m", cwd=project)
        assert code == 0 and "-DROCKET_FUZZ_SECONDS=300" in out and "--target rocket_fuzz_tests" in out, out
        assert "-DROCKET_FUZZER=libfuzzer" in out and "build/native-debug-fuzz" in out.replace("\\", "/"), out
    assert pk("fuzz", "--time=soon", cwd=project)[0] == 2
    code, out = pk("add", "fuzz", "ghost/text", cwd=project)
    assert code == 1 and "there is no library ghost" in out, out
    assert pk("add", "lib", "engine", cwd=project)[0] == 0
    assert pk("add", "fuzz", "engine/fuzz_scene", cwd=project)[0] == 0
    text = (project / "tests" / "engine" / "fuzz_scene.cpp").read_text()
    assert "#include <engine/core.hpp>" in text and "corpus/fuzz_scene/" in text
    assert (project / "tests" / "CMakeLists.txt").read_text().count("pk_create_test(") == 2


# In C, and in a folder the library has too, where the name says that it is a test
@pytest.mark.slow
@requires_cmake
@requires_ninja
def test_fuzz_in_c(pk, tmp_path):
    project = rocket(pk, tmp_path, "--lang=c", "--layout=flat")
    assert pk("add", "fuzz", "text", cwd=project)[0] == 0
    test = next(project.rglob("fuzz_text.c"))
    (test.parent / "corpus" / "fuzz_text").mkdir(parents=True)
    (test.parent / "corpus" / "fuzz_text" / "one.c").write_text("this is no code {")
    code, out = pk("tree", "check", cwd=project)
    assert code == 0, out
    code, out = pk("test", "--werror", cwd=project)
    assert code == 0 and "out of 2" in out, out


# Apple's clang has no libFuzzer, and neither has MSYS2's
def test_the_compiler_that_fuzzes(monkeypatch):
    died = []
    command = SimpleNamespace(self_name="pk", install_fix=lambda tool: {"say": tool},
                              die=lambda *args, **more: died.append(args[1]))
    monkeypatch.setattr(pk_module, "host_platform", lambda: "linux")
    monkeypatch.setattr(pk_module, "have", lambda tool: tool == "clang")
    assert pk_module.Pk.fuzz_compiler(command) == "clang"
    monkeypatch.setattr(pk_module, "host_platform", lambda: "windows")
    monkeypatch.setattr(pk_module.msvc, "installations", lambda: ["C:/VS"])
    assert pk_module.Pk.fuzz_compiler(command) == "msvc"
    monkeypatch.setattr(pk_module.msvc, "installations", lambda: [])
    assert pk_module.Pk.fuzz_compiler(command) == "clang" and not died
    monkeypatch.setattr(pk_module, "have", lambda tool: False)
    pk_module.Pk.fuzz_compiler(command)
    assert died == ["PK300"]
    monkeypatch.setattr(pk_module, "host_platform", lambda: "macos")
    here = ["/usr/local/opt/llvm@9/bin/clang", "/usr/local/opt/llvm@18/bin/clang"]
    monkeypatch.setattr(pk_module.glob, "glob", lambda pattern: [
        path[:-len("/bin/clang")] for path in here if fnmatch.fnmatch(path, pattern + "/bin/clang")])
    monkeypatch.setattr(pk_module.os.path, "isfile", lambda path: path in here)
    assert pk_module.Pk.fuzz_compiler(command) == here[1]
    here.append("/opt/homebrew/opt/llvm/bin/clang")
    assert pk_module.Pk.fuzz_compiler(command) == here[2]


# Visual Studio's compiler has one sanitizer, and can't be given two
@pytest.mark.parametrize("compiler, generator, wanted", [
    ("msvc", "", "address"), ("clang-cl", "", "address"), ("clang", "", "address,undefined"),
    ("", "Visual Studio 17 2022", "address"), ("", "Ninja", "address,undefined")])
def test_default_sanitizers(compiler, generator, wanted):
    given = []
    command = SimpleNamespace(config_defs=given, prefix="ROCKET", compiler_name=compiler, default_toolchain="",
                              generator=generator, only_visual_studio=lambda: False,
                              add_option=lambda name, value: given.append(f"ROCKET_{name}={value}"))
    pk_module.Pk.turn_on_sanitizers(command)
    assert given == [f"ROCKET_SANITIZE={wanted}"]
    pk_module.Pk.turn_on_sanitizers(command)
    assert len(given) == 1
