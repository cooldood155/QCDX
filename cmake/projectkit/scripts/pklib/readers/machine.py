"""The machine itself, under any tool: no memory, no disk space or no more
processes, a program that still runs, a folder nothing can run from, a clock
that is behind. Read before what a tool says of its own: it only says that it
failed."""

from __future__ import annotations

import os
import re
import tempfile
import time
from typing import Dict, List, Optional

from ..problems import fix_hint, fix_run
from . import Context, Diagnosis, reader

STEPS = ("deps", "configure", "build", "install")

# GCC, its linker, Clang, MSVC, the shell of a build step, and the build tool starting one
MEMORY = re.compile(r"Killed signal terminated program|internal compiler error: Killed|terminated with signal 9\b"
                    r"|unable to execute command: Killed|virtual memory exhausted|out of memory allocating"
                    r"|memory exhausted$|LLVM ERROR: out of memory|Cannot allocate memory"
                    r"|\b(?:fatal )?error (?:C1060|C1076|LNK1102)\b|^\S*sh: .*\bKilled\b|\*\*\* .*\bKilled$"
                    r"|Not enough memory resources|: Out of memory\b", re.MULTILINE)  # the last is musl's
PROCESSES = re.compile(r"(?:fork|posix_spawn|pthread_create|clone)\b.*Resource temporarily unavailable"
                       r"|(?:retry: )?fork: .*(?:Resource temporarily unavailable|No child processes)", re.IGNORECASE)
DISK = re.compile(r"No space left on device|not enough space on the disk|(?:Dis[ck] )?quota exceeded|\berror LNK1180\b"
                  r"|insufficient disk space", re.IGNORECASE)
FILES = re.compile(r"Too many open files|No file descriptors available", re.IGNORECASE)
CLOCK = re.compile(r"still dirty after \d+ tries")
# ld, lld and link.exe that may not write their output: on Windows it is still running
RUNNING = re.compile(r"cannot open output file (?P<ld>\S.*?): (?:Permission denied|Text file busy|Device or resource "
                     r"busy)"
                     r"|LNK1168: cannot open (?P<link>.+?) for writing"
                     r"|LNK1104: cannot open file '(?P<open>[^']+\.(?:exe|dll))'"
                     r"|failed to (?:open|write)(?: output)? '?(?P<lld>[^'\n]*?\.(?:exe|dll))'?: permission denied",
                     re.IGNORECASE)
# Smart App Control and other rules (0x11C7), Defender, a group policy
BLOCKED = re.compile(r"Application Control policy has blocked|contains a virus or potentially unwanted software"
                     r"|blocked by (?:group policy|your (?:system )?administrator)", re.IGNORECASE)
NO_EXEC = re.compile(r"^(?:\S*sh: (?:\d+: |line \d+: )?)(?P<sh>/[^\n]+?): Permission denied$", re.MULTILINE)


def fewer_jobs(context: Context) -> List[Dict[str, object]]:
    """The command that failed with half the jobs it had, or [] when it had one."""
    argv = [str(word) for word in context.get("argv") or ()]  # type: ignore[union-attr]
    end = argv.index("--") if "--" in argv else len(argv)
    kept: List[str] = []
    jobs, value = 0, False
    for word in argv[:end]:
        found = re.fullmatch(r"(?:-j=?|--jobs=)(\d+)", word)
        if value or found:
            jobs = int(found.group(1) if found else word) if found or word.isdigit() else jobs
            value = False
        elif word in ("-j", "--jobs"):
            value = True
        else:
            kept.append(word)
    jobs = jobs or (os.cpu_count() or 1) + 2  # what Ninja takes by itself
    if not kept or context.get("step") != "build" or jobs == 1:
        return []
    return [fix_run(["pk", *kept, f"-j{max(1, jobs // 2)}", *argv[end:]], "fewer compilers at once", rerun=False)]


@reader(STEPS, order=1)
def no_memory(text: str, context: Context) -> Optional[Diagnosis]:
    killed = context.get("status") in (-9, 137, 247)  # 247 is -9 of PyPI's cmake
    if not killed and not MEMORY.search(text):
        return None
    why = "this machine (or the container's limit) had no memory left for the compiler" if MEMORY.search(text) else \
        f"the system killed {context.get('tool') or 'it'}, as it does when memory runs out"
    return Diagnosis("PK607", why, [
        *fewer_jobs(context),
        fix_hint("close what takes memory, or give the machine more: swap, or a higher limit for the container")])


@reader(STEPS, order=2)
def no_processes(text: str, context: Context) -> Optional[Diagnosis]:
    if not PROCESSES.search(text):
        return None
    return Diagnosis("PK607", "this user (or the container) may not start any more processes", [
        *fewer_jobs(context), fix_hint("raise the limit: ulimit -u, or docker run --pids-limit")])


@reader((*STEPS, "test"), order=3)
def no_disk(text: str, context: Context) -> Optional[Diagnosis]:
    if not DISK.search(text):
        return None
    import shutil

    where = "the disk is full"
    for folder, what in ((str(context.get("root") or "."), "the project's disk is full"),
                         (tempfile.gettempdir(), f"the disk of {tempfile.gettempdir()} is full: compilers keep their "
                                                 "temporary files there (TMPDIR names another folder)")):
        try:
            if shutil.disk_usage(folder).free < 1 << 20:
                where = what
                break
        except OSError:
            continue
    return Diagnosis("PK215", where, [fix_hint("free some space ('pk full-clean' deletes what this project built), "
                                               "then run it again")])


@reader(STEPS, order=3)
def few_files(text: str, context: Context) -> Optional[Diagnosis]:
    if not FILES.search(text):
        return None
    return Diagnosis("PK215", "this shell may open too few files", [fix_hint("ulimit -n 4096    (then run it again)")])


@reader(STEPS, order=4)
def still_running(text: str, context: Context) -> Optional[Diagnosis]:
    found = RUNNING.search(text)
    if not found:
        return None
    path = next(name for name in found.groups() if name)
    name = re.split(r"[\\/]", path)[-1]
    if os.name != "nt" and not re.search(r"\.(?:exe|dll)$", name) and "busy" not in found.group(0):
        return None
    return Diagnosis("PK608", f"{name} is still running (or open in another program), and Windows does not replace "
                              "it then" if name.lower().endswith((".exe", ".dll")) else f"{name} is still running", [
        fix_hint(f"close it, then run this again    (taskkill /F /IM {name} ends it at once)"
                 if name.lower().endswith(".exe") else "close the program that uses it, then run this again")])


@reader((*STEPS, "test"), order=5)
def blocked(text: str, context: Context) -> Optional[Diagnosis]:
    found = BLOCKED.search(text)
    if not found:
        return None
    virus = "virus" in found.group(0).lower()
    return Diagnosis("PK216", "a virus scanner takes a program of this build for a virus" if virus else
                     "Smart App Control (or a rule of this computer) blocks a program of this build", BLOCKED_FIX)


BLOCKED_FIX = [fix_hint("allow it in Windows Security    (pk explain PK216 says where)"),
               fix_hint("or build on a computer or drive without that rule    (WSL has none)")]


@reader(("configure", "build"), order=5)
def no_exec(text: str, context: Context) -> Optional[Diagnosis]:
    for found in NO_EXEC.finditer(text):
        why = cannot_run_from(found.group("sh"))
        if why:
            return Diagnosis("PK215", why, [NO_EXEC_FIX])
    return None


NO_EXEC_FIX = fix_hint("move the project to a folder programs can run from, like your home folder")


def cannot_run_from(path: str) -> str:
    """Why no program in this folder can run ('' when they can): a USB drive,
    Android's /sdcard, a /tmp that is mounted noexec."""
    try:
        if not os.statvfs(path).f_flag & os.ST_NOEXEC:
            return ""
    except (OSError, AttributeError):
        return ""
    return f"{path} is on a drive that is mounted 'noexec': no program there may run"


@reader("build", order=6)
def clock_behind(text: str, context: Context) -> Optional[Diagnosis]:
    if not CLOCK.search(text):
        return None
    now = time.strftime("%Y-%m-%d %H:%M")
    return Diagnosis("PK603", "CMake's or the project's files are dated in the future, so they are newer than "
                              f"anything built now: it is {now} for this machine", [
        fix_hint("set the clock when that is wrong    (Linux: sudo timedatectl set-ntp true)"),
        fix_hint("give the files a date of today: touch the ones 'find . -newermt now' lists")])
