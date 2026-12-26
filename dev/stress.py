#!/usr/bin/env python3
"""Stress-tests pk on this machine: real projects, created, built, tested and
run in the places and states people have them in.

    python dev/stress.py                  every case this machine can run
    python dev/stress.py --quick          a few of each group (minutes)
    python dev/stress.py paths git        only these groups ('--list' shows them)
    python dev/stress.py -k "with space"  only the cases with these words in their name
    python dev/stress.py --conan          also the cases that install packages with Conan
    python dev/stress.py --fuzz=5000      that many random command lines (--seed=N repeats a run)
    python dev/stress.py --pk=pk_dev      an installed pk instead of this checkout's

Every pk command any case runs has to keep the same rules (Box.judge):

  - no Python traceback or warning, and no hang
  - an exit code pk documents (0, 1, 2, 130 for Ctrl-C, 141 for a closed pipe)
  - when it fails, it says so with a code and a fix (error[PKnnn] ... fix ...)

A case that needs something this machine lacks (a shell, a compiler, Windows)
is skipped and says what. The folders and output of failed cases are kept, and
the end of the run says where. Nothing outside the run's own folder is touched:
HOME, ~/.pk, git's configuration and Conan's cache are all the run's own.

Standard library only, Python 3.9+, every system.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import platform
import random
import re
import shutil
import signal
import site
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, NamedTuple, Optional, Sequence, Set, Tuple, Union

ROOT = Path(__file__).resolve().parents[1]
WINDOWS = os.name == "nt"
MACOS = sys.platform == "darwin"
OS_RELEASE = Path("/etc/os-release")
UBUNTU_24 = OS_RELEASE.is_file() and 'VERSION_ID="24.04"' in OS_RELEASE.read_text(encoding="utf-8", errors="replace")
BASE = ["--deps=none", "--vcs=none"]  # no network, no repository: only CMake, Ninja and a compiler

# What picks a compiler and its flags: taken out of the run, but for the case that is about them. A conda or Nix
# shell has its compiler only there, so with none on PATH they stay.
COMPILER_VARIABLES = ("CC", "CXX", "CFLAGS", "CXXFLAGS", "CPPFLAGS", "LDFLAGS", "CMAKE_GENERATOR")
BAD_OUTPUT = (
    "Traceback (most recent call last)", "SyntaxWarning:", "DeprecationWarning:", "ResourceWarning:",
    "Exception ignored in", "kit_problems failed", "Fatal Python error", "RecursionError", "error[PK999]",
)
EXIT_CODES = (0, 1, 2, 130, 141)


class Skip(Exception):
    """The machine lacks something the case needs."""


class Fail(Exception):
    pass


class Done(NamedTuple):
    argv: List[str]
    cwd: str
    code: int
    out: str
    seconds: float

    def has(self, *words: str) -> bool:
        return all(word in self.out for word in words)


class Case(NamedTuple):
    group: str
    name: str
    run: Callable[["Box"], None]
    quick: bool
    alone: bool


CASES: List[Case] = []
NEW_HERE: List[str] = []  # what new_on() caught, with the whole log
GROUPS: Dict[str, str] = {
    "paths": "project folders with spaces, accents, brackets, quotes ... in their path",
    "names": "project names: libraries', commands', headers' and tools' own names",
    "layouts": "sources, headers, apps and tests in every arrangement, moved to another one and back",
    "code": "pk add, watch, coverage, fuzz, bench, abi, sbom and workspace, and two projects in one build",
    "env": "environment variables that change what Python, CMake or the compiler do",
    "locale": "languages and encodings",
    "home": "home folders that are missing, read-only or shared",
    "git": "repositories with hooks, signing, other owners, no identity",
    "files": "settings written by other editors and shells: BOMs, UTF-16, CRLF, garbage",
    "trees": "build trees that were moved, copied, half written or made by tools now gone",
    "crash": "builds stopped by Ctrl-C or killed at a random moment",
    "machine": "no memory, a full disk, a wrong clock, a program that still runs, another user's files",
    "tools": "compilers, generators, launchers and linkers",
    "plain": "the presets with CMake and CTest alone, as somebody without pk builds the project",
    "mistakes": "errors in code and CMake files, in the words of every compiler, linker and build tool",
    "shells": "pk's shell function and completion in every shell",
    "terminal": "a real terminal: the wizard, prompts, any size, Ctrl-C and Ctrl-D",
    "python": "every Python on this machine",
    "parallel": "many pk's at once",
    "cwd": "the folder pk is run from",
    "matrix": "pk new's choices with each other, built",
    "flags": "pk build's flags with each other",
    "commands": "every command, in every kind of folder",
    "conan": "dependencies from Conan (--conan)",
    "fuzz": "random command lines",
}


def case(group: str, name: str, quick: bool = False, alone: bool = False):
    """Registers a case; `quick` ones run with --quick, `alone` ones with nothing next to them."""
    def register(function: Callable[["Box"], None]):
        CASES.append(Case(group, name, function, quick, alone))
        return function
    return register


def add(group: str, name: str, function: Callable[["Box"], None], quick: bool = False, alone: bool = False) -> None:
    CASES.append(Case(group, name, function, quick, alone))


def new_on(here: bool) -> Callable[[Callable[["Box"], None]], Callable[["Box"], None]]:
    """For a case nobody has seen work on this kind of system yet: what goes wrong there is printed at the
    end, and fails nothing. Take it off once the case is green there."""
    def wrap(function: Callable[["Box"], None]) -> Callable[["Box"], None]:
        def run(box: "Box") -> None:
            try:
                function(box)
            except Fail as fail:
                NEW_HERE.append(f"{box.dir.name}: {fail}\n" + "\n\n".join(box.log))
                raise Skip(f"new here, and it failed: {fail}")
        return run if here else function
    return wrap


# -- running pk ----------------------------------------------------------------------

# 'pk fix' runs these, and a run must leave this machine as it is
INSTALLERS = ("winget", "scoop", "choco", "brew", "port", "apt", "apt-get", "dnf", "pacman", "apk", "zypper",
              "xbps-install", "emerge", "eopkg", "pkg", "pkg_add", "pkgin", "nix-shell", "pipx", "uv", "xcode-select")


def no_installers(folder: Path) -> None:
    """A program in the place of each installer there is here, that installs nothing."""
    folder.mkdir(exist_ok=True)
    for name in INSTALLERS:
        real = shutil.which(name)
        if real and WINDOWS:
            write(folder / f"{name}.cmd", "@echo the stress test installs nothing 1>&2\n@exit /b 1\n")
        elif real:
            asks = name in ("brew", "xcode-select")  # CMake asks these where things are
            write(folder / name, "#!/bin/sh\n" + (f'case " $* " in *install*) ;; *) exec "{real}" "$@" ;; esac\n'
                                                  if asks else "") +
                  "echo 'the stress test installs nothing' >&2\nexit 1\n")
            (folder / name).chmod(0o755)


def end(process: subprocess.Popen) -> None:
    """Kills a program Stress.start() started, with everything it started itself."""
    if WINDOWS:
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(process.pid)], stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL)
        return
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except OSError:  # it ended by itself
        pass


class Stress:
    """What every case of a run shares."""

    def __init__(self, options: argparse.Namespace) -> None:
        self.options = options
        self.pk = [sys.executable, "-m", "qcdx"]
        if options.pk:
            words = [options.pk] if shutil.which(options.pk) else options.pk.split()
            found = shutil.which(words[0])
            if not found:
                raise SystemExit(f"--pk: no program '{words[0]}' on PATH")
            self.pk = [os.path.abspath(found), *words[1:]]
        given = options.dir or os.environ.get("PK_STRESS_DIR")
        self.base = Path(given or tempfile.mkdtemp(prefix="pk-stress.")).resolve()
        self.base.mkdir(parents=True, exist_ok=True)
        self.stubs = self.base / "installers"
        no_installers(self.stubs)
        self.started = time.monotonic()
        self.lock = threading.Lock()
        self.seeds: Dict[str, Path] = {}
        self.running: List[subprocess.Popen] = []
        self.stopped = False

    def start(self, argv: Sequence[str], **more: Any) -> subprocess.Popen:
        """A program in a process group of its own, for end() and stop()."""
        if WINDOWS:
            more["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
        elif "preexec_fn" not in more:
            more["start_new_session"] = True
        if self.stopped:
            raise Fail("the run was stopped")
        process = subprocess.Popen(argv, **more)
        self.running = [one for one in self.running if one.poll() is None] + [process]
        return process

    def stop(self) -> None:
        self.stopped = True
        for process in self.running:
            if process.poll() is None:
                end(process)

    def environment(self, home: Path) -> Dict[str, str]:
        """This machine's environment without what would leak into the run."""
        env = {key: value for key, value in os.environ.items()
               if not key.upper().startswith(("PK_", "GIT_", "CONAN_", "PYTEST"))
               and key.upper() not in ("PYTHONPATH", "NO_COLOR", "FORCE_COLOR", "CLICOLOR_FORCE", "GITHUB_ACTIONS",
                                       "GITHUB_STEP_SUMMARY")}
        if any(shutil.which(name) for name in ("cc", "gcc", "clang", "cl", "clang-cl")):
            for name in COMPILER_VARIABLES:
                env.pop(name, None)
        env.update(HOME=str(home), PK_HOME=str(home / ".pk"), CONAN_HOME=str(self.base / "conan"),
                   GIT_CONFIG_GLOBAL=str(home / "gitconfig"), GIT_CONFIG_NOSYSTEM="1", PK_VCPKG_BASELINE="none")
        env.setdefault("PYTHONUSERBASE", site.getuserbase())  # programs from 'pip install --user' (conan) need theirs
        if WINDOWS:
            env.update(USERPROFILE=str(home), LOCALAPPDATA=str(home / "AppData" / "Local"),
                       APPDATA=str(home / "AppData" / "Roaming"))
        if not self.options.pk:
            env["PYTHONPATH"] = str(ROOT / "src")
        env["PATH"] = f"{self.stubs}{os.pathsep}{env.get('PATH', '')}"
        env["PIP_NO_INDEX"] = "1"
        return env


class Box:
    """One case's own folder, home and environment."""

    def __init__(self, stress: Stress, label: str) -> None:
        self.stress = stress
        safe = re.sub(r"[^A-Za-z0-9]+", "-", label).strip("-")[:40]
        self.dir = Path(tempfile.mkdtemp(prefix=f"{safe}.", dir=str(stress.base)))
        self.home = self.dir / "home"
        self.home.mkdir()
        write(self.home / "gitconfig", "[user]\n\tname = Stress Test\n\temail = stress@example.com\n"
                                       "[commit]\n\tgpgsign = false\n[init]\n\tdefaultBranch = main\n")
        self.env = stress.environment(self.home)
        self.log: List[str] = []

    # -- commands

    def run(self, argv: Sequence[str], cwd: Union[Path, str, None] = None, env: Optional[Dict[str, str]] = None,
            timeout: int = 0, stdin: str = "") -> Done:
        """Any program, its output kept in the case's log."""
        argv = [str(word) for word in argv]
        where = str(cwd or self.dir)
        timeout = timeout or self.stress.options.timeout
        started = time.monotonic()
        process = self.stress.start(argv, cwd=where, env=env or self.env, stdin=subprocess.PIPE,
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        late = False
        try:
            out = process.communicate(stdin.encode("utf-8"), timeout)[0]
        except subprocess.TimeoutExpired:
            late = True
            end(process)
            try:
                out = process.communicate(timeout=20)[0]
            except subprocess.TimeoutExpired as left:  # one of its programs got away and still has the pipe
                out = left.stdout or b""
        text = out.decode("utf-8", "replace").replace("\r\n", "\n")
        if late:
            self.log.append(f"$ {' '.join(argv)}    (in {where})\n{text}\n[still running after {timeout}s]")
            raise Fail(f"'{' '.join(argv[-4:])}' was still running after {timeout}s")
        done = Done(argv, where, process.returncode, text, time.monotonic() - started)
        self.log.append(f"$ {' '.join(argv)}    (in {where})\n{done.out}[exit {done.code}, {done.seconds:.1f}s]")
        return done

    def pk(self, *args: str, cwd: Union[Path, str, None] = None, env: Optional[Dict[str, str]] = None,
           ok: Optional[bool] = True, error: str = "", timeout: int = 0, stdin: str = "",
           pk: Optional[List[str]] = None, bare: bool = False) -> Done:
        """A pk command, held to the rules; ok=False has to fail, ok=None may do
        either; `error` is the code it has to fail with. `bare`: failing with
        no error[...] is right (format --check, a program's own exit code)."""
        done = self.run([*(pk or self.stress.pk), *args], cwd, env, timeout, stdin)
        what = f"pk {' '.join(args)}"[:120]
        self.judge(done, what, bare or args[:1] == ("doctor",))  # doctor's own lines are the errors and fixes
        if error and (done.code == 0 or f"error[{error}]" not in done.out):
            raise Fail(f"'{what}' should fail with {error}: exit {done.code}, {first_error(done.out)}")
        if ok is True and not error and done.code != 0:
            raise Fail(f"'{what}' failed ({done.code}): {first_error(done.out)}")
        if ok is False and done.code == 0:
            raise Fail(f"'{what}' should have failed")
        return done

    def judge(self, done: Done, what: str, bare: bool = False) -> None:
        for bad in BAD_OUTPUT:
            if bad in done.out:
                raise Fail(f"'{what}' printed '{bad}': {last_line(done.out)}")
        if done.code not in EXIT_CODES and not bare:
            raise Fail(f"'{what}' ended with exit code {done.code}")
        if done.code in (1, 2) and not bare:
            if not re.search(r"error\[PK\d+\]", done.out):
                raise Fail(f"'{what}' failed ({done.code}) with no error code: {last_line(done.out)}")
            if not re.search(r"^ +(fix|or) +\S", done.out, re.MULTILINE):
                raise Fail(f"'{what}' failed and says no fix: {first_error(done.out)}")

    # -- projects

    def new(self, name: str = "rocket", *flags: str, at: Union[Path, str, None] = None,
            cwd: Union[Path, str, None] = None, env: Optional[Dict[str, str]] = None) -> Path:
        """A project made by pk new, without packages or git unless `flags` ask for them."""
        args = [name] + ([str(at)] if at is not None else [])
        base = [flag for flag in BASE if not any(given.partition("=")[0] == flag.partition("=")[0] for given in flags)]
        self.pk("new", *args, *base, *flags, cwd=cwd, env=env)
        return Path(cwd or self.dir) / (at if at is not None else name)

    def copy(self, *flags: str, at: Union[Path, str, None] = None) -> Path:
        """A copy of a project other cases use too (made once per run)."""
        key = " ".join(flags)
        with self.stress.lock:
            seed = self.stress.seeds.get(key)
            if seed is None:
                seed = Path(tempfile.mkdtemp(prefix="seed.", dir=str(self.stress.base))) / "rocket"
                self.new("rocket", *flags, at=seed)
                self.stress.seeds[key] = seed
        target = self.dir / (at or "rocket")
        shutil.copytree(str(seed), str(target), symlinks=True)
        return target

    def cycle(self, project: Union[Path, str], name: str = "rocket", env: Optional[Dict[str, str]] = None,
              flags: Sequence[str] = ()) -> None:
        """Builds, tests and runs the project, then builds again: nothing left to do."""
        self.pk("build", *flags, cwd=project, env=env)
        self.pk("test", *flags, cwd=project, env=env)
        ran = self.pk("run", *flags, cwd=project, env=env)
        if f"{name} 0.0.0" not in ran.out:
            raise Fail(f"pk run did not print '{name} 0.0.0': {last_line(ran.out)}")
        again = self.pk("build", *flags, cwd=project, env=env)
        if "==> configure" in again.out:
            raise Fail("the second build configured again")


def write(path: Union[Path, str], text: str, encoding: str = "utf-8", newline: str = "\n") -> None:
    with open(path, "w", encoding=encoding, newline=newline) as file:
        file.write(text)


def read(path: Union[Path, str]) -> str:
    with open(path, encoding="utf-8") as file:
        return file.read()


def last_line(text: str) -> str:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return lines[-1][:200] if lines else "(no output)"


def first_error(text: str) -> str:
    for pattern in (r"error\[PK\d+\].*", r"(?i).*\b(error|failed)\b.*"):
        found = re.search(pattern, text)
        if found:
            return found.group(0).strip()[:200]
    return last_line(text)


def needs(*programs: str) -> str:
    """The first of `programs` on this machine."""
    for program in programs:
        if shutil.which(program):
            return program
    raise Skip(f"no {' or '.join(programs)}")


def posix() -> None:
    if WINDOWS:
        raise Skip("not on Windows")


# -- paths ---------------------------------------------------------------------------

PATHS = (
    "with space", "two  spaces", "\u00fcn\u00efc\u00f6d\u00e9", "\u65e5\u672c\u8a9e",
    "\u043a\u0438\u0440\u0438\u043b\u043b\u0438\u0446\u0430", "emoji \U0001f600", "a&b", "p(x86)", "it's", "dol$HOME",
    "per%TEMP%cent", "ha#sh", "com,ma", "pl+us", "a@b", "ba!ng", "ca^ret", "til~de", "br[ack]et", "cu{rly}", "eq=ual",
    "back`tick", "-dash", ".hidden", "cafe\u0301", "UPPER", "se;mi",
)
PATHS_POSIX = (
    "quo\"te", "star*", "q?m", "pi|pe", "lt<gt>", "tab\tx", "co:lon", "back\\slash", "dot.", "trail ", "new\nline",
)
# CMake itself can't build in a folder with one of these in its path.
CMAKE_CANT = ";\"|<>\\\n\r"


def path_case(folder: str) -> Callable[[Box], None]:
    def run(box: Box) -> None:
        parent = box.dir / folder
        try:
            parent.mkdir()
            write(parent / "probe", "x")
        except (OSError, ValueError, UnicodeError) as error:
            raise Skip(f"this system has no such folder: {error}") from None
        if any(char in folder for char in CMAKE_CANT):
            box.pk("new", "rocket", *BASE, cwd=parent, ok=False)
            seed = box.copy()
            moved = parent / "rocket"
            shutil.move(str(seed), str(moved))
            box.pk("build", cwd=moved, ok=False)
            return
        project = box.new(cwd=parent)
        if WINDOWS and "this ninja only knows" in box.pk("configure", cwd=project, ok=None).out:
            raise Skip("this ninja only knows the letters of Windows' code page, and pk says so")
        box.cycle(project)
        box.pk("stage", cwd=project)
        box.pk("full-clean", "--yes", cwd=project)
    return run


for _folder in PATHS + PATHS_POSIX:
    add("paths", repr(_folder)[1:-1], path_case(_folder),
        quick=_folder in ("with space", "\u65e5\u672c\u8a9e", "br[ack]et", "se;mi"))


@case("paths", "a very long path")
def long_path(box: Box) -> None:
    parent = box.dir
    while len(str(parent)) < (150 if WINDOWS else 600):
        parent = parent / "a-folder-with-a-rather-long-name"
    try:
        parent.mkdir(parents=True)
    except OSError as error:
        raise Skip(str(error)) from None
    done = box.pk("new", "rocket", *BASE, cwd=parent, ok=None)
    if done.code == 0:
        box.pk("build", cwd=parent / "rocket", ok=None)


@case("paths", "through a symlink")
def symlinked(box: Box) -> None:
    real = box.copy(at="real")
    link = box.dir / "link"
    try:
        link.symlink_to(real, target_is_directory=True)
    except (OSError, NotImplementedError) as error:
        raise Skip(f"no symlinks here: {error}") from None
    box.cycle(link)
    box.cycle(real)
    (box.dir / "elsewhere").mkdir()


# -- names ---------------------------------------------------------------------------

NAMES = (
    # what headers, libraries and namespaces are already called
    "string", "vector", "math", "time", "list", "map", "version", "filesystem", "memory", "random", "thread",
    "format", "print", "array", "stack", "queue", "chrono", "utility", "locale", "signal", "assert", "errno",
    "stdio", "windows", "winsock", "threads", "openssl", "zlib", "png", "boost", "fmt", "gtest", "catch2",
    "doctest", "benchmark", "ssl", "crypto", "dl", "rt", "pthread", "gcc", "ucrt", "msvcrt", "kernel32", "abi",
    # what the build uses
    "cmake", "conan", "ninja", "make", "build", "src", "include", "tools", "tests", "apps", "app", "lib", "bin",
    "stage", "debug", "release", "native", "host", "cross", "kit", "scripts", "profiles", "toolchain", "toolchains",
    "projectkit", "qcdx", "pk", "pk_app", "codegen", "options", "warnings", "core", "export", "config", "project",
    "target", "targets", "deps", "generated", "shared", "interface", "object", "module", "import", "header",
    "headers", "sources", "helpers", "verify", "package_info", "git", "python", "default", "standards",
    "none", "off", "on", "yes", "no", "true_", "null", "nil", "main", "exit", "abs", "printf", "errors",
    # the shape of a name
    "a1", "x2y", "a_b", "a_b_c", "ab_", "a1b2c3", "my_very_long_project_name_that_keeps_going_and_going_on",
    "z" * 60, "id3v2", "h264", "x86", "x86_64", "arm64", "win32", "win64", "linux2", "unix2", "i386", "vax",
    # names that aren't words of C++, or are its own
    "my-lib", "my.lib", "My-Lib_2.x", "Notepad++", "2048", "3d-engine", "7", "SDL", "Rocket", "HttpServer", "x++",
    "class", "new", "int", "std", "namespace", "delete", "typename", "size_t", "c++", "c-", "a--b", "a.b.c-d_e",
)


def name_case(name: str) -> Callable[[Box], None]:
    def run(box: Box) -> None:
        if WINDOWS and len(name) > 40:
            raise Skip("it makes paths of over 260 characters, where Windows stops")
        made = box.pk("new", name, *BASE, ok=None)
        if made.code != 0:
            if "error[PK904]" not in made.out:
                raise Fail(f"pk new {name}: {first_error(made.out)}")
            return
        project = box.dir / name
        box.cycle(project, name)
        box.pk("stage", cwd=project)
        box.pk("build", "--lib=shared", cwd=project)
        box.pk("run", cwd=project)
    return run


for _name in NAMES:
    add("names", _name, name_case(_name), quick=_name in ("string", "cmake", "app", "pk", "windows", "Notepad++"))


@case("names", "renamed to and from")
def renames(box: Box) -> None:
    project = box.copy()
    before = "rocket"
    for after in ("satellite", "a_b", "string", "x86", "my-lib", "Notepad++", "2048", "Time", "my.lib", "ordinary"):
        box.pk("rename", after, "--yes", cwd=project, ok=None)
        named = box.pk("--version", cwd=project)
        if named.code != 0:
            raise Fail("pk --version failed after a rename")
        shown = box.pk("status", cwd=project).out.split(" ", 1)[0].strip()
        before = shown or before
        box.cycle(project, before)


# -- layouts -------------------------------------------------------------------------

LAYOUTS = tuple(sorted(path.stem for path in (ROOT / "cmake" / "projectkit" / "layouts").glob("*.conf")))
# Arrangements that have no name
PLACES = {
    "right in the project's folder": ["--place=headers=.,sources=.,apps=.,tests=."],
    "the name in the middle": ["--place=headers=lib/{name}/api,sources=lib/{name}/code,tests=lib/{name}/test"],
    "one folder for everything of a library": ["--place=headers=code,sources=code,tests=code,apps=programs"],
    "headers in a folder without the name": ["--place=headers=inc/.,sources=src/."],
    "deep below others": ["--place=sources=a/b/c/{name}/d/e,headers=a/b/include,tests=a/tests"],
    "Conan's files in a folder": ["--place=deps=conan,lock=conan,recipe=conan"],
    "everything moved": ["--tree=minimal", "--layout=merged",
                         "--place=deps=.pk,lock=.pk,recipe=.pk,tools=dev/tools,cmake=dev/cmake"],
}


def files_of(project: Path) -> List[str]:
    """Where the project's own code is."""
    return sorted(path.relative_to(project).as_posix() for path in project.rglob("*")
                  if path.suffix in (".cpp", ".hpp", ".c", ".h") and not {"build", "stage", "projectkit", "kit"} &
                  set(path.relative_to(project).parts))


def layout_case(*flags: str) -> Callable[[Box], None]:
    """Built where it is, the classic way, and back again, where every file has to be in its old place."""
    def run(box: Box) -> None:
        project = box.new("rocket", *flags)
        box.cycle(project)
        box.pk("stage", cwd=project)
        box.pk("tree", "check", cwd=project)
        first = files_of(project)
        tree = project / ".pk" / "tree.conf"
        saved = read(tree) if tree.exists() else ""
        moved = box.pk("tree", "apply", "classic", "--yes", cwd=project, ok=None)
        if "error[PK900]" in moved.out and "--omit=" in moved.out:  # parts this project never had
            box.pk("fix", "--yes", cwd=project)
        elif moved.code:
            raise Fail(f"pk tree apply classic: {first_error(moved.out)}")
        box.cycle(project)
        if saved:
            write(box.dir / "saved.conf", saved)
            box.pk("tree", "apply", str(box.dir / "saved.conf"), "--yes", cwd=project)
            box.cycle(project)
            if files_of(project) != first:
                raise Fail(f"after a tree and back: {sorted(set(files_of(project)) ^ set(first))}")
        box.pk("rename", "satellite", "--yes", cwd=project)
        box.cycle(project, "satellite")
    return run


for _name in LAYOUTS:
    if _name != "classic":
        add("layouts", _name, layout_case(f"--layout={_name}"), quick=_name == "flat")
for _name, _flags in PLACES.items():
    add("layouts", _name, layout_case(*_flags))
add("layouts", "in C", layout_case("--lang=c", "--layout=flat"))
add("layouts", "other endings", layout_case("--ext=hxx/cxx", "--layout=merged"))
add("layouts", "a namespace of its own", layout_case("--namespace=acme::rocket", "--layout=libs"))


@case("layouts", "two libraries where there is room for one")
def crowded(box: Box) -> None:
    project = box.new("rocket", "--layout=flat")
    box.pk("add", "lib", "engine", cwd=project, error="PK910")
    lists = project / "src" / "CMakeLists.txt"
    write(lists, read(lists) + "\npk_create_library(NAME engine)\n")
    box.pk("build", cwd=project, error="PK500")


# -- code ----------------------------------------------------------------------------

def grown_case(*flags: str, app: bool = True, library: bool = True) -> Callable[[Box], None]:
    """pk add, everything it can: it builds without warnings, its tests pass, and it installs."""
    def run(box: Box) -> None:
        project = box.new("rocket", *flags)
        in_c = "--lang=c" in flags
        for line in ("lib engine", "lib math --header-only", "app viewer --link=engine,math", "class engine/HttpServer",
                     "class Camera --private", "file engine/util/text", "file parser", "fuzz engine/text",
                     "fuzz math/x", "bench engine/text", "bench math/x"):
            if in_c and line.startswith("class") or "--kind=header-only" in flags and "--private" in line:
                continue
            if "--kind=app" in flags:  # which has no library of its own
                line = line.replace("Camera", "engine/Camera").replace("parser", "engine/parser")
            added = box.pk("add", *line.split(), cwd=project, ok=None)
            if "error[PK910]" in added.out and "has room for one" in added.out:
                box.pk("fix", "--yes", cwd=project)  # folders for more than one, and then this again
            elif added.code:
                raise Fail(f"pk add {line}: {first_error(added.out)}")
        box.pk("test", "--werror", cwd=project)
        said = box.pk("run", "viewer", cwd=project).out
        if "viewer 0.0.0" not in said:
            raise Fail(f"the new application says {last_line(said)}")
        if app:
            box.pk("run", "rocket", cwd=project)
        box.pk("test", "release", "--lib=shared", cwd=project)
        if library:
            box.pk("stage", cwd=project)
        box.pk("tree", "check", cwd=project)
        box.pk("rename", "comet", "--yes", cwd=project)
        box.pk("test", cwd=project)
    return run


add("code", "pk add", grown_case(), quick=True)
add("code", "pk add in C", grown_case("--lang=c"))
add("code", "pk add to an application", grown_case("--kind=app", library=False))
add("code", "pk add to a library of headers", grown_case("--kind=header-only", app=False))
add("code", "pk add to a library", grown_case("--kind=library", "--layout=libs", app=False))
add("code", "pk add with a shared kit", grown_case("--kit=shared", "--tree=minimal"))


TWO = """cmake_minimum_required(VERSION 3.25)
project(super CXX C)
add_subdirectory(alpha)
add_subdirectory(beta-2)
add_executable(super main.cpp)
target_link_libraries(super PRIVATE alpha::alpha beta-2::beta-2)
"""
USES_TWO = """#include <alpha/core.hpp>
#include <beta-2/core.hpp>
#include <cstdio>
int main() { std::printf("%s and %s\\n", alpha::version(), beta_2::version()); }
"""


def two_case(kit: str, generator: str, tool: str) -> Callable[[Box], None]:
    """Two projects in another one's build, which knows nothing of pk."""
    def run(box: Box) -> None:
        needs("cmake")
        needs(*tool.split("|"))
        folder = box.dir / "super"
        folder.mkdir()
        for name in ("alpha", "beta-2"):
            box.new(name, f"--kit={kit}", cwd=folder)
        write(folder / "CMakeLists.txt", TWO)
        write(folder / "main.cpp", USES_TWO)
        parts = [f"-D{name}_{option}=ON" for name in ("ALPHA", "BETA_2") for option in ("BUILD_TESTS", "BUILD_APPS")]
        for argv in (["cmake", "-S", ".", "-B", "build", "-G", generator, "-DCMAKE_BUILD_TYPE=Debug", *parts],
                     ["cmake", "--build", "build"], ["ctest", "--test-dir", "build", "--output-on-failure"]):
            done = box.run(argv, cwd=folder)
            if done.code:
                raise Fail(f"{' '.join(argv[:2])}: {first_error(done.out)}")
        exe = next(path for path in (folder / "build" / "super", folder / "build" / "super.exe") if path.is_file())
        said = box.run([str(exe)], cwd=folder).out.strip()
        if said != "0.0.0 and 0.0.0":
            raise Fail(f"the program says {said}")
    return run


add("code", "two projects in one build", two_case("vendored", "Ninja", "ninja"))
add("code", "two projects in one build, on a shared kit", two_case("shared", "Ninja", "ninja"), quick=True)
if not WINDOWS:
    add("code", "two projects in one build, with make", two_case("shared", "Unix Makefiles", "make|gmake"))


@case("code", "pk workspace")
@new_on(MACOS or WINDOWS)
def workspaces(box: Box) -> None:
    """Three projects in a folder with a space, on two kinds of kit: one links the others, one of those the third."""
    folder = box.dir / "my work"
    folder.mkdir()
    box.pk("workspace", "init", "acme", cwd=folder)
    box.new("core", "--version=1.0.0", cwd=folder)
    box.new("my-lib", "--version=1.1.0", "--kit=shared", "--tree=minimal", at="libs/my-lib", cwd=folder)
    rocket = box.new("rocket", "--version=1.2.0", cwd=folder)
    for project, others in ((folder / "libs" / "my-lib", ("core",)), (rocket, ("core", "my-lib"))):
        for other in others:
            box.pk("dep", "add", other, cwd=project)
        lists = project / "src" / "CMakeLists.txt"
        write(lists, read(lists).replace("REQUIRE_PUBLIC_HEADERS",
                                         f"REQUIRE_PUBLIC_HEADERS\n  DEPS_PRIVATE {' '.join(others)}"))
        source = next((project / "src").glob("*/core.cpp"))
        calls = " && ".join(f"{other.replace('-', '_')}::version()" for other in others)
        write(source, "".join(f"#include <{other}/core.hpp>\n" for other in others)
              + re.sub(r"return (\w+_VERSION_STRING);", rf'return {calls} ? \1 : "";', read(source)))
    if not box.pk("run", cwd=rocket).has("rocket 1.2.0", "core 1.0.0 is ../core", "my-lib 1.1.0 is ../libs/my-lib"):
        raise Fail("pk run did not take the workspace's packages")
    done = box.pk("workspace", "test", cwd=folder)
    if [line.split()[0] for line in done.out.splitlines()[-3:]] != ["core", "my-lib", "rocket"]:
        raise Fail(f"the wrong order: {last_line(done.out)}")
    box.pk("stage", cwd=rocket)
    write(folder / "core" / "src" / "core" / "core.cpp", "int broken( {\n")
    if "my-lib   not run: core failed" not in box.pk("workspace", "build", "--keep-going", cwd=folder,
                                                     error="PK912").out:
        raise Fail("what needs a project that failed was built")
    shutil.rmtree(str(folder / "core"), onerror=lambda function, path, _info: unlock(function, path))
    box.pk("workspace", "build", cwd=folder, error="PK218")


def no_runtime(done: Done) -> None:
    """A compiler without the libraries for coverage, sanitizers or fuzzing can't be asked for them."""
    if "error[PK300]" in done.out or "error[PK501]" in done.out and "Windows SDK" in done.out:
        raise Skip(f"the compiler can't: {first_error(done.out)}")


@case("code", "pk coverage")
@new_on(not UBUNTU_24)
def covered(box: Box) -> None:
    project = box.copy()
    box.pk("add", "class", "Unused", cwd=project)
    done = box.pk("coverage", cwd=project, ok=None)
    no_runtime(done)
    if done.code or not re.search(r"^src/rocket/core\.cpp +\d+ +100\.0%", done.out, re.MULTILINE):
        raise Fail(f"pk coverage: {first_error(done.out)}")
    box.pk("coverage", "--min=100", cwd=project, error="PK704")


@case("code", "pk sbom")
@new_on(not UBUNTU_24)
def licensed(box: Box) -> None:
    """A copied library with a license of its own is in the list, the project's own folders aren't."""
    project = box.copy()
    copied = project / "third_party" / "tiny"
    copied.mkdir(parents=True)
    (copied / "LICENSE").write_bytes(b"\xef\xbb\xbfTiny's license, \xc3\xa9\r\n")
    (copied / "tiny.hpp").write_text("#pragma once\n", encoding="utf-8")
    with open(project / "apps" / "CMakeLists.txt", "a", encoding="utf-8") as file:
        file.write('target_include_directories(rocket_app PRIVATE "${PROJECT_SOURCE_DIR}/third_party/tiny")\n')
    for folder in (project, project / "src"):
        box.pk("sbom", "release", cwd=folder)
        found = json.loads(next((project / "build").glob("rocket-*.cdx.json")).read_text(encoding="utf-8"))
        if [each["name"] for each in found["components"]] != ["tiny"]:
            raise Fail(f"pk sbom lists {[each['name'] for each in found['components']]}, not tiny")
    text = (project / "build" / "THIRD_PARTY_LICENSES.txt").read_text(encoding="utf-8")
    if "Tiny's license, \u00e9\n" not in text or str(project) in text:
        raise Fail("THIRD_PARTY_LICENSES.txt lacks the text, or has a path of this machine")


@case("code", "pk fuzz")
@new_on(not UBUNTU_24)
def fuzzed(box: Box) -> None:
    # Visual Studio's compiler is the one with libFuzzer on Windows, and has no C23
    project = box.new("rocket", "--omit=tools", *(["--c-std=17"] if WINDOWS else []))
    box.pk("fuzz", "-n", cwd=project, ok=None)
    box.pk("add", "fuzz", "text", cwd=project)
    first = box.pk("fuzz", "--time=2", cwd=project, ok=None)
    if first.code and ("cannot link libFuzzer" in first.out or "error[PK300]" in first.out
                       or "error[PK501]" in first.out):
        raise Skip("no Clang with libFuzzer")
    if first.code or "none broke it" not in first.out:
        raise Fail(f"pk fuzz: {first_error(first.out)}")
    source = project / "tests" / "rocket" / "fuzz_text.cpp"
    write(source, read(source).replace("return 0;", "return text.size() > 1 && text[0] == 'P' && text[1] == 'K'\n"
                                                    "        ? *static_cast<volatile int*>(nullptr) : 0;"))
    found = box.pk("fuzz", "--time=60", cwd=project, error="PK700")
    if "found an input that breaks it" not in found.out:
        raise Fail(f"pk fuzz: {first_error(found.out)}")
    box.pk("test", cwd=project, error="PK700")


@case("code", "C++ modules")
@new_on(not UBUNTU_24)
def modules(box: Box) -> None:
    project = box.new("rocket", "--modules", "--omit=tools", "--deps=none")
    with_it: List[str] = []
    for name in ("", "gcc-15", "gcc-14", "clang-18"):  # Ubuntu 24's own GCC is too old for them
        if name and not shutil.which(name):
            continue
        with_it = [f"--toolchain={name}"] if name else []
        first = box.pk("test", *with_it, cwd=project, ok=None)
        if "error[PK508]" not in first.out:
            break
    else:
        raise Skip(f"no modules here: {first_error(first.out)}")
    if first.code:
        raise Fail(f"pk test: {first_error(first.out)}")
    box.pk("add", "module", "orbit", cwd=project)
    box.pk("add", "lib", "engine", "--modules", cwd=project)
    box.pk("stage", *with_it, cwd=project)
    box.pk("test", "--lib=shared", *with_it, cwd=project)
    if "rocket 0.0.0" not in box.pk("run", *with_it, cwd=project).out:
        raise Fail("pk run doesn't say 'rocket 0.0.0'")


@case("code", "tests of a cross build")
@new_on(not UBUNTU_24)
def cross_tests(box: Box) -> None:
    ran = False
    project = box.new("rocket", "--omit=tools", "--deps=none", "--presets={os}-{arch}-{compiler}-{type}")
    for target in ("aarch64-linux-gnu", "x86_64-mingw-w64", "wasm32-emscripten"):
        done = box.pk("test", "-x", target, cwd=project, ok=None)
        if done.code and re.search(r"error\[PK(30\d|501|505)\]", done.out):
            continue  # no compiler for it here, or nothing that runs its programs
        if done.code or "100% tests passed" not in done.out:
            raise Fail(f"pk test -x {target}: {first_error(done.out)}")
        ran = True
    if not ran:
        raise Skip("no cross compiler here, or nothing that runs what it makes")


WORKS = """\
#include <rocket/core.hpp>
int main() {
    volatile unsigned long sum = 0;
    for (unsigned long i = 0; i < 20000000; i++) sum = sum + i;
    return rocket::version() == nullptr;
}
"""


@case("code", "pk bench")
@new_on(not UBUNTU_24)
def measured(box: Box) -> None:
    project = box.new("rocket", "--omit=tools", "--tests=none", "--deps=none")
    box.pk("bench", cwd=project, error="PK701")
    write(project / "tests" / "rocket" / "bench_own.cpp", WORKS)
    said = box.pk("bench", "--save=before.json", cwd=project).out
    if "for the whole program" not in said or "saved 1 benchmark" not in said:
        raise Fail(f"pk bench: {first_error(said) or last_line(said)}")
    before = json.loads(read(project / "before.json"))
    if not (before["cpu"] and before["compiler"] and before["benchmarks"][0]["ns"] > 1000):
        raise Fail(f"pk bench --save wrote {before}")
    box.pk("bench", "own", "--compare=before.json", "--limit=100000", cwd=project)
    before["benchmarks"][0]["ns"] /= 100
    write(project / "before.json", json.dumps(before))
    box.pk("bench", "--compare=before.json", "--limit=50", cwd=project, error="PK705")
    if "bench_own" in box.pk("test", cwd=project).out:
        raise Fail("pk test ran a benchmark")


@case("code", "pk bench with Google Benchmark")
@new_on(not UBUNTU_24)
def measured_by_google(box: Box) -> None:
    needs("git")
    project = box.new("rocket", "--omit=tools", "--tests=none", "--deps=none")
    box.pk("add", "bench", "text", cwd=project)
    done = box.pk("bench", "--save=before.json", cwd=project, ok=None)
    if done.code and re.search(r"Failed to clone|Could not resolve|unable to access|Failed to connect", done.out):
        raise Skip("no network")
    if done.code or "saved 1 benchmark" not in done.out:
        raise Fail(f"pk bench: {first_error(done.out)}")
    box.pk("bench", "text", "--compare=before.json", "--", "--benchmark_min_time=0.05s", cwd=project)


@case("code", "pk abi")
@new_on(not UBUNTU_24)
def compared(box: Box) -> None:
    needs("git")
    project = box.new("rocket", "--omit=tools", "--tests=none", "--deps=none")
    header, source = project / "include/rocket/core.hpp", project / "src/rocket/core.cpp"
    code = read(source)

    def exported(functions: str) -> None:
        write(header, before + "".join(f"\nnamespace rocket {{ ROCKET_EXPORT int {name}(int a); }}\n"
                                       for name in functions.split()))
        write(source, code + "".join(f"\nint rocket::{name}(int a) {{ return a + 1; }}\n"
                                     for name in functions.split()))

    before = read(header)
    exported("half")
    if not (project / ".git").exists():
        box.run(["git", "init", "-q"], cwd=project)
    for argv in (["add", "-A"], ["commit", "-q", "-m", "one"]):
        box.run(["git", *argv], cwd=project)
    box.pk("abi", cwd=project, error="PK707")
    box.run(["git", "tag", "v0.0.0"], cwd=project)
    exported("half third")
    if "only additions" not in box.pk("abi", cwd=project).out:
        raise Fail("pk abi doesn't see that a function is new")
    exported("third")
    if "half" not in box.pk("abi", cwd=project, error="PK706").out:
        raise Fail("pk abi doesn't name the function that is gone")
    box.pk("bump", "minor", cwd=project)
    if "says so" not in box.pk("abi", cwd=project).out:
        raise Fail("pk abi doesn't see that the version says it")
    if len(box.run(["git", "worktree", "list"], cwd=project).out.split("\n")) > 2:
        raise Fail("pk abi left its worktree")


@case("code", "pk watch")
def watched(box: Box) -> None:
    project = box.copy()
    box.pk("build", cwd=project)
    log = box.dir / "watch.log"
    with open(log, "wb") as out:
        process = box.stress.start([*box.stress.pk, "watch", "build"], cwd=str(project), env=box.env,
                                   stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT)
        try:
            for times, change in ((1, "int one() { return 1; }"), (2, "int two( { return 2; }"), (3, "")):
                started = time.monotonic()
                while read(log).count("watching ") <= times - 1 or process.poll() is not None:
                    if process.poll() is not None or time.monotonic() - started > 120:
                        raise Fail(f"after {times - 1} changes: {last_line(read(log))}")
                    time.sleep(0.2)
                source = project / "src" / "rocket" / "core.cpp"
                write(source, read(source).split("\n//")[0] + f"\n// {times}\n{change}\n")
            started = time.monotonic()
            while read(log).count("watching ") < 4:
                if time.monotonic() - started > 120:
                    raise Fail(f"after three changes: {last_line(read(log))}")
                time.sleep(0.2)
        finally:
            end(process)
            process.wait()
            box.log.append(read(log))
    if read(log).count("exit code 1") != 1 or "changed: src/rocket/core.cpp" not in read(log):
        raise Fail(f"three changes, one of them wrong: {last_line(read(log))}")


# -- environment ---------------------------------------------------------------------

ENVIRONMENTS: Dict[str, Dict[str, Optional[str]]] = {
    "no TERM": {"TERM": None},
    "TERM=dumb": {"TERM": "dumb"},
    "NO_COLOR": {"NO_COLOR": "1"},
    "forced colors": {"FORCE_COLOR": "1", "CLICOLOR_FORCE": "1"},
    "COLUMNS=1": {"COLUMNS": "1", "LINES": "1"},
    "COLUMNS=nonsense": {"COLUMNS": "wide"},
    "PYTHONUTF8=0": {"PYTHONUTF8": "0"},
    "PYTHONIOENCODING=ascii": {"PYTHONIOENCODING": "ascii"},
    "PYTHONWARNINGS=error": {"PYTHONWARNINGS": "error"},
    "PYTHONOPTIMIZE=2": {"PYTHONOPTIMIZE": "2"},
    "PYTHONSAFEPATH": {"PYTHONSAFEPATH": "1"},
    "PYTHONDONTWRITEBYTECODE": {"PYTHONDONTWRITEBYTECODE": "1"},
    "PYTHONDEVMODE": {"PYTHONDEVMODE": "1"},
    "PYTHONHASHSEED": {"PYTHONHASHSEED": "7"},
    "CMAKE_GENERATOR=Unix Makefiles": {"CMAKE_GENERATOR": "Unix Makefiles"},
    "CMAKE_BUILD_TYPE=Release": {"CMAKE_BUILD_TYPE": "Release"},
    "CMAKE_BUILD_PARALLEL_LEVEL": {"CMAKE_BUILD_PARALLEL_LEVEL": "1"},
    "CMAKE_BUILD_PARALLEL_LEVEL empty": {"CMAKE_BUILD_PARALLEL_LEVEL": ""},
    "CMAKE_EXPORT_COMPILE_COMMANDS=OFF": {"CMAKE_EXPORT_COMPILE_COMMANDS": "OFF"},
    "CMAKE_PREFIX_PATH": {"CMAKE_PREFIX_PATH": "/nowhere"},
    "CMAKE_INSTALL_PREFIX": {"CMAKE_INSTALL_PREFIX": "/nowhere"},
    "CMAKE_COLOR_DIAGNOSTICS": {"CMAKE_COLOR_DIAGNOSTICS": "ON"},
    "CTEST_OUTPUT_ON_FAILURE": {"CTEST_OUTPUT_ON_FAILURE": "1", "CTEST_PARALLEL_LEVEL": "3"},
    "NINJA_STATUS": {"NINJA_STATUS": "%f/%t "},
    "NINJA_STATUS empty": {"NINJA_STATUS": ""},
    "VERBOSE": {"VERBOSE": "1"},
    "MAKEFLAGS": {"MAKEFLAGS": "-j4 -k"},
    "DESTDIR": {"DESTDIR": os.path.join(tempfile.gettempdir(), "pk-stress-destdir")},
    "CXXFLAGS": {"CXXFLAGS": "-O1", "CFLAGS": "-O1", "LDFLAGS": ""},
    "CPATH": {"CPATH": "", "LIBRARY_PATH": ""},
    "CDPATH": {"CDPATH": ".:/tmp"},
    "XDG folders": {"XDG_CACHE_HOME": "/nowhere/cache", "XDG_CONFIG_HOME": "/nowhere/config"},
    "GITHUB_ACTIONS": {"GITHUB_ACTIONS": "true", "CI": "true"},
    "empty PK variables": {"PK_TOOLCHAIN": "", "PK_CMAKE": "", "PK_PYTHON": "", "PK_REPO_ROOT": "", "PK_KITS": ""},
    "PK_SUBPROCESS": {"PK_SUBPROCESS": "1"},
    "PK_TOOLS_PATH=0": {"PK_TOOLS_PATH": "0"},
    "PK_CMAKE_BUILD": {"PK_CMAKE_BUILD": "1"},
    "PATH with empty and missing folders": {"PATH": None},
    "a virtual environment gone": {"VIRTUAL_ENV": "/nowhere/venv", "CONDA_PREFIX": "/nowhere/conda"},
    "SHELL missing": {"SHELL": None, "USER": None, "LOGNAME": None},
}


def env_case(changes: Dict[str, Optional[str]]) -> Callable[[Box], None]:
    def run(box: Box) -> None:
        env = dict(box.env)
        for key, value in changes.items():
            if key == "PATH":
                env["PATH"] = os.pathsep.join(["", "/nowhere", ".", env.get("PATH", ""), "", "\"/quoted folder\""])
            elif value is None:
                env.pop(key, None)
            else:
                env[key] = value
        project = box.new(env=env)
        box.cycle(project, env=env)
        box.pk("stage", cwd=project, env=env)
        box.pk("status", cwd=project, env=env)
        box.pk("doctor", cwd=project, env=env, ok=None)
    return run


for _label, _changes in ENVIRONMENTS.items():
    add("env", _label, env_case(_changes), quick=_label in ("PYTHONWARNINGS=error", "PYTHONUTF8=0",
                                                            "CMAKE_GENERATOR=Unix Makefiles"))


@case("env", "CMAKE_TOOLCHAIN_FILE")
def toolchain_variable(box: Box) -> None:
    """vcpkg's documentation has people set it: a file that is there is used, one that isn't is named."""
    project = box.copy()
    box.pk("build", cwd=project, env=dict(box.env, CMAKE_TOOLCHAIN_FILE="/nowhere/toolchain.cmake"), error="PK202")
    own = box.dir / "own.cmake"
    write(own, "set(STRESS_TOOLCHAIN_READ ON CACHE BOOL \"\")\n")
    env = dict(box.env, CMAKE_TOOLCHAIN_FILE=str(own))
    box.cycle(project, env=env)


@case("env", "a proxy that is off")
def dead_proxy(box: Box) -> None:
    """Nothing can be downloaded: pk names the server and the proxy, not a line of deps.json."""
    env = dict(box.env)
    for name in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"):
        env[name] = "http://127.0.0.1:9"
    for name in ("NO_PROXY", "no_proxy"):
        env.pop(name, None)
    for manager, tool in (("conan", "conan"), ("fetch", "git"), ("cpm", "git")):
        if shutil.which(tool):
            project = box.new(manager, f"--deps={manager}", env=env)
            done = box.pk("test", cwd=project, env=env, error="PK402")
            if "proxy" not in done.out:
                raise Fail(f"{manager}: no word about the proxy")
    box.cycle(box.copy(), env=env)


@case("env", "this shell's own CC, CXX and flags")
def own_compiler(box: Box) -> None:
    given = {name: os.environ[name] for name in COMPILER_VARIABLES if os.environ.get(name)}
    if not given:
        raise Skip("it has none")
    project = box.copy()
    box.cycle(project, env=dict(box.env, **given))
    box.pk("stage", cwd=project, env=dict(box.env, **given))
    box.pk("doctor", cwd=project, env=dict(box.env, **given), ok=None)


@case("env", "modules with the kit's names on PYTHONPATH")
def shadowed(box: Box) -> None:
    folder = box.dir / "shadow"
    folder.mkdir()
    for name in ("common", "tree", "kit", "config", "errors", "tools", "targets", "package", "release", "registry",
                 "names", "problems", "readers", "managers", "verify", "layout", "new"):
        write(folder / f"{name}.py", "raise RuntimeError('a module of the user, not of pk')\n")
    env = dict(box.env)
    env["PYTHONPATH"] = os.pathsep.join(part for part in (str(folder), env.get("PYTHONPATH", "")) if part)
    project = box.new(env=env)
    box.cycle(project, env=env)


@case("env", "a strict umask")
def strict_umask(box: Box) -> None:
    posix()
    old = os.umask(0o077)
    try:
        project = box.new()
        box.cycle(project)
        box.pk("stage", cwd=project)
    finally:
        os.umask(old)


@case("env", "a temporary folder that is missing")
def no_tmp(box: Box) -> None:
    env = dict(box.env, TMPDIR=str(box.dir / "no-such-tmp"), TEMP=str(box.dir / "no-such-tmp"),
               TMP=str(box.dir / "no-such-tmp"))
    project = box.copy()
    box.pk("build", cwd=project, env=env, ok=None if WINDOWS else True)


@case("env", "a temporary folder with a space")
def spaced_tmp(box: Box) -> None:
    folder = box.dir / "my temp"
    folder.mkdir()
    env = dict(box.env, TMPDIR=str(folder), TEMP=str(folder), TMP=str(folder))
    project = box.new("rocket", "--tree=minimal", env=env)
    box.cycle(project, env=env)
    box.pk("stage", cwd=project, env=env)


@case("env", "only what the build needs on PATH")
def bare_path(box: Box) -> None:
    posix()
    folder = box.dir / "bin"
    folder.mkdir()
    for tool in ("cmake", "ctest", "ninja", "cc", "c++", "gcc", "g++", "clang", "clang++", "ld", "ar", "ranlib", "as",
                 "nm", "strip", "sh", "uname", "env", "python3"):
        found = shutil.which(tool)
        if found:
            os.symlink(os.path.realpath(found) if tool not in ("cmake", "ctest") else found, folder / tool)
    project = box.new(env=dict(box.env, PATH=str(folder)))
    box.cycle(project, env=dict(box.env, PATH=str(folder)))


@case("env", "no tools at all")
def no_tools(box: Box) -> None:
    empty = box.dir / "bin"
    empty.mkdir()
    env = dict(box.env, PATH=str(empty), PK_TOOLS_PATH="0")
    project = box.new(env=env)
    for command in ("build", "test", "run", "status", "list", "doctor", "deps", "stage", "format", "tree", "analyze"):
        box.pk(command, cwd=project, env=env, ok=None)


# -- locale --------------------------------------------------------------------------

def locale_case(name: str) -> Callable[[Box], None]:
    def run(box: Box) -> None:
        posix()
        if name not in ("C", "POSIX"):
            known = subprocess.run(["locale", "-a"], stdout=subprocess.PIPE).stdout.decode("utf-8", "replace") \
                if shutil.which("locale") else ""
            if name.lower().replace("-", "") not in known.lower().replace("-", ""):
                raise Skip(f"no locale {name}")
        env = dict(box.env, LANG=name, LC_ALL=name, LC_CTYPE=name)
        # What the locale's own encoding can't spell can't be typed in it either.
        spelled = name in ("C", "POSIX") or "UTF-8" in name
        author, about = "Zoe Unal", "A plain project"
        if spelled:
            author, about = "Zo\u00eb \u00dcnal", "Ein sch\u00f6nes Projekt, \u65e5\u672c\u8a9e"
        parent = box.dir / ("\u00fcn\u00ef \u65e5\u672c" if spelled else "plain")
        parent.mkdir()
        project = box.new("rocket", f"--author={author} <z@example.com>", f"--description={about}",
                          "--tree=minimal", cwd=parent, env=env)
        recipe = read(project / "conanfile.py")
        if author not in recipe or about not in recipe:
            raise Fail("the author or description lost its accents")
        box.cycle(project, env=env)
        for command in ("status", "tree", "list", "doctor"):
            box.pk(command, cwd=project, env=env, ok=None)
    return run


for _locale in ("C", "POSIX", "C.UTF-8", "en_US.UTF-8", "tr_TR.UTF-8", "ja_JP.EUC-JP", "en_US.ISO-8859-1",
                "de_DE.UTF-8"):
    add("locale", _locale, locale_case(_locale), quick=_locale in ("C", "tr_TR.UTF-8"))


@case("locale", "an author with accents, from git")
def git_author(box: Box) -> None:
    needs("git")
    write(box.home / "gitconfig", "[user]\n\tname = Zo\u00eb M\u00fcller \u5c71\u7530\n\temail = zoe@example.com\n"
                                  "[commit]\n\tgpgsign = false\n[init]\n\tdefaultBranch = main\n")
    project = box.new("rocket", "--vcs=git")
    if "Zo\u00eb M\u00fcller \u5c71\u7530" not in read(project / "conanfile.py"):
        raise Fail("git's user.name did not arrive in conanfile.py: "
                   + next(line for line in read(project / "conanfile.py").splitlines() if "author" in line))


@case("locale", "a compiler that speaks German")
def german_compiler(box: Box) -> None:
    """gcc and clang translate 'error:', which is what pk looks for in their output."""
    env = dict(box.env, LANG="de_DE.UTF-8", LC_ALL="de_DE.UTF-8", LANGUAGE="de")
    project = box.copy()
    source = project / "src" / "rocket" / "core.cpp"
    good = read(source)
    write(source, good + "\nint broken( { return 1; }\n")
    box.pk("build", cwd=project, env=env, error="PK600")
    write(source, good + "\n#include <no/such/header.hpp>\n")
    box.pk("build", cwd=project, env=env, error="PK602")
    write(source, good + "\nint missing_function();\nint pk_calls_it = missing_function();\n")
    box.pk("build", cwd=project, env=env, ok=False)
    write(source, good)
    box.cycle(project, env=env)


# -- home ----------------------------------------------------------------------------

@case("home", "no HOME", quick=True)
def no_home(box: Box) -> None:
    env = {key: value for key, value in box.env.items() if key not in ("HOME", "USERPROFILE", "HOMEDRIVE", "HOMEPATH",
                                                                       "PK_HOME", "LOCALAPPDATA", "APPDATA")}
    project = box.new(env=env)
    box.cycle(project, env=env)
    for command in (["list"], ["config"], ["kit", "list"], ["tree"], ["--version"], ["config", "path"]):
        box.pk(*command, env=env, ok=None)
    box.pk("doctor", cwd=project, env=env, ok=None)


@case("home", "a user with no passwd entry (docker run --user)")
def unknown_user(box: Box) -> None:
    posix()
    if os.geteuid() != 0 or not shutil.which("setpriv"):
        raise Skip("needs root and setpriv")
    env = {key: value for key, value in box.env.items() if key not in ("HOME", "PK_HOME", "USER", "LOGNAME")}
    env["GIT_CONFIG_GLOBAL"] = os.devnull
    work = box.dir / "work"
    work.mkdir()
    os.chmod(box.dir, 0o755)
    os.chmod(work, 0o777)
    os.chmod(box.stress.base, 0o755)
    python = shutil.which("python3", path="/usr/bin:/usr/local/bin") or sys.executable
    pk = ["setpriv", "--reuid=54321", "--regid=54321", "--clear-groups", python, "-m", "qcdx"]
    env["PYTHONPATH"] = str(ROOT / "src")
    env["PATH"] = "/usr/local/bin:/usr/bin:/bin"
    if box.run([*pk[:-2], "-c", "import qcdx"], env=env).code:
        raise Skip("another user can't read this checkout")
    for home in (None, "/", str(box.dir / "nowhere")):
        given = dict(env) if home is None else dict(env, HOME=home)
        name = f"rocket{len(list(work.iterdir()))}"
        box.pk("new", name, *BASE, cwd=work, env=given, pk=pk)
        box.pk("build", cwd=work / name, env=given, pk=pk)
        box.pk("run", cwd=work / name, env=given, pk=pk)
        for command in (["list"], ["config"], ["kit", "list"], ["config", "set", "new.license", "MIT"]):
            box.pk(*command, cwd=work, env=given, pk=pk, ok=None)


@case("home", "a home that can't be written")
def readonly_home(box: Box) -> None:
    locked = box.dir / "locked"
    write(locked, "a file where a folder should be\n")
    env = dict(box.env, HOME=str(locked), USERPROFILE=str(locked), PK_HOME=str(locked / ".pk"))
    project = box.new(env=env)
    box.cycle(project, env=env)
    for command in (["list"], ["config"], ["config", "set", "new.license", "MIT"], ["kit", "list"],
                    ["kit", "install"]):
        box.pk(*command, env=env, ok=None)


@case("home", "~ with a space and accents")
def accented_home(box: Box) -> None:
    home = box.dir / "J\u00fcrgen Gro\u00df"
    home.mkdir()
    shutil.copy(str(box.home / "gitconfig"), str(home / "gitconfig"))
    env = box.stress.environment(home)
    project = box.new("rocket", "--kit=shared", env=env)
    box.cycle(project, env=env)
    box.pk("kit", "list", env=env)


# -- git -----------------------------------------------------------------------------

def git(box: Box, *args: str, cwd: Union[Path, str, None] = None, env: Optional[Dict[str, str]] = None) -> Done:
    quiet = ["-c", "gc.auto=0", "-c", "maintenance.auto=false"]  # no packing in the background, in the next one's way
    done = box.run(["git", *quiet, *args], cwd, env)
    if done.code:
        raise Fail(f"git {' '.join(args)}: {last_line(done.out)}")
    return done


@case("git", "a repository, its first commit and a clean tree", quick=True)
def git_new(box: Box) -> None:
    needs("git")
    project = box.new("rocket", "--vcs=git")
    if git(box, "status", "--porcelain", cwd=project).out.strip():
        raise Fail("the new project has uncommitted files")
    box.cycle(project)
    if git(box, "status", "--porcelain", cwd=project).out.strip():
        raise Fail("building left files git sees")
    for command in (["status"], ["format", "--check"], ["doctor"], ["tree"], ["sync", "-n"]):
        box.pk(*command, cwd=project, ok=None, bare=command[0] in ("format", "sync"))


@case("git", "no user.name or user.email")
def git_anonymous(box: Box) -> None:
    needs("git")
    env = dict(box.env, GIT_CONFIG_GLOBAL=os.devnull, EMAIL="")
    write(box.home / "gitconfig", "[user]\n\tuseConfigOnly = true\n")
    env["GIT_CONFIG_GLOBAL"] = str(box.home / "gitconfig")
    project = box.new("rocket", "--vcs=git", env=env)
    box.cycle(project, env=env)


@case("git", "commits that must be signed, with no key")
def git_signing(box: Box) -> None:
    needs("git")
    with open(box.home / "gitconfig", "a", encoding="utf-8") as file:
        file.write("[commit]\n\tgpgsign = true\n[gpg]\n\tprogram = no-such-gpg\n")
    project = box.new("rocket", "--vcs=git")
    box.cycle(project)


@case("git", "autocrlf")
def git_autocrlf(box: Box) -> None:
    needs("git")
    with open(box.home / "gitconfig", "a", encoding="utf-8") as file:
        file.write("[core]\n\tautocrlf = true\n\tsafecrlf = true\n")
    project = box.new("rocket", "--vcs=git")
    clone = box.dir / "clone"
    git(box, "clone", "-q", str(project), str(clone))
    box.cycle(clone)


@case("git", "inside another repository")
def git_nested(box: Box) -> None:
    needs("git")
    outer = box.dir / "outer"
    outer.mkdir()
    git(box, "init", "-q", cwd=outer)
    project = box.new("rocket", "--vcs=git", cwd=outer)
    if (project / ".git").exists():
        raise Fail("a repository was made inside the other one")
    box.cycle(project)
    box.pk("status", cwd=project)


@case("git", "a worktree and a submodule")
def git_worktree(box: Box) -> None:
    needs("git")
    project = box.new("rocket", "--vcs=git")
    git(box, "worktree", "add", "-q", str(box.dir / "tree"), "-b", "side", cwd=project)
    box.cycle(box.dir / "tree")
    outer = box.dir / "outer"
    outer.mkdir()
    git(box, "init", "-q", cwd=outer)
    git(box, "-c", "protocol.file.allow=always", "submodule", "add", "-q", str(project), "sub", cwd=outer)
    box.cycle(outer / "sub")


@case("git", "a project another user owns")
def git_dubious(box: Box) -> None:
    needs("git")
    posix()
    if os.geteuid() != 0:
        raise Skip("needs root")
    project = box.new("rocket", "--vcs=git")
    for directory, dirs, files in os.walk(str(project)):
        for name in [directory, *[os.path.join(directory, item) for item in dirs + files]]:
            os.lchown(name, 12345, 12345)
    if "dubious" not in box.run(["git", "status"], cwd=project).out:
        raise Skip("this git trusts it")
    box.cycle(project)
    done = box.pk("sync", "-n", cwd=project, ok=None)
    if "safe.directory" not in done.out:
        raise Fail("pk sync does not say that git refuses the folder: " + first_error(done.out))
    box.pk("doctor", cwd=project, ok=None)


@case("git", "run from a commit hook")
def git_in_hook(box: Box) -> None:
    """git sets GIT_DIR and GIT_INDEX_FILE for a hook: pk must not write another project into that repository."""
    needs("git")
    project = box.new("rocket", "--vcs=git")
    env = dict(box.env, GIT_DIR=str(project / ".git"), GIT_INDEX_FILE=str(project / ".git" / "index"),
               GIT_WORK_TREE=str(project))
    before = git(box, "rev-parse", "HEAD", cwd=project).out
    other = box.new("satellite", "--vcs=git", env=env)
    if git(box, "rev-parse", "HEAD", cwd=project).out != before:
        raise Fail("pk new committed into the repository whose hook ran it")
    if not (other / ".git").is_dir():
        raise Fail("pk new made no repository of its own")
    box.pk("format", "--check", cwd=project, env=env, ok=None, bare=True)
    box.pk("status", cwd=project, env=env)


@case("git", "hooks that fail")
def git_failing_hook(box: Box) -> None:
    needs("git")
    hooks = box.dir / "hooks"
    hooks.mkdir()
    write(hooks / "pre-commit", "#!/bin/sh\necho 'no commits today' >&2\nexit 1\n")
    os.chmod(hooks / "pre-commit", 0o755)
    with open(box.home / "gitconfig", "a", encoding="utf-8") as file:
        file.write(f"[core]\n\thooksPath = {hooks.as_posix()}\n")
    project = box.new("rocket", "--vcs=git")
    box.cycle(project)


# -- files ---------------------------------------------------------------------------

def encoded(text: str, how: str) -> bytes:
    if how == "utf-16":  # PowerShell 5.1's > and Out-File
        return b"\xff\xfe" + text.replace("\n", "\r\n").encode("utf-16-le")
    if how == "utf-16-be":
        return b"\xfe\xff" + text.replace("\n", "\r\n").encode("utf-16-be")
    if how == "utf-8-sig":  # Notepad's and Set-Content's 'UTF8'
        return b"\xef\xbb\xbf" + text.replace("\n", "\r\n").encode("utf-8")
    if how == "crlf":
        return text.replace("\n", "\r\n").encode("utf-8")
    if how == "cp1252":
        return text.encode("cp1252", "replace")
    return text.encode("utf-8")


ENCODINGS = ("utf-8-sig", "utf-16", "utf-16-be", "crlf", "cp1252")


def config_case(how: str) -> Callable[[Box], None]:
    def run(box: Box) -> None:
        folder = box.home / ".pk"
        folder.mkdir()
        (folder / "config").write_bytes(encoded("# r\u00e9glages\nnew.license=MIT\nnew.cxx-std=20\n", how))
        shown = box.pk("config", "get", "new.license")
        if shown.out.strip() != "MIT":
            raise Fail(f"pk config get: {last_line(shown.out)}")
        box.pk("config", "set", "new.author", "Zo\u00eb")
        if "20" not in box.pk("config", "get", "new.cxx-std").out:
            raise Fail("pk config set lost the other settings")
        project = box.new()
        if "&:compiler.cppstd=20" not in read(project / "profiles" / "standards"):
            raise Fail("pk new did not read the config")
    return run


def drawing_case(how: str) -> Callable[[Box], None]:
    def run(box: Box) -> None:
        drawn = box.pk("tree", "minimal").out
        (box.dir / "my.tree").write_bytes(encoded(drawn, how))
        project = box.new("rocket", "--tree=my.tree")
        box.cycle(project)
    return run


def project_files_case(how: str) -> Callable[[Box], None]:
    def run(box: Box) -> None:
        project = box.copy("--tree=minimal")
        # Python and CMake read these two themselves: neither takes UTF-16, and CMake's JSON no mark.
        own = {"conanfile.py": ("utf-16", "utf-16-be"), "CMakePresets.json": ("utf-16", "utf-16-be", "utf-8-sig")}
        files = {project / "deps.json", *(project / name for name in own), *project.rglob("*.conf")}
        for path in files:
            if path.is_file() and how not in own.get(path.name, ()):
                path.write_bytes(encoded(read(path), how))
        box.cycle(project)
        for command in (["status"], ["dep", "ls"], ["dep", "check"], ["doctor"], ["tree"], ["tree", "check"], ["std"],
                        ["list"], ["generator"]):
            box.pk(*command, cwd=project, ok=None)
    return run


for _how in ENCODINGS:
    add("files", f"~/.pk/config in {_how}", config_case(_how), quick=_how == "utf-16")
    add("files", f"a tree drawing in {_how}", drawing_case(_how), quick=_how == "utf-16")
    if _how != "cp1252":
        add("files", f"the project's files in {_how}", project_files_case(_how))

GARBAGE = {
    "empty": b"", "not JSON": b"{ not json", "binary": bytes(range(256)), "null": b"null", "a list": b"[1, 2]",
    "a folder": None,
}
STATE_FILES = ("build/pk-presets.json", "build/pk-last-error.json", "build/native-debug/CMakeCache.txt",
               "build/native-debug/.ninja_deps", "build/native-debug/.ninja_log", "build/native-debug/build.ninja",
               ".pk/sync-base.zip")


def garbage_case(name: str, what: str) -> Callable[[Box], None]:
    def run(box: Box) -> None:
        project = box.copy()
        box.pk("build", cwd=project)
        path = project.joinpath(*name.split("/"))
        if path.is_dir():
            shutil.rmtree(str(path))
        elif path.exists():
            path.unlink()
        data = GARBAGE[what]
        if data is None:
            path.mkdir()
        else:
            path.write_bytes(data)
        for command in (["status"], ["explain"], ["list"], ["sync", "-n"]):
            box.pk(*command, cwd=project, ok=None)
        done = box.pk("build", cwd=project, ok=None)
        if done.code:
            box.pk("fix", "--yes", cwd=project)
        ran = box.pk("run", cwd=project)
        if "rocket 0.0.0" not in ran.out:
            raise Fail("the program did not run after the repair")
    return run


for _file in STATE_FILES:
    for _what in GARBAGE:
        add("files", f"{_file} is {_what}", garbage_case(_file, _what),
            quick=(_file, _what) == (STATE_FILES[2], "empty"))


def broken_input_case(name: str, what: str, *flags: str) -> Callable[[Box], None]:
    def run(box: Box) -> None:
        project = box.copy(*flags)
        path = project.joinpath(*name.split("/"))
        data = GARBAGE[what]
        if path.is_dir():
            shutil.rmtree(str(path))
        elif path.exists():
            path.unlink()
        if data is None:
            path.mkdir(parents=True)
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        for command in (["build"], ["status"], ["list"], ["doctor"], ["dep", "ls"], ["dep", "check"], ["tree"],
                        ["tree", "check"], ["std"], ["generator"], ["sync", "-n"], ["ide"], ["help"], ["kit"],
                        ["dep", "switch", "vcpkg", "-n"], ["rename", "satellite", "--dry-run"], ["--version"]):
            box.pk(*command, cwd=project, ok=None)
    return run


for _file in ("CMakePresets.json", "deps.json", "CMakeLists.txt", "conanfile.py", ".pk/tree.conf", ".pk/kit.conf",
              "scripts/helpers/pk/pk.conf", "scripts/helpers/pk/upstream.conf", "profiles/standards", "conan.lock"):
    for _what in GARBAGE:
        add("files", f"the project's {_file} is {_what}", broken_input_case(_file, _what),
            quick=(_file, _what) == ("deps.json", "not JSON"))


for _what in GARBAGE:
    add("files", f"a minimal tree's .pk/tree.conf is {_what}",
        broken_input_case(".pk/tree.conf", _what, "--tree=minimal"), quick=_what == "not JSON")


@case("files", "a damaged tree.conf, and pk tree reset")
def tree_reset(box: Box) -> None:
    for flags in ((), ("--tree=minimal",), ("--tree=minimal", "--omit=tools,tests,clangd")):
        project = box.new(f"rocket{len(flags)}", *flags)
        write(project / ".pk" / "tree.conf", "{ not a tree")
        box.pk("build", cwd=project, error="PK201")
        box.pk("tree", "reset", cwd=project)
        box.pk("build", cwd=project)
        box.pk("run", cwd=project)


@case("files", "the registry and the kit store are garbage")
def broken_home(box: Box) -> None:
    folder = box.home / ".pk"
    folder.mkdir()
    for what, data in GARBAGE.items():
        for name in ("projects.json", "config"):
            path = folder / name
            if path.is_dir():
                shutil.rmtree(str(path))
            elif path.exists():
                path.unlink()
            if data is None:
                path.mkdir()
            else:
                path.write_bytes(data)
        for command in (["list"], ["list", "--prune"], ["config"], ["kit", "list"], ["tree"]):
            box.pk(*command, ok=None)
        name = "p" + re.sub(r"[^a-z]", "", what.lower())
        project = box.new(name)
        box.pk("status", cwd=project)


@case("files", "a project that can't be written")
def readonly_project(box: Box) -> None:
    posix()
    if os.geteuid() == 0:
        raise Skip("root writes anywhere")
    project = box.copy()
    for directory, _dirs, _files in os.walk(str(project)):
        os.chmod(directory, 0o555)
    try:
        for command in (["build"], ["status"], ["list"], ["test"], ["tree"], ["std", "20"],
                        ["rename", "satellite", "--yes"]):
            box.pk(*command, cwd=project, ok=None)
    finally:
        for directory, _dirs, _files in os.walk(str(project)):
            os.chmod(directory, 0o755)


# -- build trees -----------------------------------------------------------------------

@case("trees", "the project moved after a build", quick=True)
def moved(box: Box) -> None:
    project = box.copy()
    box.pk("build", cwd=project)
    box.pk("test", cwd=project)
    after = box.dir / "moved here"
    shutil.move(str(project), str(after))
    box.pk("build", cwd=after)
    box.cycle(after)


@case("trees", "the project copied after a build")
def copied(box: Box) -> None:
    project = box.copy()
    box.pk("build", cwd=project)
    second = box.dir / "second"
    shutil.copytree(str(project), str(second), symlinks=True)
    source = second / "src" / "rocket" / "core.cpp"
    write(source, read(source).replace('"0.0.0"', '"9.9.9"').replace("ROCKET_VERSION_STRING", "ROCKET_OTHER_STRING"))
    if "9.9.9" not in box.pk("run", cwd=second).out:
        raise Fail("the copy ran the original's program")
    if "9.9.9" in box.pk("run", cwd=project).out:
        raise Fail("building the copy changed the original")


@case("trees", "a source file added, renamed and deleted")
def sources_change(box: Box) -> None:
    project = box.copy()
    box.pk("build", cwd=project)
    folder = project / "src" / "rocket"
    write(folder / "extra.cpp", "int rocket_extra() { return 1; }\n")
    if "extra" not in box.pk("build", "--verbose", cwd=project).out:
        raise Fail("the new file was not compiled")
    os.replace(folder / "extra.cpp", folder / "other.cpp")
    box.pk("build", cwd=project)
    os.remove(folder / "other.cpp")
    box.cycle(project)


@case("trees", "a header with an error, fixed")
def compile_error(box: Box) -> None:
    project = box.copy()
    box.pk("build", cwd=project)
    source = project / "src" / "rocket" / "core.cpp"
    good = read(source)
    write(source, good + "\nint broken( { return 1; }\n")
    box.pk("build", cwd=project, error="PK600")
    write(source, good + "\n#include <no/such/header.hpp>\n")
    box.pk("build", cwd=project, error="PK602")
    write(source, good)
    box.cycle(project)


@case("trees", "build deleted by hand")
def deleted_build(box: Box) -> None:
    project = box.copy()
    box.pk("build", cwd=project)
    for part in ("build/native-debug/build.ninja", "build/native-debug/CMakeFiles", "build/native-debug", "build"):
        path = project.joinpath(*part.split("/"))
        if path.is_dir():
            shutil.rmtree(str(path))
        else:
            path.unlink()
        box.pk("build", cwd=project)
        box.pk("run", cwd=project)


@case("trees", "standards and settings changed after a build")
def settings_change(box: Box) -> None:
    project = box.copy()
    commands = project / "build" / "native-debug" / "compile_commands.json"

    def built(standard: str) -> None:
        box.pk("build", cwd=project)
        used = set(re.findall(r"[-/]std[=:](?:c|gnu)\+\+(\w+)", read(commands)))
        if used != {standard}:
            raise Fail(f"C++{standard} was asked for, the compiler gets {used}")

    built("23")
    box.pk("std", "20", cwd=project)
    built("20")
    box.pk("std", "17", "11", cwd=project)
    built("17")
    box.pk("rebuild", cwd=project)
    built("17")
    box.pk("build", "-O", "CXX_STANDARD=20", cwd=project)
    built("20")
    box.pk("build", "--reset", cwd=project)
    built("17")
    box.pk("build", "--lib=both", cwd=project)
    made = {path.suffix for path in (project / "build" / "native-debug").rglob("*rocket*")}
    if not made & {".so", ".dylib", ".dll"} or not made & {".a", ".lib"}:
        raise Fail(f"--lib=both made only {', '.join(sorted(made))}")
    box.cycle(project)


@case("trees", "the kit deleted, and put back as pk says")
def deleted_kit(box: Box) -> None:
    for tree, kit in (("classic", "cmake/projectkit"), ("minimal", ".pk/projectkit")):
        project = box.new(f"rocket_{tree}", f"--tree={tree}")
        folder = project.joinpath(*kit.split("/"))
        shutil.rmtree(str(folder))
        for command in ("build", "status", "list", "doctor", "tree"):
            box.pk(command, cwd=project, error="PK201")
        shutil.copytree(os.path.join(box.pk("cmake-dir", cwd=project).out.strip(), "projectkit"), str(folder))
        box.cycle(project, project.name)


@case("trees", "types, variants and generators one after another")
def switching(box: Box) -> None:
    project = box.copy()
    for args in (["build"], ["build", "release"], ["build", "--variant=two"], ["build", "--lib=shared"],
                 ["build", "--lib=both"], ["build", "--reset"], ["test"], ["build", "--no-tests"],
                 ["build", "-G", "multi"], ["run"], ["build", "-G", "ninja"], ["rebuild"], ["run", "release"],
                 ["clean"], ["run"], ["build", "--no-apps"], ["build", "--apps"], ["run"]):
        box.pk(*args, cwd=project)


def wrapper(folder: Path, name: str, target: str) -> None:
    """A program `name` in `folder` that runs `target`."""
    if WINDOWS:
        shutil.copy(target, str(folder / f"{name}.exe"))
        return
    write(folder / name, f'#!/bin/sh\nexec "{target}" "$@"\n')
    os.chmod(folder / name, 0o755)


def gone_case(tools: Sequence[str]) -> Callable[[Box], None]:
    """The tree remembers a tool's path, and an upgrade or a deleted virtual environment took it away."""
    def run(box: Box) -> None:
        posix()
        folder = box.dir / "old-tools"
        folder.mkdir()
        for tool in tools:
            found = shutil.which(tool)
            if not found:
                raise Skip(f"no {tool}")
            wrapper(folder, tool, os.path.abspath(found))
        project = box.copy()
        env = dict(box.env, PATH=os.pathsep.join([str(folder), box.env["PATH"]]))
        box.pk("build", cwd=project, env=env)
        shutil.rmtree(str(folder))
        box.pk("build", cwd=project)
        box.cycle(project)
    return run


add("trees", "ninja gone", gone_case(["ninja"]))
add("trees", "the compiler gone", gone_case(["c++", "cc"]))


@case("trees", "cmake gone")
def cmake_gone(box: Box) -> None:
    posix()
    import venv

    folder = box.dir / "old"
    venv.create(str(folder), with_pip=False)
    found = shutil.which("cmake")
    if not found:
        raise Skip("no cmake")
    wrapper(folder / "bin", "cmake", os.path.abspath(found))
    project = box.copy()
    box.pk("build", cwd=project, env=dict(box.env, PATH=os.pathsep.join([str(folder / "bin"), box.env["PATH"]])))
    cache = project / "build" / "native-debug" / "CMakeCache.txt"
    real = re.search(r"^CMAKE_COMMAND:INTERNAL=(.*)$", read(cache), re.MULTILINE)
    old = str(folder / "bin" / "cmake")
    for path in (cache, project / "build" / "native-debug" / "build.ninja"):
        write(path, read(path).replace(real.group(1) if real else found, old))
    shutil.rmtree(str(folder))
    write(project / "CMakeLists.txt", read(project / "CMakeLists.txt") + "\n")
    box.pk("build", cwd=project)
    box.cycle(project)


# -- crash -----------------------------------------------------------------------------

def crash_case(how: str, seed: int) -> Callable[[Box], None]:
    def run(box: Box) -> None:
        chance = random.Random(f"{box.stress.options.seed}/{how}/{seed}")
        project = box.copy()
        for _round in range(4):
            command = chance.choice((["build"], ["test"], ["build", "--reset"], ["rebuild"], ["build", "--lib=shared"]))
            process = box.stress.start([*box.stress.pk, *command], cwd=str(project), env=box.env,
                                       stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            time.sleep(chance.uniform(0.05, 3.0))
            if how != "Ctrl-C":
                end(process)
            elif process.poll() is None:
                try:
                    if WINDOWS:
                        process.send_signal(signal.CTRL_BREAK_EVENT)
                    else:
                        os.killpg(process.pid, signal.SIGINT)
                except OSError:
                    end(process)
                    raise Skip("no console to press Ctrl-C in") from None
            try:
                out = process.communicate(timeout=box.stress.options.timeout)[0].decode("utf-8", "replace")
            except subprocess.TimeoutExpired:
                end(process)
                raise Fail(f"'pk {' '.join(command)}' went on after {how}") from None
            box.log.append(f"$ pk {' '.join(command)} [{how}]\n{out}[exit {process.returncode}]")
            if "Traceback" in out and how == "Ctrl-C":
                raise Fail(f"Ctrl-C printed a traceback: {last_line(out)}")
        box.cycle(project)
    return run


for _how in ("Ctrl-C", "killed"):
    for _seed in range(4):
        add("crash", f"{_how} {_seed + 1}", crash_case(_how, _seed), quick=_seed == 0 and _how == "killed")


# -- machine -------------------------------------------------------------------------

def dated(top: Path, seconds: float) -> None:
    """Every file below `top` as if it was written `seconds` from now."""
    then = time.time() + seconds
    for folder, _dirs, files in os.walk(str(top)):
        for name in files:
            path = os.path.join(folder, name)
            if not os.path.islink(path):
                os.utime(path, (then, then))


@case("machine", "files dated tomorrow", quick=True)
def tomorrow(box: Box) -> None:
    project = box.copy()
    dated(project, 86400)
    if "dated in the future" not in box.pk("build", cwd=project).out:
        raise Fail("pk did not say that the files are from the future")
    box.cycle(project)


@case("machine", "a build tree dated tomorrow")
def built_tomorrow(box: Box) -> None:
    project = box.copy()
    box.cycle(project)
    dated(project / "build", 86400)
    main = project / "apps" / "rocket" / "main.cpp"
    write(main, read(main).replace('"rocket "', '"satellite "'))
    box.cycle(project, "satellite")


@case("machine", "a clock that is behind")
def clock_behind(box: Box) -> None:
    faketime = needs("faketime")
    project = box.copy()
    box.pk("build", cwd=project, pk=[faketime, "-f", "-400d", *box.stress.pk], ok=None)
    box.cycle(project)


def in_little(box: Box, project: Path, limit: str, *allowed: str) -> None:
    done = box.run(["sh", "-c", f'{limit} && exec "$@"', "sh", *box.stress.pk, "build"], project)
    if "==> build" not in done.out or "MemoryError" in done.out:
        return  # not even pk or CMake could start
    box.judge(done, f"pk build with {limit}")
    if done.code and not any(code in done.out for code in allowed):
        raise Fail(f"with {limit}: {first_error(done.out)}")


@case("machine", "little memory")
def little_memory(box: Box) -> None:
    if sys.platform != "linux":
        raise Skip("needs Linux's ulimit -v")
    for megabytes in (120, 150, 200, 300, 500):
        in_little(box, box.copy(at=f"m{megabytes}"), f"ulimit -v {megabytes * 1000}",
                  "error[PK607]", "error[PK609]")  # ar and others crash when they get none
    box.pk("build", "-j1", cwd=box.dir / "m150")


@case("machine", "few open files")
def few_files(box: Box) -> None:
    posix()
    for number in (12, 20, 32, 64):
        in_little(box, box.copy(at=f"f{number}"), f"ulimit -n {number}", "error[PK")


def on_disk(box: Box, options: str, *commands: str) -> List[Done]:
    """pk's commands in a project on a disk of its own, mounted with `options`."""
    needs("unshare")
    mounted = box.dir / "disk"
    mounted.mkdir(exist_ok=True)
    project = box.copy(at=f"for-{re.sub('[^a-z0-9]+', '-', options)}")
    size = sum(path.stat().st_size // 4096 * 4 + 4 for path in project.rglob("*"))
    options = re.sub(r"\+(\d+)k", lambda match: f"{size + int(match.group(1))}k", options)
    script = 'mount -t tmpfs -o "$1" tmpfs "$2" && cp -r "$3" "$2/rocket" && cd "$2/rocket" && shift 3 && exec "$@"'
    done = []
    for command in commands:
        ran = box.run(["unshare", "-rm", "sh", "-c", script, "sh", options, str(mounted), str(project),
                       *box.stress.pk, *command.split()], box.dir)
        if "rocket  " not in ran.out:
            raise Skip(f"can't mount a disk here: {last_line(ran.out)}")
        done.append(ran)
    return done


@case("machine", "a full disk")
def full_disk(box: Box) -> None:
    for more in (100, 300, 500, 700, 900, 1300, 2000):
        for ran in on_disk(box, f"size=+{more}k", "build"):
            box.judge(ran, f"pk build with {more} KB left on the disk")
            if ran.code and "error[PK215]" not in ran.out:
                raise Fail(f"with {more} KB left: {first_error(ran.out)}")


@case("machine", "a disk nothing runs from")
def noexec_disk(box: Box) -> None:
    ran = on_disk(box, "size=100000k,noexec", "run")[0]
    box.judge(ran, "pk run on a noexec disk")
    if "noexec" not in ran.out:
        raise Fail(f"pk run on a noexec disk: {first_error(ran.out)}")


@case("machine", "a temporary folder nothing runs from")
def noexec_temporary(box: Box) -> None:
    needs("unshare")
    project, disk = box.copy(), box.dir / "tmp"
    disk.mkdir()
    ran = box.run(["unshare", "-rm", "sh", "-c", 'mount -t tmpfs -o noexec tmpfs "$1" && shift && exec "$@"', "sh",
                   str(disk), *box.stress.pk, "stage"], project, dict(box.env, TMPDIR=str(disk)))
    if "rocket  " not in ran.out:
        raise Skip(f"can't mount a disk here: {last_line(ran.out)}")
    if ran.code:
        raise Fail(f"pk stage: {first_error(ran.out)}")


WAITS = """#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <thread>
int main(int argc, char** argv) {
  std::printf("rocket 0.0.0\\n");
  std::fflush(stdout);
  const char* what = argc > 1 ? argv[1] : "";
  if (!std::strcmp(what, "wait")) std::this_thread::sleep_for(std::chrono::seconds(120));
  if (!std::strcmp(what, "abort")) std::abort();
  if (!std::strcmp(what, "null")) { volatile int* volatile nowhere = nullptr; *nowhere = 1; }
  return !std::strcmp(what, "seven") ? 7 : 0;
}
"""


@case("machine", "the program is still running")
def still_running(box: Box) -> None:
    project = box.copy()
    main = project / "apps" / "rocket" / "main.cpp"
    write(main, WAITS)
    box.cycle(project)
    exe = next(path for path in (project / "build" / "native-debug" / "bin").iterdir() if path.stem == "rocket")
    with subprocess.Popen([str(exe), "wait"], stdout=subprocess.PIPE, env=box.env) as running:
        try:
            running.stdout.readline()  # type: ignore[union-attr]
            write(main, WAITS.replace("0.0.0", "0.0.1"))
            box.pk("build", cwd=project, error="PK608" if WINDOWS else "")
        finally:
            running.kill()
    box.pk("build", cwd=project)
    if "rocket 0.0.1" not in box.pk("run", cwd=project).out:
        raise Fail("the old program is still there")


@case("machine", "programs that crash", quick=True)
def crashing(box: Box) -> None:
    project = box.copy()
    write(project / "apps" / "rocket" / "main.cpp", WAITS)
    if box.pk("run", "--", "seven", cwd=project, ok=None, bare=True).code != 7:
        raise Fail("pk run does not end with the program's exit code")
    for how, signal_ in (("abort", 134), ("null", 139)):
        ran = box.pk("run", "--", how, cwd=project, ok=None, bare=True)
        if ran.code in (0, 1) or (not WINDOWS and (ran.code != signal_ or "error[PK703]" not in ran.out)):
            raise Fail(f"a crash ({how}) ended with exit code {ran.code}: {last_line(ran.out)}")


@case("machine", "a build of root's")
def roots_build(box: Box) -> None:
    posix()
    if os.geteuid() != 0 or not shutil.which("setpriv"):
        raise Skip("needs root and setpriv")
    project = box.copy()
    box.pk("build", cwd=project)
    home = box.dir / "guest"
    home.mkdir()
    os.chown(str(home), 12345, 12345)
    for folder in (box.stress.base, box.dir, project):
        os.chmod(str(folder), 0o777)
    guest = ["setpriv", "--reuid=12345", "--regid=12345", "--clear-groups"]
    env = dict(box.env, HOME=str(home), PK_HOME=str(home / ".pk"), PYTHONDONTWRITEBYTECODE="1")
    for args in (["build"], ["clean"], ["full-clean", "--yes"]):
        done = box.pk(*args, cwd=project, env=env, pk=[*guest, *box.stress.pk], ok=False)
        if "chown" not in done.out:
            raise Fail(f"'pk {args[0]}' does not say whose files they are: {first_error(done.out)}")


# -- tools -----------------------------------------------------------------------------

def compiler_case(cc: str, how: str) -> Callable[[Box], None]:
    def run(box: Box) -> None:
        if not shutil.which(cc):
            raise Skip(f"no {cc}")
        cxx = re.sub(r"clang(?!-cl)", "clang++", cc) if "clang" in cc else cc.replace("gcc", "g++")
        if not shutil.which(cxx):
            raise Skip(f"no {cxx}")
        project = box.copy()
        env, flags = dict(box.env), []
        if how == "CC":
            env.update(CC=cc, CXX=cxx)
        elif how == "PK_TOOLCHAIN":
            env["PK_TOOLCHAIN"] = cc
        else:
            flags = [f"--toolchain={shutil.which(cc) if how == 'path' else cc}"]
        first = box.pk("build", *flags, cwd=project, env=env, ok=None)
        if first.code:
            if "PK401" in first.out or "standard" in first.out:
                box.pk("fix", "--yes", cwd=project, env=env, ok=None)
                box.pk("std", "17", "11", cwd=project, env=env)
                box.pk("build", *flags, cwd=project, env=env)
            elif "error[PK501]" in first.out and "Windows SDK" in first.out:
                raise Skip("this clang needs Visual Studio, which is not here")
            else:
                raise Fail(f"{cc}: {first_error(first.out)}")
        box.cycle(project, env=env, flags=flags)
        cache = read(project / "build" / "native-debug" / "CMakeCache.txt")
        used = re.search(r"^CMAKE_CXX_COMPILER:[A-Z]+=(.*)$", cache, re.MULTILINE)
        if not used or re.sub(r"(?i)\.exe$", "", os.path.basename(used.group(1))) != os.path.basename(cxx):
            raise Fail(f"asked for {cxx}, built with {used.group(1) if used else '?'}")
    return run


for _cc in ("gcc", "clang", *[f"gcc-{n}" for n in range(9, 18)], *[f"clang-{n}" for n in range(12, 24)]):
    add("tools", f"--toolchain={_cc}", compiler_case(_cc, "flag"), quick=_cc in ("gcc", "clang"))
for _cc in ("gcc", "clang"):
    for _how in ("CC", "PK_TOOLCHAIN", "path"):
        add("tools", f"{_cc} from {_how}", compiler_case(_cc, _how))


def variable_case(changes: Dict[str, str], *programs: str) -> Callable[[Box], None]:
    def run(box: Box) -> None:
        for program in programs:
            needs(program)
        project = box.copy()
        env = dict(box.env, **changes)
        if WINDOWS and ("CC" in changes) != ("CXX" in changes) and \
                "error[PK501]" in box.pk("build", cwd=project, env=env, ok=None).out:
            raise Skip("its clang and gcc don't go together, and pk says so")
        if "LDFLAGS" in changes and "'-fuse-ld=" in box.pk("build", cwd=project, env=env, ok=None).out:
            raise Skip("this compiler doesn't know that linker, and pk says so")
        box.cycle(project, env=env)
        box.pk("doctor", cwd=project, env=env, ok=None)
    return run


add("tools", "CC with ccache in front", variable_case({"CC": "ccache gcc", "CXX": "ccache g++"}, "ccache", "g++"))
add("tools", "CC with flags", variable_case({"CC": "gcc -pipe", "CXX": "g++ -pipe"}, "g++"))
add("tools", "CC as a path", variable_case({"CC": shutil.which("gcc") or "", "CXX": shutil.which("g++") or ""}, "g++"))
add("tools", "CXX only", variable_case({"CXX": "clang++"}, "clang++"))
add("tools", "CC only", variable_case({"CC": "clang"}, "clang"))
add("tools", "a compiler launcher", variable_case({"CMAKE_CXX_COMPILER_LAUNCHER": "ccache",
                                                   "CMAKE_C_COMPILER_LAUNCHER": "ccache"}, "ccache"))
add("tools", "the mold linker", variable_case({"LDFLAGS": "-fuse-ld=mold"}, "mold", "g++"))
add("tools", "the lld linker", variable_case({"LDFLAGS": "-fuse-ld=lld"}, "ld.lld", "g++"))


def visual_studio(box: Box, *flags: str, at: str = "rocket", env: Optional[Dict[str, str]] = None) -> Path:
    """A project Visual Studio has built, which is C17."""
    if not WINDOWS:
        raise Skip("only Windows has Visual Studio")
    project = box.new("rocket", "--c-std=17", at=at, env=env)
    first = box.pk("build", *flags, cwd=project, env=env, ok=None)
    if "error[PK300]" in first.out or "error[PK501]" in first.out and "Visual Studio that is here" not in first.out:
        raise Skip(f"no Visual Studio with what this needs: {first_error(first.out)}")
    if first.code:
        raise Fail(first_error(first.out))
    return project


def visual_studio_case(name: str) -> Callable[[Box], None]:
    def run(box: Box) -> None:
        project = visual_studio(box, f"--toolchain={name}")
        box.cycle(project)
        box.pk("stage", cwd=project)
        box.pk("test", "release", f"--toolchain={name}", cwd=project)
        box.pk("doctor", cwd=project, ok=None)
    return run


for _name in ("msvc", "clang-cl"):
    add("tools", f"--toolchain={_name}", visual_studio_case(_name), quick=_name == "msvc")


@case("tools", "pk sanitize with Visual Studio")
@new_on(WINDOWS)
def visual_studio_sanitizes(box: Box) -> None:
    project = visual_studio(box, "--toolchain=msvc")
    box.pk("sanitize", "--toolchain=msvc", cwd=project)
    source = project / "src" / "rocket" / "core.cpp"
    write(source, read(source) + "\nstatic int beyond() {\n  int* some = new int[4]();\n  volatile int at = 4;\n"
                                 "  const int found = some[at];\n  delete[] some;\n  return found;\n}\n"
                                 "static const int kBeyond = beyond();\n")
    found = box.pk("sanitize", "--toolchain=msvc", cwd=project, ok=False)
    if "AddressSanitizer" not in found.out:
        raise Fail(f"a read behind the end of an array: {last_line(found.out)}")


@case("tools", "Visual Studio and no other compiler")
def visual_studio_alone(box: Box) -> None:
    env = dict(box.env)
    env["PATH"] = os.pathsep.join(folder for folder in env["PATH"].split(os.pathsep) if folder and not any(
        os.path.isfile(os.path.join(folder, f"{name}.exe")) for name in ("gcc", "g++", "clang", "clang++", "cl")))
    for name in ("MSYSTEM", "VSCMD_VER"):
        env.pop(name, None)
    project = visual_studio(box, env=env)
    box.cycle(project, env=env)


@case("tools", "a compiler that isn't there")
def no_such_compiler(box: Box) -> None:
    project = box.copy()
    box.pk("build", "--toolchain=gcc-99", cwd=project, error="PK300")
    box.pk("build", cwd=project, env=dict(box.env, CC="no-such-cc", CXX="no-such-cxx"), ok=False)
    box.cycle(project)


def generator_case(name: str, tool: str) -> Callable[[Box], None]:
    def run(box: Box) -> None:
        needs(*tool.split("|"))
        project = box.new("rocket", f"--generator={name}")
        box.cycle(project)
        box.pk("stage", cwd=project)
        box.pk("test", "release", cwd=project)
    return run


for _name, _tool in (("Ninja", "ninja"), ("Unix Makefiles", "make|gmake"), ("Ninja Multi-Config", "ninja"),
                     ("MinGW Makefiles", "mingw32-make"), ("NMake Makefiles", "nmake"), ("Xcode", "xcodebuild")):
    add("tools", f"generator {_name}", generator_case(_name, _tool), quick=_name == "Ninja Multi-Config")


# -- plain ---------------------------------------------------------------------------

def plain_cycle(box: Box, project: Path, env: Optional[Dict[str, str]] = None, app: str = "rocket") -> None:
    """Configures, builds, tests and installs a release with the commands a project's README has."""
    needs("cmake")
    needs("c++", "g++", "clang++", "cl")
    for command in (["cmake", "--preset", "native-release"], ["cmake", "--build", "--preset", "native-release"],
                    ["ctest", "--preset", "native-release"], ["cmake", "--workflow", "--preset", "native-debug"],
                    ["cmake", "--install", "build/native-release", "--config", "Release", "--prefix", "out"]):
        done = box.run(command, cwd=project, env=env)
        if done.code:
            raise Fail(f"{' '.join(command)}: {last_line(done.out)}")
    program = project / "out" / "bin" / (app + (".exe" if WINDOWS else ""))
    done = box.run([str(program)], cwd=project, env=env)
    if f"{app} 0.0.0" not in done.out:
        raise Fail(f"{program} did not print '{app} 0.0.0': {last_line(done.out)}")
    if "-O3" not in read(project / "build" / "native-release" / "compile_commands.json") and not WINDOWS:
        raise Fail("native-release was not built as a release")


def plain_case(generator: str, tool: str) -> Callable[[Box], None]:
    def run(box: Box) -> None:
        if tool != "ninja":
            posix()  # Windows' CMake needs MSYS2's sh around MSYS2's make, which pk sees to
        needs(*tool.split("|"))
        project = box.new("rocket", f"--generator={generator}")
        plain_cycle(box, project)
        box.pk("test", "release", cwd=project)
    return run


for _name, _tool in (("Ninja", "ninja"), ("Ninja Multi-Config", "ninja"), ("Unix Makefiles", "make|gmake")):
    add("plain", _name, plain_case(_name, _tool), quick=_name == "Ninja Multi-Config")


@case("plain", "a shared kit that is not installed")
def plain_shared(box: Box) -> None:
    """CMake downloads the release's kit (here from a folder), says why when it can't, and once is enough."""
    project = box.new("rocket", "--kit=shared")
    env = dict(box.env, PK_KITS=str(box.dir / "none"), PK_KIT_URL=(box.dir / "mirror").as_uri())
    done = box.run(["cmake", "--preset", "native-release"], cwd=project, env=env)
    if not done.code or "PK206" not in done.out or "could not be downloaded" not in done.out:
        raise Fail(f"no PK206 without a kit: {last_line(done.out)}")
    version = re.search(r"^kit *= *(\S+)", read(project / ".pk" / "kit.conf"), re.MULTILINE).group(1)
    (box.dir / "mirror").mkdir()
    with tarfile.open(str(box.dir / "mirror" / f"v{version}.tar.gz"), "w:gz") as archive:
        archive.add(str(ROOT / "cmake" / "projectkit"), f"QCDX-{version}/cmake/projectkit")
    plain_cycle(box, project, env)
    shutil.rmtree(str(box.dir / "mirror"))
    plain_cycle(box, project, env)


@case("plain", "after pk eject")
def plain_ejected(box: Box) -> None:
    project = box.new("rocket")
    box.pk("eject", "--yes", "--force", cwd=project)
    plain_cycle(box, project)


def program(folder: Path, name: str, script: str, interpreter: str = "/bin/sh") -> None:
    folder.mkdir(exist_ok=True)
    write(folder / name, f"#!{interpreter}\n{script}")
    os.chmod(folder / name, 0o755)


OLD_CMAKE = """if [ "$1" = --version ]; then echo 'cmake version 3.22.1'; exit 0; fi
echo 'CMake Error at CMakeLists.txt:1 (cmake_minimum_required):' >&2
echo '  CMake 3.25 or higher is required.  You are running version 3.22.1' >&2
exit 1
"""


@case("tools", "an old CMake first on PATH")
def old_cmake(box: Box) -> None:
    """Ubuntu 22.04's own CMake in front of a newer one: pk takes the newer. Alone, it says what to do."""
    posix()
    needs("cmake")
    folder = box.dir / "bin"
    program(folder, "cmake", OLD_CMAKE)
    program(folder, "ctest", OLD_CMAKE)
    project = box.copy()
    box.cycle(project, env=dict(box.env, PATH=os.pathsep.join([str(folder), box.env["PATH"]])))
    alone = dict(box.env, PK_CMAKE=str(folder / "cmake"))
    box.pk("build", cwd=project, env=alone, error="PK502")
    box.pk("doctor", cwd=project, env=alone, ok=False)


def broken_tool_case(tool: str) -> Callable[[Box], None]:
    """A tool pip or pipx installed, whose Python was upgraded or removed since: the file is there and can't run."""
    def run(box: Box) -> None:
        posix()
        needs(tool)
        project = box.new("rocket", "--deps=conan") if tool == "conan" else box.copy()
        for number, (interpreter, script) in enumerate((
                ("/nowhere/venv/bin/python3", "import sys\n"),
                ("/bin/sh", f"echo \"ModuleNotFoundError: No module named '{tool}'\" >&2\nexit 1\n"))):
            folder = box.dir / f"bin{number}"
            program(folder, tool, script, interpreter)
            env = dict(box.env, PATH=os.pathsep.join([str(folder), box.env["PATH"]]))
            env[f"PK_{tool.upper()}"] = str(folder / tool)
            for command in ("build", "status", "list", "doctor", "deps", "test"):
                box.pk(command, cwd=project, env=env, ok=False if command in ("build", "doctor") else None)
    return run


for _tool in ("cmake", "ninja", "conan"):
    add("tools", f"a {_tool} that is there and can't run", broken_tool_case(_tool))


# -- mistakes --------------------------------------------------------------------------

# (what is wrong, the file, what it says too, pk's code for it, words of the error); "=" replaces the file
MISTAKES = (
    ("a syntax error", "src/rocket/core.cpp", "int broken( { return 1; }", "PK600", ("core.cpp",)),
    ("a header that isn't there", "src/rocket/core.cpp", "#include <no/such/header.hpp>", "PK602",
     ("no/such/header.hpp",)),
    ("std::sort on a list", "src/rocket/core.cpp", "#include <algorithm>\n#include <list>\n"
     "void sorted(std::list<int>& all) { std::sort(all.begin(), all.end()); }", "PK600", ("core.cpp line",)),
    ("a picture in one line", "apps/rocket/more.cpp", "extern const signed char picture[];\n"
     f"const signed char picture[] = {{{'0x1f,' * 60000}nothing}};", "PK600", ("more.cpp", "nothing")),
    ("a function nobody defines", "apps/rocket/main.cpp", "int nobody();\nint used = nobody();", "PK601", ("nobody",)),
    ("a function defined twice", "apps/rocket/more.cpp", "int twice() { return 1; }", "PK601", ("twice", "more.cpp")),
    ("two main()", "apps/rocket/more.cpp", "int main() { return 0; }", "PK601", ("main", "more.cpp")),
    ("no main()", "apps/rocket/main.cpp", "=int not_main() { return 0; }", "PK606", ("main()",)),
    ("a library that isn't there", "apps/CMakeLists.txt", "target_link_libraries(rocket_app PRIVATE no-such-library)",
     "PK601", ("no-such-library",)),
    ("a ')' too few", "apps/CMakeLists.txt", "pk_create_app(NAME two", "PK500", ("apps/CMakeLists.txt line",)),
    ("a command CMake doesn't know", "apps/CMakeLists.txt", "pk_create_ap(NAME two)", "PK500",
     ("apps/CMakeLists.txt line",)),
    ("a merge conflict", "apps/CMakeLists.txt", "<<<<<<< HEAD", "PK500", ("merge conflict in apps/CMakeLists.txt",)),
    ("a folder that isn't there", "apps/CMakeLists.txt", "add_subdirectory(nope)", "PK500", ("nope",)),
    ("an app without sources", "apps/CMakeLists.txt", "pk_create_app(NAME two)", "PK506", ("DEFAULT_DIRS",)),
    ("an option no compiler has", "apps/CMakeLists.txt", "target_compile_options(rocket_app PRIVATE -fnonsense)",
     "PK600", ("-fnonsense",)),
)


def make_mistakes(box: Box, project: Path, flags: Sequence[str] = (), env: Optional[Dict[str, str]] = None,
                  fine: Sequence[str] = (), pause: float = 0) -> None:
    """Every mistake on its own: pk names it, and builds again once it is gone. `fine`: what this linker takes.
    `pause`: seconds until the next change, for a tool that doesn't see one right after a build."""
    write(project / "apps" / "rocket" / "twin.cpp", "int twice() { return 2; }\n")
    first = box.pk("build", *flags, cwd=project, env=env, ok=None)
    if "error[PK501]" in first.out and "Windows SDK" in first.out:
        raise Skip("this clang needs Visual Studio, which is not here")
    if "error[PK501]" in first.out and "'-fuse-ld=" in first.out:
        raise Skip("this compiler doesn't know that linker, and pk says so")
    if first.code:
        raise Fail(first_error(first.out))
    time.sleep(pause)
    wrong = []
    for what, name, text, code, words in (one for one in MISTAKES if one[0] not in fine):
        path = project.joinpath(*name.split("/"))
        good = read(path) if path.exists() else None
        write(path, text[1:] + "\n" if text.startswith("=") else (good or "") + f"\n{text}\n")
        start = time.monotonic()
        done = box.pk("build", *flags, cwd=project, env=env, ok=None)
        if time.monotonic() - start > 120:
            wrong.append(f"{what}: pk needed {time.monotonic() - start:.0f} seconds for it")
        time.sleep(pause)
        # what pk itself says, not the output of the tool above it
        said = done.out[done.out.rfind("error[PK"):].replace("\\", "/")
        said = re.sub(r"\n {8}(?=\S)", " ", said)
        if re.search(f"(?<!my )projects/rocket|{re.escape(box.dir.as_posix())}/my(?! projects/)|CMakeFiles/", said):
            wrong.append(f"{what}: that isn't a file of the project: {' '.join(said.split())[:220]}")
        if f"error[{code}]" not in said or not all(word in said for word in words):
            wrong.append(f"{what} is not {code} with {', '.join(words)}: "
                         f"{' '.join(said.split())[:220] if done.code else 'it built'}")
        if good is None:
            path.unlink()
        else:
            write(path, good)
    box.pk("build", *flags, cwd=project, env=env)
    if wrong:
        raise Fail("; ".join(wrong))


def mistakes_case(changes: Dict[str, str], *programs: str, new: Sequence[str] = (), flags: Sequence[str] = (),
                  fine: Sequence[str] = (), pause: float = 0) -> Callable[[Box], None]:
    def run(box: Box) -> None:
        for name in programs:
            needs(*name.split("|"))
        project = box.new("rocket", "--omit=tests,tools", *new, at="my projects/rocket")
        make_mistakes(box, project, flags, dict(box.env, **changes), fine, pause)
    return run


add("mistakes", "with this machine's compiler", mistakes_case({}), quick=True)
add("mistakes", "with clang", mistakes_case({}, "clang", "clang++", flags=["--toolchain=clang"]))
add("mistakes", "with the lld linker", mistakes_case({"LDFLAGS": "-fuse-ld=lld"}, "ld.lld", "g++"))
add("mistakes", "with the mold linker", mistakes_case({"LDFLAGS": "-fuse-ld=mold"}, "mold", "g++",
                                                      fine=("a function defined twice", "two main()")))
add("mistakes", "with make", mistakes_case({}, "make|gmake", new=["--generator=Unix Makefiles"],
                                           pause=1.1))  # macOS' and Windows' only look at whole seconds
add("mistakes", "with Ninja Multi-Config", mistakes_case({}, "ninja", new=["--generator=Ninja Multi-Config"]))


@case("mistakes", "with MSVC")
def msvc_mistakes(box: Box) -> None:
    make_mistakes(box, visual_studio(box, "--toolchain=msvc", at="my projects/rocket"), ["--toolchain=msvc"],
                  fine=("an option no compiler has",))  # cl only warns


@case("mistakes", "with clang-cl")
def clang_cl_mistakes(box: Box) -> None:
    make_mistakes(box, visual_studio(box, "--toolchain=clang-cl", at="my projects/rocket"), ["--toolchain=clang-cl"],
                  fine=("an option no compiler has",))


@case("mistakes", "GCC and a header of Apple's")
def gcc_and_apple(box: Box) -> None:
    """A GCC made for an older macOS can't compile some of them: pk names the line that includes one."""
    found = [f"gcc-{version}" for version in range(20, 8, -1) if MACOS and shutil.which(f"gcc-{version}")]
    if not found:
        raise Skip("needs a GCC on macOS")
    project = box.new("rocket", "--omit=tests,tools")
    source = project / "src" / "rocket" / "core.cpp"
    write(source, read(source) + "\n#include <mach/mach.h>\n")
    for name in found:
        done = box.pk("build", f"--toolchain={name}", cwd=project, ok=None)
        said = done.out[done.out.rfind("error[PK"):]
        if done.code and not ("error[PK600]" in said and "core.cpp" in said and "--toolchain=clang" in said):
            raise Fail(f"{name}: {' '.join(said.split())[:220]}")


# -- shells ----------------------------------------------------------------------------

class Shell(NamedTuple):
    kind: str  # its name for pk shell-init
    plain: Tuple[str, ...]  # what runs one line without its own settings
    started: Tuple[str, ...]  # what runs one line as a new shell of the user's
    complete: str = ""  # prints what completes 'pk bu'


SHELLS = {
    "bash": Shell("bash", ("--norc", "--noprofile", "-c"), ("-l" if MACOS else "-i", "-c"),  # what Terminal starts
                  'COMP_WORDS=(pk bu); COMP_CWORD=1; _pk_complete; echo "${COMPREPLY[@]}"'),
    "zsh": Shell("zsh", ("-f", "-c"), ("-i", "-c"),
                 "compadd() { print -r -- ${(P)2} }; words=(pk bu); CURRENT=2; _pk"),
    "fish": Shell("fish", ("-c",), ("-c",), "complete -C 'pk bu'"),
    "nu": Shell("nu", ("--no-config-file", "-c"), ("--login", "-c"), 'nu-complete pk "pk bu" | str join " "'),
    "pwsh": Shell("powershell", ("-NoProfile", "-NonInteractive", "-Command"), ("-NonInteractive", "-Command"),
                  "(TabExpansion2 'pk bu' 5).CompletionMatches.CompletionText -join ' '"),
    "powershell": Shell("powershell", ("-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command"), (),
                        "(TabExpansion2 'pk bu' 5).CompletionMatches.CompletionText -join ' '"),
    "sh": Shell("sh", ("-c",), ("-l", "-c")),
    "dash": Shell("sh", ("-c",), ("-l", "-c")),
    "ksh": Shell("sh", ("-c",), ("-l", "-c")),
    "mksh": Shell("sh", ("-c",), ("-l", "-c")),
    "busybox": Shell("sh", ("sh", "-c"), ("sh", "-l", "-c")),
}


def path_without_pk(box: Box) -> str:
    """PATH as on a machine where only the clone has a pk."""
    folders = []
    for number, folder in enumerate(box.env["PATH"].split(os.pathsep)):
        if not shutil.which("pk", path=folder):
            folders.append(folder)
        elif not WINDOWS:
            rest = box.dir / f"path{number}"
            rest.mkdir()
            for name in os.listdir(folder):
                if name != "pk":
                    os.symlink(os.path.join(folder, name), rest / name)
            folders.append(str(rest))
    return os.pathsep.join(folders)


def shell_case(name: str) -> Callable[[Box], None]:
    def run(box: Box) -> None:
        found = shutil.which(needs(name)) or ""
        if WINDOWS and name in ("bash", "sh") and "system32" in found.lower():
            raise Skip("it is WSL's")
        if not WINDOWS and name == "powershell":
            raise Skip("it is pwsh")
        shell = SHELLS[name]
        project = box.copy(at="it's a $folder")
        inside = project / "src" / "rocket"
        env = {key: value for key, value in box.env.items() if key not in ("PYTHONPATH", "XDG_CONFIG_HOME", "ZDOTDIR")}
        env["PATH"] = path_without_pk(box)

        def said(line: str, cwd: Path, flags: Sequence[str], given: Dict[str, str] = env) -> str:
            return box.run([found, *flags, line], cwd=cwd, env=given).out

        script = box.dir / {"powershell": "pk.ps1", "nu": "pk.nu", "fish": "pk.fish"}.get(shell.kind, "pk.sh")
        text = box.pk("shell-init", shell.kind, cwd=project).out
        script.write_bytes(encoded(text, "utf-8-sig") if name == "powershell" else text.encode("utf-8"))
        load = f"source '{script}'; " if shell.kind == "nu" else f". '{script.as_posix()}'; "  # dash wants slashes
        if "rocket" not in said(load + "pk list", inside, shell.plain):
            raise Fail(f"pk in {name}, in a project: {last_line(box.log[-1])}")
        for outside in (box.dir, Path(box.dir.anchor)):
            if "no project" not in said(load + "pk list", outside, shell.plain):
                raise Fail(f"pk in {name}, outside, in {outside}: {last_line(box.log[-1])}")
        if shell.complete and "build" not in said(load + shell.complete, inside, shell.plain):
            raise Fail(f"completing 'pk bu' in {name}: {last_line(box.log[-1])}")

        own = box.dir / "own"
        own.mkdir()
        write(own / "pk", "#!/bin/sh\necho \"the pk on PATH, $*\"\n[ \"$1\" != read ] || cat\n")
        os.chmod(own / "pk", 0o755)
        write(own / "pk.cmd", "@echo the pk on PATH, %*\n", newline="\r\n")
        ahead = dict(env, PATH=os.pathsep.join([str(own), env["PATH"]]))
        if "the pk on PATH, list --prune" not in said(load + "pk list --prune", box.dir, shell.plain, ahead):
            raise Fail(f"pk in {name} did not run the pk on PATH: {last_line(box.log[-1])}")
        if "the pk on PATH, run -- --help" not in said(load + "pk run -- --help", box.dir, shell.plain, ahead):
            raise Fail(f"pk in {name} lost the '--': {last_line(box.log[-1])}")
        words = "'piped words'" if shell.kind in ("powershell", "nu") else "echo piped words"
        if not WINDOWS and "\npiped words" not in said(load + f"{words} | pk read", box.dir, shell.plain, ahead):
            raise Fail(f"pk in {name} got nothing of what was piped into it: {last_line(box.log[-1])}")

        if WINDOWS and (shell.kind == "powershell" or name == "dash"):
            return  # its profile is the user's own, wherever HOME points; dash can't read MSYS2's, which is bash's
        asks = {key: value for key, value in box.env.items() if key not in ("XDG_CONFIG_HOME", "ZDOTDIR")}
        box.pk("shell-init", shell.kind, "--install", cwd=project, env=asks)
        if "already" not in box.pk("shell-init", shell.kind, "--install", cwd=project, env=asks).out:
            raise Fail("installing it twice added it twice")
        # MSYS2's profile goes home without that variable
        if "rocket" not in said("pk list", inside, shell.started, dict(env, CHERE_INVOKING="1")):
            raise Fail(f"a new {name} has no pk: {last_line(box.log[-1])}")
    return run


for _program in SHELLS:
    add("shells", _program, shell_case(_program), quick=_program in ("bash", "zsh", "pwsh"))


# -- terminal --------------------------------------------------------------------------

def on_terminal(box: Box, args: Sequence[str], cwd: Union[Path, str], typed: Sequence[Tuple[str, str]] = (),
                size: Tuple[int, int] = (24, 80), codes: Sequence[int] = (0,)) -> str:
    """Runs pk in a terminal of its own and types each answer when what it has written ends with the question."""
    try:
        import fcntl
        import pty
        import struct
        import termios
    except ImportError:
        raise Skip("needs a POSIX terminal") from None
    import select

    def own_terminal() -> None:
        signal.signal(signal.SIGINT, signal.SIG_DFL)  # 'python dev/stress.py &' ignores it, and so would pk
        os.setsid()
        fcntl.ioctl(0, termios.TIOCSCTTY, 0)  # Ctrl-C reaches the program

    master, slave = pty.openpty()
    fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", *size, 0, 0))
    process = box.stress.start([*box.stress.pk, *args], cwd=str(cwd), env=dict(box.env, TERM="xterm-256color"),
                               stdin=slave, stdout=slave, stderr=slave, preexec_fn=own_terminal)
    os.close(slave)
    data, seen, left, deadline = b"", 0, list(typed), time.monotonic() + box.stress.options.timeout
    while True:
        if left and data[seen:].rstrip().endswith(left[0][0].encode()):
            seen = len(data)
            time.sleep(0.2)  # as fast as a person: pk has asked and waits
            os.write(master, left.pop(0)[1].encode())
        ready, _, _ = select.select([master], [], [], 0.2)
        if ready:
            try:
                chunk = os.read(master, 65536)
            except OSError:  # Linux' end of file
                break
            if not chunk:
                break
            data += chunk
        elif process.poll() is not None:
            break
        if time.monotonic() > deadline:
            end(process)
            break
    code = process.wait()
    os.close(master)
    text = data.decode("utf-8", "replace").replace("\r\n", "\n")
    what = f"pk {' '.join(args)} on a terminal"
    box.log.append(f"$ {what}    (in {cwd}, {size[1]}x{size[0]})\n{text}[exit {code}]")
    if time.monotonic() > deadline:
        raise Fail(f"'{what}' was still running, waiting for {left[0][1] if left else 'nothing'!r}: {last_line(text)}")
    for bad in BAD_OUTPUT:
        if bad in text:
            raise Fail(f"'{what}' printed '{bad}': {last_line(text)}")
    if code not in codes:
        raise Fail(f"'{what}' ended with {code}, not {' or '.join(map(str, codes))}: {last_line(text)}")
    return text


def size_case(rows: int, columns: int) -> Callable[[Box], None]:
    def run(box: Box) -> None:
        project = box.copy()
        for args in (["build"], ["test"], ["status"], ["list"], ["help"], ["tree"]):
            on_terminal(box, args, project, size=(rows, columns))
        source = project / "src" / "rocket" / "core.cpp"
        write(source, read(source) + "\nint broken( { return 1; }\n")
        on_terminal(box, ["build"], project, size=(rows, columns), codes=(1,))
    return run


for _rows, _columns in ((24, 80), (1, 1), (0, 0), (5, 20), (60, 400)):
    add("terminal", f"{_columns}x{_rows}", size_case(_rows, _columns), quick=(_rows, _columns) == (1, 1))


@case("terminal", "pk new asks for everything", quick=True)
def wizard(box: Box) -> None:
    # more Enters than it has questions: what is left when it ends doesn't matter
    answers = [(":", typed) for typed in ("bad name\n", "test\n", "\n", "rocket\n", *["\n"] * 30)]
    said = on_terminal(box, ["new"], box.dir, answers)
    if "is a reserved" not in said or "like bad-name" not in said or \
            not (box.dir / "rocket" / "scripts" / "pk.py").is_file():
        raise Fail(f"the answers made no project: {last_line(said)}")
    for key in ("\x03", "\x04"):
        for typed in ([(":", key)], [(":", "satellite\n"), (":", key)]):
            on_terminal(box, ["new"], box.dir, typed, codes=(130,))
            if (box.dir / "satellite").exists():
                raise Fail("stopping the questions made a project")


@case("terminal", "yes, no, Ctrl-C and Ctrl-D at a question")
def prompts(box: Box) -> None:
    project = box.copy()
    build = project / "build"
    for key, codes in (("n\n", (0, 1)), ("\n", (0, 1)), ("maybe\n", (0, 1)), ("\x04", (0, 1)), ("\x03", (130,))):
        build.mkdir(exist_ok=True)
        on_terminal(box, ["full-clean"], project, [("[y/N]", key)], codes=codes)
        if not build.is_dir():
            raise Fail(f"full-clean deleted build/ after {key!r}")
    on_terminal(box, ["full-clean"], project, [("[y/N]", "y\n")])
    if build.exists():
        raise Fail("full-clean kept build/ after 'y'")
    on_terminal(box, ["biuld"], project, codes=(2,))
    on_terminal(box, ["fix"], project, [("[y/N]", "n\n")], codes=(0, 1))
    on_terminal(box, ["biuld"], project, codes=(2,))
    on_terminal(box, ["fix"], project, [("[y/N]", "y\n")])
    if not (project / "build" / "native-debug").is_dir():
        raise Fail("pk fix did not run the corrected command")


@case("terminal", "stdin, stdout or stderr closed")
def closed_streams(box: Box) -> None:
    """What a daemon, cron or a build system may start pk with."""
    posix()
    project = box.copy()
    for closed in ("<&-", ">&-", "2>&-", "<&- >&- 2>&-"):
        for command in ("build", "status", "list", "full-clean", "new", "fix"):
            done = box.run(["sh", "-c", f'exec "$@" {closed}', "sh", *box.stress.pk, command], cwd=project)
            box.judge(done, f"pk {command} {closed}", bare=True)
            if command in ("build", "status", "list") and done.code:
                raise Fail(f"pk {command} {closed} failed ({done.code}): {last_line(done.out)}")


# -- python ----------------------------------------------------------------------------

def pythons() -> List[str]:
    """Every Python on PATH (python3.6 ... python3.20, python3, python), and Windows' py launcher's."""
    found: Dict[str, str] = {}
    names = [f"python3.{minor}" for minor in range(6, 21)] + ["python3", "python", "python2.7"]
    for name in names:
        path = shutil.which(name)
        if path:
            found.setdefault(os.path.realpath(path), path)
    if WINDOWS and shutil.which("py"):
        listed = subprocess.run(["py", "-0p"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL).stdout
        for line in listed.decode("utf-8", "replace").splitlines():
            path = line.split()[-1] if line.split() else ""
            if os.path.isfile(path):
                found.setdefault(os.path.realpath(path), path)
    for path in os.environ.get("PK_STRESS_PYTHONS", "").split(os.pathsep):
        if path and os.path.isfile(path):
            found.setdefault(os.path.realpath(path), path)
    return list(found.values())


def python_case(path: str) -> Callable[[Box], None]:
    def run(box: Box) -> None:
        asked = box.run([path, "-c", "import sys; print('%d.%d' % sys.version_info[:2])"])
        if asked.code or not re.fullmatch(r"\d+\.\d+", asked.out.strip()):
            raise Skip("it does not run")
        version = tuple(int(part) for part in asked.out.strip().split("."))
        if version < (3, 9):
            # an old system's python3: pk runs in a newer one that is here too, or says what it needs
            empty = box.dir / "empty"
            empty.mkdir()
            script = [path, str(box.copy() / "scripts" / "pk.py")]
            told = box.pk("status", cwd=box.dir, env=dict(box.env, PATH=str(empty)), pk=script, error="PK300")
            if "3.9" not in told.out:
                raise Fail(f"Python {asked.out.strip()} is not told that pk needs 3.9: {last_line(told.out)}")
            if any(shutil.which(f"python3.{minor}") for minor in range(9, 21)):
                box.pk("status", cwd=box.dir, pk=script)
            return
        env = dict(box.env, PYTHONPATH=str(ROOT / "src"), PYTHONDEVMODE="1")
        pk = [path, "-X", "dev", "-W", "error", "-m", "qcdx"]
        for name, flags in (("rocket", []), ("satellite", ["--tree=minimal", "--kit=shared", "--ide=vscode"])):
            box.pk("new", name, *BASE, *flags, env=env, pk=pk)
            project = box.dir / name
            for command in (["build"], ["test"], ["run"], ["stage"], ["status"], ["list"], ["doctor"], ["tree"],
                            ["std", "20", "17"], ["build", "release"], ["dep", "ls"], ["dep", "check"], ["kit"],
                            ["ide", "add", "vscode"], ["sync", "-n"], ["rename", f"{name}2", "--yes"], ["build"],
                            ["format", "--check"], ["full-clean", "--yes"], ["explain", "--list"], ["help", "build"]):
                box.pk(*command, cwd=project, env=env, pk=pk, bare=command[0] == "format",
                       ok=None if command[0] in ("doctor", "sync", "format") else True)
        script = [path, "-X", "dev", "-W", "error", str(box.dir / "rocket" / "scripts" / "pk.py")]
        box.pk("build", cwd=box.dir / "rocket", env=dict(box.env), pk=script)
    return run


for _python in pythons():
    add("python", _python, python_case(_python))


# -- parallel --------------------------------------------------------------------------

@case("parallel", "twelve projects at once", alone=True)
def many_new(box: Box) -> None:
    with concurrent.futures.ThreadPoolExecutor(12) as pool:
        list(pool.map(lambda n: box.pk("new", f"proj{n}", *BASE), range(12)))
    listed = box.pk("list").out
    missing = [n for n in range(12) if not re.search(rf"\bproj{n}\b", listed)]
    if missing:
        raise Fail(f"pk list forgot {len(missing)} of 12 projects")


@case("parallel", "four builds of one tree", alone=True)
def same_tree(box: Box) -> None:
    project = box.copy()
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        list(pool.map(lambda _n: box.pk("build", cwd=project), range(4)))
    box.cycle(project)


@case("parallel", "every build type at once", alone=True)
def all_types(box: Box) -> None:
    project = box.copy()
    types = ("debug", "release", "relwithdebinfo", "minsizerel")
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        list(pool.map(lambda t: box.pk("test", t, cwd=project), types))
    for build_type in types:
        box.pk("run", build_type, cwd=project)


@case("parallel", "one shared kit installed by many", alone=True)
def shared_at_once(box: Box) -> None:
    with concurrent.futures.ThreadPoolExecutor(6) as pool:
        list(pool.map(lambda n: box.pk("new", f"proj{n}", *BASE, "--kit=shared"), range(6)))
    box.pk("kit", "check")
    box.cycle(box.dir / "proj0", "proj0")


# -- cwd -------------------------------------------------------------------------------

@case("cwd", "a folder that was deleted", quick=True)
def deleted_cwd(box: Box) -> None:
    posix()
    gone = box.dir / "gone"
    for command in ("--version", "help", "list", "build", "new rocket --deps=none --vcs=none", "tree", "config",
                    "kit list", "adopt", "eject", "explain PK200", "cmake-dir"):
        gone.mkdir()
        done = box.run(["sh", "-c", 'cd "$1" && rmdir "$1" && shift && exec "$@"', "sh", str(gone), *box.stress.pk,
                        *command.split()])
        box.judge(done, f"pk {command}")
        if gone.exists():
            shutil.rmtree(str(gone))


@case("cwd", "the project's own subfolders")
def subfolders(box: Box) -> None:
    project = box.copy()
    for folder in ("src/rocket", "cmake/projectkit/docs", ".pk", "profiles"):
        inside = project.joinpath(*folder.split("/"))
        for command in (["build"], ["run"], ["status"], ["list"], ["tree"]):
            box.pk(*command, cwd=inside)


@case("cwd", "a drive's or the system's root")
def root_folder(box: Box) -> None:
    for command in (["list"], ["build"], ["tree"], ["--version"], ["config"], ["adopt"], ["eject"], ["kit"]):
        box.pk(*command, cwd=os.path.abspath(os.sep), ok=None)


@case("cwd", "another drive")
def other_drive(box: Box) -> None:
    if not WINDOWS:
        raise Skip("only Windows has drives")
    here = os.path.splitdrive(str(box.dir))[0].upper()
    others = [f"{letter}:\\" for letter in "CDEFGHIJKLMNOPQRSTUVWXYZ"
              if f"{letter}:" != here and os.path.isdir(f"{letter}:\\")]
    if not others:
        raise Skip("this machine has one drive")
    project = box.dir / "rocket"
    box.pk("new", "rocket", str(project), *BASE, cwd=others[0])
    box.pk("list", cwd=others[0])
    box.cycle(project)


# -- matrix ----------------------------------------------------------------------------

CHOICES: Dict[str, Tuple[str, ...]] = {
    "--kind": ("", "app", "library", "header-only"),
    "--lang": ("", "c"),
    "--layout": ("", "flat", "libs", "tiny"),
    "--ext": ("", "hxx/cxx"),
    "--namespace": ("", "acme::rocket"),
    "--ci": ("", "gitlab,azure", "none"),
    "--tree": ("classic", "minimal"),
    "--kit": ("vendored", "shared"),
    "--generator": ("Ninja", "Ninja Multi-Config", "Unix Makefiles"),
    "--cxx-std": ("17", "20", "23"),
    "--c-std": ("99", "11", "17"),
    "--ide": ("", "vscode", "vscode,vs"),
    "--omit": ("", "tools", "tests", "apps", "tools,clangd,pre-commit,verify-ci,release-ci"),
    "--vcs": ("none", "git"),
}


def pairs(choices: Dict[str, Tuple[str, ...]], seed: int) -> List[Dict[str, str]]:
    """Few combinations that still have every two choices together once."""
    chance = random.Random(seed)
    keys = list(choices)
    left = {(a, x, b, y) for i, a in enumerate(keys) for b in keys[i + 1:] for x in choices[a] for y in choices[b]}
    rows: List[Dict[str, str]] = []
    while left:
        best: Tuple[int, Dict[str, str]] = (-1, {})
        for _try in range(60):
            row = {key: chance.choice(values) for key, values in choices.items()}
            covered = sum((a, row[a], b, row[b]) in left for i, a in enumerate(keys) for b in keys[i + 1:])
            if covered > best[0]:
                best = (covered, row)
        rows.append(best[1])
        left -= {(a, best[1][a], b, best[1][b]) for i, a in enumerate(keys) for b in keys[i + 1:]}
    return rows


def possible(row: Dict[str, str]) -> Dict[str, str]:
    """The choices without those the others make senseless, which pk new refuses."""
    row = dict(row)
    if row["--lang"] == "c":
        row["--ext"] = row["--namespace"] = ""
    has_none = {"app": ("tests", "tools"), "library": ("apps",), "header-only": ("apps", "tools")}
    left_out = has_none.get(row["--kind"], ())
    row["--omit"] = ",".join(part for part in row["--omit"].split(",") if part not in left_out
                             and not (part == "apps" and row["--kind"] == "app")
                             and not (part in ("verify-ci", "release-ci") and row["--ci"]))
    return row


def matrix_case(row: Dict[str, str]) -> Callable[[Box], None]:
    def run(box: Box) -> None:
        if row["--vcs"] == "git":
            needs("git")
        if row["--generator"] == "Unix Makefiles":
            needs("make", "gmake")
        project = box.new("rocket", *[f"{key}={value}" for key, value in row.items() if value])
        omitted = row["--omit"].split(",")
        box.pk("build", cwd=project)
        if "tests" not in omitted and row["--kind"] != "app":
            box.pk("test", cwd=project)
        if "apps" not in omitted and row["--kind"] in ("", "app"):
            box.pk("run", cwd=project)
        if row["--kind"] != "app":
            box.pk("stage", cwd=project)
        for command in (["status"], ["list"], ["tree"], ["tree", "check"], ["std"], ["generator"], ["kit"], ["ide"],
                        ["dep", "ls"], ["dep", "check"], ["ci"], ["bump", "minor", "-n"]):
            box.pk(*command, cwd=project)
        box.pk("rename", "satellite", "--yes", cwd=project)
        box.pk("build", cwd=project)
    return run


for _index, _row in enumerate(map(possible, pairs(CHOICES, 7))):
    _label = " ".join(f"{key[2:]}={value}" for key, value in _row.items() if value)
    add("matrix", f"{_index + 1:02d} {_label}", matrix_case(_row), quick=_index == 0)


# -- flags -----------------------------------------------------------------------------

FLAGS: Dict[str, Tuple[str, ...]] = {
    "type": ("debug", "release", "relwithdebinfo", "minsizerel"),
    "lib": ("--lib=static", "--lib=shared", "--lib=both"),
    "lto": ("", "--lto"),
    "tests": ("", "--tests"),
    "werror": ("", "--werror"),
    "sanitize": ("", "--sanitize=address,undefined"),
    "coverage": ("", "--coverage"),
    "toolchain": ("", "--toolchain=gcc", "--toolchain=clang"),
}


def flags_case(row: Dict[str, str]) -> Callable[[Box], None]:
    def run(box: Box) -> None:
        name = row["toolchain"].partition("=")[2]
        if name:
            needs(name)
            needs({"gcc": "g++", "clang": "clang++"}[name])
        if WINDOWS and row["sanitize"]:
            raise Skip("MinGW has no sanitizers")
        flags = [value for value in row.values() if value]
        project = box.copy()
        tested = box.pk("test", *flags, cwd=project, ok=None)
        if "error[PK300]" in tested.out and "runtime library" in tested.out:
            raise Skip("the compiler has no runtime library for coverage or sanitizers")
        if "error[PK300]" in tested.out and "--lto" in tested.out:
            raise Skip("the compiler has no plugin for the linker")
        if "error[PK501]" in tested.out and "Windows SDK" in tested.out:
            raise Skip("this clang needs Visual Studio, which is not here")
        if tested.code:
            raise Fail(f"pk test {' '.join(flags)}: {first_error(tested.out)}")
        box.pk("run", *flags, cwd=project)
        box.pk("install", *flags, cwd=project)
    return run


for _index, _row in enumerate(pairs(FLAGS, 3)):
    _label = " ".join(value for value in _row.values() if value)
    add("flags", f"{_index + 1:02d} {_label}", flags_case(_row), quick=_index == 0)


# -- commands --------------------------------------------------------------------------

COMMANDS = (
    "", "help", "--help", "-h", "--version", "-V", "version", "list", "list --prune", "tree", "tree list",
    "tree show", "tree check", "tree draw", "tree minimal", "tree nothing", "config", "config list", "config path",
    "config get new.tree", "config get nope", "config set new.tree", "config set nope 1", "config unset new.tree",
    "config --help", "kit", "kit list", "kit --help", "kit path nope", "kit check", "kit status", "kit diff",
    "kit nothing", "kit prune --yes", "adopt --help", "eject --help", "explain", "explain --list", "explain PK401",
    "explain nope", "cmake-dir", "new --help", "new", "new Bad-Name", "new test", "new con", "new x",
    "new ok_name --cxx-std=98", "new ok_name --nope", "new a b c", "build", "build nothing", "build --nope",
    "build -t", "build -j x", "build --cross=nope", "build --toolchain=nope", "build -G nope", "build -O x",
    "build --variant=a/b", "build -n", "build -h", "configure", "test -R nothing", "run", "run nothing", "run a b",
    "deps", "dep", "dep ls", "dep help", "dep check", "dep add", "dep rm nope", "dep why nope", "dep switch nope",
    "dep tree", "install -n", "stage -n", "status", "std", "std 20 17", "std 98", "std 1 2 3", "generator",
    "generator nope", "generator ninja", "ide", "ide add nope", "ide add vscode", "ide remove vscode", "ide update",
    "format --check", "fix", "fix -n", "fix --yes", "clean", "clean --all --yes", "full-clean -n", "full-clean --yes",
    "rename", "rename x", "rename satellite --dry-run", "sync -n", "sync --from=/nowhere", "shell-init",
    "shell-init bash", "shell-init nope", "verify list", "verify help", "package help", "release list",
    "release help", "memcheck -n", "analyze -n", "sanitize -n", "rebuild -n", "s", "b -n", "why PK200", "doctor",
    "add", "add help", "add nothing x", "add lib", "add lib engine -n", "add lib Bad/Name -n", "add lib rocket -n",
    "add app viewer -n", "add app viewer --link=nope -n", "add class HttpServer -n", "add class 9x -n",
    "add class nope/X -n", "add file util/text -n", "add test rocket -n", "add test nope", "add fuzz text -n",
    "add fuzz nope/text -n", "add lib engine --lang=d", "bump", "bump -n", "bump minor -n", "bump mayor", "bump x.y",
    "bump 9999999.0.0 -n", "ci", "ci help", "ci nothing", "ci add", "ci add nope", "ci run nope", "ci release nope",
    "ci remove azure", "sbom -n", "sbom --output=", "sbom nothing",
    "coverage -n", "coverage --min=x", "coverage --min=101", "debug -n", "debug nothing -n",
    "debug --with=nope -n", "fuzz -n", "fuzz nothing -n", "fuzz --time=0", "fuzz --time=soon", "run --with=nope -n",
    "bench -n", "bench nothing -n", "bench --limit=5", "bench --limit=x --compare=x", "bench --compare=deps.json",
    "bench --compare=nope.json", "bench --save=", "add bench text -n", "add bench nope/text -n",
    "abi nope", "abi a b", "abi HEAD -n", "abi --report=", "abi -x nope",
    "watch help", "watch nope", "dep search", "tree layout", "tree layout nope", "tree layout flat -n",
    "tree layout tiny --yes", "tree move", "tree move tests", "tree move nope x", "tree move tests test --yes",
    "rename my-lib -n", "rename Notepad++ --yes", "rename rocket --namespace=9x", "rename --namespace=acme::x --yes",
    "tree apply classic --yes", "new Notepad++", "new shared", "new rocket2 --kind=nope", "new rocket2 --kind=app",
    "new rocket2 --layout=nope", "new rocket3 --place=nope=x", "new rocket3 --place=tests=../x", "new r4 --ext=x",
    "new r4 --ci=nope", "new r4 --namespace=class", "build",
    "workspace", "workspace --help", "workspace list", "workspace add", "workspace add nope", "workspace build -n",
    "workspace nothing", "workspace sync -n", "__words :workspace :",
    "__words", "__words :build :--", "__words :run :",
)
BARE = ("format", "config get", "fix", "explain", "ide remove", "kit", "sync", "verify", "package", "release", "doctor")


def folder_kinds(box: Box) -> Dict[str, Path]:
    """The kinds of folder a command can be run in."""
    kinds: Dict[str, Path] = {}
    empty = box.dir / "empty"
    empty.mkdir()
    kinds["an empty folder"] = empty
    plain = box.dir / "plain"
    plain.mkdir()
    write(plain / "CMakeLists.txt", "cmake_minimum_required(VERSION 3.20)\nproject(plain CXX)\n"
                                    "add_executable(plain main.cpp)\n")
    write(plain / "main.cpp", "int main() { return 0; }\n")
    kinds["a plain CMake project"] = plain
    kinds["a project"] = box.copy()
    kinds["a project with everything left out"] = box.copy("--omit=tools,tests,apps,clangd,clang-format,clang-tidy",
                                                           at="bare")
    kinds["a project on a shared kit"] = box.new("onshared", "--kit=shared")
    return kinds


def commands_case(kind: str) -> Callable[[Box], None]:
    def run(box: Box) -> None:
        folder = folder_kinds(box)[kind]
        for line in COMMANDS:
            box.pk(*line.split(), cwd=folder, ok=None, bare=line.startswith(BARE) or not line)
    return run


for _kind in ("an empty folder", "a plain CMake project", "a project", "a project with everything left out",
              "a project on a shared kit"):
    add("commands", _kind, commands_case(_kind), quick=_kind == "an empty folder")


@case("commands", "output to a closed pipe")
def closed_pipe(box: Box) -> None:
    project = box.copy()
    for command in (["help"], ["explain", "--list"], ["status"], ["build"], ["list"], ["tree"]):
        process = box.stress.start([*box.stress.pk, *command], cwd=str(project), env=box.env,
                                   stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        assert process.stdout is not None and process.stderr is not None
        process.stdout.read(1)
        process.stdout.close()
        error = process.stderr.read().decode("utf-8", "replace")
        process.stderr.close()
        process.wait()
        box.log.append(f"$ pk {' '.join(command)} | head -c1\n{error}[exit {process.returncode}]")
        if "Traceback" in error or "Exception ignored" in error:
            raise Fail(f"pk {' '.join(command)} | head: {last_line(error)}")


@case("commands", "adopted and ejected projects build")
def adopted(box: Box) -> None:
    plain = folder_kinds(box)["a plain CMake project"]
    box.pk("adopt", str(plain), "--deps=none", "--yes", ok=None)
    if (plain / "scripts").is_dir():
        box.pk("build", cwd=plain)
        box.pk("run", cwd=plain)
    project = box.copy(at="out")
    box.pk("eject", "--yes", "--force", cwd=project)
    if (project / "scripts" / "pk.py").exists():
        raise Fail("pk eject left pk behind")
    needs("cmake")
    for argv in (["cmake", "--preset", "native-debug"], ["cmake", "--build", "build/native-debug"]):
        done = box.run(argv, cwd=project)
        if done.code:
            raise Fail(f"the ejected project: {first_error(done.out)}")


# -- conan -----------------------------------------------------------------------------

def conan_case(folder: str, *flags: str) -> Callable[[Box], None]:
    def run(box: Box) -> None:
        if not box.stress.options.conan:
            raise Skip("only with --conan (it downloads packages)")
        needs("conan")
        parent = box.dir / folder
        parent.mkdir()
        project = box.new("rocket", "--deps=conan", *flags, cwd=parent)
        box.pk("doctor", "--fix", cwd=project, ok=None)
        box.cycle(project)
        box.pk("stage", cwd=project)
        moved_to = parent / "moved"
        shutil.move(str(project), str(moved_to))
        box.cycle(moved_to)
    return run


add("conan", "the default project", conan_case("plain"))
add("conan", "a path with spaces and accents", conan_case("mein sch\u00f6ner Ordner"))
add("conan", "the minimal tree and GoogleTest", conan_case("minimal", "--tree=minimal", "--tests=gtest"))


# -- fuzz ------------------------------------------------------------------------------

def fuzz_words(project: Path) -> List[str]:
    kit = str(project / "cmake" / "projectkit" / "scripts")
    code = ("import sys; sys.path.insert(0, sys.argv[1]); from pklib import pk; "
            "print('\\n'.join([w for row in pk.COMMANDS for w in (row[1], *row[2].split(), *row[3].split())] "
            "+ [p.split('=')[0] for f in pk.FLAG_SPELLING.values() for p in f.replace(',', ' ').split() "
            "if p[0] == '-']))")
    listed = subprocess.run([sys.executable, "-c", code, kit], stdout=subprocess.PIPE).stdout.decode("utf-8")
    return [word for word in listed.split() if word]


ODD = (
    "", " ", "-", "--", "---", "=", "-=", "--=", "a", "A", "0", "-1", "99999999999999999999", "../..", "/", "\\", ".",
    "..", "~", "*", "?", "[", "]", "[a", "{}", "$HOME", "%PATH%", "`x`", "$(x)", ";", "|", "&", "\"", "'", "\t", "\n",
    "\u00e9", "\u65e5\u672c", "\U0001f600", "\u202e", "\x1b[31m", "x" * 5000, "null", "None", "True", "NaN", "--=x",
    "--type=", "-t", "-D", "-DX", "-DX=", "-D=", "-O=", "-OX=ON", "-j", "-j0", "-j-1", "debug", "Release", "RELEASE",
    "native", "cross-", "%s%n", "{0}", "\\", "C:\\", "\\\\server\\share", "CON", "nul", "--help", "-h", "--version",
    "PK401", "pk401", "PK9999", "vscode", "conan", "vcpkg", "gcc", "Ninja", "multi", "23", "c++20", "minimal",
    "classic", "rocket", "core", "@", "@file",
)
HARMLESS = ("-n", "--dry-run", "--help")


def fuzz_case(part: int, count: int) -> Callable[[Box], None]:
    def run(box: Box) -> None:
        chance = random.Random(f"{box.stress.options.seed}/fuzz/{part}")
        project = box.copy()
        words = fuzz_words(project)
        commands = [word for word in words if not word.startswith("-") and word not in ("watch", "w")]  # it never ends
        commands += ["new", "config", "kit", "explain", "tree", "dep"]
        flags = [word for word in words if word.startswith("-")]
        for _round in range(count):
            line = [chance.choice(commands)] if chance.random() < 0.9 else [chance.choice(ODD)]
            for _word in range(chance.randrange(0, 5)):
                kind = chance.random()
                word = chance.choice(flags if kind < 0.45 else ODD if kind < 0.9 else commands)
                if word.startswith("--") and chance.random() < 0.5:
                    word += "=" + chance.choice(ODD)
                line.append(word)
            line = [word.replace("\0", "") for word in line]
            # building is another group's work: here every line that would build only says so
            if line[0] not in ("new", "config", "kit", "explain", "tree", "dep", "help", "status", "list", "std", "ide",
                               "generator", "rename", "shell-init", "verify", "package", "release", "fix", "ci"):
                line.insert(1, "-n")
            elif line[0] in ("rename", "sync", "verify", "package", "release", "new", "ci"):
                line.insert(1, chance.choice(HARMLESS))
            if WINDOWS and any(char in word for word in line for char in "\n\"\x1b"):
                continue
            where = project if chance.random() < 0.8 else box.dir
            box.pk(*line, cwd=where, ok=None, bare=True, timeout=120)
            if where is project and not (project / "scripts" / "pk.py").is_file():
                raise Fail(f"'pk {' '.join(line)}' broke the project")
    return run


# -- the run ---------------------------------------------------------------------------

def run_case(stress: Stress, item: Case) -> Dict[str, object]:
    started = time.monotonic()
    label = f"{item.group}/{item.name}"
    box: Optional[Box] = None
    status, why = "ok", ""
    try:
        if stress.options.minutes and started - stress.started > 60 * stress.options.minutes:
            raise Skip(f"out of time ({stress.options.minutes} minutes)")
        box = Box(stress, label)
        item.run(box)
    except Skip as skip:
        status, why = "skip", str(skip)
    except Fail as fail:
        status, why = "FAIL", str(fail)
    except Exception as error:  # a bug in the case itself
        import traceback

        status, why = "FAIL", f"the case itself: {type(error).__name__}: {error}"
        if box:
            box.log.append(traceback.format_exc())
    kept = ""
    if box:
        if status == "FAIL" or stress.options.keep:
            write(box.dir / "stress.log", "\n\n".join(box.log) + "\n")
            kept = str(box.dir)
        else:
            shutil.rmtree(str(box.dir), onerror=lambda function, path, _info: unlock(function, path))
    return {"group": item.group, "name": item.name, "status": status, "why": why, "folder": kept,
            "seconds": round(time.monotonic() - started, 1)}


def unlock(function: Callable[[str], object], path: str) -> None:
    try:
        os.chmod(path, 0o700)
        function(path)
    except OSError:
        pass


def chosen(options: argparse.Namespace) -> List[Case]:
    if options.fuzz:
        parts = max(1, options.fuzz // 50)
        for part in range(parts):
            add("fuzz", f"{part + 1} of {parts} (seed {options.seed})", fuzz_case(part, options.fuzz // parts),
                quick=part == 0)
    unknown = [group for group in options.groups if group not in GROUPS]
    if unknown:
        raise SystemExit(f"no group '{unknown[0]}': {', '.join(GROUPS)}")
    wanted = [words.lower().split() for words in options.k] or [[]]
    return [item for item in CASES
            if (not options.groups or item.group in options.groups)
            and (not options.quick or item.quick)
            and any(all(word in f"{item.group}/{item.name}".lower() for word in words) for words in wanted)]


def summary(results: List[Dict[str, object]], options: argparse.Namespace, seconds: float) -> str:
    count = {status: sum(1 for row in results if row["status"] == status) for status in ("ok", "FAIL", "skip")}
    lines = [f"## pk stress: {count['ok']} passed, {count['FAIL']} failed, {count['skip']} skipped", "",
             f"{platform.platform()}, Python {platform.python_version()}, seed {options.seed}, {seconds:.0f} s", ""]
    failed = [row for row in results if row["status"] == "FAIL"]
    if failed:
        lines += ["| failed | why |", "| :-- | :-- |"]
        lines += [f"| {row['group']}/{row['name']} | {str(row['why']).replace('|', '/')} |" for row in failed]
        lines.append("")
    lines += ["| group | passed | failed | skipped |", "| :-- | --: | --: | --: |"]
    for group in GROUPS:
        rows = [row for row in results if row["group"] == group]
        if rows:
            lines.append(f"| {group} | " + " | ".join(str(sum(1 for row in rows if row["status"] == status))
                                                      for status in ("ok", "FAIL", "skip")) + " |")
    return "\n".join(lines) + "\n"


def main(argv: Optional[List[str]] = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(prog="stress.py", description="Stress-tests pk on this machine.")
    parser.add_argument("groups", nargs="*", metavar="GROUP", help="only these groups (default: all)")
    parser.add_argument("-k", metavar="WORDS", action="append", default=[],
                        help="only cases with all of these words in their name (more than one -k: with any)")
    parser.add_argument("--quick", action="store_true", help="a few cases of each group")
    parser.add_argument("--list", action="store_true", help="print the cases and stop")
    parser.add_argument("--conan", action="store_true", help="also install packages with Conan (downloads)")
    parser.add_argument("--fuzz", type=int, default=200, metavar="N", help="random command lines (default 200, 0 none)")
    parser.add_argument("--seed", type=int, default=1, help="repeats a run's random choices (default 1)")
    parser.add_argument("-j", "--jobs", type=int, default=0, help="cases at once (default: half the processors)")
    parser.add_argument("--pk", default="", help="the pk to test, e.g. pk_dev (default: this checkout)")
    parser.add_argument("--dir", default="", help="where to work (default: a new temporary folder)")
    parser.add_argument("--minutes", type=int, default=0, metavar="N", help="start no more cases after N minutes")
    parser.add_argument("--timeout", type=int, default=300, metavar="N",
                        help="a command that runs for N seconds hangs (default 300)")
    parser.add_argument("--keep", action="store_true", help="keep every case's folder, not only failed ones")
    parser.add_argument("--report", metavar="FILE", help="write the results here too: .md, or .json with every case")
    options = parser.parse_args(argv)

    cases = chosen(options)
    if options.list:
        for group, about in GROUPS.items():
            names = [item.name for item in cases if item.group == group]
            if names:
                print(f"{group}  ({len(names)})  {about}")
                for name in names:
                    print(f"    {name}")
        return 0
    if not cases:
        print("no such case (--list shows them)")
        return 2

    stress = Stress(options)
    jobs = options.jobs or max(1, (os.cpu_count() or 2) // 2)
    print(f"{len(cases)} cases, {jobs} at once, in {stress.base}")
    started = time.monotonic()
    results: List[Dict[str, object]] = []

    def report(row: Dict[str, object]) -> None:
        results.append(row)
        line = f"[{len(results):>4}/{len(cases)}] {row['status']:<4}  {row['group']}/{row['name']}  {row['seconds']}s"
        print(line + (f"\n              {row['why']}" if row["why"] else ""), flush=True)

    pool = concurrent.futures.ThreadPoolExecutor(jobs)
    waiting: Set[concurrent.futures.Future] = set()
    try:
        for batch in ([item for item in cases if not item.alone], *[[item] for item in cases if item.alone]):
            waiting = {pool.submit(run_case, stress, item) for item in batch}
            while waiting:  # half a second at a time: Windows only hands on a Ctrl-C in between
                done, waiting = concurrent.futures.wait(waiting, 0.5, concurrent.futures.FIRST_COMPLETED)
                for future in done:
                    report(future.result())
    except KeyboardInterrupt:
        pool.shutdown(wait=False, cancel_futures=True)
        stress.stop()
        concurrent.futures.wait([future for future in waiting if future.running()], 10)
        print(f"\nstopped after {len(results)} of {len(cases)} cases")

    seconds = time.monotonic() - started
    text = summary(results, options, seconds)
    if options.report:
        write(options.report, json.dumps(results, indent=1, ensure_ascii=False) + "\n"
              if options.report.endswith(".json") else text)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as file:
            file.write(text)

    failed = [row for row in results if row["status"] == "FAIL"]
    passed = sum(1 for row in results if row["status"] == "ok")
    print(f"\n{passed} passed, {len(failed)} failed, {len(results) - passed - len(failed)} skipped in {seconds:.0f}s")
    for row in failed:
        log = os.path.join(str(row["folder"]), "stress.log")
        print(f"  FAIL  {row['group']}/{row['name']}\n        {row['why']}\n        {log}")
    for text in NEW_HERE:
        print("\n" + "\n".join(f"new here| {line}" for line in text.splitlines()[-300:]))
    if not failed and not options.keep:
        shutil.rmtree(str(stress.base), ignore_errors=True)
    if stress.stopped:
        sys.stdout.flush()
        os._exit(130)  # whatever still runs
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
