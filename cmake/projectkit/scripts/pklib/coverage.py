"""pk coverage: which lines of the project its tests ran.

The counts come from gcov, or from LLVM's reader of the same files for Clang.
Both write one text file per source file, and that text is all this reads: it
has looked the same in every version of the two.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
from typing import Dict, List, NamedTuple, Tuple

from .common import C, capture, have, host_platform, out

Lines = Dict[int, int]  # line number -> how often it ran

_LINE = re.compile(r"^\s*([-#=$%0-9.kMG*]+):\s*([0-9]+):(.*)$")


class CoverageError(Exception):
    pass


class Reader(NamedTuple):
    argv: Tuple[str, ...]
    name: str


def reader(compiler: str, kind: str) -> Reader:
    """What reads this compiler's counts: gcov-14 for g++-14, llvm-cov-18 for clang++-18."""
    folder, base = os.path.split(compiler)
    base = re.sub(r"\.exe$", "", base)
    version = re.search(r"-([0-9.]+)$", base)
    suffix = version.group(0) if version else ""
    if "clang" in kind:
        if host_platform() == "macos" and capture(["xcrun", "--find", "llvm-cov"])[0] == 0:
            return Reader(("xcrun", "llvm-cov", "gcov"), "llvm-cov")
        names, tail = [f"llvm-cov{suffix}", "llvm-cov"], ("gcov",)
    else:
        prefix = re.sub(r"(?:g\+\+|gcc|c\+\+|cc)(?:-[0-9.]+)?$", "", base)
        names, tail = [f"{prefix}gcov{suffix}", f"gcov{suffix}", "gcov"], ()
    for name in names:
        beside = os.path.join(folder, name + (".exe" if os.name == "nt" else ""))
        if folder and os.path.isfile(beside):
            return Reader((beside, *tail), name)
        if have(name):
            return Reader((shutil.which(name) or name, *tail), name)
    raise CoverageError(names[0])


def counts(tree: str, tool: Reader, root: str) -> Dict[str, Lines]:
    """The project's files the tree was built from, and their lines' counts.
    A header compiled into several objects has the sum of them. An object
    nothing ran has a .gcno and no .gcda, and counts with 0."""
    data = [os.path.join(folder, name) for folder, _dirs, names in os.walk(tree) for name in names
            if name.endswith(".gcno")]
    built = targets(tree)
    data = [path for path in data if any(within(os.path.realpath(path), folder) for folder in built)] or data
    found: Dict[str, Lines] = {}
    with tempfile.TemporaryDirectory(prefix="pk-coverage.") as work:
        for number, path in enumerate(sorted(data)):
            place = os.path.join(work, str(number))
            os.mkdir(place)
            done = subprocess.run([*tool.argv, "-p", "-o", os.path.dirname(path), path], cwd=place,
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            texts = [name for name in os.listdir(place) if name.endswith(".gcov")]
            if done.returncode != 0 and not texts:
                said = done.stdout.decode("utf-8", "replace").strip()
                raise CoverageError(said.splitlines()[-1] if said else tool.name)
            for name in texts:
                source, lines = parse(os.path.join(place, name))
                if not source:
                    continue
                source = os.path.realpath(os.path.join(tree, source))
                relative = os.path.relpath(source, root).replace(os.sep, "/") if within(source, root) else ""
                if not relative or relative.startswith(("build/", "../")) or not os.path.isfile(source):
                    continue
                known = found.setdefault(relative, {})
                for line, count in lines.items():
                    known[line] = known.get(line, 0) + count
    return found


def targets(tree: str) -> List[str]:
    """The folders CMake has for the objects of the tree's targets: those of an
    app that '--no-apps' left out since are still lying in theirs."""
    try:
        with open(os.path.join(tree, "CMakeFiles", "TargetDirectories.txt"), encoding="utf-8",
                  errors="surrogateescape") as file:
            return [line.strip() for line in file if line.strip().endswith(".dir")]
    except OSError:
        return []


def within(path: str, root: str) -> bool:
    try:
        return os.path.commonpath([os.path.realpath(root), path]) == os.path.realpath(root)
    except ValueError:  # another drive
        return False


def parse(path: str) -> Tuple[str, Lines]:
    """One .gcov file: the source it is about, and the lines that have code."""
    source, lines = "", {}  # type: str, Lines
    with open(path, encoding="utf-8", errors="replace") as file:
        for text in file:
            match = _LINE.match(text)
            if not match:
                continue
            count, line, rest = match.group(1), int(match.group(2)), match.group(3)
            if line == 0:
                if rest.startswith("Source:"):
                    source = rest[len("Source:"):].strip()
                continue
            if count == "-":
                continue
            value = 0 if count[0] in "#=$%" else int(re.sub(r"\D", "", count.split(".")[0]) or 0) or 1
            lines[line] = max(lines.get(line, 0), value)  # a template has the line once for each of its types
    return source, lines


def ranges(numbers: List[int]) -> str:
    """[3, 4, 5, 9] is '3-5, 9'."""
    parts: List[List[int]] = []
    for number in sorted(numbers):
        if parts and number == parts[-1][1] + 1:
            parts[-1][1] = number
        else:
            parts.append([number, number])
    return ", ".join(str(a) if a == b else f"{a}-{b}" for a, b in parts)


def lcov(found: Dict[str, Lines], root: str) -> str:
    """The format editors and Codecov read."""
    text = ["TN:"]
    for name, lines in sorted(found.items()):
        text.append(f"SF:{os.path.join(os.path.realpath(root), *name.split('/'))}")
        text += [f"DA:{line},{count}" for line, count in sorted(lines.items())]
        text += [f"LF:{len(lines)}", f"LH:{sum(1 for count in lines.values() if count)}", "end_of_record"]
    return "\n".join(text) + "\n"


def percent(hit: int, total: int) -> float:
    return 100.0 * hit / total if total else 100.0


def table(found: Dict[str, Lines]) -> float:
    """Prints a line for every file, and returns the whole project's percentage."""
    wide = max([len(name) for name in found] + [5])
    out(f"\n{C.bold}{'FILE':<{wide}}  LINES   RUN      NOT RUN{C.reset}")
    ran = every = 0
    for name, lines in sorted(found.items()):
        hit = sum(1 for count in lines.values() if count)
        ran, every = ran + hit, every + len(lines)
        share = percent(hit, len(lines))
        color = C.green if share >= 90 else C.yellow if share >= 60 else C.red
        missing = ranges([line for line, count in lines.items() if not count])
        missing = missing if len(missing) <= 60 else missing[:60].rsplit(",", 1)[0] + ", ..."
        out(f"{name:<{wide}}  {len(lines):>5}  {color}{share:5.1f}%{C.reset}   {missing}")
    total = percent(ran, every)
    out(f"{C.bold}{'all':<{wide}}  {every:>5}  {total:5.1f}%{C.reset}")
    return total
