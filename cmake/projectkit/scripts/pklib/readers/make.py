"""make (Unix Makefiles, MinGW Makefiles, MSYS Makefiles, NMake Makefiles):
what 'cmake --build' prints with a Makefile generator. Compiler and linker
errors are read by compilers.py, whatever the build tool."""

from __future__ import annotations

import re
from typing import List, Tuple

from . import Context, excerpt, line_filter
from .cmake import CMakeFilter

PROGRESS = re.compile(r"^\[\s*\d+%\] ")
# a Makefile CMake wrote that make can't read
BROKEN = re.compile(r"^[^\n:]*(?:Makefile2?|(?:build|flags|depend|compiler_depend)\.make):\d+: \*\*\* ", re.MULTILINE)
MAKE = re.compile(r"^(?:g|mingw32-|n)?make(?:\[\d+\])?: ")
# one make telling the next that it failed
CHAIN = re.compile(MAKE.pattern + r"(?:\*\*\* (?:\[[^\n]*\] Error |Waiting for unfinished)|(?:Entering|Leaving) dir)")
QUIET = ("Scanning dependencies of target ", "Consolidate compiler generated dependencies of target ")


@line_filter("make")
class MakeFilter(CMakeFilter):
    """Progress ([ 42%] Building ..., Built target ...) goes to the status
    line, make's own directory and error lines are left out (the problem says
    what failed), and everything else is printed: warnings, and errors, for make
    only says afterwards that a step failed."""

    holds_errors = False

    def line(self, text: str) -> Tuple[bool, str]:
        if PROGRESS.match(text):
            self.block = "ok"
            return False, text
        if text.startswith(QUIET):
            return False, text
        if MAKE.match(text):
            if "***" in text:
                self.block = "failed"
            return False, ""
        if text.startswith(("CMake ", "-- ", "The following files were")) or self.block in ("warning", "error",
                                                                                            "glob"):
            return super().line(text)
        return self.block != "failed" and bool(text.strip()), ""


@excerpt("make")
def last_lines(text: str, context: Context, limit: int = 30) -> List[str]:
    """What the filter prints, and what it doesn't: CMake's error, and what comes after the first job that failed. A
    command that fails without a word has only make's line."""
    quiet, lines, said = MakeFilter(), text.splitlines(), []
    for line in lines:
        keep = quiet.line(line)[0] or quiet.block in ("error", "failed")
        if keep and line.strip() and not CHAIN.match(line) and ("***" in line or not MAKE.match(line)):
            said.append(line)
    return said[-limit:] or [line for line in lines if "***" in line][:1]
