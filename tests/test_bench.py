"""Benchmarks: files of a library's tests that 'pk bench' builds, runs and compares."""

import json
import re
import shutil
import sys
from xml.etree import ElementTree

import pytest

from conftest import ROOT, requires_cmake

sys.path.insert(0, str(ROOT / "cmake" / "projectkit" / "scripts"))

from pklib import bench  # noqa: E402

requires_ninja = pytest.mark.skipif(shutil.which("ninja") is None, reason="ninja not installed")

GOOGLE = {"context": {"date": "today"}, "benchmarks": [
    {"name": "short", "run_name": "short", "run_type": "iteration", "real_time": 9.0, "cpu_time": 8.0,
     "time_unit": "ns"},
    {"name": "long/8/repeats:3", "run_name": "long/8/repeats:3", "run_type": "iteration", "real_time": 7.0,
     "cpu_time": 7.0, "time_unit": "us"},
    {"name": "long/8/repeats:3_mean", "run_name": "long/8/repeats:3", "run_type": "aggregate",
     "aggregate_name": "mean", "real_time": 6.0, "cpu_time": 6.0, "time_unit": "us"},
    {"name": "long/8/repeats:3_median", "run_name": "long/8/repeats:3", "run_type": "aggregate",
     "aggregate_name": "median", "real_time": 5.5, "cpu_time": 5.0, "time_unit": "us"},
    {"name": "long/8/repeats:3_stddev", "run_name": "long/8/repeats:3", "run_type": "aggregate",
     "aggregate_name": "stddev", "real_time": 0.5, "cpu_time": 0.25, "time_unit": "us"},
    {"name": "long_BigO", "run_name": "long", "run_type": "aggregate", "aggregate_name": "BigO", "cpu_coefficient": 1.0,
     "real_coefficient": 1.0, "big_o": "N"},
    {"name": "waits/real_time", "run_name": "waits/real_time", "run_type": "iteration", "real_time": 3.0,
     "cpu_time": 0.1, "time_unit": "ms"},
    {"name": "breaks", "run_name": "breaks", "run_type": "iteration", "error_occurred": True,
     "error_message": "no file", "real_time": 0.0, "cpu_time": 0.0, "time_unit": "ns"}]}
CATCH2 = """<?xml version="1.0" encoding="UTF-8"?>
<Catch2TestRun name="x"><TestCase name="parses"><BenchmarkResults name="a=1 &amp; b" samples="100"
iterations="4"><mean value="12.5" lowerBound="12" upperBound="13" ci="0.95"/><standardDeviation value="0.75"
lowerBound="0.5" upperBound="1" ci="0.95"/></BenchmarkResults></TestCase><TestCase name="nothing"/></Catch2TestRun>
"""


# Google Benchmark, Catch2 and a program's own time end up as the same numbers
def test_what_was_measured():
    found, failed = bench.google("rocket_bench_x", GOOGLE)
    assert found == [("rocket_bench_x/short", 8.0, None), ("rocket_bench_x/long/8", 5000.0, 250.0),
                     ("rocket_bench_x/waits/real_time", 3e6, None)]
    assert failed == ["rocket_bench_x/breaks: no file"]
    assert bench.catch2("x", ElementTree.fromstring(CATCH2)) == [("x/parses/a=1 & b", 12.5, 0.75)]
    assert bench.timed("x", [0.003, 0.001, 0.002]) == ("x", 2e6, 1e6) and bench.timed("x", [0.5]).spread is None
    assert [bench.shown(ns) for ns in (0.5, 12.34, 123.4, 1234, 5.6e7, 2.5e9)] == [
        "0.50 ns", "12.3 ns", "123 ns", "1.23 us", "56.0 ms", "2.50 s"]


def test_saved_and_compared(tmp_path, capsys):
    path = tmp_path / "new folder" / "before.json"
    bench.save(str(path), [bench.Result("a", 100.0, 1.0), bench.Result("b", 100.0), bench.Result("c", 50.0, 5.0),
                           bench.Result("gone", 7.0)], {"cpu": "One", "compiler": "GNU 13.3.0", "type": "Release"})
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["schema"] == 1 and data["pk"] and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", data["date"])
    assert data["benchmarks"][:2] == [{"name": "a", "ns": 100.0, "spread": 1.0}, {"name": "b", "ns": 100.0}]
    assert '\n    {"name": "a", "ns": 100.0, "spread": 1.0},\n' in path.read_text(encoding="utf-8")
    before, about = bench.load(str(path))
    now = [bench.Result("a", 120.0, 1.0), bench.Result("b", 90.0), bench.Result("c", 52.0), bench.Result("new", 1.0)]
    assert bench.compare(before, now, True) == {"a": 20.0, "b": -10.0, "c": 4.0}
    rows = [line.split() for line in capsys.readouterr().out.splitlines() if line]
    assert rows == [["BENCHMARK", "BEFORE", "NOW", "CHANGE"], ["a", "100", "ns", "120", "ns", "+20.0%"],
                    ["b", "100", "ns", "90.0", "ns", "-10.0%"],
                    ["c", "50.0", "ns", "52.0", "ns", "+4.0%", "within", "the", "spread"],
                    ["new", "-", "1.00", "ns", "new"], ["gone", "7.00", "ns", "-", "gone"]]
    assert bench.compare(before, now[:1], False) == {"a": 20.0} and "gone" not in capsys.readouterr().out
    assert bench.differs(about, {"cpu": "Two", "compiler": "GNU 13.3.0", "type": "Debug"}) == [
        "cpu One", "type Release"]
    assert bench.cpu()


@pytest.mark.parametrize("text", ["", "{", "[]", '{"benchmarks": [{"name": "x"}]}', '{"schema": 1}'])
def test_not_a_saved_run(tmp_path, text):
    path = tmp_path / "x.json"
    path.write_text(text)
    with pytest.raises(bench.BenchError, match="isn't what 'pk bench --save' writes"):
        bench.load(str(path))


def rocket(pk, tmp_path, *flags):
    assert pk("new", "rocket", "--no-git", *flags)[0] == 0
    return tmp_path / "rocket"


# What each kind of project starts with, and where its package comes from
@pytest.mark.parametrize("flags, file, has, package", [
    ((), "bench_parse.cpp", '#include <catch2/benchmark/catch_benchmark.hpp>', None),
    (("--tests=gtest",), "bench_parse.cpp", "BENCHMARK(measure_parse);", {}),
    (("--tests=gtest", "--deps=fetch"), "bench_parse.cpp", "BENCHMARK(measure_parse);",
     {"fetch": {"git": "https://github.com/google/benchmark.git", "tag": "v1.9.4"}}),
    (("--tests=none", "--deps=cpm"), "bench_parse.cpp", "BENCHMARK(measure_parse);",
     {"cpm": {"source": "gh:google/benchmark@1.9.4"}}),
    (("--tests=none", "--deps=none", "--ext=hxx/cxx"), "bench_parse.cxx", "#include <rocket/core.hxx>",
     {"manager": "fetch", "fetch": {"git": "https://github.com/google/benchmark.git", "tag": "v1.9.4"}}),
    (("--tests=none", "--lang=c", "--deps=none"), "bench_parse.c", "rocket_version()[0]", None)])
def test_add(pk, tmp_path, flags, file, has, package):
    project = rocket(pk, tmp_path, *flags)
    code, out = pk("add", "bench", "parse", cwd=project)
    assert code == 0 and "next: pk bench" in out, out
    text = (project / "tests" / "rocket" / file).read_text()
    assert has in text and "rocket" in text and "@" not in text
    entry = json.loads((project / "deps.json").read_text())["packages"].get("benchmark")
    if package is None:
        assert entry is None
    else:
        assert entry["kind"] == "test" and {key: entry.get(key) for key in package} == package
    code, out = pk("add", "bench", "ghost/parse", cwd=project)
    assert code == 1 and "there is no library ghost" in out, out
    assert pk("add", "lib", "engine", "--header-only", cwd=project)[0] == 0
    assert pk("add", "bench", "engine/scene_benchmark", cwd=project)[0] == 0
    assert list((project / "tests" / "engine").glob("scene_benchmark.*"))


# The command the error names adds it, whatever the packages come from
@pytest.mark.parametrize("deps, manager", [("fetch", None), ("cpm", None), ("none", "fetch"), ("vcpkg", None)])
def test_dep_add_benchmark(pk, tmp_path, deps, manager):
    project = rocket(pk, tmp_path, "--tests=none", f"--deps={deps}")
    code, out = pk("dep", "add", "benchmark", cwd=project)
    assert code == 0 and "pk add bench NAME" in out, out
    entry = json.loads((project / "deps.json").read_text())["packages"]["benchmark"]
    assert entry["ref"] == "benchmark/[>=1.8.3 <2]" and entry["cmake"]["package"] == "benchmark"
    assert entry["kind"] == "test" and entry.get("manager") == manager
    assert pk("dep", "check", cwd=project)[0] == 0


def test_bench_commands(pk, tmp_path):
    project = rocket(pk, tmp_path, "--tests=none", "--deps=none")
    code, out = pk("bench", "-n", "--save=x.json", cwd=project)
    assert code == 0 and "-DROCKET_BUILD_BENCHMARKS=ON" in out and "--target rocket_benchmarks" in out, out
    assert "build/native-release-bench" in out.replace("\\", "/") and not (project / "x.json").exists()
    assert "native-debug-bench" in pk("bench", "debug", "-n", cwd=project)[1]
    for wrong, code_of in (("--limit=5", "PK106"), ("--limit=x", "PK105"), ("--compare=nope.json", "PK105"),
                           ("--save=", "PK104"), ("--compare=deps.json", "PK105")):
        code, out = pk("bench", wrong, cwd=project)
        assert code == 2 and f"error[{code_of}]" in out, out
    code, out = pk("bench", "-x", "aarch64-linux-gnu", cwd=project)
    assert code != 0 and "error[PK" in out, out
    code, out = pk("test", "-n", cwd=project)
    assert "bench" not in out, out


# A package that measures like Google Benchmark, as far as pk sees: the real one takes a minute to build
CONFIG = """add_library(benchmark::benchmark INTERFACE IMPORTED)
target_include_directories(benchmark::benchmark INTERFACE "${CMAKE_CURRENT_LIST_DIR}/include")
add_library(benchmark::benchmark_main INTERFACE IMPORTED)
target_link_libraries(benchmark::benchmark_main INTERFACE benchmark::benchmark)
"""
HEADER = r"""#pragma once
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <iostream>
#define BENCHMARK(NAME, NS)                                                                   \
    int main(int argc, char** argv) {                                                         \
        for (int i = 1; i < argc; i++) {                                                      \
            std::cout << "given " << argv[i] << '\n';                                         \
            if (std::strncmp(argv[i], "--benchmark_out=", 16) == 0) {                         \
                std::ofstream(argv[i] + 16) << "{\"benchmarks\": [{\"name\": \"" #NAME        \
                    "\", \"real_time\": 1, \"cpu_time\": " << NS << ", \"time_unit\": \"ns\"}]}"; \
            }                                                                                 \
        }                                                                                     \
        return std::getenv("PK_BENCHMARK_BREAKS") != nullptr;                                 \
    }
"""


@pytest.mark.slow
@requires_cmake
@requires_ninja
def test_bench(pk, tmp_path, monkeypatch):
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    project = rocket(pk, tmp_path, "--deps=none", "--tests=none")
    assert pk("add", "bench", "parse", cwd=project)[0] == 0
    google = tmp_path / "google"
    (google / "include" / "benchmark").mkdir(parents=True)
    (google / "benchmarkConfig.cmake").write_text(CONFIG)
    (google / "include" / "benchmark" / "benchmark.h").write_text(HEADER)
    monkeypatch.setenv("benchmark_DIR", str(google))
    source = project / "tests" / "rocket" / "bench_parse.cpp"
    source.write_text("#include <benchmark/benchmark.h>\n#include <rocket/core.hpp>\nBENCHMARK(parse, 100)\n")
    # a program of its own, and one that is only named like a benchmark
    (project / "tests" / "rocket" / "own_bench.cpp").write_text(
        "#include <rocket/core.hpp>\nint main() { return rocket::version() == nullptr; }\n")
    (project / "tests" / "rocket" / "bench_words.cpp").write_text("int words();\nint words() { return 0; }\n")
    core = project / "tests" / "rocket" / "tests_core.cpp"
    core.write_text("int words();\n" + core.read_text().replace("int main() {\n",
                                                                "int main() {\n    if (words()) return 1;\n"))
    # no other command knows of them
    code, out = pk("test", cwd=project)
    assert code == 0 and "out of 1" in out and "bench" not in out, out
    # the package isn't there: the message names what adds it
    deps = project / "deps.json"
    with_google = deps.read_text()
    deps.write_text('{"schema": 1, "manager": "system", "packages": {}}\n')
    code, out = pk("bench", cwd=project)
    assert code == 1 and "error[PK503]" in out and "tests/rocket/bench_parse.cpp is a benchmark" in out, out
    assert "pk dep add benchmark" in out
    deps.write_text(with_google.replace('"manager": "fetch"', '"manager": "system"'))
    code, out = pk("bench", "--save=before.json", "--", "--flag", cwd=project / "tests")
    assert code == 0 and "given --flag" in out and "saved 2 benchmarks in before.json" in out, out
    saved = json.loads((project / "tests" / "before.json").read_text())
    assert [row["name"] for row in saved["benchmarks"]] == ["rocket_bench_parse/parse", "rocket_own_bench"]
    assert saved["benchmarks"][0]["ns"] == 100 and saved["benchmarks"][1]["spread"] > 0
    assert saved["type"] == "Release" and saved["project"] == "rocket" and saved["cpu"] and saved["compiler"]
    source.write_text(source.read_text().replace("100", "150"))
    before = str(project / "tests" / "before.json")
    code, out = pk("bench", "parse", f"--compare={before}", f"--save={before}", "--limit=20", cwd=project)
    assert code == 1 and "error[PK705]" in out and "rocket_bench_parse/parse +50.0%" in out, out
    assert "own_bench" not in out and json.loads((project / "tests" / "before.json").read_text()) == saved
    assert pk("bench", "parse", f"--compare={before}", "--limit=50", cwd=project)[0] == 0
    code, out = pk("bench", "nothing", cwd=project)
    assert code == 1 and "there is rocket_bench_parse, rocket_own_bench" in out, out
    monkeypatch.setenv("PK_BENCHMARK_BREAKS", "1")
    code, out = pk("bench", "parse", cwd=project)
    assert code == 1 and "rocket_bench_parse failed (exit status 1)" in out, out
    # and never with 'pk test', also in a tree that builds them
    code, out = pk("test", "release", "--variant=bench", cwd=project)
    assert code == 0 and "out of 1" in out, out


# In C, and where the library has the folder too: the name says that it is a test's
@pytest.mark.slow
@requires_cmake
@requires_ninja
def test_bench_in_c(pk, tmp_path):
    project = rocket(pk, tmp_path, "--deps=none", "--tests=none", "--lang=c", "--layout=flat")
    assert pk("add", "bench", "text", cwd=project)[0] == 0
    code, out = pk("tree", "check", cwd=project)
    assert code == 0, out
    code, out = pk("bench", "--werror", cwd=project)
    assert code == 0 and "for the whole program" in out, out
    # Google Benchmark is C++, and so is what it measures with
    source = next(project.rglob("bench_text.c"))
    source.write_text("#include <benchmark/benchmark.h>\nBENCHMARK(x);\n")
    assert pk("dep", "add", "benchmark", "--manager=system", cwd=project)[0] == 0
    code, out = pk("bench", cwd=project)
    assert code == 1 and "bench_text.c' is C" in out and "main() of its own" in " ".join(out.split()), out
    code, out = pk("rename", "comet", "--yes", cwd=project)
    assert code == 0 and "comet" not in source.read_text(), out
