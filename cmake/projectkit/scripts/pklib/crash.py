"""How a program ended that was stopped by the system: a signal, or one of
Windows' exception codes as its exit status. In a shell the shell says
'Segmentation fault'; under 'pk run' pk has to, or the program just ends."""

from __future__ import annotations

import os
import re
import shutil
import signal
from typing import Dict, List, Tuple

MEMORY = "it used memory that isn't its own: a null or dangling pointer, or an index out of range"
ABORT = "an assert() failed, nobody caught an exception, or the C++ library found a mistake: its message is above"
INSTRUCTION = "this processor doesn't have an instruction in it (built with -march=native elsewhere?), or the code " \
              "went where undefined behavior sent it"

# name: (what a shell calls it, why)
SIGNALS: Dict[str, Tuple[str, str]] = {
    "SIGSEGV": ("segmentation fault", MEMORY + ", or recursion that never ends"),
    "SIGBUS": ("bus error", MEMORY),
    "SIGABRT": ("aborted", ABORT),
    "SIGFPE": ("arithmetic error", "an integer was divided by zero"),
    "SIGILL": ("illegal instruction", INSTRUCTION),
    "SIGTRAP": ("trapped", "the compiler put a trap where the code can't go: undefined behavior"),
    "SIGKILL": ("killed", "the system does that when memory runs out; so does 'kill -9'"),
}
CODES: Dict[int, Tuple[str, str]] = {
    0xC0000005: ("access violation", MEMORY),
    0xC00000FD: ("stack overflow", "recursion that never ends, or a very large local array"),
    0xC0000094: ("division by zero", "an integer was divided by zero"),
    0xC0000374: ("heap corruption", "it wrote past the end of memory it had allocated, or freed it twice"),
    0xC0000409: ("aborted", ABORT + "; or a buffer on the stack was overrun"),
    0xC000001D: ("illegal instruction", INSTRUCTION),
    0xC0000135: ("a DLL is missing", "a DLL it needs is not next to it and not on PATH"),
    0xC0000139: ("a DLL is the wrong one", "a DLL has no function by the name it asks for: another version comes "
                                           "first on PATH"),
    0xC000007B: ("a DLL is the wrong one", "a 32-bit DLL comes first on PATH for a 64-bit program, or the other way "
                                           "round"),
}


def exit_status(status: int) -> int:
    """What pk itself ends with: 128 + the signal, as a shell does; Windows'
    codes as the signed number sys.exit() takes."""
    if status < 0 and os.name != "nt":
        return 128 - status
    return status - (1 << 32) if status >= 1 << 31 else status


def of_a_tool(status: int) -> int:
    """A tool's exit status, where 250 is -6: PyPI's cmake and ninja are a
    Python script that passes on what the program ended with."""
    return status - 256 if os.name != "nt" and 240 < status < 256 else status


def explain(status: int) -> Tuple[str, str]:
    """(what happened, why) when the system stopped the program, else ("", "").
    Ctrl-C, 'kill' and a closed pipe are no crash."""
    if os.name == "nt":
        code = status & 0xFFFFFFFF
        what, why = CODES.get(code, ("", ""))
        return (f"{what} (0x{code:08X})", why) if what else ("", "")
    if status >= 0:
        return "", ""
    try:
        name = signal.Signals(-status).name
    except ValueError:
        return "", ""
    what, why = SIGNALS.get(name, ("", ""))
    return (f"{what} ({name})", why) if what else ("", "")


def missing_dlls(exe: str, dump: str, search: List[str]) -> List[str]:
    """The DLLs `objdump -p` lists for the program that are in none of the
    folders Windows looks in."""
    root = os.environ.get("SystemRoot", "C:\\Windows")
    folders = [os.path.dirname(exe), os.path.join(root, "System32"), root, *search]
    names = re.findall(r"^\s*DLL Name: (.+?)\s*$", dump, re.MULTILINE)
    return [name for name in names if not name.lower().startswith(("api-ms-", "ext-ms-"))
            and not any(os.path.isfile(os.path.join(folder, name)) for folder in folders if folder)]


def debugger(exe: str) -> str:
    """The command that shows where, with the debugger there is here."""
    if shutil.which("gdb"):
        return f'gdb -ex run --args "{exe}"'
    return f'lldb -o run -- "{exe}"' if shutil.which("lldb") else ""
