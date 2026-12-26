"""Runs clang-tidy for a target that has C++ modules (Modules.cmake).

  tidy_modules.py <read|skip> <clang-tidy> [its arguments...] <source> -- <compile command>

CMake hands clang-tidy the compile command without the flags that say where the
modules are: it keeps those next to the object file. 'read' adds them, for a
Clang of clang-tidy's own version. 'skip' is for every other compiler, whose
modules clang-tidy can't read: a source that has or imports one isn't checked.
"""

import re
import shlex
import subprocess
import sys

USES = re.compile(r"^[ \t]*(?:(?:export[ \t]+)?(?:module|import)[ \t]+[\w.:]+[^;\n]*;|module[ \t]*;)", re.MULTILINE)
OTHERS = ("-fmodules-ts", "-fmodule-mapper=", "-fdeps-", "-fmodule-only")  # GCC's, which Clang doesn't know


def read(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as file:
            return file.read()
    except OSError:
        return ""


def main(how, command):
    if "--" not in command:
        return subprocess.call(command)
    end = command.index("--")
    source, flags = command[end - 1], command[end + 1:]
    if how == "skip":
        if USES.search(read(source)):
            return 0
        flags = [flag for flag in flags if not flag.startswith(OTHERS)]
    elif "-o" in flags[:-1]:
        said = shlex.split(read(flags[flags.index("-o") + 1] + ".modmap"))
        flags += [flag for flag in said if not flag.startswith("-fmodule-output")]
    return subprocess.call([*command[:end + 1], *flags])


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2:]))
