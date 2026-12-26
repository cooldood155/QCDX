"""pk bench: how long the code takes, and how that changed since a saved run.

A benchmark is a file bench_NAME.cpp among the tests, a program of its own
(TestCreator.cmake). Google Benchmark and Catch2 write down what they
measured, each in its way; of a program with a main() of its own the whole
run is timed. All three end up the same here: a name and nanoseconds.
"""

from __future__ import annotations

import contextlib
import datetime
import json
import os
import platform
import re
import statistics
import subprocess
import time
from typing import Dict, List, NamedTuple, Optional, Sequence, Tuple
from xml.etree import ElementTree

from . import crash
from .common import C, capture, flush, host_arch, host_platform, out
from .problems import Problem, fix_hint, kit_version
from .problems import report as report_problem

GOOGLE, CATCH2, PLAIN = "benchmark", "catch2", "none"  # TestCreator.cmake's words for them
RUNS = 5  # of each, for a result that is kept: enough to see how far one run is from the next
UNITS = {"ns": 1.0, "us": 1e3, "ms": 1e6, "s": 1e9}


class BenchError(Exception):
    pass


class Program(NamedTuple):
    name: str  # its target, which is the ctest test
    argv: List[str]
    folder: str
    kind: str
    path: List[str]  # folders that go first on PATH: MinGW's DLLs


class Result(NamedTuple):
    name: str
    ns: float
    spread: Optional[float] = None  # the standard deviation, when it was measured more than once


def programs(tests: str) -> List[Program]:
    """The benchmarks in what 'ctest --show-only=json-v1' prints."""
    try:
        listed = json.loads(tests[tests.index("{"):])["tests"]
    except (ValueError, KeyError):
        return []
    found = []
    for test in listed:
        values = {item["name"]: item["value"] for item in test.get("properties", [])}
        kind = next((line.partition("=")[2] for line in values.get("ENVIRONMENT", [])
                     if line.startswith("PK_BENCHMARK=")), PLAIN)
        path = [line.partition(":")[2] for line in values.get("ENVIRONMENT_MODIFICATION", [])
                if line.startswith("PATH=path_list_prepend:")]
        if test.get("command"):
            found.append(Program(test["name"], test["command"], values.get("WORKING_DIRECTORY", "."), kind, path))
    return found


def asks(program: Program, extra: Sequence[str], report: str) -> Tuple[List[str], Dict[str, str]]:
    """The command of a program that writes its results to `report` ('': none), and what goes into its environment."""
    argv = [*program.argv, *extra]
    if not report:
        return argv, {}
    if program.kind == GOOGLE:  # where a flag of its own after '--' wins
        return [*argv, f"--benchmark_out={report}", "--benchmark_out_format=json"], {
            "BENCHMARK_REPETITIONS": str(RUNS), "BENCHMARK_DISPLAY_AGGREGATES_ONLY": "true"}
    if program.kind == CATCH2:
        return [*argv, "--reporter", "console", "--reporter", f"xml::out={report}"], {}
    return argv, {}


def read(program: Program, report: str) -> Tuple[List[Result], List[str]]:
    """What a program wrote down, and the lines about benchmarks that measured nothing."""
    try:
        with open(report, encoding="utf-8", errors="replace") as file:
            text = file.read()
        return google(program.name, json.loads(text)) if program.kind == GOOGLE else \
            (catch2(program.name, ElementTree.fromstring(text)), [])
    except (OSError, ValueError, KeyError, ElementTree.ParseError) as error:
        raise BenchError(f"{program.name} wrote no results that can be read: {error}")


def google(program: str, data: Dict[str, List[Dict[str, object]]]) -> Tuple[List[Result], List[str]]:
    """The median and the standard deviation where it ran more than once, else its one time. The CPU's, by which
    Google Benchmark itself goes, unless the benchmark asks for the clock's."""
    times: Dict[str, Dict[str, float]] = {}
    failed = []
    for row in data["benchmarks"]:
        name = re.sub(r"/repeats:\d+", "", str(row.get("run_name") or row["name"]))
        if row.get("error_occurred") or row.get("skipped"):
            failed.append(f"{program}/{name}: {row.get('error_message') or row.get('skip_message') or 'skipped'}")
            continue
        what = str(row.get("aggregate_name", "")) if row.get("run_type") == "aggregate" else "once"
        if what in ("once", "median", "stddev"):
            clock = "real_time" if re.search(r"/(?:real_time|manual_time|threads:\d+)", name) else "cpu_time"
            times.setdefault(name, {})[what] = float(str(row[clock])) * UNITS[str(row.get("time_unit", "ns"))]
    return [Result(f"{program}/{name}", time.get("median", time.get("once", 0.0)), time.get("stddev"))
            for name, time in times.items() if "median" in time or "once" in time], list(dict.fromkeys(failed))


def catch2(program: str, root: ElementTree.Element) -> List[Result]:
    """Its mean, of as many samples as it took."""
    found = []
    for case in root.iter("TestCase"):
        for row in case.iter("BenchmarkResults"):
            mean, spread = row.find("mean"), row.find("standardDeviation")
            if mean is not None:
                found.append(Result(f"{program}/{case.get('name')}/{row.get('name')}", float(mean.get("value", "0")),
                                    float(spread.get("value", "0")) if spread is not None else None))
    return found


def timed(program: str, seconds: Sequence[float]) -> Result:
    """A program without a framework: how long it ran each time."""
    return Result(program, statistics.median(seconds) * 1e9,
                  statistics.stdev(seconds) * 1e9 if len(seconds) > 1 else None)


def measure(pk, chosen: Sequence[Program]) -> Optional[List[Result]]:
    """Runs the benchmarks, whose output you see, and returns what they measured: None when one of them failed."""
    results: List[Result] = []
    failed = False
    env = pk.program_env()
    keep = bool(pk.save_to or pk.compare_with)
    for program in chosen:
        report = os.path.join(pk.root, pk.tree, "bench", f"{program.name}.txt") if keep else ""
        argv, more = asks(program, pk.extra, report)
        if report:
            os.makedirs(os.path.dirname(report), exist_ok=True)
            with contextlib.suppress(OSError):
                os.remove(report)
        pk.step(f"run {program.name}")
        if pk.loud:
            pk.show(argv)
        path = os.pathsep.join([*program.path, env.get("PATH", "")])
        seconds: List[float] = []
        status = 0
        while not status and len(seconds) < (RUNS if keep and program.kind == PLAIN else 1):
            flush()
            began = time.perf_counter()
            try:
                status = subprocess.run(argv, cwd=program.folder, env={**more, **env, "PATH": path},
                                        stdout=subprocess.DEVNULL if seconds else None).returncode
            except OSError as error:
                pk.cannot_run(argv[0], error)
            seconds.append(time.perf_counter() - began)
        if status:
            failed = True
            what, why = crash.explain(status)
            report_problem(Problem(
                "PK703" if what else "PK705",
                f"{program.name} {f'crashed: {what}' if what else f'failed (exit status {status})'}", why,
                [fix_hint(f"{pk.self_name} debug {program.name} {pk.type_lower} --variant={pk.variant}    "
                          "(stops where it breaks)")]), pk.root, pk.argv, pk.self_name)
        elif program.kind == PLAIN:
            results.append(timed(program.name, seconds))
            pk.info(f"{shown(results[-1].ns)} for the whole program")
        elif keep:
            try:
                measured, skipped = read(program, report)
            except BenchError as error:
                pk.die(str(error), "PK705", "a flag after '--' can say where they go" if pk.extra else "")
            results += measured
            for line in skipped:
                pk.warn(line)
    return None if failed else results


# -- what it was measured on ----------------------------------------------------

def cpu() -> str:
    """The processor's name."""
    system = host_platform()
    if system == "linux":
        for argv in (["cat", "/proc/cpuinfo"], ["lscpu"]):  # ARM's cpuinfo has no name in it
            found = re.search(r"^model name\s*:\s*(\S.*)$", capture(argv)[1], re.MULTILINE | re.IGNORECASE)
            if found and found.group(1).strip() != "-":
                return found.group(1).strip()
    elif system == "macos":
        code, text = capture(["sysctl", "-n", "machdep.cpu.brand_string"])
        if code == 0 and text.strip():
            return text.strip()
    elif system == "windows":
        try:
            import winreg

            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,  # type: ignore[attr-defined]
                                r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
                return str(winreg.QueryValueEx(key, "ProcessorNameString")[0]).strip()  # type: ignore[attr-defined]
        except (ImportError, OSError):
            pass
    return platform.processor() or host_arch()


# -- a run that is kept ---------------------------------------------------------

def save(path: str, results: Sequence[Result], about: Dict[str, str]) -> None:
    """One format for all of them, a line for each benchmark: git shows which one changed."""
    head = {"schema": 1, "pk": kit_version(),
            "date": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), **about}
    rows = [{"name": result.name, "ns": round(result.ns, 3),
             **({} if result.spread is None else {"spread": round(result.spread, 3)})} for result in results]
    text = json.dumps(head, indent=2)[:-2] + ',\n  "benchmarks": [\n' + ",\n".join(
        f"    {json.dumps(row)}" for row in rows) + "\n  ]\n}\n"
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as file:
        file.write(text)


def load(path: str) -> Tuple[Dict[str, Result], Dict[str, str]]:
    try:
        with open(path, encoding="utf-8-sig") as file:
            data = json.load(file)
        found = [Result(str(row["name"]), float(row["ns"]), float(row["spread"]) if "spread" in row else None)
                 for row in data["benchmarks"]]
    except OSError as error:
        raise BenchError(error.strerror or str(error))
    except (ValueError, KeyError, TypeError):
        raise BenchError("it isn't what 'pk bench --save' writes")
    return {result.name: result for result in found}, {
        key: str(value) for key, value in data.items() if isinstance(value, (str, int))}


def shown(ns: float) -> str:
    """1234.5 is 1.23 us."""
    unit = next((name for name in ("s", "ms", "us") if ns >= UNITS[name]), "ns")
    value = ns / UNITS[unit]
    return f"{value:.{0 if value >= 100 else 1 if value >= 10 else 2}f} {unit}"


def compare(before: Dict[str, Result], now: Sequence[Result], everything: bool) -> Dict[str, float]:
    """Prints a line for each benchmark, and returns by how many percent each changed. `everything` ran: what is only
    in `before` is gone."""
    names = [result.name for result in now] + ([name for name in before if name not in {r.name for r in now}]
                                               if everything else [])
    wide = max([len(name) for name in names] + [9])
    out(f"\n{C.bold}{'BENCHMARK':<{wide}}  {'BEFORE':>9}  {'NOW':>9}   CHANGE{C.reset}")
    after = {result.name: result for result in now}
    changes: Dict[str, float] = {}
    for name in names:
        old, new = before.get(name), after.get(name)
        said, color, noise = "new" if old is None else "gone", "", ""
        if old is not None and new is not None:
            changes[name] = 100.0 * (new.ns - old.ns) / old.ns if old.ns else 0.0
            said = f"{changes[name]:+.1f}%"
            if abs(new.ns - old.ns) <= max(old.spread or 0.0, new.spread or 0.0):
                noise = "   within the spread"
            else:
                color = C.red if changes[name] > 5 else C.green if changes[name] < -5 else ""
        out(f"{name:<{wide}}  {shown(old.ns) if old else '-':>9}  {shown(new.ns) if new else '-':>9}  "
            f"{color}{said:>7}{C.reset if color else ''}{C.dim if noise else ''}{noise}{C.reset if noise else ''}")
    return changes


def differs(before: Dict[str, str], now: Dict[str, str]) -> List[str]:
    """What else is another one than when `before` was saved, and can be why the times are."""
    return [f"{key} {before[key]}" for key in ("cpu", "compiler", "type") if before.get(key) and now.get(key) and
            before[key] != now[key]]
