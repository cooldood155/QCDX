"""ninja, the build tool: its progress lines, which step failed, and its own
errors. What the compiler said in that step is compilers.py's. Alpine's ninja
is samurai, with words of its own."""

from __future__ import annotations

import re
from typing import List, Optional, Tuple

from ..problems import fix_hint, fix_run
from . import Context, Diagnosis, excerpt, line_filter, reader
from .cmake import CMakeFilter

STATUS = re.compile(r"^\[\d+/\d+\] ")
# ninja's own complaints about its files: half written, or not ninja's at all
BROKEN = re.compile(r"^ninja: (?:error|fatal): (?:loading '|[^\n:]*\.ninja:\d+: (?!multiple rules generate )"
                    r"|(?:loading|opening) (?:build|deps) log|[^\n]*\.ninja_(?:log|deps))"
                    r"|^ninja: build stopped: Error writing to (?:build|deps) log: Is a directory"
                    r"|^ninja: (?:\S*\.ninja:\d+:\d+: |open \S*\.ninja(?:_log|_deps)?(?:\.tmp)?: )", re.MULTILINE)
# what says nothing: samurai's are in lower case
NOISE = ("ninja: build stopped", "ninja: no work to do", "ninja: Entering directory", "ninja: entering directory",
         "ninja: nothing to do", "ninja: subcommand", "ninja: cannot make progress")
FAILED = ("FAILED: ", "ninja: job ")  # samurai: job failed with status 1: COMMAND


@line_filter("ninja")
class NinjaFilter(CMakeFilter):
    """Progress goes to the status line; what a step prints while it works
    (warnings) is printed; a failed step is printed with the problem. CMake's
    lines, when it re-runs to regenerate build.ninja, are read as CMake's."""

    def line(self, text: str) -> Tuple[bool, str]:
        if STATUS.match(text):
            self.block = "ok"
            return False, text
        if text.startswith(FAILED):
            self.block = "failed"
            return False, ""
        if text.startswith(NOISE):
            return False, ""
        if text.startswith(("CMake ", "-- ", "The following files were")) or self.block in ("warning", "error",
                                                                                            "glob"):
            return super().line(text)
        return self.block != "failed" and bool(text.strip()), ""


@excerpt("ninja")
def failed_step(text: str, context: Context, limit: int = 30) -> List[str]:
    """The output of the first failed step, without its (huge) command line
    unless verbose; its output file goes to context["target"]."""
    lines = text.splitlines()
    start = next((index for index, line in enumerate(lines) if line.startswith(FAILED)), -1)
    if start < 0:
        return [line for line in lines if line.strip() and not STATUS.match(line)
                and not line.startswith(NOISE[2:4])][-limit:]
    target = re.match(r"FAILED: (?:\[code=\d+\] )?(\S+)", lines[start]) or re.search(r" -o (\S+)", lines[start])
    context["target"] = target.group(1) if target else ""
    block = [lines[start]]
    skip_command = not context.get("verbose")
    if skip_command and not lines[start].startswith("FAILED: "):  # samurai has the command on the same line
        block, skip_command = [f"FAILED: {context['target']}"], False
    for line in lines[start + 1:]:
        if STATUS.match(line) or line.startswith((*NOISE, *FAILED)):
            break
        if skip_command:  # the command line ninja prints after FAILED:
            skip_command = False
            continue
        block.append(line)
    if len(block) > limit:
        block = block[:limit] + [f"... ({len(block) - limit} more lines in the log)"]
    return block


# Ninja's own, pip's and MSYS2's work in UTF-8. WinLibs' gets ??? for a letter Windows' code page doesn't have
@reader(("configure", "build"), order=15)
def code_page(text: str, context: Context) -> Optional[Diagnosis]:
    if not re.search(r"ninja: (?:fatal|error): chdir to '[^'\n]*\?[^'\n]*' - ", text):
        return None
    return Diagnosis("PK214", "this ninja only knows the letters of Windows' code page, and the path of the project "
                              "has others", [
        fix_hint("pip install ninja    (one that knows them all, if it is the first on PATH)"),
        fix_hint("or move the project to a folder with a plain name")])


@reader("build", "ninja", order=20)
def build_files(text: str, context: Context) -> Optional[Diagnosis]:
    if BROKEN.search(text) or "ninja: error: rebuilding 'build.ninja'" in text:
        return Diagnosis("PK603", "ninja could not load or regenerate build.ninja", [
            fix_run(["pk", "rebuild"], "make the tree again, with the flags it had")])
    return None


@reader("build", "ninja", order=25)
def no_archiver(text: str, context: Context) -> Optional[Diagnosis]:
    found = re.search(r"CMAKE_(AR|RANLIB|LINKER)-NOTFOUND", text)
    if not found:
        return None
    tool = found.group(1).lower().replace("linker", "ld")
    return Diagnosis("PK300", f"the compiler has no '{tool}' next to it: CMake looked for {tool} and the "
                              f"compiler's own (<target>-{tool}), and found neither", [
        fix_hint("install binutils    (the package of ar, ld and ranlib)"),
        fix_run(["pk", "rebuild"], "after installing it")])
