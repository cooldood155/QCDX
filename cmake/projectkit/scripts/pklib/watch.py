"""pk watch: a pk command again, every time a file of the project changes.

A build or a test is finished first and then compared with what changed under
it. A program 'pk watch run' started is stopped, built and started again.
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
from typing import Dict, List, Optional, Tuple

from .common import C, flush, out
from .problems import Problem, closest, fix_hint, report

COMMANDS = ("build", "test", "run", "stage", "analyze", "sanitize", "memcheck", "coverage", "bench", "format",
            "configure", "verify", "debug")
SKIP = {".git", "build", "stage", "_install", "__pycache__", ".cache", ".conan-cache", "node_modules"}
Files = Dict[str, Tuple[int, int]]


def snapshot(root: str) -> Files:
    """Every file with its time and size. Not what a build writes, nor what an
    editor keeps next to a file it has open."""
    found: Files = {}
    folders = [root]
    while folders:
        folder = folders.pop()
        try:
            entries = list(os.scandir(folder))
        except OSError:  # deleted since
            continue
        for entry in entries:
            name = entry.name
            try:
                if entry.is_dir(follow_symlinks=False):
                    if name not in SKIP and not name.startswith(("build-", "cmake-build-")):
                        folders.append(entry.path)
                elif not name.startswith((".#", "#", "4913")) and not name.endswith(("~", ".swp", ".swx", ".tmp")) \
                        and name not in ("CMakeUserPresets.json", "compile_commands.json"):
                    state = entry.stat()
                    found[entry.path] = (state.st_mtime_ns, state.st_size)
            except OSError:
                continue
    return found


def changes(before: Files, after: Files) -> List[str]:
    return sorted(path for path in {*before, *after} if before.get(path) != after.get(path))


def named(paths: List[str], root: str) -> str:
    short = [os.path.relpath(path, root).replace(os.sep, "/") for path in paths]
    return ", ".join(short[:3]) + (f" and {len(short) - 3} more" if len(short) > 3 else "")


class Watch:
    def __init__(self, root: str, command: List[str], self_name: str) -> None:
        self.root, self.command, self.self_name = root, command, self_name
        self.pause = 0.3
        self.process: Optional[subprocess.Popen] = None

    def look(self) -> Files:
        """A snapshot, and a pause after it that is long for a project where one takes long."""
        started = time.monotonic()
        found = snapshot(self.root)
        self.pause = min(max(0.3, 10 * (time.monotonic() - started)), 5)
        return found

    def settled(self, before: Files) -> Files:
        """What is there once nothing changes any more: a 'git checkout' or an editor writes more than one file."""
        while True:
            time.sleep(0.2)
            now = self.look()
            if now == before:
                return now
            before = now

    def start(self) -> None:
        flush()
        env = dict(os.environ, PK_WATCHED="1")
        own = {"start_new_session": True} if os.name != "nt" else {}
        self.process = subprocess.Popen([sys.executable, os.path.abspath(sys.argv[0]), *self.command], env=env,
                                        **(own if self.command[0] in ("run", "debug") else {}))

    def stop(self) -> None:
        """The program and what it started."""
        process = self.process
        if process is None or process.poll() is not None:
            return
        if os.name == "nt":
            subprocess.call(["taskkill", "/T", "/F", "/PID", str(process.pid)], stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL)
        else:
            for sent in (signal.SIGTERM, signal.SIGKILL):
                try:
                    os.killpg(process.pid, sent) if self.command[0] in ("run", "debug") else process.send_signal(sent)
                    process.wait(3)
                    break
                except (subprocess.TimeoutExpired, OSError):
                    continue
        process.wait()

    def once(self, before: Files) -> Files:
        """Runs the command, and comes back when a file has changed since `before`."""
        self.start()
        said = False
        while True:
            running = self.process is not None and self.process.poll() is None
            if not running and not said:
                said = True
                status = self.process.returncode if self.process else 0
                word = f"{C.green}ok{C.reset}" if status == 0 else f"{C.red}exit code {status}{C.reset}"
                out(f"{word}{C.dim}, watching {len(before)} files (Ctrl+C ends it){C.reset}\n")
                flush()
            if not running or self.command[0] == "run":
                now = self.look()
                changed = changes(before, now)
                if changed:
                    now = self.settled(now)
                    out(f"{C.bold}changed:{C.reset} {named(changes(before, now) or changed, self.root)}")
                    self.stop()
                    return now
            time.sleep(self.pause)

    def loop(self) -> int:
        files = self.look()
        try:
            while True:
                files = self.once(files)
        except KeyboardInterrupt:
            self.stop()
            out("")
            return 0


def main(args: List[str], root: str, self_name: str) -> int:
    command = args or ["build"]
    if command[0] not in COMMANDS:
        right = closest(command[0], COMMANDS)
        report(Problem("PK105", f"watch: '{command[0]}' is no command to run again and again", fixes=[
            *([fix_hint(f"{self_name} watch {right}")] if right else []),
            fix_hint(f"{self_name} watch [COMMAND [flag...]]    ({', '.join(COMMANDS[:4])}, ...; build without one)")],
            status=2))
        return 2
    out(f"{C.bold}{self_name} {' '.join(command)}{C.reset}, now and every time a file changes")
    return Watch(root, command, self_name).loop()
