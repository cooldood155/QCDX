"""make (Unix Makefiles, MinGW Makefiles, MSYS Makefiles, NMake Makefiles):
what 'cmake --build' prints with a Makefile generator. Compiler and linker
errors are read by compilers.py, whatever the build tool."""

from __future__ import annotations

import re
from typing import Tuple

from . import line_filter
from .cmake import CMakeFilter

PROGRESS = re.compile(r"^\[\s*\d+%\] ")
# a Makefile CMake wrote that make can't read
BROKEN = re.compile(r"^[^\n:]*(?:Makefile2?|(?:build|flags|depend|compiler_depend)\.make):\d+: \*\*\* ", re.MULTILINE)
MAKE = re.compile(r"^(?:g|mingw32-|n)?make(?:\[\d+\])?: ")
QUIET = ("Scanning dependencies of target ", "Consolidate compiler generated dependencies of target ")


@line_filter("make")
class MakeFilter(CMakeFilter):
    """Progress ([ 42%] Building ..., Built target ...) goes to the status
    line, make's own directory and error lines are left out (the problem says
    what failed), and everything else (warnings) is printed."""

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
