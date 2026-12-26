"""pk: one CLI for every day-to-day projectkit workflow.

Conan and CMake are still what does the work, and nothing is hidden: each
step prints one line and keeps the tool's whole output in build/pk-logs/,
--verbose prints every command and every line live, and -n prints the
commands without running them (steps.py). When something fails, pk says why,
how to fix it and where to read more (problems.py); 'pk fix' applies the fix.

pk only decides *which* commands are needed:

  deps       re-run only when conanfile.py or a profile changed, or when the
             tests now need Catch2 and the last install skipped it
  configure  re-run only when the tree is new, the deps changed, or a flag
             asks for a value the tree does not yet have defined
  options    are remembered per build tree, like the CMake cache they live
             in, until changed again or reset with the --reset flag
"""

from __future__ import annotations

import contextlib
import datetime
import errno
import glob
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import zlib
from functools import lru_cache
from typing import Callable, Dict, List, Optional, Sequence, Set, Tuple

from . import (crash, crosses, emulators, generators, kits, managers, msvc, plainsync, presets, problems, readers,
               sbom, shells, standards, systems, targets, toolchains, tools, workspace)
from . import names as project_names
from . import tree as pktree
from .common import (BUILD_TYPES, GIT, KIT_DIR, SCRIPTS_DIR, C, Lock, below, capture, child_env, conan_default_profile,
                     confirm, current_folder, disk_time, entry, err, exit_code, finish_unread, flush, graph_tests,
                     has_file, have, host_arch, host_platform, lines, load_conf, mend_encoding, mend_times, native_path,
                     out, output, prefetch_versions, remove, repo_root, run, script_env, setup_output, shown,
                     spare_home, walk_files)
from .problems import Problem, fix_hint, fix_run
from .steps import Result, Runner
from .verify_base import Verify

COMMANDS = (
    ("build and run", "configure", "c", "cfg conf", "install deps and (re)configure the build tree, no build"),
    ("build and run", "build", "b", "", "install deps, configure and build what is needed"),
    ("build and run", "rebuild", "", "", "delete the build tree, then build from scratch"),
    ("build and run", "run", "r", "", "build one app and run it, forwarding args after --"),
    ("build and run", "test", "t", "", "build with tests turned on, then run them with ctest"),
    ("build and run", "watch", "w", "", "build, test or run again every time a file changes"),
    ("build and run", "debug", "", "gdb lldb", "build one app and run it in a debugger"),
    ("dependencies", "deps", "", "", "install Conan deps for a build type (profiles/native)"),
    ("dependencies", "dep", "", "", "manage deps.json/conan.lock (add, rm, update, lock, ...)"),
    ("install and ship", "install", "i", "", "build, then install into stage/ (or --prefix), no checks"),
    ("install and ship", "stage", "", "", "fresh install into stage/, checked, with a report"),
    ("install and ship", "verify", "", "check", "full verification matrix (scripts/verify.py)"),
    ("install and ship", "package", "", "", "Conan packaging: create, upload, ... (scripts/package.py)"),
    ("install and ship", "release", "", "", "release archives how the CI makes them (scripts/release.py)"),
    ("install and ship", "abi", "", "", "do programs built with an older version run with this one's libraries"),
    ("install and ship", "sbom", "", "licenses", "the libraries of others in it: their licenses, and an SBOM"),
    ("code quality", "analyze", "", "", "build with clang-tidy and cppcheck (own tree)"),
    ("code quality", "sanitize", "", "", "build and test with sanitizers (own tree)"),
    ("code quality", "memcheck", "", "", "run the tests under Valgrind (own tree)"),
    ("code quality", "coverage", "cov", "", "run the tests and show which lines they ran (own tree)"),
    ("code quality", "fuzz", "", "", "look for inputs that break the fuzz tests (own tree)"),
    ("code quality", "bench", "", "benchmark", "run the benchmarks, and compare with a saved run (own tree)"),
    ("code quality", "format", "fmt", "", "clang-format every C and C++ file (or --check)"),
    ("cleanup", "clean", "", "", "delete one build tree (--deps: its Conan output too)"),
    ("cleanup", "full-clean", "", "purge distclean", "delete everything generated, stage/ included"),
    ("inspect", "status", "st", "", "show build trees, their options and dependency state"),
    ("inspect", "list", "ls", "", "list build types, apps, cross targets and presets"),
    ("inspect", "doctor", "", "", "check tools, versions and standards (--fix to repair)"),
    ("when something fails", "fix", "", "", "apply the last error's fix, then run the failed command again"),
    ("when something fails", "explain", "", "why", "explain an error code (the last error without one)"),
    ("project and shell", "add", "", "", "one more library, app, test or class, where the tree has them"),
    ("project and shell", "sync", "", "upgrade", "update the kit (projectkit, scripts) from the QCDX template"),
    ("project and shell", "tree", "", "layout", "show, check, draw or change where each part of the project lives"),
    ("project and shell", "rename", "", "bootstrap", "rename a project made from the template"),
    ("project and shell", "std", "", "standard", "show or set the project's C and C++ standards"),
    ("project and shell", "generator", "gen", "", "show or set the project's default CMake generator"),
    ("project and shell", "cross", "", "", "the systems it can be built for from here; add or remove one"),
    ("project and shell", "presets", "", "", "the presets in CMakePresets.json, and what they are called"),
    ("project and shell", "bump", "", "", "show or raise the project's version"),
    ("project and shell", "ide", "", "editor", "write the files VS Code or Visual Studio need (CLion, Xcode: how)"),
    ("project and shell", "ci", "", "", "the files GitHub, GitLab and Azure run, and what their jobs do"),
    ("project and shell", "help", "", "", "show help ('help <command>' for one command)"),
    ("project and shell", "shell-init", "", "", "a 'pk' function + completion for your shell"),
)
NAMES = [row[1] for row in COMMANDS]
INSTALLED = ("new", "workspace", "kit", "config", "adopt", "eject", "cmake-dir")  # src/qcdx/cli.py answers these
# Other tools' words for what pk calls something else
MEANT = {
    **dict.fromkeys(("remove", "rm", "delete", "del"), ("clean    (a build tree)", "dep rm NAME    (a package)")),
    **dict.fromkeys(("compile", "make"), ("build",)), **dict.fromkeys(("start", "exec", "launch"), ("run",)),
    **dict.fromkeys(("init", "create"), ("new NAME    (makes a project)",)),
    "lint": ("analyze",), "tidy": ("analyze",),
    "update": ("dep update    (the packages)", "sync    (the kit)"),
    "uninstall": ("clean    (a build tree; what 'install' wrote is listed in its install_manifest.txt)",),
}
# What is after '--' goes to the tool these run
FORWARDS = ("configure", "build", "rebuild", "run", "test", "deps", "install", "analyze", "sanitize", "memcheck",
            "coverage", "fuzz", "bench", "debug", "watch")
# What these change, they finish, also when nobody reads their output any more
CHANGES = ("add", "dep", "clean", "full-clean", "fix", "sync", "tree", "rename", "std", "generator", "ide", "ci",
           "bump", "cross", "presets")

CONFIG_FLAGS = ["tests", "apps", "lib", "werror", "lto", "sanitize", "coverage", "analyze", "generator", "option",
                "define", "reset"]
TREE_FLAGS = ["type", "cross", "variant", "toolchain", "update", "workspace", "dry", "verbose"]
COMMAND_FLAGS = {
    "deps": ["type", "cross", "update", "workspace", "dry", "verbose"],
    "configure": TREE_FLAGS + CONFIG_FLAGS,
    "build": TREE_FLAGS + CONFIG_FLAGS + ["jobs", "target"],
    "rebuild": TREE_FLAGS + CONFIG_FLAGS + ["jobs", "target"],
    "analyze": TREE_FLAGS + CONFIG_FLAGS + ["jobs", "target"],
    "run": TREE_FLAGS + CONFIG_FLAGS + ["jobs", "with"],
    "debug": TREE_FLAGS + CONFIG_FLAGS + ["jobs", "with"],
    "test": TREE_FLAGS + CONFIG_FLAGS + ["jobs", "filter", "label"],
    "memcheck": TREE_FLAGS + CONFIG_FLAGS + ["jobs", "filter", "label"],
    "sanitize": TREE_FLAGS + CONFIG_FLAGS + ["jobs", "filter", "label"],
    "coverage": TREE_FLAGS + CONFIG_FLAGS + ["jobs", "filter", "label", "min"],
    "fuzz": TREE_FLAGS + CONFIG_FLAGS + ["jobs", "time"],
    "bench": TREE_FLAGS + CONFIG_FLAGS + ["jobs", "save", "compare", "limit"],
    "bump": ["dry"],
    "install": TREE_FLAGS + CONFIG_FLAGS + ["jobs", "prefix"],
    "stage": TREE_FLAGS + CONFIG_FLAGS + ["jobs", "consumer"],
    "abi": ["report", "toolchain", "generator", "option", "define", "reset", "update", "jobs", "dry", "verbose"],
    "sbom": TREE_FLAGS + ["output", "licenses", "shipped"],
    "clean": ["type", "cross", "variant", "all", "deps", "yes", "dry", "verbose"],
    "full-clean": ["keepdeps", "cache", "yes", "dry", "verbose"],
    "format": ["check", "dry", "verbose"],
    "doctor": ["fix"],
    "fix": ["yes", "dry"],
    "sync": ["from", "branch", "base", "nocommit", "dry"],
}
FLAG_SPELLING = {
    "type": "-t, --type=TYPE", "cross": "-x, --cross=NAME", "variant": "--variant=NAME",
    "generator": "-G, --generator=NAME", "toolchain": "--toolchain=NAME",
    "update": "--update", "workspace": "--no-workspace", "dry": "-n, --dry-run", "verbose": "-v, --verbose",
    "tests": "--tests, --no-tests", "apps": "--apps, --no-apps", "lib": "--lib=KIND",
    "werror": "--werror, --no-werror", "lto": "--lto, --no-lto",
    "sanitize": "--sanitize=LIST, --no-sanitize", "coverage": "--coverage, --no-coverage",
    "analyze": "--analyze, --no-analyze", "option": "-O, --option NAME=VALUE",
    "define": "-D NAME=VALUE", "reset": "--reset", "jobs": "-j, --jobs=N", "target": "--target=NAME",
    "filter": "-R, --filter=REGEX", "label": "-L, --label=REGEX", "prefix": "--prefix=DIR",
    "all": "--all", "deps": "--deps", "keepdeps": "--keep-deps", "check": "--check", "fix": "--fix",
    "consumer": "--no-consumer",
    "cache": "--cache", "yes": "-y, --yes", "from": "--from=URL|PATH", "branch": "--branch=NAME",
    "base": "--base=COMMIT", "nocommit": "--no-commit", "with": "--with=PROGRAM", "min": "--min=PERCENT",
    "time": "--time=SECONDS", "save": "--save=FILE", "compare": "--compare=FILE", "limit": "--limit=PERCENT",
    "report": "--report=FILE", "output": "--output=FILE", "licenses": "--licenses=FILE", "shipped": "--shipped=DIR",
}
SWITCHES = {
    "--update": ("update", "update", True), "--no-workspace": ("workspace", "no_workspace", True),
    "-n": ("dry", "dry_run", True),
    "--dry-run": ("dry", "dry_run", True), "-v": ("verbose", "verbose", True),
    "--verbose": ("verbose", "verbose", True), "--reset": ("reset", "reset", True),
    "--all": ("all", "clean_all", True), "--deps": ("deps", "clean_deps", True),
    "--keep-deps": ("keepdeps", "keep_deps", True),
    "--check": ("check", "check", True), "-y": ("yes", "assume_yes", True),
    "--yes": ("yes", "assume_yes", True), "--cache": ("cache", "clean_cache", True),
    "--no-consumer": ("consumer", "no_consumer", True), "--no-commit": ("nocommit", "no_commit", True),
    "--fix": ("fix", "fix", True), "--tests": ("tests", "tests", "ON"), "--no-tests": ("tests", "tests", "OFF"),
}
OPTION_SWITCHES = {
    "--apps": ("apps", "BUILD_APPS", "ON"), "--no-apps": ("apps", "BUILD_APPS", "OFF"),
    "--werror": ("werror", "WERROR", "ON"), "--no-werror": ("werror", "WERROR", "OFF"),
    "--lto": ("lto", "LTO", "ON"), "--no-lto": ("lto", "LTO", "OFF"),
    "--coverage": ("coverage", "COVERAGE", "ON"), "--no-coverage": ("coverage", "COVERAGE", "OFF"),
    "--analyze": ("analyze", "SA_ALL", "ON"), "--no-analyze": ("analyze", "SA_ALL", "OFF"),
    "--no-sanitize": ("sanitize", "SANITIZE", ""),
}
VALUE_FLAGS = {
    "-t": "type", "--type": "type", "-x": "cross", "--cross": "cross", "--variant": "variant",
    "-G": "generator", "--generator": "generator", "--toolchain": "toolchain",
    "--sanitize": "sanitize", "--lib": "lib", "-O": "option", "--option": "option", "-D": "define",
    "-j": "jobs", "--jobs": "jobs", "--target": "target", "-R": "filter", "--filter": "filter",
    "-L": "label", "--label": "label", "--prefix": "prefix", "--from": "from", "--branch": "branch",
    "--base": "base", "--with": "with", "--min": "min", "--time": "time",
    "--save": "save", "--compare": "compare", "--limit": "limit", "--report": "report", "--output": "output",
    "--licenses": "licenses", "--shipped": "shipped",
}
STATUS_OPTIONS = ("BUILD_TESTS", "BUILD_APPS", "LIBRARY_TYPE", "WERROR", "SANITIZE", "SA_ALL", "LTO",
                  "COVERAGE", "VALGRIND")
# The settings at fixed places that CMake, Conan or Python read as well as pk.
SETTINGS = ("CMakePresets.json", pktree.TREE_FILE, pktree.KIT_CONF)
STAMP_NAME = "pk-deps.stamp"
OPTIONS_NAME = "pk-options.json"  # in a build tree: the flags given to it since --reset
UNFINISHED_NAME = "pk-configure.unfinished"  # in a build tree while CMake configures it, and after it failed
KIT_CMAKE = (3, 25, 0)  # the oldest CMake the kit works with
KIT_CONAN = (2, 4, 0)
SYNC_STATE = "scripts/helpers/pk/upstream.conf"  # in the classic tree; Pk.sync_state follows the tree
UPSTREAM_REF = "refs/projectkit/upstream"
PRESETS_SCRIPT = os.path.join(SCRIPTS_DIR, "helpers", "pk", "presets.cmake")
LAST_TOOLCHAIN = os.path.join("build", "pk-toolchain")  # with a preset for each compiler: the one asked for last
DEPS_SCRIPT = os.path.join(SCRIPTS_DIR, "helpers", "pk", "deps.py")


def die_tree(error: Exception, root: str) -> None:
    problems.report(Problem("PK201", "the project tree (.pk/tree.conf) is broken", str(error),
                            [fix_run(["pk", "tree", "reset"], "go back to the last tree that worked"),
                             fix_hint("pk tree check    (what exactly is wrong)")], status=2),
                    root, sys.argv[1:])
    raise SystemExit(2)


def parse_type(word: str) -> Optional[str]:
    return {"d": "Debug", "debug": "Debug", "r": "Release", "rel": "Release", "release": "Release",
            "rwd": "RelWithDebInfo", "relwithdebinfo": "RelWithDebInfo", "msr": "MinSizeRel",
            "minsizerel": "MinSizeRel"}.get(word.lower())


def normalize_value(value: Optional[str]) -> str:
    upper = (value or "").upper()
    if upper in ("ON", "TRUE", "YES", "Y", "1"):
        return "ON"
    if upper in ("OFF", "FALSE", "NO", "N", "0", ""):
        return "OFF"
    return value or ""


def resolve_command(word: str) -> Tuple[str, str]:
    if word in NAMES:
        return word, ""
    for _group, name, short, also, _summary in COMMANDS:
        if word and word in short.split() + also.split():
            return name, ""
    matches = [name for name in NAMES if name.startswith(word)]
    if len(matches) == 1:
        return matches[0], ""
    return "", ("ambiguous: " + " ".join(matches)) if matches else "unknown"


_CACHE_ENTRY = re.compile(r"([^:\r\n]+):[A-Z_]*=(.*)")
_caches: Dict[str, Tuple[Tuple[int, int], Dict[str, str]]] = {}


def cache_get(tree: str, key: str) -> Optional[str]:
    """A CMakeCache.txt entry's value; "" when it has none, None without a
    cache. Each cache is read once, and again only after it changed."""
    path = os.path.join(tree, "CMakeCache.txt")
    try:
        info = os.stat(path)
        known = _caches.get(path)
        if known is None or known[0] != (info.st_mtime_ns, info.st_size):
            entries: Dict[str, str] = {}
            with open(path, encoding="utf-8", errors="replace") as file:
                for line in file:
                    match = _CACHE_ENTRY.match(line.rstrip("\r\n"))
                    if match and match.group(1) not in entries:
                        entries[match.group(1)] = match.group(2)
            known = ((info.st_mtime_ns, info.st_size), entries)
            _caches[path] = known
    except OSError:
        return None
    return known[1].get(key, "")


def stamp_get(conan_dir: str, key: str) -> Optional[str]:
    try:
        with open(os.path.join(conan_dir, STAMP_NAME), encoding="utf-8", errors="surrogateescape") as file:
            for line in file:
                if line.startswith(f"{key}="):
                    return line.rstrip("\r\n")[len(key) + 1:]
    except OSError:
        return None
    return None


PRESETS_CACHE = os.path.join("build", "pk-presets.json")


def presets_stamp() -> List[object]:
    """What a preset query depends on: the presets files and the script."""
    stamp: List[object] = []
    for path in ("CMakePresets.json", "CMakeUserPresets.json", PRESETS_SCRIPT):
        try:
            info = os.stat(path)
            stamp.append([path, info.st_mtime_ns, info.st_size])
        except OSError:
            stamp.append([path])
    return stamp


@lru_cache(maxsize=None)
def preset_query(query: str, preset: str = "") -> Tuple[str, ...]:
    """CMake's answer about the presets (it expands them: macros, inherits).
    The answers are kept in build/pk-presets.json until a presets file
    changes, so a command does not start CMake just to ask again."""
    stamp = presets_stamp()
    key = f"{query}|{preset}"
    try:
        with open(PRESETS_CACHE, encoding="utf-8", errors="surrogateescape") as file:
            known = json.load(file)
        if known.get("stamp") == stamp and key in known.get("answers", {}):
            return tuple(known["answers"][key])
    except (OSError, ValueError, AttributeError):
        known = {}
    code, text = capture(["cmake", f"-DPK_QUERY={query}", f"-DPK_PRESET={preset}",
                          "-DPK_PRESETS_FILE=CMakePresets.json", "-P", PRESETS_SCRIPT])
    answer = tuple(line[len("-- pk|"):] for line in text.splitlines() if line.startswith("-- pk|"))
    if code == 0 and os.path.isdir("build"):
        answers = known.get("answers", {}) if known.get("stamp") == stamp else {}
        answers[key] = list(answer)
        try:
            with open(PRESETS_CACHE, "w", encoding="utf-8", errors="surrogateescape") as file:
                json.dump({"stamp": stamp, "answers": answers}, file)
        except OSError:
            pass
    return answer


def needed_cmake(root: str) -> Tuple[int, ...]:
    """The CMake the project asks for, in CMakePresets.json and CMakeLists.txt,
    or the kit's own oldest one."""
    found = [KIT_CMAKE]
    for name, pattern in (("CMakePresets.json", r'"cmakeMinimumRequired"\s*:\s*\{\s*"major"\s*:\s*(\d+)\s*,\s*'
                                                r'"minor"\s*:\s*(\d+)(?:\s*,\s*"patch"\s*:\s*(\d+))?'),
                          ("CMakeLists.txt", r"^[ \t]*cmake_minimum_required[ \t]*\([ \t]*VERSION[ \t]+"
                                             r"(\d+)\.(\d+)(?:\.(\d+))?")):
        try:
            with open(os.path.join(root, name), encoding="utf-8", errors="replace") as file:
                match = re.search(pattern, file.read(), re.MULTILINE | re.IGNORECASE)
        except OSError:
            continue
        if match:
            found.append(tuple(int(number or 0) for number in match.groups()))
    return max(found)


def spelled(version: Sequence[int]) -> str:
    """3.25 for (3, 25, 0), 3.25.2 for (3, 25, 2)."""
    return ".".join(str(number) for index, number in enumerate(version) if number or index < 2)


def platform_cmake() -> str:
    """On FreeBSD, the version of the CMake pk uses: profiles/native hands it to Conan as
    [platform_tool_requires], ConanCenter's cmake has no FreeBSD build. '' elsewhere."""
    if host_platform() != "freebsd":
        return ""
    found = re.search(r"cmake version (\d+(?:\.\d+)+)", capture([tools.find("cmake") or "cmake", "--version"])[1])
    return found.group(1) if found else ""


def git_objects(names: List[str]) -> List[str]:
    """The ID of each object (COMMIT:PATH), '' for one that isn't there."""
    rows = capture(["git", "cat-file", "--batch-check"], given="".join(f"{name}\n" for name in names))[1].splitlines()
    return ["" if row.endswith(" missing") else row.split(" ", 1)[0] for row in rows]


@lru_cache(maxsize=None)
def lines_between(left: str, right: str) -> int:
    """How many lines differ between two git objects, files or folders."""
    if left == right:
        return 0
    code, text = capture(["git", "diff", "--numstat", left, right]) if left and right else (1, "")
    if code != 0:
        return 100000  # only on one side, or a file on one and a folder on the other: never a match
    rows = [row.split("\t") for row in text.splitlines()]
    return sum(int(row[0]) + int(row[1]) for row in rows if len(row) > 2 and row[0] != "-")


class Pk:
    def __init__(self, root: str) -> None:
        self.root = root
        self.orig_pwd = current_folder(root)
        self.v = Verify(root)
        try:
            self.layout = pktree.load(root)
        except pktree.TreeError as error:
            die_tree(error, root)
        missing = self.layout.missing(root, required_only=True)
        if missing:
            die_tree(pktree.TreeError("it does not match the files:\n" + "\n".join(missing)), root)
        conf = load_conf(root, self.layout.rel("helpers", "pk/pk.conf"))
        self.self_name = os.environ.get("PK_SELF_NAME") or "./" + self.layout.rel("scripts", "pk.py")
        mend_encoding(root, *(self.layout.rel(key) for key in pktree.FILES),
                      *(self.layout.rel("profiles", name) for name in ("native", standards.PROFILE_NAME)))
        self.plan = managers.plan(root)
        self.manager = self.plan.default
        self.cmake_needed = needed_cmake(root)
        tools.need("cmake", self.cmake_needed)
        tools.need("conan", KIT_CONAN)
        if "conan" in self.plan.managers and not os.environ.get("PK_CMAKE_VERSION") and platform_cmake():
            os.environ["PK_CMAKE_VERSION"] = platform_cmake()
        self.deps_toolchain = ""
        self.default_type = conf.get("PK_DEFAULT_TYPE", "Debug")
        self.default_jobs = conf.get("PK_DEFAULT_JOBS")
        self.stage_dir = conf.get("PK_STAGE_DIR", "stage")
        self.emulator_conf = conf.get("PK_EMULATOR")
        self.native_profile = conf.get("PK_NATIVE_PROFILE", "native")
        self.project_toolchain = conf.get("PK_TOOLCHAIN", "")
        self.default_toolchain = self.project_toolchain or toolchains.user_default()
        self.format_exclude = conf.get("PK_FORMAT_EXCLUDE",
                                       f"{self.layout.rel('kit')}/ build/ stage/ _install/").split()
        self.upstream_url = conf.get("PK_UPSTREAM_URL", "https://github.com/cooldood155/QCDX.git")
        self.verbose_default = conf.get("PK_VERBOSE", "0").lower() in ("1", "on", "yes", "true")
        self.upstream_branch = conf.get("PK_UPSTREAM_BRANCH", "main")
        # QCDX paths of the kit; sync_pairs maps each to where it is here.
        self.sync_paths = conf.get("PK_SYNC_PATHS", " ".join(plainsync.DEFAULT_PATHS)).split()
        self.sync_pairs = self.map_sync_paths(self.sync_paths)
        self.sync_state = self.layout.rel("helpers", "pk/upstream.conf")
        self.naming = presets.names(root, self.project, crosses.find)

        self.cmd = ""
        self.argv: List[str] = []
        self.type = ""
        self.cross = ""
        self.variant = ""
        self.generator = ""
        self.compiler_name = ""
        self.compiler_asked = False  # by a --toolchain on the command line
        self.compilers: Optional[toolchains.Toolchain] = None
        self._emulator: Optional[emulators.Emulator] = None
        self.dry_run = False
        self.verbose = False
        self.update = False
        self.no_workspace = conf.get("PK_WORKSPACE").lower() in ("0", "off", "no", "false")
        self.local: Optional[workspace.Local] = None
        self.reset = False
        self.jobs = self.default_jobs
        self.filter = ""
        self.label = ""
        self.prefix_dir = ""
        self.clean_all = False
        self.clean_deps = False
        self.keep_deps = False
        self.check = False
        self.fix = False
        self.assume_yes = False
        self.clean_cache = False
        self.no_consumer = False
        self.sync_from = ""
        self.sync_branch = ""
        self.sync_base = ""
        self.no_commit = False
        self.tests = ""
        self.config_defs: List[str] = []
        self.targets: List[str] = []
        self.under: List[str] = []  # the program 'pk run --with=' puts in front of the app
        self.least = 0.0
        self.seconds = 60
        self.save_to = ""
        self.compare_with = ""
        self.report_to = ""
        self.as_typed: Dict[str, str] = {}
        self.limit: Optional[float] = None
        self.sbom_file = ""
        self.licenses_file = ""
        self.shipped_dir = ""
        self.positional: List[str] = []
        self.extra: List[str] = []

        self.type_lower = ""
        self.preset = ""
        self.tree = ""
        self.toolchain = ""
        self.conan_dir = ""
        self.platform_label = ""
        self.want_tests = "OFF"
        self.tree_generator = ""
        self.multi_config = False
        self.deps_changed = False
        self.configured = False  # by this command
        self.mended = False
        self.report_lines: List[str] = []
        self.locks: Dict[str, Lock] = {}
        self._runner: Optional[Runner] = None

    @property
    def prefix(self) -> str:
        return self.v.prefix

    @property
    def project(self) -> str:
        return self.v.project

    @property
    def loud(self) -> bool:
        """Print every command pk runs (--verbose or --dry-run)."""
        return self.verbose or self.dry_run

    @property
    def runner(self) -> Runner:
        if self._runner is None:
            # the project's own readers (see pklib/readers/__init__.py) come after the kit's
            readers.load([self.layout.path(self.root, "helpers", "pk/readers")])
            self._runner = Runner(self.root, self.verbose, self.dry_run)
        return self._runner

    def step(self, message: str) -> None:
        gap = "\n" if self.loud else ""  # quiet steps are one line each, no blank line between
        out(f"{gap}{C.green}==>{C.reset} {C.bold}{message}{C.reset}")

    def info(self, message: str) -> None:
        out(f"{C.dim}  {message}{C.reset}")

    def warn(self, message: str) -> None:
        err(f"{C.yellow}warning:{C.reset} {message}")

    def die(self, message: str, code: str = "PK604", why: str = "", fixes: Sequence[Dict[str, object]] = (),
            details: Sequence[str] = (), log: str = "", status: int = 1, docs: Sequence[str] = ()) -> None:
        """Reports the error (see problems.py), records it for 'pk fix' and
        'pk explain', and exits with `status`."""
        problems.report(Problem(code, message, why, fixes, details, log, docs, status), self.root, self.argv,
                        self.self_name)
        raise SystemExit(status)

    def step_failed(self, step: str, tool: str, result: "Result", message: str, **context: object) -> None:
        """Explains a failed step from its output (the readers know the
        tool) and exits."""
        context.setdefault("profiles", [self.layout.rel("profiles", self.native_profile)]
                           + ([self.layout.rel("profiles", self.cross)] if self.cross else []))
        context.update(root=self.root, verbose=self.verbose, status=result.status, argv=self.argv)
        code, why, fixes, details, docs = problems.diagnose(step, tool, result.text, context)
        details = [line for line in details if line not in result.printed]
        self.die(message, code, why, fixes, details if "".join(details).strip() else (), result.log, docs=docs)

    def build_tool(self, tree: str) -> str:
        """The tool 'cmake --build' runs in `tree`, from its generator."""
        generator = (cache_get(tree, "CMAKE_GENERATOR") or "").lower()
        for word, tool in (("ninja", "ninja"), ("makefiles", "make"), ("visual studio", "msbuild"),
                           ("xcode", "xcodebuild")):
            if word in generator:
                return tool
        return generator or "ninja"

    def usage_die(self, message: str, code: str = "PK106", fixes: Sequence[Dict[str, object]] = ()) -> None:
        topic = f"{self.self_name} help {self.cmd}" if self.cmd else f"{self.self_name} help"
        self.die(message, code, fixes=[*fixes, fix_hint(f"'{topic}' lists what {self.cmd or 'pk'} takes")],
                 status=2)

    def corrected(self, wrong: str, right: str) -> List[str]:
        """The command line that failed with `wrong` replaced by `right`, as a
        word, a --flag=VALUE value or a -xVALUE value."""
        def fixed(word: str) -> str:
            if word == wrong:
                return right
            if word.endswith("=" + wrong) or (len(word) == len(wrong) + 2 and word[0] == "-" and word.endswith(wrong)):
                return word[:len(word) - len(wrong)] + right
            return word
        return ["pk", *[fixed(word) for word in self.argv]]

    def show(self, argv: List[str]) -> None:
        out(f"{C.yellow}+{C.reset} {shown(argv)}")

    def run(self, argv: List[str], cwd: Optional[str] = None) -> int:
        self.show(argv)
        return 0 if self.dry_run else run(argv, cwd=cwd)

    def in_the_way(self, path: str) -> str:
        """Why pk must not delete `path`, or "". Settings and presets name what it deletes, and a wrong one
        (PK_STAGE_DIR=., a preset that builds in ${sourceDir}) would take the project along."""
        full = os.path.normpath(os.path.join(self.root, path))
        for part in ("", *self.layout.paths.values(), ".git"):
            place = os.path.join(self.root, *part.split("/"))
            if os.path.lexists(place) and below(place, full):
                return f"{part or 'the whole project'} is in it"
        own = [os.path.normpath(folder) for folder in (self.v.scratch_dir, self.v.consumer_dir)
               if self.v.made_here(folder)]
        if below(full, self.root) or full in own or not os.path.lexists(full) \
                or any(os.path.lexists(os.path.join(full, name)) for name in ("CMakeCache.txt", "CMakeFiles")):
            return ""
        return "it isn't in the project"

    def remove(self, path: str) -> None:
        kept = self.in_the_way(path)
        if kept:
            self.die(f"pk doesn't delete {path}: {kept}", "PK202",
                     fixes=[fix_hint("a folder of its own for it: binaryDir in CMakePresets.json, or PK_STAGE_DIR")])
        if self.loud:
            self.show(["rm", "-rf", path])
        failed: List[OSError] = []
        if not self.dry_run and not remove(os.path.join(self.root, path), failed):
            self.die_refused(failed[0], f"could not remove {self.relative(path)}")

    def die_refused(self, error: OSError, message: str) -> None:
        problems.report(problems.refused(error, self.root, message), self.root, self.argv, self.self_name)
        raise SystemExit(1)

    def install_hint(self, tool: str, version: str = "") -> str:
        return problems.fix_text(self.tool_fixes(tool, version)[0], self.self_name)

    def install_fix(self, tool: str) -> Dict[str, object]:
        words, note = systems.install(tool)
        if systems.can_run(words) and not note.startswith("after"):
            return fix_run(words, f"installs {tool}" + (f" ({note})" if note else ""))
        return fix_hint(systems.hint(tool))

    def require_tools(self, *names: str) -> None:
        missing = [tool for tool in names if not have(tool)]
        if not missing:
            return
        named = [tools.where(tool) for tool in missing if tools.where(tool).startswith("PK_")]
        if named:  # PK_CONAN=/a/path/that/is/not/there
            self.die("; ".join(named), "PK303")
        self.die(f"{self.cmd} needs {' and '.join(missing)}, which {'is' if len(missing) == 1 else 'are'} not on PATH",
                 "PK300", fixes=[fix for tool in missing for fix in self.tool_fixes(tool)])

    def package_tool(self, args: List[str], runner: Optional[Callable[[List[str]], int]] = None) -> int:
        from . import package

        try:
            return package.main(args, self.root, runner=runner)
        except SystemExit as stop:
            return exit_code(stop)

    def deps_tool(self, args: List[str]) -> int:
        python = os.environ.get("PK_PYTHON") or sys.executable
        env = dict(child_env(), PK_CONAN=os.environ.get("PK_CONAN") or "conan",
                   PK_NATIVE_PROFILE=self.native_profile, PK_REPORT_IN=self.root)
        env.pop("PK_CMAKE_VERSION", None)  # conan.lock pins ConanCenter's cmake, never a platform one
        if self.no_workspace:
            env["PK_WORKSPACE"] = "off"
        return run([python, DEPS_SCRIPT, *args], env=env)

    def flag_meaning(self, flag: str) -> str:
        return {
            "type": "Debug (default), Release, RelWithDebInfo or MinSizeRel; a bare word works too: "
                    "'build release', 'test rwd'",
            "cross": f"cross-compile with {self.layout.rel('profiles')}/NAME and its presets, "
                     f"see '{self.self_name} list'",
            "variant": "use a separate tree build/<preset>-NAME that remembers its own options",
            "toolchain": "the compiler: gcc, clang, gcc-14, a path ... or auto (detected); remembered per tree, "
                         "default PK_TOOLCHAIN in pk.conf or build.toolchain in ~/.pk/config",
            "generator": "the build system CMake writes for: Ninja, Unix Makefiles, Ninja Multi-Config, ... "
                         "(remembered per tree; 'pk generator' sets the project's default)",
            "update": "re-run Conan even when the dependencies look current",
            "workspace": "take released packages, not the ones this workspace's projects make",
            "dry": "print every command without running anything",
            "verbose": "every command and all of its output, live, the tools at their most detailed",
            "tests": "build the test suite; off by default, 'test' turns it on",
            "apps": f"build the applications in {self.layout.shown('apps')}",
            "lib": "library artifacts: static, shared, both or none",
            "werror": "treat compiler warnings as errors",
            "lto": "link-time optimization",
            "sanitize": "sanitizers, comma separated: address,undefined,thread,leak",
            "coverage": "instrument for coverage",
            "with": "start PROGRAM with the app: gdb, 'valgrind --leak-check=full'",
            "min": "fail when the tests run less of the lines",
            "time": "how long to look in each fuzz test: 30, 5m, 2h (default: 60 seconds)",
            "save": "write the results into FILE (JSON), to compare with later",
            "compare": "show what changed since the run in FILE, which --save wrote",
            "limit": "with --compare: fail when one got slower by more than that",
            "report": "write all that changed into FILE",
            "output": "write the SBOM there, and the licenses only if --licenses says where",
            "licenses": "write the licenses there",
            "shipped": "an installed tree: list the toolchain's libraries that are in it too",
            "analyze": "run clang-tidy and cppcheck while compiling",
            "option": f"set project option {self.prefix}_NAME, e.g. -O VALGRIND=ON",
            "define": "pass any CMake cache variable through unchanged",
            "reset": "forget remembered options and reconfigure from scratch",
            "jobs": "parallel compile jobs (default: the build tool's own choice)",
            "target": "build only this CMake target; repeatable",
            "filter": "run only tests whose name matches REGEX",
            "label": "run only tests whose label matches REGEX",
            "prefix": f"install location, default {self.stage_dir}/",
            "all": f"same as '{self.self_name} full-clean'",
            "deps": "also delete the Conan output for this build type",
            "keepdeps": "keep the Conan output in build/, so nothing reinstalls",
            "check": "list files that need formatting, change nothing (exit 1 if any)",
            "fix": "create Conan's default profile when it is missing",
            "consumer": "skip building a consumer project against stage/",
            "cache": "also remove this package from the local Conan cache",
            "yes": "do not ask first",
            "from": "template to sync from: a URL (remembered) or a local clone (this sync only)",
            "branch": f"template branch, default {self.upstream_branch} (remembered)",
            "base": "template commit the kit currently matches, if pk guesses wrong",
            "nocommit": "stage the update for review instead of committing it",
        }.get(flag, "")

    def usage_line(self, command: str) -> str:
        if command in ("build", "rebuild", "install", "analyze"):
            return f"{command} [TYPE] [flag...] [-- build-tool args]"
        if command in ("test", "memcheck", "sanitize"):
            return f"{command} [TYPE] [flag...] [-- ctest args]"
        if command in ("verify", "package", "release", "rename"):
            return f"{command} [args...]   (everything is passed to the script)"
        return {
            "configure": "configure [TYPE] [flag...] [-- cmake args]",
            "deps": "deps [TYPE] [flag...] [-- conan args]",
            "run": "run [APP] [TYPE] [flag...] [-- app args]",
            "clean": "clean [TYPE] [flag...]",
            "stage": "stage [TYPE] [flag...]",
            "sbom": "sbom [TYPE] [--output=FILE] [--licenses=FILE] [flag...]",
            "full-clean": "full-clean [--keep-deps] [--cache] [-y] [-n]",
            "sync": "sync [--from URL|PATH] [--branch NAME] [--base COMMIT] [--no-commit] [-n]",
            "format": "format [--check] [path...]",
            "help": "help [command]",
            "fix": "fix [--yes] [-n]",
            "explain": "explain [CODE]",
            "shell-init": f"shell-init [{'|'.join(shells.NAMES)}] [--install]",
            "std": "std [CXX [C]] [--cxx=N] [--c=N] [-n]",
            "generator": "generator [NAME] [-n]",
            "ide": "ide [add|update|remove] [IDE...]",
            "add": "add lib|app|test|class|file NAME [flag...]",
            "ci": "ci [add|remove] [CI...] | ci run|release|setup TARGET",
            "debug": "debug [APP] [TYPE] [flag...] [-- app args]",
            "watch": "watch [COMMAND [args...]]",
            "bump": "bump [major|minor|patch|X.Y.Z] [-n]",
            "fuzz": "fuzz [NAME...] [flag...]",
            "bench": "bench [NAME...] [TYPE] [flag...] [-- the benchmarks' args]",
            "abi": "abi [TAG|COMMIT] [flag...]",
        }.get(command, command)

    def examples(self, command: str) -> List[str]:
        s, p = self.self_name, self.project
        table = {
            "build": [f"{s} build", f"{s} build release --werror", f"{s} build --lib=shared --target={p}",
                      f"{s} build -x x86_64-mingw-w64"],
            "run": [f"{s} run", f"{s} run {p} release -- --help", f'{s} run --with="strace -f"'],
            "test": [f"{s} test", f"{s} test release -R core", f"{s} test -- --repeat until-fail:5"],
            "configure": [f"{s} configure --tests --werror",
                          f"{s} configure -O LTO=ON -D CMAKE_VERBOSE_MAKEFILE=ON", f"{s} configure --reset"],
            "deps": [f"{s} deps", f"{s} deps release --update"],
            "install": [f"{s} install release", f"{s} install --prefix=/tmp/{p}"],
            "clean": [f"{s} clean", f"{s} clean release --deps"],
            "sync": [f"{s} sync -n", f"{s} sync", f"{s} sync --from /path/to/QCDX"],
            "full-clean": [f"{s} full-clean -n", f"{s} full-clean", f"{s} full-clean --keep-deps",
                           f"{s} full-clean --cache --yes"],
            "sbom": [f"{s} sbom", f"{s} sbom release --licenses=THIRD_PARTY_LICENSES.txt",
                     f"{s} sbom release -x x86_64-mingw-w64"],
            "stage": [f"{s} stage", f"{s} stage release --lib=shared",
                      f'grep "^check|" {self.stage_dir}/pk-stage.txt'],
            "analyze": [f"{s} analyze"],
            "memcheck": [f"{s} memcheck"],
            "sanitize": [f"{s} sanitize", f"{s} sanitize --sanitize=thread"],
            "format": [f"{s} format", f"{s} format --check"],
            "fix": [f"{s} fix", f"{s} fix -n", f"{s} fix --yes"],
            "explain": [f"{s} explain", f"{s} explain PK401", f"{s} explain --list"],
            "doctor": [f"{s} doctor", f"{s} doctor --fix"],
            "verify": [f"{s} verify list", f"{s} verify run --native --build_type=Debug"],
            "package": [f"{s} package create", f"{s} package help"],
            "release": [f"{s} release list", f"{s} release stage linux-x86_64", f"{s} release pack linux-x86_64"],
            "add": [f"{s} add lib engine", f"{s} add app viewer --link=engine", f"{s} add class engine/Camera",
                    f"{s} add file parser --private", f"{s} add test engine"],
            "rename": [f"{s} rename NEW_NAME --dry-run"],
            "std": [f"{s} std", f"{s} std 20", f"{s} std 17 11", f"{s} std --c=17 -n"],
            "generator": [f"{s} generator", f'{s} generator "Unix Makefiles"', f"{s} generator multi",
                          f"{s} build -G make    (this tree only)"],
            "ide": [f"{s} ide", f"{s} ide add vscode", f"{s} ide add vs", f"{s} ide update",
                    f"{s} ide remove vscode"],
            "ci": [f"{s} ci add gitlab", f"{s} ci run native    (what a job does, on a CI's own machine)"],
            "debug": [f"{s} debug", f"{s} debug {p} -- --verbose", f"{s} debug --with=lldb"],
            "watch": [f"{s} watch", f"{s} watch test -R core", f"{s} watch run"],
            "bump": [f"{s} bump", f"{s} bump minor", f"{s} bump 1.0.0"],
            "coverage": [f"{s} coverage", f"{s} coverage --min=80"],
            "fuzz": [f"{s} fuzz", f"{s} fuzz parse --time=10m", f"{s} add fuzz parse    (makes one)"],
            "bench": [f"{s} bench", f"{s} bench parse --save=before.json",
                      f"{s} bench --compare=before.json --limit=10",
                      f"{s} bench -- --benchmark_filter=short    (a flag of Google Benchmark)",
                      f"{s} add bench parse    (makes one)"],
            "abi": [f"{s} abi", f"{s} abi v1.2.0 --report=abi.txt", f"{s} abi main --toolchain=clang"],
            "shell-init": [f"{s} shell-init --install    (once: the shell you are in now)",
                           f"{s} shell-init zsh --install",
                           f'eval "$({s} shell-init)"    (only this bash or zsh, nothing saved)'],
        }
        return table.get(command, [])

    def notes(self, command: str) -> List[str]:
        table = {
            "generator": ["The default is the base preset's \"generator\" in CMakePresets.json; 'build -G NAME'",
                          "picks another for one build tree, which remembers it. Names: "
                          + ", ".join(generators.known()) + ",",
                          "or make, mingw, msys, nmake, multi, xcode, vs. Tested so far: "
                          + ", ".join(generators.TESTED) + "."],
            "std": [f"C++ takes {', '.join(standards.CXX_STANDARDS)}; C takes {', '.join(standards.C_STANDARDS)}.",
                    f"They live in {self.layout.rel('profiles', standards.PROFILE_NAME)}, which every profile "
                    "includes, and in",
                    "pk_project_setup() in CMakeLists.txt; std changes both. Only the project",
                    "is built with them: dependencies keep the default profile's standard.",
                    "The next build reinstalls the dependencies and configures again."],
            "run": ["APP defaults to the only app when there is one. Runs from the directory you",
                    "called pk from. Not available for cross builds."],
            "test": ["Turns tests on in the tree (remembered) and installs Catch2 if the last",
                     "dependency install skipped it. Not available for cross builds."],
            "debug": ["pk run in gdb or lldb, whichever is here (macOS: lldb first); --with= names another",
                      "one. Ctrl+C stops the app, not the debugger."],
            "watch": ["Runs COMMAND (build without one) now and again every time a file of the project",
                      "changes, until Ctrl+C. 'watch run' stops the app, builds and starts it again."],
            "bump": ["project(VERSION) in CMakeLists.txt is the only place the version is: the recipe, the",
                     "package files and the release read it. major, minor and patch raise it."],
            "coverage": ["Uses tree build/<preset>-coverage, runs the tests, and shows for every file of the",
                         "project (not its tests) the lines they never ran; --no-apps leaves the apps out.",
                         "lcov.info in that tree is the same for an editor or Codecov. --min=PERCENT fails",
                         "below it. GCC and Clang."],
            "fuzz": ["Uses tree build/<preset>-fuzz with libFuzzer, which comes with Clang: that is the",
                     "compiler here unless --toolchain= names one, with --sanitize=address,undefined.",
                     "On Windows it is Visual Studio's, with --sanitize=address.",
                     "Every fuzz test runs for --time, or only those with NAME in theirs. An input that",
                     "breaks one goes into its corpus/ folder: 'pk test' runs those there with any",
                     "compiler, and so it stays fixed."],
            "bench": ["Every file bench_NAME.cpp among the tests, or those with NAME in theirs, built in",
                      "Release in tree build/<preset>-bench and run one after the other. They are written",
                      "with Google Benchmark ('pk dep add benchmark'), with Catch2 when the tests are, or",
                      "are a program with a main() of its own, whose whole run is timed. No other command",
                      "builds or runs them. --save and --compare measure each more than once."],
            "abi": ["Builds the shared libraries of this checkout and of an older version, the newest tag",
                    "vX.Y.Z before this one unless told otherwise, and compares them: a function that is",
                    "gone or a type that changed breaks programs built with the older one. That is an",
                    "error unless the major version (below 1.0 the minor one) is another. abidiff, from",
                    "libabigail, sees both; without it only the functions' names are compared."],
            "analyze": ["Uses tree build/<preset>-analyze so your normal tree keeps compiling fast."],
            "memcheck": [f"Uses tree build/<preset>-memcheck with {self.prefix}_VALGRIND=ON and runs the",
                         "'valgrind' labelled tests. Linux only."],
            "sanitize": ["Uses tree build/<preset>-sanitize; default sanitizers: address,undefined."],
            "format": [f"Formats tracked and new (not ignored) files; skips {' '.join(self.format_exclude)}"],
            "clean": ["Without flags only the selected build tree goes; Conan output is kept so the",
                      "next build does not reinstall anything. For everything, use full-clean."],
            "sync": [f"Brings the template's kit changes into this project: {' '.join(p for _, p in self.sync_pairs)}.",
                     "Only the template's changes since the last sync are applied, as a 3-way",
                     "merge, so changes you made to the kit here are kept; where both sides",
                     "changed the same lines you get conflict markers to resolve. The result is",
                     f"one commit that touches only those paths plus {self.sync_state}, which",
                     "records the template URL, branch and commit for the next sync. The first",
                     "sync finds the template commit this kit matches by itself.",
                     "Needs: no staged changes, no uncommitted changes in those paths. Your",
                     "other uncommitted work is left alone."],
            "full-clean": [f"Removes every build tree and Conan output (build/), {self.stage_dir}/, _install/,",
                           "compile_commands.json, verify's scratch and consumer directories, the Conan",
                           "test_package build, clangd's index, other CMake build dirs (build-*,",
                           "cmake-build-*), Conan-written presets and sanitizer logs. Lists what exists",
                           "and asks first. Ignored files it does not own (.vscode/, docs/notes...) are",
                           "listed afterwards but never touched. --keep-deps keeps every Conan output",
                           "folder in build/ and the Conan-written presets, so the next build only",
                           "configures and compiles."],
            "stage": ["Like verify's install and consumer stages, for the tree you build with:",
                      f"{self.stage_dir}/ is emptied, the tree is installed into it, the package files",
                      "are checked, pkg-config reads the .pc, and a consumer project is built",
                      f"against {self.stage_dir}/ and run. Every result is written to",
                      f"{self.stage_dir}/pk-stage.txt, one 'kind|field|value' record per line:",
                      "  meta|type|Debug   file|lib/libx.a   check|<label>|pass   result|passed",
                      "Your build tree and its options are not touched."],
            "sbom": ["Lists every library of others that the project's libraries and apps link, with what those",
                     "need: name, version, license, and where it is from. Test frameworks and the build's",
                     "tools aren't in it. Without flags it writes build/NAME-VERSION.cdx.json (CycloneDX) and",
                     "build/THIRD_PARTY_LICENSES.txt, which has the text of every license. 'release' and",
                     "'package' put them in what they make. A license pk doesn't find: PK_RELEASE_LICENSE_FILES",
                     f"in {self.layout.rel('helpers', 'release/release.conf')} names its file."],
            "ide": ["vscode writes .vscode/ (settings, tasks running pk, a debug configuration per app,",
                    "the extensions to install), vs writes .vs/launch.vs.json (a debug configuration",
                    "per app); both let their files past .gitignore. CLion and Xcode need no files:",
                    "'ide' says how to open the project in them. pk owns only its 'pk: ...' entries",
                    "and its settings; the rest of each file is yours. 'update' writes them again",
                    "after an app is added ('tree apply' runs it)."],
            "shell-init": shells.NOTES,
            "fix": ["Every error pk reports is kept in build/pk-last-error.json with its fix. 'fix'",
                    "shows what it will do, asks, does it, then runs the command that failed again.",
                    "Errors only you can fix (a typo in your code) are shown again instead."],
            "explain": ["Every error has a code (error[PK401]). 'explain CODE' says what it means, the",
                        "usual causes and where to read more; 'explain --list' lists every code."],
        }
        return table.get(command, [])

    def print_examples(self, pairs: List[Tuple[str, str]]) -> None:
        width = max(len(command) for command, _ in pairs)
        width = width + 2 - width % 2
        for command, comment in pairs:
            out(f"  {command:<{width}}# {comment}")

    def help_overview(self) -> int:
        s = self.self_name
        out(f"{C.bold}pk{C.reset} - {self.project} project workflows without typing Conan or CMake\n")
        out(f"usage: {s} <command> [TYPE] [flag...] [-- passthrough]")
        last = ""
        for group, command, short, _also, summary in COMMANDS:
            if group != last:
                out(f"\n{C.bold}{group}{C.reset}")
                last = group
            out(f"  {command:<12}{short:<6}{summary}")
        out(f"\n{C.bold}build types{C.reset} (a bare word anywhere, or -t TYPE; default: {self.default_type})")
        out("  debug (d)  release (r)  relwithdebinfo (rwd)  minsizerel (msr)")
        out(f"\nAny unambiguous prefix also works: '{s} san' is sanitize.")
        out(f"\n{C.bold}examples{C.reset}")
        self.print_examples([
            (f"{s} build", "first run installs deps and configures"),
            (f"{s} run", "build and start the app"),
            (f"{s} test release", "Release build with tests, then ctest"),
            (f"{s} build --werror --lto", "options are remembered per build tree"),
            (f"{s} status", "what is configured and how"),
            (f"{s} help build", "every flag 'build' accepts"),
        ])
        out("\nEach step prints one line, its output goes to build/pk-logs/; -v (--verbose) shows every")
        out("command and all of its output, -n only prints the commands. When something fails,")
        out(f"'{s} fix' fixes it and '{s} explain' says more.")
        return 0

    def help_command(self, command: str) -> int:
        out(f"usage: {self.self_name} {self.usage_line(command)}\n")
        out(next((row[4] for row in COMMANDS if row[1] == command), ""))
        notes = self.notes(command)
        if notes:
            out("\n" + "\n".join(notes))
        flags = COMMAND_FLAGS.get(command, [])
        if flags:
            out(f"\n{C.bold}flags{C.reset}")
            for flag in flags:
                out(f"  {FLAG_SPELLING[flag]:<32} {self.flag_meaning(flag)}")
            out(f"  {'-h, --help':<32} this help")
        examples = self.examples(command)
        if examples:
            out(f"\n{C.bold}examples{C.reset}")
            for example in examples:
                out(f"  {example}")
        return 0

    def flag_ok(self, flag: str) -> bool:
        return flag in COMMAND_FLAGS.get(self.cmd, [])

    def flag_allowed(self, flag: str) -> None:
        if not self.flag_ok(flag):
            self.usage_die(f"'{self.cmd}' does not take {FLAG_SPELLING[flag]}", "PK103")

    def add_option(self, name: str, value: str) -> None:
        if not name.startswith(f"{self.prefix}_"):
            name = f"{self.prefix}_{name.upper()}"
        self.config_defs.append(f"{name}={value}")

    def parse_args(self, args: List[str]) -> None:
        index = 0
        args = self.joined(args)
        while index < len(args):
            arg = args[index]
            index += 1
            if arg == "--":
                self.extra = args[index:]
                return
            if arg in ("-h", "--help"):
                self.help_command(self.cmd)
                raise SystemExit(0)

            if arg in SWITCHES:
                flag, attribute, value = SWITCHES[arg]
                self.flag_allowed(flag)
                setattr(self, attribute, value)
                continue
            if arg in OPTION_SWITCHES:
                flag, option, value = OPTION_SWITCHES[arg]
                self.flag_allowed(flag)
                self.add_option(option, value)
                continue

            key, sep, value = arg.partition("=") if arg.startswith("--") else (arg, "", "")
            if not sep and len(arg) > 2 and arg[:2] in ("-O", "-D", "-j", "-G"):
                key, sep, value = arg[:2], "=", arg[2:]
            flag = VALUE_FLAGS.get(key)
            if flag is None:
                if arg.startswith("-"):
                    self.unknown_flag(arg)
                build_type = parse_type(arg)
                if not self.type and self.flag_ok("type") and build_type:
                    self.type = build_type
                else:
                    self.positional.append(arg)
                continue

            self.flag_allowed(flag)
            if not sep:
                if index >= len(args):
                    self.usage_die(f"{arg} needs a value", "PK104",
                                   [fix_hint(f"{arg}=VALUE    ({FLAG_SPELLING[flag]})")])
                value = args[index]
                index += 1
            self.set_value_flag(flag, value)

    @staticmethod
    def joined(args: List[str]) -> List[str]:
        """PowerShell gives a program '-DSIZE=1.5' as '-DSIZE=1' and '.5'."""
        whole: List[str] = []
        for index, arg in enumerate(args):
            if arg == "--":
                return whole + args[index:]
            if whole and re.fullmatch(r"-[DO]\w+=.*", whole[-1]) and re.match(r"\.[^./\\]", arg):
                whole[-1] += arg
            else:
                whole.append(arg)
        return whole

    def unknown_flag(self, arg: str) -> None:
        name, sep, value = arg.partition("=")
        types = ["--debug", "--release", "--relwithdebinfo", "--minsizerel"] if self.flag_ok("type") and not sep else []
        spelled = [part.split("=", 1)[0] for flag in COMMAND_FLAGS.get(self.cmd, [])
                   for part in FLAG_SPELLING[flag].replace(",", " ").split() if part.startswith("--")]
        right = problems.closest(name.lower(), [*types, *spelled])
        fixes = []
        if right in types:  # cargo's --release
            fixes = [fix_run(self.corrected(arg, right[2:]), "the build type is a word of its own", rerun=False)]
        elif right:
            fixes = [fix_run(self.corrected(arg, right + sep + value), f"{right}, not {name}", rerun=False)]
        self.usage_die(f"unknown flag '{arg}'", "PK102", fixes)

    def bad_value(self, message: str, wrong: str, choices: Sequence[str]) -> None:
        right = problems.closest(wrong.lower(), choices)
        fixes = [fix_run(self.corrected(wrong, right), f"{right}, not {wrong}", rerun=False)] if right else []
        self.usage_die(message, "PK105", fixes)

    def typed_path(self, path: str) -> str:
        """A path as it was typed: '~/x' (bash leaves it like that after an '='),
        or relative to the folder pk was started in."""
        path = os.path.expanduser(path)
        return path if os.path.isabs(path) or self.same_folder(self.orig_pwd) else os.path.join(self.orig_pwd, path)

    def set_value_flag(self, flag: str, value: str) -> None:
        if flag == "type":
            build_type = parse_type(value)
            if not build_type:
                self.bad_value(f"unknown build type '{value}': Debug, Release, RelWithDebInfo or MinSizeRel",
                               value, ["debug", "release", "relwithdebinfo", "minsizerel"])
            self.type = build_type or ""
        elif flag == "cross":
            self.cross = value
        elif flag == "toolchain":
            value = value.strip()
            self.compiler_name = os.path.abspath(self.typed_path(value)) if os.path.dirname(value) else value
            self.compiler_asked = True
        elif flag == "generator":
            generator = generators.resolve(value)
            if not generator:
                self.bad_value(f"unknown generator '{value}': {', '.join(generators.known())}, or an alias "
                               "(make, mingw, msys, multi, nmake, xcode, vs)", value,
                               [name.lower() for name in generators.known()] + list(generators.ALIASES))
            self.generator = generator or ""
        elif flag == "variant":
            if not value or "/" in value or "\\" in value or " " in value:
                self.usage_die("variant names are one word without '/'", "PK105")
            self.variant = value
        elif flag == "sanitize":
            self.add_option("SANITIZE", value)
        elif flag == "lib":
            kinds = {"static": "STATIC", "shared": "SHARED", "both": "STATIC+SHARED",
                     "static+shared": "STATIC+SHARED", "none": "NONE"}
            if value.lower() not in kinds:
                self.bad_value(f"--lib takes static, shared, both or none, not '{value}'", value, list(kinds))
            self.add_option("LIBRARY_TYPE", kinds[value.lower()])
        elif flag in ("option", "define"):
            if "=" not in value:
                self.usage_die(f"{'-O' if flag == 'option' else '-D'} takes NAME=VALUE, got '{value}'", "PK105")
            if flag == "option":
                name, _, option_value = value.partition("=")
                self.add_option(name, option_value)
            else:
                self.config_defs.append(value)
        elif flag == "jobs":
            if not value.isdigit():
                self.usage_die(f"--jobs takes a number, not '{value}'", "PK105")
            self.jobs = value
        elif flag == "target":
            self.targets.append(value)
        elif flag == "with":
            self.under = shlex.split(value, posix=os.name != "nt")
        elif flag == "min":
            if not re.fullmatch(r"[0-9]{1,3}(?:\.[0-9]+)?%?", value) or float(value.rstrip("%")) > 100:
                self.usage_die(f"--min takes a percentage, not '{value}'", "PK105")
            self.least = float(value.rstrip("%"))
        elif flag == "time":
            given = re.fullmatch(r"([1-9][0-9]*)(s|m|h|)", value.lower())
            if not given:
                self.usage_die(f"--time takes seconds, or 5m, or 2h, not '{value}'", "PK105")
            self.seconds = int(given.group(1)) * {"m": 60, "h": 3600}.get(given.group(2), 1)
        elif flag in ("save", "compare", "report"):
            if not value:
                self.usage_die(f"--{flag} takes a file", "PK104")
            self.as_typed[flag] = value
            setattr(self, {"save": "save_to", "compare": "compare_with", "report": "report_to"}[flag],
                    self.typed_path(value))
        elif flag == "limit":
            if not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?%?", value):
                self.usage_die(f"--limit takes a percentage, not '{value}'", "PK105")
            self.limit = float(value.rstrip("%"))
        elif flag in ("output", "licenses", "shipped"):
            if not value.strip():
                self.usage_die(f"--{flag} takes a {'folder' if flag == 'shipped' else 'file'}", "PK104")
            setattr(self, {"output": "sbom_file", "licenses": "licenses_file", "shipped": "shipped_dir"}[flag],
                    self.typed_path(value))
        else:
            if flag == "prefix" or (flag == "from" and "://" not in value and not re.search(r"@.*:", value)):
                value = self.typed_path(value)
            setattr(self, {"filter": "filter", "label": "label", "prefix": "prefix_dir",
                           "from": "sync_from", "branch": "sync_branch", "base": "sync_base"}[flag], value)

    def preset_dirs(self, preset: str) -> Optional[Tuple[str, str]]:
        answer = preset_query("dirs", preset)
        if not answer or answer == ("missing",):
            return None
        binary = next((line[len("binary|"):] for line in answer if line.startswith("binary|")), "")
        toolchain = next((line[len("toolchain|"):] for line in answer if line.startswith("toolchain|")), "")
        return binary, toolchain

    def cross_names(self) -> List[str]:
        """The cross targets: a profile, and presets of its name."""
        folder = self.layout.path(self.root, "profiles")
        there = os.listdir(folder) if os.path.isdir(folder) else []
        found = {self.naming.cross(name, "Debug"): name for name in there
                 if name not in (self.native_profile, standards.PROFILE_NAME) and not name.startswith(("ci-", "."))}
        return [found[preset] for preset in preset_query("configure-presets") if preset in found]

    def native_preset(self, build_type: str) -> str:
        """The preset of a native build: where names have the system or the compiler in them, this machine's."""
        return self.naming.native(build_type, self.machine() if self.naming.machines else None)

    def machine(self) -> presets.Machine:
        return targets.machine(compiler=self.machine_compiler() if self.naming.compilers else "-")

    def machine_compiler(self) -> str:
        """gcc, clang, msvc, ...: the compiler asked for, or the one that builds when none is."""
        if generators.is_visual_studio(self.generator):
            return "clang-cl" if toolchains.msvc_family(self.compiler_name) == "clang-cl" else "msvc"
        name = self.compiler_name or self.default_toolchain
        kind = toolchains.msvc_family(name) if name not in ("", "auto") else self.compiler_in_use()[1]
        if not kind:
            word = re.search(r"clang|gcc", os.path.basename(name))
            kind = word.group() if word else "clang" if "clang" in capture([name, "--version"])[1].lower() else "gcc"
        return {"apple-clang": "clang", "intel-cl": "intel"}.get(kind, kind)

    @property
    def emulator(self) -> emulators.Emulator:
        """What runs the programs of the cross target here."""
        if self._emulator is None:
            known = targets.cross(self.cross, self.root)
            if known is None and self.emulator_conf:
                known = crosses.find("x86_64-linux-gnu")  # only for its type: PK_EMULATOR says it all
            folder = os.path.join(self.root, "build", "pk-emulators")
            self._emulator = emulators.find(known, self.emulator_conf, folder) if known else emulators.Emulator(
                [], "", False, f"pk doesn't know what kind of machine {self.cross} is", [fix_hint(emulators.GIVEN)])
        return self._emulator

    def app_names(self) -> List[str]:
        return self.names_of("apps", "app")

    def library_names(self) -> List[str]:
        return self.names_of("headers", "library")

    def names_of(self, part: str, kind: str) -> List[str]:
        """The apps or libraries: the folders they have, and where the tree
        gives them none, what CMakeLists.txt calls them."""
        if not self.layout.has(part):
            return []
        if not self.layout.flat(part):
            return self.layout.names(self.root, part)
        from .treecmd import create_calls, read_file

        folders = dict.fromkeys([self.root, self.layout.path(self.root, "sources"), self.layout.path(self.root, part)])
        files = [os.path.join(folder, "CMakeLists.txt") for folder in folders]
        return sorted({call.name for path in files if os.path.isfile(path) for call in create_calls(read_file(path))
                       if call.kind == kind and "$" not in call.name})

    def tool_fixes(self, tool: str, version: str = "") -> List[Dict[str, object]]:
        """How to get a tool here: the system's package, and for cmake, ninja
        and conan also Python's. Few systems have a conan package, and a cmake
        older than `version` is often the newest they have."""
        name = "cmake" if tool == "ctest" else tool
        fixes: List[Dict[str, object]] = []
        if name in ("cmake", "ninja", "conan"):
            argv = tools.python_install(name)
            if argv:
                fixes.append(fix_run(argv, f"installs {name}" + (f" ({version} or newer)" if version else "")))
            elif name == "conan" or tools.has_wheels():
                fixes.append(fix_hint(f"{systems.hint('pipx')} && pipx install {name}"))
        return fixes if fixes and (version or name == "conan") else [self.install_fix(tool), *fixes]

    def check_cmake(self) -> None:
        path = tools.find("cmake")
        if not path:
            self.die("cmake is not on PATH" if tools.where("cmake") == "not found" else tools.where("cmake"),
                     "PK300" if tools.where("cmake") == "not found" else "PK303",
                     fixes=self.tool_fixes("cmake") if tools.where("cmake") == "not found" else [])
        old = tools.too_old("cmake")
        if old:
            wanted = spelled(self.cmake_needed)
            self.die(f"the project needs CMake {wanted} or newer, and this one is {spelled(old)}", "PK502",
                     f"{path} is the newest one pk found, on PATH and where installers put it",
                     self.tool_fixes("cmake", wanted))

    def select(self) -> None:
        unbuildable = project_names.path_problem(self.root)
        if unbuildable:
            self.die(unbuildable, "PK214", fixes=[fix_hint(fix) for fix in project_names.path_fixes(self.root)])
        broken = managers.broken(self.root)
        if broken:
            self.die(broken, "PK414")
        self.check_cmake()
        if not self.type:
            build_type = parse_type(self.default_type)
            if not build_type:
                self.die(f"PK_DEFAULT_TYPE='{self.default_type}' is not a build type", "PK202",
                         fixes=[fix_hint(f"set PK_DEFAULT_TYPE=Debug in {self.layout.rel('helpers', 'pk/pk.conf')}")])
            self.type = build_type or ""
        self.type_lower = self.type.lower()

        if self.cross:
            self.require_target()
            self.preset = self.naming.cross(self.cross, self.type)
        else:
            if self.naming.compilers and not self.compiler_name:
                self.compiler_name = self.last_toolchain()
            self.preset = self.native_preset(self.type)

        dirs = self.preset_dirs(self.preset)
        if dirs is None:
            add = ["pk", "presets", "add", *([f"--toolchain={self.compiler_name}"] if self.compiler_name else [])]
            self.die(f"CMakePresets.json has no configure preset '{self.preset}'", "PK204",
                     fixes=[fix_run(add, "adds this machine's")] if self.naming.machines and not self.cross else [])
            return
        if self.naming.compilers and self.compiler_asked and not self.cross and not self.dry_run:
            self.keep_toolchain()
        self.tree, self.toolchain = dirs
        if self.variant:
            self.tree = f"{self.tree}-{self.variant}"
        self.tree_generator = cache_get(self.tree, "CMAKE_GENERATOR") or ""
        self.generator = (self.generator or self.tree_generator
                          or generators.preset_generator(self.root, self.preset) or "Ninja")
        self.multi_config = generators.is_multi(self.generator)
        self.choose_compilers()
        self.platform_label = f"cross {self.cross}" if self.cross else "native"
        self.deps_toolchain = self.managers_toolchain()
        if self.cross:
            self.cross_managers()
        self.runtime_path()
        if self.deps_toolchain != "conan":
            self.check_presets_toolchain()
            if self.deps_toolchain == "vcpkg" or self.plan.uses("vcpkg"):
                self.setup_vcpkg()
            self.conan_dir = self.tree
            return
        if not self.toolchain:
            self.die(f"preset '{self.preset}' has no toolchainFile, pk needs Conan's", "PK204",
                     fixes=[fix_run(["pk", "dep", "switch"], "give the presets the toolchain deps.json needs")])
        self.conan_dir = os.path.dirname(os.path.dirname(self.toolchain))
        self.platform_label = f"cross {self.cross}" if self.cross else "native"

    def require_target(self) -> None:
        """--cross=NAME is one of this project's targets."""
        if self.cross.startswith("cross-"):
            self.cross = self.cross[len("cross-"):]
        if not os.path.isfile(self.layout.path(self.root, "profiles", self.cross)):
            names = self.cross_names()
            right = problems.closest(self.cross, names)
            fixes = [fix_run(["pk", "cross", "add", self.cross], "makes its profile, toolchain file and presets")] \
                if crosses.find(self.cross) else \
                [fix_run(self.corrected(self.cross, right), f"{right}, not {self.cross}", rerun=False)] if right else \
                [fix_run(["pk", "cross", "add", name], f"adds {name}") for name in crosses.suggestions(self.cross)[:2]]
            self.die(f"no cross target '{self.cross}' (no {self.layout.rel('profiles', self.cross)})", "PK203",
                     f"cross targets here: {' '.join(names) or 'none'}", fixes, status=2)

    def require_cross_compiler(self) -> None:
        known = crosses.find(self.cross)
        missing = targets.missing_compiler(f"cross-{self.cross}", known.compiler) if known and not self.dry_run else ""
        if known and missing and not os.environ.get("CONAN_HOST_TOOLCHAIN"):
            self.die(f"{self.cross} can't be built here: {missing}", "PK300",
                     fixes=[fix_hint(systems.cross_hint(known))], docs=["kit:PK.md#cross-targets"])

    def last_toolchain(self) -> str:
        """The --toolchain given last: with one tree for each compiler, no tree can remember it."""
        try:
            with open(LAST_TOOLCHAIN, encoding="utf-8", errors="surrogateescape") as file:
                return file.read().strip()
        except OSError:
            return ""

    def keep_toolchain(self) -> None:
        with contextlib.suppress(OSError):
            os.makedirs("build", exist_ok=True)
            with open(LAST_TOOLCHAIN, "w", encoding="utf-8", errors="surrogateescape", newline="\n") as file:
                file.write(f"{self.compiler_name if self.compiler_name != 'auto' else ''}\n")

    def managers_toolchain(self) -> str:
        """The toolchain deps.json's managers need: conan, vcpkg or ''."""
        try:
            return self.plan.toolchain
        except managers.ManagerError as error:
            self.die(str(error).split("; move")[0], "PK412",
                     fixes=[fix_hint(f"{self.self_name} dep set NAME --manager MANAGER    (for one side's packages)"),
                            fix_hint(f"{self.self_name} dep ls    (where every package comes from)")],
                     docs=["kit:PK_DEP.md#mixing-managers"])
            return ""

    def cross_managers(self) -> None:
        """Cross builds take Conan's cross toolchain, also where no package is
        on Conan; packages from a manager that builds for this machine can't
        go in them."""
        native = [f"{name} ({manager})" for name, manager in self.plan.of.items()
                  if manager in ("vcpkg", "conda", "spack", "xrepo")]
        recipe = os.path.isfile(self.layout.path(self.root, "recipe"))
        if native or not recipe:
            why = f"packages from this machine's managers: {', '.join(native)}" if native else \
                f"this project has no {self.layout.rel('recipe')} it comes from"
            self.die(f"cross builds need Conan's cross toolchain, and {why}", "PK301",
                     why="Conan, fetch, cpm and system packages go in a cross build; vcpkg, conda, spack and "
                         "xrepo ones are built for this machine" if native else "",
                     fixes=[fix_run(["pk", "dep", "switch", "conan"], "move the project to Conan", rerun=False)],
                     docs=["kit:PK_DEP.md#mixing-managers"], status=2)
        self.require_cross_compiler()
        self.deps_toolchain = "conan"

    def check_presets_toolchain(self) -> None:
        """The native presets have the toolchain the managers need (conan's is
        checked from the preset itself)."""
        presets = os.path.join(self.root, "CMakePresets.json")
        have = managers.presets_toolchain(presets)
        if have != self.deps_toolchain and os.path.isfile(presets):
            wanted = f"{self.deps_toolchain}'s" if self.deps_toolchain else "none"
            now = f"{have}'s toolchain" if have else "no toolchain"
            self.die(f"CMakePresets.json's native presets have {now}, and deps.json's packages need {wanted}", "PK204",
                     fixes=[fix_run(["pk", "dep", "switch"], "give the presets the toolchain deps.json needs")])

    def setup_vcpkg(self) -> None:
        """VCPKG_ROOT for the presets' toolchain file, found where vcpkg is."""
        root, why = managers.find_vcpkg_root()
        if not root:
            home = "C:/vcpkg" if os.name == "nt" else "~/vcpkg"
            script = "bootstrap-vcpkg.bat" if os.name == "nt" else "bootstrap-vcpkg.sh"
            self.die(f"packages on vcpkg, and no vcpkg here ({why})", "PK300",
                     why="pk looks at PK_VCPKG_ROOT, VCPKG_ROOT, the vcpkg program on PATH, "
                         f"VCPKG_INSTALLATION_ROOT and {', '.join(managers.vcpkg_places()[:3])}",
                     fixes=[*([fix_hint(f"unset {why.split('=')[0]}    (pk then looks for vcpkg itself)")]
                              if why.startswith(("VCPKG_ROOT=", "PK_VCPKG_ROOT=")) else []),
                            fix_hint(f"git clone https://github.com/microsoft/vcpkg.git {home} && {home}/{script}"),
                            fix_hint("or set VCPKG_ROOT to the vcpkg you have")],
                     docs=["kit:PK_DEP.md#vcpkg"])
            return
        os.environ["VCPKG_ROOT"] = root

    def runtime_path(self) -> None:
        """A conda environment's DLLs on PATH (Windows finds DLLs on PATH only),
        for the tests and programs pk runs."""
        if os.name != "nt" or not self.plan.uses("conda"):
            return
        folder = managers.conda_lib_dir(os.path.join(self.root, managers.CONDA_PREFIX))
        paths = os.environ.get("PATH", "").split(os.pathsep)
        if folder not in paths:
            os.environ["PATH"] = os.pathsep.join([folder, *paths])

    def vcpkg_triplet(self) -> str:
        """The triplet MinGW (MSYS2) builds need: vcpkg's own default on Windows
        is MSVC's. '' leaves it to vcpkg."""
        if os.name != "nt" or os.environ.get("VCPKG_DEFAULT_TRIPLET"):
            return ""
        msystem = os.environ.get("MSYSTEM", "").upper()
        kind = os.environ.get("PK_CC_KIND", "")
        if kind in toolchains.MSVC_KINDS:
            return ""  # vcpkg's own Windows default is MSVC's
        if msystem in ("MINGW64", "UCRT64", "CLANG64", "CLANGARM64") or kind == "gcc":
            arch = "arm64" if msystem == "CLANGARM64" or host_arch() in ("armv8", "arm64", "aarch64") else "x64"
            return f"{arch}-mingw-dynamic"
        return ""

    def choose_compilers(self) -> None:
        """--toolchain, else the tree's remembered one, else the project's or
        your default; 'auto' (or nothing) leaves it to detection. MSVC, clang-cl
        and icx on Windows (and NMake) get Visual Studio's environment; the
        Visual Studio generators pick their compiler themselves."""
        own = any(re.match(r"CMAKE_(C|CXX)_COMPILER[:=]", given) for given in self.config_defs)
        remembered = cache_get(self.tree, "PK_TOOLCHAIN")
        name = self.compiler_name or remembered or self.default_toolchain or (
            "msvc" if not own and self.only_visual_studio() else "")
        source = f"--toolchain={name}" if self.compiler_name else f"{self.tree}'s toolchain, {name}" if remembered \
            else f"PK_TOOLCHAIN={name} in {self.layout.rel('helpers')}/pk/pk.conf" if self.project_toolchain \
            else f"build.toolchain={name} in ~/.pk/config"
        self.compiler_name = "" if name == "auto" else name
        for key in ("PK_CC", "PK_CXX", "PK_CC_KIND", "PK_MSVC_TOOLSET"):
            os.environ.pop(key, None)
        self.compilers = None
        family = toolchains.msvc_family(self.compiler_name) if self.compiler_name else ""
        visual_studio = generators.is_visual_studio(self.generator)
        if visual_studio and self.compiler_name and family not in ("msvc", "clang-cl"):
            self.die(f"the {self.generator} generator builds with MSVC or clang-cl, not {self.compiler_name}",
                     "PK300", fixes=[fix_hint(f"{self.self_name} build --toolchain=msvc    (or clang-cl)"),
                                     fix_hint(f"{self.self_name} build -G ninja --toolchain={self.compiler_name}")],
                     docs=["kit:PK.md#compilers-on-windows"])
        if self.generator == "Xcode" and self.compiler_name:
            self.die(f"the Xcode generator builds with Xcode's clang, not {self.compiler_name}", "PK300",
                     fixes=[fix_hint(f"{self.self_name} build --toolchain=auto"),
                            fix_hint(f"{self.self_name} build -G ninja --toolchain={self.compiler_name}")],
                     docs=["kit:PK.md#compilers-on-windows"])
        nmake = self.generator == "NMake Makefiles"
        if nmake and self.compiler_name and family not in ("msvc", "clang-cl", "intel-cl"):
            self.die(f"NMake builds with MSVC-style compilers (msvc, clang-cl, icx), not {self.compiler_name}",
                     "PK300", fixes=[fix_hint(f"{self.self_name} build --toolchain=msvc")],
                     docs=["kit:PK.md#compilers-on-windows"])
        if os.name == "nt" and not visual_studio and (family in toolchains.MSVC_KINDS or nmake):
            self.load_msvc_env()
        if visual_studio:
            # MSBuild finds its own compiler; Conan builds the dependencies for its ABI
            os.environ["PK_CC_KIND"] = "clang-cl" if family == "clang-cl" else "msvc"
            if family != "clang-cl":
                return
        elif not self.compiler_name and nmake:
            os.environ["PK_CC_KIND"] = "msvc"
            return
        wanted = self.compiler_name or (
            "" if own else toolchains.windows_default(os.name == "nt", os.environ, tools.yours))
        if not wanted:
            return
        try:
            self.compilers = toolchains.resolve(wanted)
        except toolchains.ToolchainError as error:
            family_name = os.path.basename(self.compiler_name).split("-")[0]
            install = [self.install_fix(family_name)] if family_name in ("gcc", "clang") else \
                [fix_hint(f"install {self.compiler_name}, or give its path: --toolchain=/path/to/its/cc")]
            self.die(f"{source}: {error}", "PK300",
                     fixes=[*install, fix_hint(f"{self.self_name} build --toolchain=auto    (the detected compiler)")]
                     + ([fix_hint("pk config unset build.toolchain    (for every project)")]
                        if source.startswith("build.") else []),
                     docs=["kit:PK.md#compilers-on-windows"] if family else [])
            return
        text = "" if self.compilers.kind else capture([self.compilers.cc, "--version"])[1]
        kind = toolchains.kind_of(self.compilers, text)
        os.environ.update(PK_CC=self.compilers.cc, PK_CXX=self.compilers.cxx, PK_CC_KIND=kind)
        if kind in ("clang-cl", "intel-cl") and msvc.toolset_version():
            os.environ["PK_MSVC_TOOLSET"] = msvc.toolset_version()

    @staticmethod
    def only_visual_studio() -> bool:
        """Whether Visual Studio is here and no compiler on PATH: PowerShell and
        cmd don't have its cl there, so CMake would find none."""
        return os.name == "nt" and not any(os.environ.get(name) for name in ("MSYSTEM", "CC", "CXX")) \
            and not any(tools.yours(tool) for tool in ("gcc", "clang", "cl")) and bool(msvc.installations())

    def load_msvc_env(self) -> None:
        """Visual Studio's C++ environment (vcvarsall.bat), unless it's there."""
        try:
            env, batch = msvc.environment(self.root)
        except msvc.MsvcError as error:
            self.die(f"Visual Studio's C++ tools: {error}", "PK300",
                     why="cl, clang-cl, icx and nmake need the environment Visual Studio's vcvarsall.bat sets; "
                         "pk looks for Visual Studio with vswhere (PK_VS_PATH names one)",
                     fixes=[fix_hint("install Visual Studio or its Build Tools with the 'Desktop development "
                                     "with C++' workload"),
                            fix_hint("or run pk from a Developer Command Prompt")],
                     docs=["https://visualstudio.microsoft.com/downloads/", "kit:PK.md#compilers-on-windows"])
            return
        if env:
            msvc.apply(env)
            self.info(f"Visual Studio's environment: {batch} {msvc.arch()}")

    @property
    def pass_compilers(self) -> bool:
        """Whether CMake gets the compilers: not with the Visual Studio and
        Xcode generators, which pick their own (clang-cl: the ClangCL toolset)."""
        return bool(self.compilers) and not generators.is_visual_studio(self.generator) \
            and self.generator != "Xcode"

    def generator_toolset(self) -> str:
        if generators.is_visual_studio(self.generator) and os.environ.get("PK_CC_KIND") == "clang-cl":
            return "ClangCL"
        return ""

    def banner(self) -> None:
        tests_now = cache_get(self.tree, f"{self.prefix}_BUILD_TESTS")
        line = (f"{C.bold}{self.project}{C.reset}  {self.cmd}  {C.bold}{self.type}{C.reset}  "
                f"{self.platform_label}  tree {self.tree}")
        if tests_now:
            line += f"  (tests {normalize_value(tests_now)})"
        if self.generator != "Ninja":
            line += f"  [{self.generator}]"
        if self.compilers:
            line += f"  [{self.compiler_name or os.path.basename(self.compilers.cc)}]"
        out(line)

    def deps_key(self, host_profile: str) -> str:
        picked = os.environ.get("PK_CC")
        checksum = zlib.crc32(f"{picked}|{os.environ.get('PK_CXX', '')}".encode()) if picked else 0
        if os.environ.get("PK_CC_KIND"):  # the Visual Studio generators: MSVC's ABI with no PK_CC
            checksum = zlib.crc32(os.environ["PK_CC_KIND"].encode(), checksum)
        if os.environ.get("PK_CMAKE_VERSION"):
            checksum = zlib.crc32(os.environ["PK_CMAKE_VERSION"].encode(), checksum)
        for name in (self.layout.rel("recipe"), "conanfile.txt", self.layout.rel("deps"), self.layout.rel("lock"),
                     self.layout.rel("profiles", self.native_profile),
                     self.layout.rel("profiles", standards.PROFILE_NAME), host_profile):
            if name and os.path.isfile(name):
                with open(name, "rb") as file:
                    checksum = zlib.crc32(file.read(), checksum)
        if self.local and self.local.conan:
            checksum = zlib.crc32(self.local.key(self, self.cross if host_profile else "").encode("utf-8", "replace"),
                                  checksum)
        return str(checksum)

    def deps_current(self, conan_dir: str, toolchain: str, host_profile: str,
                     want_tests: bool) -> Tuple[bool, str]:
        if not os.path.isfile(toolchain):
            return False, "not installed yet"
        key = stamp_get(conan_dir, "key")
        if key is None:
            return False, "installed outside pk, reinstalling once"
        root = stamp_get(conan_dir, "root")
        if root and not self.same_folder(root):
            return False, f"the project moved here from {root}"
        if key != self.deps_key(host_profile):
            here = ", ".join(self.local.conan) if self.local else ""
            if here != (stamp_get(conan_dir, "workspace") or ""):
                return False, f"{here or 'nothing'} from the workspace now"
            return False, "conanfile.py, deps.json, conan.lock or a profile changed"
        if want_tests and stamp_get(conan_dir, "tests") != "1":
            return False, "tests need Catch2, the last install skipped it"
        return True, "up to date"

    def ensure_deps(self, build_type: str, cross: str, conan_dir: str, toolchain: str,
                    want_tests: bool) -> None:
        for manager in self.plan.managers:
            if manager == "conan":
                continue
            names = self.plan.names(manager)
            where = f"deps.json \"manager\": \"{manager}\"" if len(self.plan.managers) == 1 else ", ".join(names)
            self.info(f"deps {build_type}: {managers.MEANING[manager]} ({where})")
        if self.plan.uses("vcpkg"):
            self.write_vcpkg_json()
        if self.plan.uses("conda"):
            self.ensure_conda()
        if self.plan.uses("spack"):
            self.ensure_spack()
        if "conan" not in self.plan.managers and not cross:  # with no package too: its toolchain
            return
        self.old_conanfile_warning()
        host_profile = self.layout.rel("profiles", cross) if cross else ""
        label = f"cross {cross}" if cross else "native"
        want_tests = want_tests and (not cross or self.emulator.works)

        current, why = self.deps_current(conan_dir, toolchain, host_profile, want_tests)
        if current and not self.update:
            self.info(f"deps {build_type} ({label}): up to date")
            return
        if self.update:
            why = "--update given"
        heading = f"deps {build_type} ({label}): {why}"
        if not self.dry_run:
            self.require_tools("conan")
            if conan_default_profile():
                self.info("made Conan's default profile, as 'conan profile detect' does")

        local = self.local if self.local and self.local.conan else None
        unpinned = [name for name in self.unpinned_packages() if not local or name not in local.conan]
        if unpinned and not self.dry_run:
            self.info(f"conan.lock doesn't pin {', '.join(unpinned)} yet: {self.self_name} dep lock")
            if self.deps_tool(["lock"]) != 0:
                self.die(f"conan.lock could not pin {', '.join(unpinned)}", "PK404",
                         fixes=[fix_run(["pk", "dep", "lock"], "try again (it needs the Conan remote)")])

        args = [f"--build_type={build_type}"]
        if os.path.isfile(self.layout.rel("profiles", self.native_profile)):
            args.append(f"--profile={self.native_profile}")
        if cross:
            args.append(f"--host-profile={cross}")
        args += ["--", *self.conan_flags(want_tests)]
        if self.verbose:
            args.append("-vvv")
        env = None
        if local:
            folder = f"{workspace.FOLDER}/{os.path.relpath(conan_dir, 'build').replace(os.sep, '-')}"
            args += [f"--lockfile={folder}/conan.lock", "--lockfile-partial"]
            if not self.dry_run:
                env = dict(child_env(), CONAN_HOME=self.of_workspace(lambda: local.conan_home(self, folder, cross)))
                local.lockfile(folder)
        if self.cmd == "deps":
            args += self.extra

        results = []

        def conan(argv: List[str]) -> int:
            results.append(self.runner.run(argv, heading, "conan", f"{os.path.basename(self.tree)}.deps", env=env))
            return results[-1].status

        if self.dry_run:
            self.package_tool(["install", "--dry-run", *args], conan)
            self.deps_changed = True
            return
        if self.package_tool(["install", *args], conan) != 0:
            message = f"conan install failed for {build_type} ({label})"
            if not results:
                self.die(message, "PK400")
            profiles = [self.layout.rel("profiles", self.native_profile)] + ([host_profile] if host_profile else [])
            self.step_failed("deps", "conan", results[-1], message, profiles=profiles)
        with open(os.path.join(conan_dir, STAMP_NAME), "w", encoding="utf-8", errors="surrogateescape",
                  newline="\n") as file:
            file.write(f"key={self.deps_key(host_profile)}\ntests={1 if want_tests else 0}\nroot={self.root}\n"
                       + (f"workspace={', '.join(local.conan)}\n" if local else ""))
        self.deps_changed = True

    def write_vcpkg_json(self) -> None:
        settings = self.plan.data.get("vcpkg") if isinstance(self.plan.data.get("vcpkg"), dict) else {}
        root = os.environ.get("VCPKG_ROOT", "")
        if not settings.get("baseline") and root and not managers.vcpkg_has_ports(root):
            self.die(f"this vcpkg ({root}) has no ports of its own, so vcpkg.json needs a baseline, and deps.json "
                     "has none", "PK413",
                     why="Visual Studio's vcpkg (and the one-line installer's) take every port from the registry, "
                         "at the commit deps.json's \"vcpkg\": {\"baseline\": ...} names",
                     fixes=[fix_run(["pk", "dep", "switch"], "write the registry's newest commit as the baseline"),
                            fix_hint("or set \"vcpkg\": {\"baseline\": \"<40-hex commit>\"} in deps.json")],
                     docs=["kit:PK_DEP.md#vcpkg"])
            return
        try:
            written = managers.write_vcpkg_json(self.root, self.plan.data) if not self.dry_run else None
        except managers.EditedError as error:
            self.die(str(error), "PK413", fixes=[fix_hint(fix) for fix in managers.edited_fixes(error)],
                     docs=["kit:PK_DEP.md#vcpkg"])
            return
        except managers.ManagerError as error:
            self.die(str(error), "PK413", fixes=[fix_hint("move vcpkg.json's dependencies into deps.json, then "
                                                           "delete it")], docs=["kit:PK_DEP.md#vcpkg"])
            return
        if written:
            self.info("wrote vcpkg.json from deps.json")
            self.deps_changed = True

    def manager_spec_die(self, error: Exception) -> None:
        self.die(str(error), "PK413",
                 fixes=[fix_hint(f"{self.self_name} dep check    (every entry a manager can't use)")],
                 docs=["kit:PK_DEP.md#package-managers"])

    def stamp_matches(self, path: str, key: str) -> bool:
        try:
            with open(path, encoding="utf-8", errors="surrogateescape") as file:
                return file.read().strip() == key
        except OSError:
            return False

    def ensure_conda(self) -> None:
        """build/conda: a conda environment with deps.json's packages on conda,
        made again (from scratch) when they change."""
        prefix = os.path.join(self.root, managers.CONDA_PREFIX)
        try:
            channels, specs = managers.conda_request(self.plan.data)
        except managers.ManagerError as error:
            self.manager_spec_die(error)
            return
        key = str(zlib.crc32(json.dumps([channels, specs]).encode()))
        stamp = os.path.join(prefix, ".pk-conda")
        if os.path.isdir(os.path.join(prefix, "conda-meta")) and self.stamp_matches(stamp, key) and not self.update:
            self.info(f"deps conda: up to date ({managers.CONDA_PREFIX.replace(os.sep, '/')})")
            return
        tool, kind = managers.find_conda()
        if not tool:
            fixes = [fix_hint("brew install micromamba")] if host_platform() == "macos" else []
            fixes.append(fix_hint("Invoke-Expression ((Invoke-WebRequest -Uri https://micro.mamba.pm/install.ps1)"
                                  ".Content)    (PowerShell)" if os.name == "nt" else
                                  "\"${SHELL}\" <(curl -L micro.mamba.pm/install.sh)    (micromamba)"))
            fixes.append(fix_hint("or set PK_CONDA to the micromamba, mamba or conda you have"))
            self.die(f"packages on conda, and no micromamba, mamba or conda here ({kind})", "PK300", fixes=fixes,
                     docs=["https://mamba.readthedocs.io/en/latest/installation/micromamba-installation.html",
                           "kit:PK_DEP.md#conda"])
            return
        args = [tool, "create", "--yes", "--prefix", prefix]
        if kind != "micromamba":
            args.append("--override-channels")  # no 'defaults' channel unless deps.json names it
        for channel in channels:
            args += ["--channel", channel]
        args += specs
        if self.dry_run:
            self.show(args)
            return
        if os.path.isdir(prefix):
            shutil.rmtree(prefix)
        result = self.runner.run(args, f"deps conda: {' '.join(specs)}", kind, "conda.deps")
        if result.status:
            where = managers.CONDA_PREFIX.replace(os.sep, "/")
            self.step_failed("deps", kind, result, f"{kind} could not make {where}")
        with open(stamp, "w", encoding="utf-8", errors="surrogateescape", newline="\n") as file:
            file.write(key + "\n")
        self.deps_changed = True

    def ensure_spack(self) -> None:
        """build/spack: a Spack environment with deps.json's packages on spack,
        viewed in build/spack/view."""
        env_dir = os.path.join(self.root, managers.SPACK_ENV)
        view = os.path.join(env_dir, managers.SPACK_VIEW)
        try:
            text = managers.spack_yaml(self.plan.data, os.path.abspath(view), managers.spack_externals())
        except managers.ManagerError as error:
            self.manager_spec_die(error)
            return
        key = str(zlib.crc32(text.encode()))
        stamp = os.path.join(env_dir, ".pk-spack")
        if os.path.isdir(view) and self.stamp_matches(stamp, key) and not self.update:
            self.info(f"deps spack: up to date ({managers.SPACK_ENV.replace(os.sep, '/')})")
            return
        spack, why = managers.find_spack()
        if not spack:
            self.die(f"packages on spack, and no spack here ({why})", "PK300",
                     fixes=[fix_hint("git clone --depth=2 https://github.com/spack/spack.git ~/spack"),
                            fix_hint("or set PK_SPACK to the spack you have")],
                     docs=["https://spack.readthedocs.io/en/latest/getting_started.html", "kit:PK_DEP.md#spack"])
            return
        steps = [[spack, "-D", env_dir, "concretize", "--force"], [spack, "-D", env_dir, "install"]]
        if self.dry_run:
            for argv in steps:
                self.show(argv)
            return
        os.makedirs(env_dir, exist_ok=True)
        with open(os.path.join(env_dir, "spack.yaml"), "w", encoding="utf-8", newline="\n") as file:
            file.write(text)
        for argv in steps:
            result = self.runner.run(argv, f"deps spack: {argv[3]}", "spack", "spack.deps")
            if result.status:
                self.step_failed("deps", "spack", result, f"spack {argv[3]} failed")
        with open(stamp, "w", encoding="utf-8", errors="surrogateescape", newline="\n") as file:
            file.write(key + "\n")
        self.deps_changed = True

    def old_conanfile_warning(self) -> None:
        others = [name for name, manager in self.plan.of.items() if manager != "conan"]
        if others and not managers.conanfile_filters(self.root):
            self.warn(f"conanfile.py installs every deps.json package with Conan, {', '.join(others)} too: "
                      "give it the template's _pk_deps(), which keeps the packages on Conan (PK_DEP.md, "
                      "'Mixing managers')")

    def standards_settings(self) -> List[str]:
        """The project's standards for Conan where its settings don't have them: MSVC's C23 and
        C++26 are the one before there, and pk_project_setup() takes the project's own again when
        CMake has a flag for it. For icx the native profile can't include profiles/standards
        (intel-cc has no compiler.cstd)."""
        kind = os.environ.get("PK_CC_KIND", "")
        wanted, _source = standards.current(self.root, self.layout.rel("profiles"), self.native_profile)
        fits = standards.fitting(kind, wanted)
        settings = []
        if fits.cxx != wanted.cxx or kind.startswith("intel"):
            settings += ["-s:h", f"&:compiler.cppstd={fits.cxx}"]
        if fits.c != wanted.c:
            settings += ["-s:h", f"&:compiler.cstd={fits.c}"]
        return settings

    def conan_flags(self, want_tests: bool) -> List[str]:
        skip = "False" if want_tests else "True"
        return ["-c", f"tools.build:skip_test={skip}", *graph_tests(want_tests), *self.standards_settings()]

    def unpinned_packages(self) -> List[str]:
        """deps.json packages conan.lock has no pin for (a framework 'pk new --tests'
        just added, or a hand edit)."""
        wanted = set(self.plan.names("conan"))
        try:
            with open(self.layout.rel("lock"), encoding="utf-8", errors="surrogateescape") as file:
                lock = json.load(file)
        except (OSError, ValueError):
            return []
        pinned = {ref.split("/", 1)[0] for key in ("requires", "build_requires") for ref in lock.get(key, [])}
        return sorted(wanted - pinned)

    def ensure_host_tools(self) -> None:
        tools = self.preset_dirs("host-tools")
        if tools is None:
            self.info("no host-tools preset, skipping host tools")
            return
        native = self.preset_dirs(presets.native_base(self.naming, self.type))
        if native is None:
            self.die(f"no {presets.native_base(self.naming, self.type)} preset for host tools", "PK204")
            return
        tools_tree, native_toolchain = tools[0], native[1]

        saved = self.deps_changed
        self.deps_changed = False
        self.ensure_deps(self.type, "", os.path.dirname(os.path.dirname(native_toolchain)),
                         native_toolchain, False)
        native_changed = self.deps_changed
        self.deps_changed = saved

        multi = generators.is_multi(generators.preset_generator(self.root, "host-tools"))
        if cache_get(tools_tree, "CMAKE_BUILD_TYPE") != self.type or native_changed:
            self.remove(tools_tree)
            # Conan's for this machine; a native build whose packages come from elsewhere has none
            toolchain = [f"-DCMAKE_TOOLCHAIN_FILE={native_path(os.path.join(self.root, native_toolchain))}"] \
                if native_toolchain else []
            self.cmake_step(["cmake", "--preset", "host-tools", f"-DCMAKE_BUILD_TYPE={self.type}",
                             *([f"-DCMAKE_CONFIGURATION_TYPES={self.type}"] if multi else []), *toolchain],
                            f"configure host tools {self.type}", "host-tools.configure", "host-tools configure failed")
        self.build_step(["cmake", "--build", tools_tree, *(["--config", self.type] if multi else []),
                         *(["-v"] if self.verbose else [])],
                        f"build host tools {tools_tree}", "host-tools.build", "host-tools build failed", tools_tree)

    def cmake_step(self, args: List[str], heading: str, log: str, failed: str) -> None:
        """Runs a CMake configure, explaining a failure."""
        if self.verbose:
            args = [*args, "--log-level=TRACE"]
        result = self.runner.run(args, heading, "cmake", log)
        if result.status:
            self.step_failed("configure", "cmake", result, failed)

    def build_step(self, args: List[str], heading: str, log: str, failed: str, tree: str) -> None:
        """Runs a 'cmake --build', explaining a failure. Build files that are
        broken (a crash or a full disk while they were written) are made
        again, once."""
        tool = self.build_tool(tree)
        result = self.runner.run(args, heading, tool, log)
        if result.status and tree == self.tree and not self.mended and readers.broken_build_files(result.text):
            self.mended = True
            self.info(f"the build files in {tree} are broken: making them again")
            for name in ("build.ninja", ".ninja_deps", ".ninja_log", "Makefile", "CMakeCache.txt"):
                if os.path.lexists(os.path.join(tree, name)):
                    remove(os.path.join(tree, name))
            _caches.clear()
            self.configure(True)
            result = self.runner.run(args, heading, tool, log)
        if result.status:
            compiler = cache_get(tree, "CMAKE_CXX_COMPILER") or cache_get(tree, "CMAKE_C_COMPILER") or ""
            self.step_failed("build", tool, result, failed, tree=tree, compiler=compiler)

    def decide_tests(self, needs: bool) -> None:
        cached = cache_get(self.tree, f"{self.prefix}_BUILD_TESTS")
        if self.tests:
            self.want_tests = self.tests
        elif needs:
            self.want_tests = "ON"
        elif cached:
            self.want_tests = normalize_value(cached)
        else:
            self.want_tests = "OFF"

        if self.cross and self.want_tests == "ON":
            if needs and self.cmd != "test":
                self.die(f"'{self.cmd}' runs binaries, a cross build cannot", "PK301",
                         fixes=[fix_hint(f"{self.self_name} test -x {self.cross}    (runs its tests)")],
                         status=2)
            if needs and not self.emulator.works:
                self.nothing_runs()
            if not self.emulator.works:
                self.warn("tests are built but not run for cross targets")

    def nothing_runs(self) -> None:
        """No program for the cross target can run here."""
        self.die(f"nothing here runs the programs of {self.cross}", "PK301", self.emulator.why,
                 [*self.emulator.fixes, fix_hint(f"{self.self_name} build -x {self.cross}    (builds, runs nothing)")],
                 status=2, docs=["kit:PK.md#cross-targets"])

    def same_folder(self, other: str) -> bool:
        """Whether `other`, a folder a build tree remembers, is this project's
        (also through a symlink, or spelled another way on Windows)."""
        if os.path.normcase(os.path.normpath(other)) == os.path.normcase(os.path.normpath(self.root)):
            return True
        try:
            return os.path.samefile(other, self.root)
        except OSError:
            return False

    def stale_tree(self) -> str:
        """Why the tree's cache can't be used any more, or '': the project was
        moved or copied, or a program it was configured with is gone (an
        upgrade, a virtual environment that was deleted)."""
        home = cache_get(self.tree, "CMAKE_HOME_DIRECTORY")
        if not home:
            return "its CMakeCache.txt is broken"
        if not self.same_folder(home):
            return f"the project moved here from {home}"
        for key, what in (("CMAKE_COMMAND", "cmake"), ("CMAKE_MAKE_PROGRAM", "the build tool"),
                          ("CMAKE_CXX_COMPILER", "the compiler"), ("CMAKE_C_COMPILER", "the compiler")):
            path = cache_get(self.tree, key) or ""
            if os.path.isabs(path) and not os.path.isfile(path):
                return f"{what} it was made with is gone ({path})"
        return ""

    def given_options(self) -> Dict[str, str]:
        """The flags given to this tree since its last --reset: a tree that has
        to be configured from scratch gets them again."""
        path = os.path.join(self.tree, OPTIONS_NAME)
        try:
            with open(path, encoding="utf-8", errors="surrogateescape") as file:
                known = json.load(file)
            if isinstance(known, dict):
                return {str(key): str(value) for key, value in known.items()}
        except (OSError, ValueError):
            pass
        # a tree of an older kit: what its cache has of pk's own flags
        found = {f"{self.prefix}_{name}": cache_get(self.tree, f"{self.prefix}_{name}") for name in STATUS_OPTIONS}
        return {key: value for key, value in found.items() if value}

    def keep_options(self, given: Dict[str, str]) -> None:
        try:
            os.makedirs(self.tree, exist_ok=True)
            with open(os.path.join(self.tree, OPTIONS_NAME), "w", encoding="utf-8", newline="\n") as file:
                json.dump(given, file, indent=1)
        except OSError:
            pass

    def configure(self, force: bool, why: str = "requested") -> None:
        given = {} if self.reset else self.given_options()
        given.update(definition.partition("=")[::2] for definition in self.config_defs)
        given[f"{self.prefix}_BUILD_TESTS"] = self.want_tests
        defs = [f"{self.prefix}_BUILD_TESTS={self.want_tests}", *self.config_defs]
        if self.multi_config:
            defs.append(f"CMAKE_CONFIGURATION_TYPES={self.type}")
        defs.append(f"PK_TOOLCHAIN={self.compiler_name or 'auto'}")
        if self.pass_compilers and self.compilers:
            defs += [f"CMAKE_C_COMPILER={self.compilers.cc}", f"CMAKE_CXX_COMPILER={self.compilers.cxx}"]
        defs += self.manager_defs()
        workspace_defs = self.workspace_defs({key.split(":")[0] for key in given})
        defs += workspace_defs
        if self.cross and self.want_tests == "ON" and self.emulator.works:
            defs.append(f"CMAKE_CROSSCOMPILING_EMULATOR={';'.join(self.emulator.cmake)}")
        cached_cxx = cache_get(self.tree, "CMAKE_CXX_COMPILER") or ""
        cached_toolchain = cache_get(self.tree, "CMAKE_TOOLCHAIN_FILE") or ""
        have_toolchain = "conan" if "conan_toolchain" in cached_toolchain else \
            "vcpkg" if cached_toolchain.replace("\\", "/").endswith("buildsystems/vcpkg.cmake") else ""
        triplet = next((d.split("=", 1)[1] for d in defs if d.startswith("VCPKG_TARGET_TRIPLET=")), "")
        cached_triplet = cache_get(self.tree, "VCPKG_TARGET_TRIPLET") or ""
        fresh = False
        reason = ""
        cache = os.path.join(self.tree, "CMakeCache.txt")
        if os.path.isdir(cache) and not self.dry_run:
            remove(cache)
        if not os.path.isfile(cache):
            reason = "new tree"
        elif self.stale_tree():
            reason, fresh = self.stale_tree(), True
        elif self.tree_generator and self.tree_generator != self.generator:
            reason, fresh = f"generator {self.tree_generator} -> {self.generator}", True
        elif (self.pass_compilers and self.compilers and cached_cxx
              and not toolchains.same_compiler(cached_cxx, self.compilers.cxx)) or \
                (not self.pass_compilers and (cache_get(self.tree, "PK_TOOLCHAIN") or "auto")
                 != (self.compiler_name or "auto")):
            now = self.compilers.cxx if self.pass_compilers and self.compilers else (self.compiler_name or "detected")
            reason, fresh = f"compiler -> {now}", True
        elif (cache_get(self.tree, "CMAKE_GENERATOR_TOOLSET") or "") != self.generator_toolset():
            reason, fresh = f"toolset -> {self.generator_toolset() or 'the default'}", True
        elif os.path.isfile(os.path.join(self.tree, UNFINISHED_NAME)) or \
                not (any(os.path.isfile(os.path.join(self.tree, name)) for name in ("build.ninja", "Makefile"))
                  or glob.glob(os.path.join(self.tree, "*.sln")) or glob.glob(os.path.join(self.tree, "*.slnx"))
                  or glob.glob(os.path.join(self.tree, "*.xcodeproj"))):
            # its cache can hold what it failed on: a toolchain file that isn't there, a library that wasn't installed
            reason, fresh = "last configure did not finish", True
        elif have_toolchain != self.deps_toolchain and (have_toolchain or self.deps_toolchain in ("conan", "vcpkg")):
            reason, fresh = f"package manager toolchain is now {self.deps_toolchain or 'none'}", True
        elif triplet and cached_triplet and triplet != cached_triplet:
            reason, fresh = f"vcpkg triplet {cached_triplet} -> {triplet}", True
        elif self.cmd == "rebuild":
            reason = "rebuild"
        elif self.reset:
            reason, fresh = "--reset", True
        elif self.deps_changed:
            reason = "dependencies changed"
        elif force:
            reason = why
        else:
            for definition in defs:
                key, _, value = definition.partition("=")
                key = key.split(":", 1)[0]
                cached = cache_get(self.tree, key) or ""
                if normalize_value(cached) != normalize_value(value):
                    reason = f"{key}: {cached or 'unset'} -> {value or 'empty'}" if definition not in workspace_defs \
                        else "other packages from the workspace" if value else "released packages, not the workspace's"
                    break

        if not reason:
            self.info(f"configure {self.tree}: up to date")
            return
        if fresh or reason == "new tree":  # --fresh empties the cache, and the flags remembered in it
            defs = [f"{key}={value}" for key, value in given.items()
                    if key not in {definition.partition("=")[0] for definition in defs}] + defs
        variant = f" ({self.variant})" if self.variant else ""
        args = ["cmake", "--preset", self.preset, "-G", self.generator]
        if self.variant:
            args += ["-B", self.tree]
        if fresh:
            args.append("--fresh")
        if self.generator_toolset():
            args += ["-T", self.generator_toolset()]
        args += [f"-D{definition}" for definition in defs]
        if self.cmd == "configure":
            args += self.extra
        unfinished = os.path.join(self.tree, UNFINISHED_NAME)
        if not self.dry_run:
            self.keep_options(given)
            with contextlib.suppress(OSError):
                open(unfinished, "w").close()
        self.cmake_step(args, f"configure {self.preset}{variant}: {reason}", f"{os.path.basename(self.tree)}.configure",
                        f"configure failed for {self.preset}{variant}")
        self.configured = True
        if not self.dry_run:
            with contextlib.suppress(OSError):
                os.remove(unfinished)
            self.keep_workspace_defs(workspace_defs)
            _caches.pop(self.tree, None)
            for note in filter(None, (cache_get(self.tree, "PK_STANDARDS_NOTE") or "").split(";")):
                self.info(note)

    def manager_defs(self) -> List[str]:
        """The cache variables deps.json's managers need at configure."""
        defs: List[str] = []
        if self.plan.uses("vcpkg"):
            tests = self.want_tests == "ON" and any(self.plan.packages[name].get("kind") == "test"
                                                    for name in self.plan.names("vcpkg"))
            defs.append(f"VCPKG_MANIFEST_FEATURES={managers.TESTS_FEATURE if tests else ''}")
            triplet = self.vcpkg_triplet()
            if triplet:
                defs += [f"VCPKG_TARGET_TRIPLET={triplet}", f"VCPKG_HOST_TRIPLET={triplet}"]
        if self.plan.uses("conda"):
            defs.append(f"PK_CONDA_PREFIX={os.path.join(self.root, managers.CONDA_PREFIX).replace(os.sep, '/')}")
        if self.plan.uses("spack"):
            view = os.path.join(self.root, managers.SPACK_ENV, managers.SPACK_VIEW)
            defs.append(f"PK_SPACK_VIEW={view.replace(os.sep, '/')}")
        if self.plan.uses("xrepo"):
            xmake = tools.find("xmake")
            if xmake:
                defs.append(f"XMAKE_CMD={xmake.replace(os.sep, '/')}")
        return defs

    def of_workspace(self, what: Callable[[], object]):
        """`what` a workspace does for this project, its errors in pk's shape."""
        try:
            return what()
        except workspace.WorkspaceError as error:
            self.die(error.message, error.code, error.why, [fix_hint(fix) for fix in error.fixes],
                     docs=["kit:PK.md#workspaces"])

    def take_local(self) -> None:
        """The packages that other projects of the workspace make: built there first, taken from there."""
        self.local = None if self.no_workspace else self.of_workspace(lambda: workspace.of(self.root))
        if self.local is None:
            return
        for note in self.local.notes:
            self.warn(note)
        if self.local.taken:
            self.info(f"workspace {self.local.workspace.name}: {self.local.said()}    (--no-workspace: released ones)")
        self.of_workspace(lambda: self.local.install(self))

    def workspace_defs(self, given: Set[str]) -> List[str]:
        """The cache variables CMake finds the workspace's packages with, but for those you gave yourself. One the tree
        had for a package that comes from elsewhere now is emptied."""
        now = {key: value for key, value in (self.local.variables(self) if self.local else {}).items()
               if key not in given}
        try:
            with open(os.path.join(self.tree, workspace.GIVEN), encoding="utf-8") as file:
                before = [key for key in json.load(file) if key not in now and key not in given]
        except (OSError, ValueError):
            before = []
        return [f"{key}={value}" for key, value in now.items()] + [f"{key}=" for key in before]

    def keep_workspace_defs(self, defs: List[str]) -> None:
        path = os.path.join(self.tree, workspace.GIVEN)
        given = [definition.partition("=")[0] for definition in defs if not definition.endswith("=")]
        with contextlib.suppress(OSError):
            if given:
                with open(path, "w", encoding="utf-8", newline="\n") as file:
                    json.dump(given, file, indent=1)
            elif os.path.exists(path):
                os.remove(path)

    def lock(self, name: str, what: str) -> bool:
        """Waits until no other pk works on `what` (a build tree, the
        dependencies) and keeps it to this one; True when it had to wait."""
        if self.dry_run:
            return False
        path = os.path.join(self.root, "build", "pk-locks", f"{name}.lock")
        return self.locks.setdefault(name, Lock(path)).take(
            lambda: self.info(f"waiting for another pk to finish with {what}"))

    def unlock(self, *names: str) -> None:
        for name in names or list(self.locks):
            if name in self.locks:
                self.locks[name].free()

    def select_alone(self) -> None:
        """select(), and the tree is this pk's from here on: an IDE's build
        task and a terminal can start one each. After a wait everything read
        from the tree is read again."""
        self.select()
        if self.lock(os.path.basename(self.tree), self.tree):
            _caches.clear()
            self.select()

    def dependencies(self, tests: bool) -> None:
        self.deps_changed = False
        self.lock("dependencies", "the dependencies")
        if self.cross:
            self.ensure_host_tools()
        self.ensure_deps(self.type, self.cross, self.conan_dir, self.toolchain, tests)
        self.unlock("dependencies")

    def built_in_the_future(self) -> bool:
        """The tree was built while the clock was ahead of what it is now, or
        on another computer's: all in it counts as newer than what you change
        today, so none of that would be built."""
        newest = 0.0
        for name in (".ninja_log", "build.ninja", "Makefile", "CMakeCache.txt"):
            with contextlib.suppress(OSError):
                newest = max(newest, os.path.getmtime(os.path.join(self.tree, name)))
        return newest > time.time() + 60 and newest > disk_time(self.tree) + 60

    def prepare(self, needs_tests: bool, force_configure: bool) -> None:
        if not self.dry_run:
            mend_times(self.root)
        self.select_alone()
        if self.built_in_the_future():
            self.warn(f"{self.tree} is dated in the future, so what you change now would not be built: making it again")
            self.start_over()
        self.decide_tests(needs_tests)
        self.banner()
        self.take_local()
        self.dependencies(self.want_tests == "ON")
        self.configure(force_configure)

    def config_args(self) -> List[str]:
        """--config for a multi-config generator, whose tree holds this one build type."""
        return ["--config", self.type] if self.multi_config else []

    def ninja_of(self) -> str:
        """The tree's ninja (CMAKE_MAKE_PROGRAM) when its generator is plain
        Ninja: pk runs it itself, as 'cmake --build' would, without starting
        CMake first. '' otherwise, or with PK_CMAKE_BUILD=1."""
        if self.multi_config or os.environ.get("PK_CMAKE_BUILD") == "1":
            return ""
        if cache_get(self.tree, "CMAKE_GENERATOR") != "Ninja":
            return ""
        program = cache_get(self.tree, "CMAKE_MAKE_PROGRAM") or ""
        return program if os.path.isfile(program) else ""

    def build(self, *build_targets: str) -> None:
        chosen = list(build_targets) or self.targets
        ninja = self.ninja_of()
        if ninja:
            jobs = self.jobs or os.environ.get("CMAKE_BUILD_PARALLEL_LEVEL", "")
            args = [ninja, "-C", self.tree, *(["-j", jobs] if jobs else []), *(["-v"] if self.verbose else []),
                    *chosen]
            if self.cmd in ("build", "rebuild", "install", "analyze") and self.extra:
                args += self.extra
        else:
            args = ["cmake", "--build", self.tree, *self.config_args()]
            if self.jobs:
                args += ["-j", self.jobs]
            if self.verbose:
                args.append("-v")
            if chosen:
                args += ["--target", *chosen]
            if self.cmd in ("build", "rebuild", "install", "analyze") and self.extra:
                args += ["--", *self.extra]
        what = f" ({' '.join(chosen)})" if chosen else ""
        self.build_step(args, f"build {self.tree}{what}", f"{os.path.basename(self.tree)}.build",
                        f"build failed in {self.tree}", self.tree)

    def ctest(self, about: Optional[Callable[[], Optional[Tuple[str, str, List[Dict[str, object]]]]]] = None) -> int:
        """Runs the tests. `about` has the message, why and fixes of a failure a command knows more about."""
        args = ["ctest", "--test-dir", self.tree, "--output-on-failure"]
        if self.multi_config:
            args += ["-C", self.type]
        if self.jobs:
            args += ["-j", self.jobs]
        if self.filter:
            args += ["-R", self.filter]
        if self.label:
            args += ["-L", self.label]
        elif normalize_value(cache_get(self.tree, f"{self.prefix}_BUILD_BENCHMARKS")) == "ON":
            args += ["-LE", "^bench$"]  # 'pk bench' runs those
        if self.verbose:
            args.append("-VV")
        args += self.extra
        result = self.runner.run(args, f"test {self.tree}", "ctest", f"{os.path.basename(self.tree)}.test")
        if result.status:
            code, why, fixes, details, docs = problems.diagnose("test", "ctest", result.text,
                                                                {"root": self.root, "argv": self.argv})
            message, why, fixes = (about() if about else None) or ("tests failed", why, fixes)
            problems.report(Problem(code, message, why, fixes, details, result.log, docs), self.root,
                            self.argv, self.self_name)
        if not result.status and "No tests were found" in result.text:
            only = " and ".join([f"-R {self.filter}"] * bool(self.filter) + [f"-L {self.label}"] * bool(self.label))
            if not only:
                self.warn("there are no tests to run")
                return 0
            problems.report(Problem("PK701", f"no test matches {only}", "", [
                fix_run(["pk", "test", "--", "-N"], "lists every test and runs none", rerun=False)], log=result.log),
                self.root, self.argv, self.self_name)
            return 1
        return 1 if result.status else 0  # ctest's own is 8, or the number it crashed with

    def no_positionals(self) -> None:
        if self.positional:
            word = self.positional[0]
            if parse_type(word) and self.flag_ok("type"):
                self.usage_die(f"one build type at a time, not {self.type} and {parse_type(word)}", "PK106",
                               [fix_hint(f"{self.self_name} {self.cmd} {self.type.lower()} && {self.self_name} "
                                         f"{self.cmd} {word}")])
            right = problems.closest(word.lower(), ["debug", "release", "relwithdebinfo", "minsizerel"]) \
                if self.flag_ok("type") else ""
            fixes = [fix_run(self.corrected(word, right), f"the build type {right}", rerun=False)] if right else []
            if self.cmd in FORWARDS:
                fixes.append(fix_hint(f"{self.self_name} {self.cmd} -- {' '.join(self.positional)}    "
                                      "(when it is meant for the tool pk runs)"))
            self.usage_die(f"unexpected argument '{word}'", "PK106", fixes)
        if self.extra and self.cmd not in FORWARDS:
            self.usage_die(f"'{self.cmd}' runs no tool that '-- {' '.join(self.extra)}' could go to", "PK106")

    def cmd_deps(self) -> int:
        self.no_positionals()
        self.select()
        self.banner()
        self.take_local()
        self.dependencies(normalize_value(cache_get(self.tree, f"{self.prefix}_BUILD_TESTS")) == "ON")
        return 0

    def cmd_configure(self) -> int:
        self.no_positionals()
        self.prepare(False, True)
        return 0

    def cmd_build(self) -> int:
        self.no_positionals()
        self.prepare(False, False)
        self.build()
        return 0

    def cmd_rebuild(self) -> int:
        self.no_positionals()
        self.select_alone()
        self.start_over()
        self.prepare(False, False)
        self.build()
        return 0

    def start_over(self) -> None:
        """Deletes the build tree. The flags given to it stay (without --reset)."""
        if not self.reset:
            given = self.given_options()
            self.tests = self.tests or normalize_value(given.pop(f"{self.prefix}_BUILD_TESTS", "OFF"))
            now = {definition.partition("=")[0] for definition in self.config_defs}
            self.config_defs = [f"{key}={value}" for key, value in given.items() if key not in now] + self.config_defs
        self.step(f"remove {self.tree}")
        self.remove(self.tree)
        _caches.clear()

    def cmd_test(self) -> int:
        self.no_positionals()
        if not self.layout.has("tests"):
            self.die("this project's tree leaves the tests out", "PK205",
                     f"{pktree.TREE_FILE} says 'omit = tests'; 'pk tree' shows the tree")
        self.prepare(True, False)
        self.build()
        return self.ctest()

    def cmd_install(self) -> int:
        self.no_positionals()
        self.prepare(False, False)
        self.build()
        prefix = self.prefix_dir or self.stage_dir
        result = self.runner.run(["cmake", "--install", self.tree, *self.config_args(),
                                  "--prefix", native_path(prefix), *(["-v"] if self.verbose else [])],
                                 f"install into {prefix}", "cmake-install", f"{os.path.basename(self.tree)}.install")
        if result.status:
            self.step_failed("install", "cmake-install", result, f"install into {prefix} failed")
        return 0

    def cmd_run(self) -> int:
        if len(self.positional) > 1:
            self.usage_die(f"run takes one APP, got: {' '.join(self.positional)}", "PK106",
                           [fix_hint(f"{self.self_name} run {self.positional[0]} -- {' '.join(self.positional[1:])}"
                                     "    (app arguments go after --)")])
        app = self.positional[0] if self.positional else ""
        adopted = os.path.isfile(".pk/adopted.json")
        if not app and not self.layout.has("apps") and not adopted:
            self.die("this project's tree leaves the apps out", "PK205",
                     f"{pktree.TREE_FILE} says 'omit = apps'; 'pk tree' shows the tree")
        if not app:
            apps = self.app_names()
            if len(apps) == 1:
                app = apps[0]
            elif not apps and not adopted:
                self.die(f"no app found ({self.layout.shown('apps')})", "PK701",
                         fixes=[fix_hint(f"{self.self_name} run NAME    (name the executable)")], status=2)
            elif apps:
                self.usage_die(f"several apps: {' '.join(apps)}", "PK107",
                               [fix_hint(f"{self.self_name} run {app_name}") for app_name in apps[:3]])
        if self.cross:
            self.require_target()
            if not self.emulator.works:
                self.nothing_runs()
        self.prepare(False, False)

        if not app:  # an adopted project: what its build makes
            self.build()
            made = self.executables()
            if len(made) > 1:
                self.usage_die(f"several executables: {' '.join(made)}", "PK107",
                               [fix_hint(f"{self.self_name} run {name}") for name in made[:3]])
            if not made:
                self.die("the build made no executable" if not self.dry_run else "which executable, a dry run "
                         "can't tell", "PK701", fixes=[fix_hint(f"{self.self_name} run NAME")], status=2)
            app = made[0]
        target = f"{app}_app"
        if not self.dry_run and "Ninja" in (cache_get(self.tree, "CMAKE_GENERATOR") or ""):
            query = [cache_get(self.tree, "CMAKE_MAKE_PROGRAM") or "ninja", "-C", self.tree, "-t", "query"]
            if capture(query + [target])[0] != 0:
                target = app if capture(query + [app])[0] == 0 else ""
        elif not self.dry_run:
            target = ""  # only ninja says which targets there are: build everything
        if target:
            self.build(target)
        else:
            self.build()

        exe = f"{self.tree}/bin/{app}{self.exe_suffix()}"
        if not self.dry_run and not os.path.isfile(exe):
            exe = self.find_executable(app) or exe
        if not self.dry_run and not os.path.isfile(exe):
            bin_dir = os.path.join(self.tree, "bin")
            found = sorted(n for n in os.listdir(bin_dir) if os.path.isfile(os.path.join(bin_dir, n))) \
                if os.path.isdir(bin_dir) else []
            right = problems.closest(app, [os.path.splitext(name)[0] for name in found])
            self.die(f"no {exe}", "PK701", f"executables in {self.tree}/bin: {' '.join(found) or 'none'}",
                     [fix_run(self.corrected(app, right), f"{right}, not {app}", rerun=False)] if right else [])

        self.step(f"run {app}")
        exe_path = os.path.normpath(os.path.join(self.root, exe))
        command = [*(self.emulator.argv if self.cross else []), exe_path, *self.extra]
        if self.under:
            self.require_tools(self.under[0])
            split = {"gdb": ["--args"], "lldb": ["--"]}.get(re.sub(r"(-[0-9.]+)?(\.exe)?$", "",
                                                                  os.path.basename(self.under[0])), [])
            command = [self.under[0], *self.under[1:], *split, *command]
        self.unlock()  # your program can run for hours
        env = self.program_env()
        if self.loud:
            self.show(command)
        if self.dry_run:
            return 0
        flush()
        # Ctrl+C is for the debugger, which stops the app with it
        before = signal.signal(signal.SIGINT, signal.SIG_IGN) if self.cmd == "debug" else None
        try:
            status = subprocess.run(command, cwd=self.orig_pwd, env=env, **(
                {"preexec_fn": lambda: signal.signal(signal.SIGINT, signal.SIG_DFL)}
                if self.cmd == "debug" and os.name != "nt" else {})).returncode
        except OSError as error:
            self.cannot_run(exe_path, error)
            return 1
        finally:
            if before is not None:
                signal.signal(signal.SIGINT, before)
        if self.under:
            return crash.exit_status(status)
        self.explain_crash(app, exe_path, status, env.get("PATH", "").split(os.pathsep))
        return crash.exit_status(status)

    def program_env(self) -> Dict[str, str]:
        """The environment of the project's own programs: with Conan's, which has its shared libraries on PATH."""
        generators = os.path.join(self.conan_dir, "generators")
        names = ("conanrun.bat", "conanrun.sh") if os.name == "nt" else ("conanrun.sh",)
        script = next((os.path.join(generators, name) for name in names
                       if os.path.isfile(os.path.join(generators, name))), "")
        if not script:
            return dict(os.environ)
        if self.loud:
            self.info(f"with the Conan run environment {script.replace(os.sep, '/')}")
        with_conan = None if self.dry_run else script_env(script)
        if with_conan is None and not self.dry_run:
            self.warn(f"could not read {script}, running without it")
        return with_conan or dict(os.environ)

    def cmd_debug(self) -> int:
        """pk run, in a debugger."""
        if self.cross:
            self.die("a debugger here can't start the programs of a cross target", "PK301",
                     fixes=[fix_hint(f"{self.self_name} run -x {self.cross}    (runs it, with an emulator)")], status=2)
        if not self.under:
            first = ("lldb", "gdb") if host_platform() == "macos" else ("gdb", "lldb")
            found = next((name for name in first if have(name)), "")
            if not found:
                self.die("no debugger here: gdb or lldb", "PK300",
                         "Visual Studio debugs a build of its own compiler: open the folder in it" if os.name == "nt"
                         else "", [fix_hint(systems.hint(first[0]))])
            self.under = [found, *(["-q"] if found == "gdb" else [])]
        return self.cmd_run()

    def explain_crash(self, app: str, exe: str, status: int, path: List[str]) -> None:
        what, why = crash.explain(status)
        if not what:
            return
        fixes = []
        if "DLL" in what:
            missing = crash.missing_dlls(exe, capture(["objdump", "-p", exe])[1], path) if "missing" in what else []
            why = f"{' and '.join(missing)}: not next to it and not on PATH" if missing else why
            fixes.append(fix_hint("put the folder that has the DLL first on PATH    ('where.exe NAME.dll' lists the "
                                  "ones Windows finds)"))
        elif "SIGKILL" not in what:
            if os.name != "nt" and normalize_value(cache_get(self.tree, f"{self.prefix}_SANITIZE")) == "OFF":
                again = ["pk", "run", *self.positional, "--variant=asan", "--sanitize=address,undefined",
                         *(["--", *self.extra] if self.extra else [])]
                fixes.append(fix_run(again, "names the line", rerun=False))
            if crash.debugger(exe):
                fixes.append(fix_hint(f"{crash.debugger(exe)}    ('bt' then shows where)"))
            elif os.name == "nt":
                fixes.append(fix_hint("a debugger shows where: Visual Studio's, or gdb    (MSYS2 and WinLibs have it)"))
        problems.report(Problem("PK703", f"{app} crashed: {what}", why, fixes), self.root, self.argv, self.self_name)

    def cannot_run(self, exe: str, error: OSError) -> None:
        """The program is there, and the system doesn't start it."""
        from .readers import machine

        if getattr(error, "winerror", None) in (225, 1260, 4551):  # a virus?, a group policy, an App Control policy
            self.die(f"{self.relative(exe)} does not start: {error.strerror or error}", "PK216",
                     fixes=machine.BLOCKED_FIX)
        why = machine.cannot_run_from(exe)
        fixes = [machine.NO_EXEC_FIX] if why else []
        if not why and (error.errno == errno.ENOEXEC or getattr(error, "winerror", None) in (193, 216)):
            why = "it is a program for another kind of machine (a build tree copied from there?)"
            fixes = [fix_run(["pk", "rebuild"], "builds it for this machine")]
        elif not why and error.errno == errno.ENOENT:
            why = "the system has no program loader the executable asks for: it was built for another system, or " \
                  "another C library (glibc, musl)"
            fixes = [fix_run(["pk", "rebuild"], "builds it for this machine")]
        self.die(f"{self.relative(exe)} does not start: {error.strerror or error}", "PK215", why, fixes)

    def find_executable(self, app: str) -> str:
        """The app's executable anywhere in the build tree, for projects that
        do not put them in bin/ (an adopted one): the one nearest the top."""
        name = f"{app}{self.exe_suffix()}"
        found = []
        for directory, dirs, files in os.walk(self.tree):
            dirs[:] = [d for d in dirs if d not in ("CMakeFiles", "_deps", "pk-kit", "generators")]
            if name in files and (self.cross or os.access(os.path.join(directory, name), os.X_OK)):
                found.append(os.path.relpath(os.path.join(directory, name), self.root).replace(os.sep, "/"))
        return min(found, key=lambda path: (path.count("/"), path)) if found else ""

    def exe_suffix(self) -> str:
        """What the names of the programs in this tree end with."""
        known = targets.cross(self.cross, self.root) if self.cross else None
        return emulators.suffix(known) if known else self.v.exe_suffix

    def targets_made(self) -> List[str]:
        """Every target of the build tree."""
        try:
            with open(os.path.join(self.tree, "CMakeFiles", "TargetDirectories.txt"), encoding="utf-8",
                      errors="surrogateescape") as file:
                folders = [os.path.splitext(os.path.basename(line.strip())) for line in file]
        except OSError:
            return []
        return sorted({name for name, end in folders if end == ".dir"})

    def has_target(self, name: str) -> bool:
        """Whether the build tree has a target, whose file can be newer than the tree's last configure."""
        if not self.dry_run and name not in self.targets_made() and not self.configured:
            self.configure(True, "a file that is new")
        return self.dry_run or name in self.targets_made()

    def executables(self) -> List[str]:
        """The targets whose executable is in the build tree."""
        return [name for name in self.targets_made() if self.find_executable(name)]

    def variant_command(self, default_variant: str, needs_tests: bool) -> None:
        self.variant = self.variant or default_variant
        self.no_positionals()
        self.prepare(needs_tests, False)

    def cmd_analyze(self) -> int:
        self.require_tools("clang-tidy", "cppcheck")
        self.add_option("SA_ALL", "ON")
        self.variant_command("analyze", False)
        self.build()
        return 0

    def cmd_memcheck(self) -> int:
        if host_platform() != "linux":
            self.die("memcheck needs Valgrind, which pk only supports on Linux", "PK301",
                     fixes=[fix_hint(f"{self.self_name} sanitize    (address and undefined behaviour checks)")],
                     status=2)
        self.require_tools("valgrind")
        self.add_option("VALGRIND", "ON")
        self.label = self.label or "valgrind"
        self.variant_command("memcheck", True)
        self.build()
        return self.ctest()

    def turn_on_sanitizers(self) -> None:
        """The ones to have without --sanitize: Visual Studio's compiler has only one."""
        if any(d.partition("=")[0] == f"{self.prefix}_SANITIZE" for d in self.config_defs):
            return
        compiler = self.compiler_name or self.default_toolchain
        visual_studio = toolchains.msvc_family(compiler) in ("msvc", "clang-cl", "intel-cl") if compiler else \
            generators.is_visual_studio(self.generator) or self.only_visual_studio()
        self.add_option("SANITIZE", "address" if visual_studio else "address,undefined")

    def cmd_sanitize(self) -> int:
        self.turn_on_sanitizers()
        self.variant_command("sanitize", True)
        self.build()
        return self.ctest()

    def cmd_fuzz(self) -> int:
        """Every fuzz test for --time seconds, in a tree of its own that has libFuzzer."""
        names, self.positional = self.positional, []
        own = any(re.match(r"CMAKE_(C|CXX)_COMPILER[:=]", given) for given in self.config_defs)
        if not own and not self.compiler_name and "clang" not in self.default_toolchain and \
                not self.only_visual_studio():
            self.compiler_name = self.fuzz_compiler()
        self.add_option("FUZZER", "libfuzzer")
        self.add_option("FUZZ_SECONDS", str(self.seconds))
        self.turn_on_sanitizers()
        self.variant_command("fuzz", True)
        target = f"{self.project}_fuzz_tests"
        if not self.has_target(target):
            place = self.layout.shown("tests") if self.layout.has("tests") else "tests/"
            self.die("this project has no fuzz tests", "PK701",
                     f"a fuzz test is a file fuzz_NAME.cpp in {place} with a function LLVMFuzzerTestOneInput()",
                     [fix_hint(f"{self.self_name} add fuzz NAME    (starts one)")], status=1)
        self.build(target)
        self.label = "^fuzz$"
        if names:
            self.filter = "|".join(re.escape(name) for name in names)
            there = re.findall(r"^\s*Test\s+#\d+: (.+)$", capture(
                ["ctest", "--test-dir", self.tree, "-N", "-L", self.label], cwd=self.root)[1], re.MULTILINE)
            if not self.dry_run and not any(re.search(self.filter, name) for name in there):
                self.die(f"no fuzz test is called {' or '.join(names)}", "PK701", f"there is {', '.join(there)}",
                         [fix_hint(f"{self.self_name} fuzz {name}") for name in there[:3]], status=1)
        began = time.time() - 2  # some file systems keep whole seconds
        status = self.ctest(lambda: self.broken_by(began))
        if not status and not self.dry_run:
            self.fuzzed()
        return status

    def fuzzed(self) -> None:
        """What libFuzzer did in each test that nothing broke."""
        try:
            with open(os.path.join(self.tree, "Testing", "Temporary", "LastTest.log"), encoding="utf-8",
                      errors="replace") as file:
                parts = re.split(r"^\d+/\d+ Testing: ", file.read(), flags=re.MULTILINE)[1:]
        except OSError:
            return
        for part in parts:
            counts = [re.search(rf"^stat::{name}:\s*(\d+)", part, re.MULTILINE)
                      for name in ("number_of_executed_units", "new_units_added")]
            if all(counts):
                ran, new = (int(count.group(1)) for count in counts if count)
                out(f"{part.split(chr(10), 1)[0].strip()}: {ran:,} inputs, {new:,} reached something new, "
                    "none broke it")

    def fuzz_compiler(self) -> str:
        """One that has libFuzzer: Clang, but not Apple's and not MSYS2's, or Visual Studio's."""
        if host_platform() == "macos":
            found = []
            for folder in ("/opt/homebrew/opt", "/usr/local/opt"):  # llvm, or else the newest llvm@18
                numbered = [int(re.sub(r"\D", "", path)) for path in glob.glob(f"{folder}/llvm@*")]
                found += [path for path in [f"{folder}/llvm/bin/clang"] + [
                    f"{folder}/llvm@{number}/bin/clang" for number in sorted(numbered, reverse=True)]
                    if os.path.isfile(path)]
            if not found:
                self.die("fuzz needs libFuzzer, which Apple's clang comes without", "PK300", fixes=[
                    fix_hint("brew install llvm"), fix_hint(f"{self.self_name} test    (the inputs that are there)")])
            return found[0]
        if host_platform() == "windows" and msvc.installations():
            return "msvc"
        if not have("clang"):
            self.die("fuzz needs libFuzzer, which comes with Clang", "PK300", fixes=[
                self.install_fix("clang"), fix_hint(f"{self.self_name} test    (the inputs that are there)")])
        return "clang"

    def broken_by(self, since: float) -> Optional[Tuple[str, str, List[Dict[str, object]]]]:
        """The inputs libFuzzer wrote down, copied to where 'pk test' takes them from."""
        found = [path for path in sorted(glob.glob(os.path.join(glob.escape(self.tree), "**", "fuzz", "*", "*-*"),
                                                   recursive=True))
                 if re.match(r"(crash|leak|timeout|oom)-", os.path.basename(path)) and os.path.getmtime(path) >= since]
        kept, tests = [], []
        for path in found:
            stem = os.path.basename(os.path.dirname(path))
            source = next((name for name in self.source_files() if os.path.splitext(os.path.basename(name))[0] == stem
                           and (self.layout.place(name) or (None,))[0] == "tests"), "")
            if not source:
                continue
            corpus = "/".join([os.path.dirname(source), "corpus", stem]).lstrip("/")
            os.makedirs(os.path.join(self.root, corpus), exist_ok=True)
            kept.append(f"{corpus}/{os.path.basename(path)[:22]}")  # crash- and 16 of the 40 digits
            shutil.copyfile(path, os.path.join(self.root, kept[-1]))
            tests += [name for name in self.targets_made() if name.endswith(f"_{stem}") and name not in tests]
        if not kept or not tests:
            return None
        return (f"{' and '.join(tests)}: libFuzzer found an input that breaks {'it' if len(tests) == 1 else 'each'}",
                f"kept as {', '.join(kept)}, which '{self.self_name} test' runs from now on",
                [fix_hint(f"{self.self_name} debug {tests[0]} --variant={self.variant} -- {kept[0]}    "
                          "(stops where it breaks)")])

    def cmd_bench(self) -> int:
        """The benchmarks among the tests, one after the other, in a Release tree of their own."""
        from . import bench

        names, self.positional = self.positional, []
        save, compare = self.as_typed.get("save", ""), self.as_typed.get("compare", "")
        before: Dict[str, bench.Result] = {}
        then: Dict[str, str] = {}
        if self.compare_with:
            try:
                before, then = bench.load(self.compare_with)
            except bench.BenchError as error:
                self.die(f"--compare={compare}: {error}", "PK105", status=2, fixes=[
                    fix_hint(f"{self.self_name} bench --save=FILE    (on the version to compare with)")])
        elif self.limit is not None:
            self.usage_die("--limit is about what --compare=FILE shows", "PK106")
        self.type = self.type or "Release"
        self.add_option("BUILD_BENCHMARKS", "ON")
        self.variant_command("bench", True)
        target = f"{self.project}_benchmarks"
        if not self.has_target(target):
            place = self.layout.shown("tests") if self.layout.has("tests") else "tests/"
            self.die("this project has no benchmarks", "PK701", f"a benchmark is a file bench_NAME.cpp in {place}",
                     [fix_hint(f"{self.self_name} add bench NAME    (starts one)")], status=1)
        self.build(target)
        there = [] if self.dry_run else bench.programs(capture(
            ["ctest", "--test-dir", self.tree, *(["-C", self.type] if self.multi_config else []),
             "--show-only=json-v1", "-L", "^bench$"], cwd=self.root)[1])
        chosen = [program for program in there if not names or any(name in program.name for name in names)]
        if names and not chosen and not self.dry_run:
            self.die(f"no benchmark is called {' or '.join(names)}", "PK701",
                     f"there is {', '.join(program.name for program in there)}",
                     [fix_hint(f"{self.self_name} bench {program.name}") for program in there[:3]], status=1)
        self.unlock()  # they can run for hours
        results = bench.measure(self, chosen)
        if results is None:
            return 1
        if self.dry_run or not (self.save_to or self.compare_with):
            return 0
        if not results:
            self.die("nothing was measured", "PK701", "what is after '--' left no benchmark" if self.extra else
                     "the programs have none in them", status=1)
        compiler = self.compiler_values(self.tree)
        now = {"project": self.project, "version": cache_get(self.tree, "CMAKE_PROJECT_VERSION") or "",
               "type": self.type, "compiler": " ".join(filter(None, [
                   compiler.get("COMPILER_ID"), compiler.get("COMPILER_VERSION")])),
               "cpu": bench.cpu(), "system": f"{host_platform()}-{host_arch()}"}
        slower: List[str] = []
        if self.compare_with:
            changes = bench.compare(before, results, not names and not self.extra)
            other = bench.differs(then, now)
            if other:
                self.warn(f"{compare} is from another machine or build, which changes the times too: "
                          f"{', '.join(other)}")
            slower = [f"{name} {change:+.1f}%" for name, change in changes.items()
                      if self.limit is not None and change > self.limit]
        same = self.save_to and self.compare_with and os.path.abspath(self.save_to) == os.path.abspath(
            self.compare_with)
        if self.save_to and not (slower and same):
            try:
                bench.save(self.save_to, results, now)
            except OSError as error:
                self.die_refused(error, f"could not write {save}")
            out(f"\nsaved {len(results)} benchmark{'s' if len(results) != 1 else ''} in {save}")
        if slower:
            self.die(f"{len(slower)} benchmark{'s' if len(slower) != 1 else ''} got slower by more than "
                     f"{self.limit:g}%", "PK705", ", ".join(slower[:5]) + (", ..." if len(slower) > 5 else ""),
                     [fix_hint(f"{self.self_name} bench --save={compare}    (when that is how it has to be)")])
        return 0

    def cmd_abi(self) -> int:
        from . import abi

        given, self.positional = self.positional, []
        return abi.main(self, given)

    def cmd_coverage(self) -> int:
        """The tests in a tree of their own, whose objects count what ran."""
        from . import coverage

        self.add_option("COVERAGE", "ON")
        self.variant_command("coverage", True)
        if toolchains.msvc_family(self.compiler_name) in ("msvc", "clang-cl", "intel-cl"):
            self.die("coverage needs GCC or Clang: Visual Studio's compiler can't count lines", "PK301",
                     fixes=[fix_hint(f"{self.self_name} coverage --toolchain=clang")], status=2)
        self.build()
        for folder, _dirs, names in os.walk(self.tree) if not self.dry_run else ():
            for name in names:
                if name.endswith(".gcda"):  # what an earlier run counted
                    os.remove(os.path.join(folder, name))
        status = self.ctest()
        if self.dry_run:
            return status
        compiler, kind = self.compiler_of(self.tree)
        try:
            found = coverage.counts(os.path.join(self.root, self.tree), coverage.reader(compiler, kind), self.root)
        except coverage.CoverageError as error:
            self.die(f"nothing reads the counts: no {error}", "PK300", f"{compiler} wrote them",
                     [fix_hint("it comes with the compiler: " + systems.hint("clang" if "clang" in kind else "gcc"))])
        # neither the tests themselves nor the tools the build runs
        shown = {}
        for name, counted in found.items():
            place = self.layout.place(name)
            if (place is None or place.part not in ("tests", "tools")) and \
                    not pktree.TEST_FILE.fullmatch(os.path.basename(name)):
                shown[name] = counted
        if not any(count for counted in shown.values() for count in counted.values()):
            self.die("no line of the project was counted", "PK704", "the tests ran, and link nothing that was compiled "
                     "with --coverage", status=1)
        total = coverage.table(shown)
        report = os.path.join(self.tree, "lcov.info")
        with open(report, "w", encoding="utf-8", newline="\n") as file:
            file.write(coverage.lcov(shown, self.root))
        out(f"{C.dim}{report.replace(os.sep, '/')} is for an editor (Coverage Gutters) or Codecov{C.reset}")
        if total < self.least:
            self.die(f"the tests run {total:.1f}% of the lines, and --min is {self.least:g}%", "PK704", status=1)
        return status

    def cmd_sbom(self) -> int:
        """The libraries of others that are in what the tree builds, with their licenses."""
        from .package import GraphError, Package

        self.no_positionals()
        # what links what is written while CMake configures: a changed CMakeLists.txt counts at once. An installed
        # tree was built just now
        self.prepare(False, not self.shipped_dir)
        settings = self.layout.rel("helpers", "release/release.conf")
        release = load_conf(self.root, settings)
        try:
            extra = sbom.given(self.root, release.get("PK_RELEASE_LICENSE_FILES"))
        except ValueError as error:
            self.die(f"PK_RELEASE_LICENSE_FILES: {error}", "PK202", f"{settings} says where the licenses are that pk "
                     "can't find", [fix_hint('PK_RELEASE_LICENSE_FILES="stb@2.30=third_party/stb/LICENSE"')])
            return 2
        graph = None
        if "conan" in self.plan.managers:
            package = Package(self.root)
            idle = [sbom.reference(name, self.plan.packages[name])[0] for name in self.idle_packages()]
            profile = self.native_profile if os.path.isfile(self.layout.rel("profiles", self.native_profile)) else ""
            flags = self.conan_flags(False)
            argv = [*package.conan_args("install", self.type, package.profile_args(profile, self.cross), flags), *flags]
            if self.loud:
                self.show(argv)
            try:
                graph = package.graph(argv, idle) if not self.dry_run else None
            except GraphError as error:
                self.die("Conan could not list the packages of this build", "PK400",
                         details=str(error).splitlines()[-8:],
                         fixes=[fix_hint(f"{self.self_name} deps {self.type.lower()} --update -v    (what is wrong)")])
        if self.dry_run:
            return 0
        cache = {key: cache_get(self.tree, key) or "" for key in (
            "VCPKG_INSTALLED_DIR", "VCPKG_TARGET_TRIPLET", "CMAKE_CXX_COMPILER", "CMAKE_C_COMPILER")}
        found = sbom.gather(self.root, self.tree, self.plan.data, graph, cache, self.shipped_dir, extra)
        self.show_libraries(found)
        version = cache_get(self.tree, "CMAKE_PROJECT_VERSION") or ""
        when = sbom.date(self.root)
        both = not self.sbom_file and not self.licenses_file
        wrote = []
        if both or self.sbom_file:
            wrote.append(self.sbom_file or os.path.join("build", f"{'-'.join(filter(None, (self.project, version)))}"
                                                        ".cdx.json"))
            own = release.get("PK_RELEASE_LICENSE").split() or sbom.named(sbom.texts_in(self.root))
            sbom.write(wrote[-1], sbom.cyclonedx(
                self.project, version, found.libraries, sbom.read_text(os.path.join(KIT_DIR, "VERSION")),
                "application" if self.app_names() else "library", own, when,
                {"build_type": self.type, "target": self.cross or f"{host_platform()}-{host_arch()}"}), when)
        licenses = self.licenses_file or os.path.join("build", sbom.LICENSES)
        if (both or self.licenses_file) and found.libraries:
            wrote.append(licenses)
            sbom.write(licenses, sbom.licenses_text(self.project, version, found.libraries), when)
        elif not found.libraries and sbom.read_text(licenses).startswith(sbom.FIRST):
            os.remove(licenses)  # of libraries it had once
        for path in wrote:
            self.info(f"wrote {self.relative(path)}")
        return 0

    def idle_packages(self) -> List[str]:
        """deps.json's packages that no library or app links, as the tree's report has it."""
        try:
            with open(os.path.join(self.tree, "pk-deps-usage.json"), encoding="utf-8",
                      errors="surrogateescape") as file:
                shipped = json.load(file).get("shipped_packages")
        except (OSError, ValueError):
            return []
        return [name for name, entry in self.plan.packages.items() if shipped is not None and name not in shipped
                and entry.get("cmake") is not False]

    def show_libraries(self, found: sbom.Found) -> None:
        rows = [("LIBRARY", "VERSION", "LICENSE", "FROM")]
        rows += [(library.name, library.version or "?", library.license or "?", library.manager)
                 for library in found.libraries]
        wide = [max(len(row[column]) for row in rows) for column in range(4)]
        for row in rows if found.libraries else ():
            out("  ".join(f"{word:<{size}}" for word, size in zip(row, wide)).rstrip())
        if not found.libraries:
            out(f"{self.project} links no libraries of others")
        for library in found.libraries:
            if not library.texts:
                self.warn(f"no license text for {library.label}: {library.missing or 'none was found'}")
        if found.idle:
            self.info(f"left out, nothing links them: {', '.join(found.idle)}")
        if found.unknown:
            self.warn(f"linked, and not in deps.json, so pk doesn't know their licenses: {', '.join(found.unknown)}")

    @staticmethod
    def compiler_values(tree: str) -> Dict[str, str]:
        """COMPILER, COMPILER_ID and COMPILER_VERSION, as CMake found them in a tree."""
        for language in ("CXX", "C"):
            for path in sorted(glob.glob(os.path.join(tree, "CMakeFiles", "*", f"CMake{language}Compiler.cmake"))):
                with open(path, encoding="utf-8", errors="replace") as file:
                    values = dict(re.findall(rf'^set\(CMAKE_{language}_(COMPILER(?:_ID|_VERSION)?) "([^"]*)"\)',
                                             file.read(), re.MULTILINE))
                if values.get("COMPILER"):
                    return values
        return {}

    def compiler_of(self, tree: str) -> Tuple[str, str]:
        """The compiler a tree was configured with, and CMake's name for its kind, lower case."""
        values = self.compiler_values(tree)
        return values.get("COMPILER", ""), values.get("COMPILER_ID", "").lower()

    def cmd_bump(self) -> int:
        """project(VERSION), which everything else reads: the recipe, the package files, the release."""
        if len(self.positional) > 1:
            self.usage_die(f"bump takes one version, got: {' '.join(self.positional)}", "PK106")
        with open("CMakeLists.txt", encoding="utf-8", errors="surrogateescape", newline="") as file:
            text = file.read()
        match = re.search(r"\bproject\s*\([^)]*?\bVERSION\s+([0-9]+(?:\.[0-9]+){0,3})", text, re.IGNORECASE)
        if not match:
            self.die("project() in CMakeLists.txt has no VERSION", "PK202", fixes=[
                fix_hint("add it by hand: project(NAME VERSION 0.1.0 ...)")])
            return 1
        now, wanted = match.group(1), (self.positional or [""])[0].lower()
        if not wanted:
            out(f"{C.bold}{self.project} {now}{C.reset}")
            return 0
        parts = [int(part) for part in (now.split(".") + ["0", "0"])[:max(3, now.count(".") + 1)]]
        if wanted in ("major", "minor", "patch"):
            place = ("major", "minor", "patch").index(wanted)
            new = ".".join(str(part) for part in [*parts[:place], parts[place] + 1, *[0] * (2 - place)])
        elif re.fullmatch(r"v?[0-9]+(?:\.[0-9]+){0,3}", wanted):
            new = wanted.lstrip("v")
        else:
            right = problems.closest(wanted, ["major", "minor", "patch"])
            self.usage_die(f"'{wanted}' is no version: X.Y.Z, major, minor or patch", "PK105",
                           [fix_hint(f"{self.self_name} bump {right}")] if right else [])
            return 2
        out(f"{C.bold}{self.project} {now} -> {new}{C.reset}")
        if new == now or self.dry_run:
            return 0
        with open("CMakeLists.txt", "w", encoding="utf-8", errors="surrogateescape", newline="") as file:
            file.write(text[:match.start(1)] + new + text[match.end(1):])
        if self.layout.has("release-ci") or os.path.isfile(".gitlab-ci.yml") or os.path.isfile("azure-pipelines.yml"):
            out(f"next, to release it:\n  git commit -am \"{self.project} {new}\"\n"
                f"  git tag -s v{new} -m \"{self.project} {new}\"\n  git push origin HEAD v{new}")
        return 0

    def cmd_clean(self) -> int:
        self.no_positionals()
        if self.clean_all:
            return self.cmd_full_clean()
        self.select_alone()
        if os.path.isdir(os.path.join(self.root, self.tree)):
            self.step(f"remove {self.tree}")
            self.remove(self.tree)
        else:
            self.info(f"there is no {self.tree}")
        if self.clean_deps:
            self.step(f"remove Conan output {self.conan_dir}")
            self.remove(self.conan_dir)
        return 0

    def relative(self, path: str) -> str:
        if path.startswith(self.root + os.sep):
            return path[len(self.root) + 1:].replace(os.sep, "/")
        return path

    def conan_outputs(self) -> List[str]:
        """Every folder right under build/ that Conan has installed into (has
        Conan's toolchain), for full-clean --keep-deps."""
        build = os.path.join(self.root, "build")
        if not os.path.isdir(build):
            return []
        return sorted(os.path.join(build, name) for name in os.listdir(build)
                      if os.path.isfile(os.path.join(build, name, "generators", "conan_toolchain.cmake")))

    def full_clean_paths(self) -> List[str]:
        root = self.root
        candidates = self.v.clean_paths() + ([] if self.stage_problem() else [os.path.join(root, self.stage_dir)]) + [
            self.layout.path(root, "kit", "test_package", "build"),
            os.path.join(root, ".cache", "clangd"),
            os.path.join(root, "CMakeUserPresets.json"),
            os.path.join(root, "ConanPresets.json"),
            os.path.join(root, ".ninja_deps"),
            os.path.join(root, ".ninja_log"),
        ]
        if self.keep_deps:
            # build/ goes folder by folder, Conan's own and the presets it wrote stay
            build = os.path.normpath(os.path.join(root, "build"))
            kept = [os.path.normpath(path) for path in self.conan_outputs()]
            kept += [os.path.normpath(os.path.join(root, folder))
                     for folder in (managers.CONDA_PREFIX, managers.SPACK_ENV)]
            kept += [os.path.normpath(os.path.join(root, name)) for name in ("CMakeUserPresets.json",
                                                                            "ConanPresets.json")]
            candidates = [path for path in candidates
                          if os.path.normpath(path) != build and os.path.normpath(path) not in kept]
            if os.path.isdir(build):
                candidates += sorted(os.path.join(build, name) for name in os.listdir(build)
                                     if os.path.join(build, name) not in kept)
        for pattern in ("asan.log.*", "ubsan.log.*", "build-*/CMakeCache.txt", "cmake-build-*/CMakeCache.txt"):
            candidates += sorted(path[:-len("/CMakeCache.txt")] if pattern.endswith(".txt") else path
                                 for path in glob.glob(os.path.join(glob.escape(root), *pattern.split("/"))))
        seen: List[str] = []
        for path in candidates:
            path = os.path.normpath(path)
            if (os.path.lexists(path)) and path not in seen:
                seen.append(path)
        return seen

    def disk_size(self, path: str) -> str:
        total = 0
        if os.path.isdir(path) and not os.path.islink(path):
            for file in walk_files(path):
                try:
                    total += os.lstat(file).st_size
                except OSError:
                    pass
        else:
            try:
                total = os.lstat(path).st_size
            except OSError:
                return "-"
        size = float(total)
        for unit in ("B", "K", "M", "G"):
            if size < 1024:
                return f"{int(size)}{unit}" if unit == "B" else f"{size:.1f}{unit}"
            size /= 1024
        return f"{size:.1f}T"

    def cmd_full_clean(self) -> int:
        self.no_positionals()
        paths = self.full_clean_paths()
        self.step(f"full clean of {self.project}")
        if self.stage_problem() and os.path.isdir(os.path.join(self.root, self.stage_dir)):
            self.info(f"PK_STAGE_DIR={self.stage_dir} stays: {self.stage_problem()}")
        if not paths and not self.clean_cache:
            self.info("nothing generated is present")
        else:
            for path in paths:
                out(f"  {self.disk_size(path):<8} {self.relative(path)}")
            if self.clean_cache:
                out(f"  {'cache':<8} this package in the local Conan cache")

            if self.dry_run:
                self.info("dry run: nothing deleted")
            elif self.assume_yes or self.ask("delete the above?"):
                # first, a pk of a shared kit can run from the build/ that goes next
                if self.clean_cache and self.package_tool(["remove", "--yes"]) != 0:
                    self.warn("removing the Conan cache entry failed")
                for path in paths:
                    self.remove(path)
                try:
                    os.rmdir(os.path.join(self.root, ".cache"))
                except OSError:
                    pass
                self.info("removed")
            else:
                self.info("nothing deleted")
                return 1

        owned = [self.relative(path) for path in paths]
        leftovers = []
        for line in lines(["git", "clean", "-ndX"]):
            entry = line[len("Would remove "):] if line.startswith("Would remove ") else line
            bare = entry.rstrip("/")
            covered = any(bare == o or bare.startswith(o + "/") or o.startswith(bare + "/") for o in owned)
            if not covered:
                leftovers.append(entry)
        if leftovers:
            out(f"\n{C.bold}ignored by git but not generated by the build, left alone:{C.reset}")
            for entry in leftovers:
                out(f"  {entry}")
        return 0

    def ask(self, prompt: str) -> bool:
        if not sys.stdin.isatty():
            self.die("not asking on a non-interactive input", "PK302",
                     fixes=[fix_hint(f"{self.self_name} {self.cmd} --yes    (when deleting is really wanted)")],
                     status=2)
        return confirm(prompt)

    def report(self, *fields: str) -> None:
        cleaned = [field.replace("|", "/").replace("\n", " ") for field in fields]
        self.report_lines.append("|".join(cleaned))

    def stage_problem(self) -> str:
        """Why PK_STAGE_DIR can't be emptied by 'pk stage' and deleted by 'pk full-clean', or ""."""
        stage = os.path.join(self.root, self.stage_dir)
        if not below(stage, self.root):
            return "it isn't in the project"
        if self.stage_dir != "stage" and lines(["git", "ls-files", "--", stage]):
            return "git has files in it"
        return self.in_the_way(self.stage_dir)

    def consumer_args(self) -> List[str]:
        """What a project linking this tree's library has to have the same:
        the compiler, and the sanitizers' and coverage's runtime."""
        args = [f"-D{key}={cache_get(self.tree, key)}" for key in ("CMAKE_CXX_COMPILER", "CMAKE_MAKE_PROGRAM")
                if self.generator_toolset() == "" and os.path.isabs(cache_get(self.tree, key) or "")
                and not generators.is_multi(self.generator)]
        flags = []
        sanitize = cache_get(self.tree, f"{self.prefix}_SANITIZE") or ""
        if normalize_value(sanitize) != "OFF" and os.environ.get("PK_CC_KIND") in toolchains.MSVC_KINDS:
            # as pk_add_options_target() does: without CMake's /RTC1, and with the standard library of the packages
            flags += ["/EHsc", f"/fsanitize={sanitize}", "/D_DISABLE_VECTOR_ANNOTATION=",
                      "/D_DISABLE_STRING_ANNOTATION="]
            args += ["-DCMAKE_CXX_FLAGS_DEBUG=/Ob0 /Od", "-DCMAKE_MSVC_RUNTIME_CHECKS="]
        elif normalize_value(sanitize) != "OFF":
            flags.append(f"-fsanitize={sanitize}")
        if normalize_value(cache_get(self.tree, f"{self.prefix}_COVERAGE")) == "ON":
            flags.append("--coverage")
        if self.local:
            args += [f"-D{key}={value}" for key, value in self.local.variables(self).items() if key.endswith("_DIR")]
        return args + ([f"-DCMAKE_CXX_FLAGS={' '.join(flags)}"] if flags else [])

    def cmd_stage(self) -> int:
        self.no_positionals()
        if self.stage_problem():
            self.die(f"PK_STAGE_DIR='{self.stage_dir}' must be a folder of its own inside the project", "PK202",
                     f"'pk stage' empties it, and {self.stage_problem()}",
                     fixes=[fix_hint(f"set PK_STAGE_DIR=stage in {self.layout.rel('helpers', 'pk/pk.conf')}")])
        self.prepare(False, False)
        self.build()

        stage = self.stage_dir
        stage_abs = os.path.join(self.root, stage)
        os.environ.pop("DESTDIR", None)  # a packager's: stage/ is always this project's own
        install = ["cmake", "--install", self.tree, *self.config_args(), "--prefix", native_path(stage_abs)]
        if self.dry_run:
            self.step(f"stage into {stage}")
            self.remove(stage)
            self.run(install)
            self.info(f"then: package file checks, pkg-config, consumer project, {stage}/pk-stage.txt")
            return 0

        v = self.v
        v.libdir = cache_get(self.tree, "CMAKE_INSTALL_LIBDIR") or "lib"
        v.on_result = lambda status, label: self.report("check", label, status)
        v.build_type = self.type
        v.pass_count = v.skip_count = 0
        v.failures = []

        for field, value in (
                ("project", self.project), ("version", cache_get(self.tree, "CMAKE_PROJECT_VERSION") or ""),
                ("type", self.type), ("platform", self.platform_label), ("preset", self.preset),
                ("tree", self.tree), ("git", output(["git", "describe", "--always", "--dirty"]) or "-"),
                ("date", datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))):
            self.report("meta", field, value)

        v.stage(f"Install into {stage}")
        self.remove(stage_abs)
        self.show(install)
        installed = v.attempt(f"install {self.tree}", install)
        if installed:
            for path in sorted(os.path.relpath(p, stage_abs).replace(os.sep, "/") for p in walk_files(stage_abs)):
                out(f"  {path}")
                self.report("file", path)

        v.stage("Package files")
        library_type = cache_get(self.tree, f"{self.prefix}_LIBRARY_TYPE")
        install_rules = cache_get(self.tree, f"{self.prefix}_INSTALL")
        if not installed:
            v.skip("package files (install failed)")
        elif library_type == "NONE" or normalize_value(install_rules) == "OFF":
            v.skip(f"package files ({self.prefix}_LIBRARY_TYPE=NONE or {self.prefix}_INSTALL=OFF)")
        elif not v.has_library:
            v.skip("package files (no library that pk_install_package() installs)")
        else:
            for expected in v.expected_install_files():
                if os.path.isfile(os.path.join(stage_abs, *expected.split("/"))):
                    v.ok(f"installed {expected}")
                else:
                    v.fail(f"missing {expected}")
            pc_dir = os.path.join(stage_abs, v.libdir, "pkgconfig")
            if not os.path.isfile(os.path.join(pc_dir, f"{v.package}.pc")):
                v.skip(f"pkg-config (no {v.package}.pc)")
            else:
                v.check_pkg_config(pc_dir)

        if self.no_consumer or self.cross or stage != "stage":
            v.stage("Consumer project")
            if self.no_consumer:
                v.skip("consumer (--no-consumer)")
            elif self.cross:
                v.skip("consumer (a cross build cannot run here)")
            else:
                v.skip(f"consumer (verify's consumer reads stage/, PK_STAGE_DIR is {stage})")
        elif installed:
            v.generator, v.consumer_args = self.generator, self.consumer_args()
            if v.stage_consumer():
                remove(v.consumer_dir)

        failed = sum(1 for line in self.report_lines if line.startswith("check|") and line.endswith("|fail"))
        self.report("result", "passed" if failed == 0 else "failed")

        report_path = os.path.join(stage_abs, "pk-stage.txt")
        if os.path.isdir(stage_abs):
            with open(report_path, "w", encoding="utf-8", errors="surrogateescape", newline="\n") as file:
                file.write('# pk stage report: one "kind|field|value" record per line\n'
                           "# kinds: meta (about the build), file (installed, relative to this\n"
                           "# directory), check (label|pass, fail or skip), result (passed/failed)\n")
                file.write("".join(f"{line}\n" for line in self.report_lines))

        out(f"\n{C.bold}---- stage {self.type} ----{C.reset}")
        out(f"passed: {v.pass_count}  skipped: {v.skip_count}  failed: {failed}")
        if os.path.isfile(report_path):
            out(f"report: {stage}/pk-stage.txt")
        if failed:
            checks = v.pass_count + failed
            first = v.failures[0] if v.failures else ""
            program = self.relative(os.path.normpath(v.consumer_source)) if v.consumer_source else ""
            fixes = []
            if program and any(re.search(r"(?:build|run) consumer", each) for each in v.failures):
                fixes = [fix_hint(f"make {program} use what your library has now    (the program pk builds against "
                                  "the installed library)")]
            self.die(f"{failed} of {checks} checks of the installed package failed", "PK702",
                     f"first: {first}" if first else "", fixes)
        return 0

    def map_sync_paths(self, paths: List[str]) -> List[Tuple[str, str]]:
        """(QCDX path, path here) for each synced path. QCDX has the classic
        tree; a kit part this project left out (pk-setup without CI) is skipped."""
        known = dict(pktree.sync_map(self.layout))
        pairs = []
        for path in paths:
            path = path.strip("/")
            if path == pktree.PK_SETUP and path not in known:
                continue
            for up, here in sorted(known.items(), key=lambda pair: -len(pair[0])):
                if path == up or path.startswith(up + "/"):
                    pairs.append((path, here + path[len(up):]))
                    break
            else:
                pairs.append((path, path))
        return pairs

    def state_get(self, key: str) -> str:
        try:
            with open(self.sync_state, encoding="utf-8", errors="surrogateescape") as file:
                for line in file:
                    if line.startswith(f"{key}="):
                        return line.rstrip("\r\n")[len(key) + 1:]
        except OSError:
            pass
        return ""

    def state_write(self, url: str, branch: str, commit: str) -> None:
        os.makedirs(os.path.dirname(self.sync_state), exist_ok=True)
        with open(self.sync_state, "w", encoding="utf-8", errors="surrogateescape", newline="\n") as file:
            file.write('# Written by "pk sync": the template cmake/projectkit comes from and\n'
                       "# the template commit it was last synced to. Keep it committed.\n"
                       f"url={url}\nbranch={branch}\ncommit={commit}\n")

    @staticmethod
    def normalize_url(url: str) -> str:
        url = re.sub(r"^[a-z+]*://", "", url, count=1)
        url = re.sub(r"^[^@/]*@", "", url, count=1)
        url = url.replace(":", "/", 1)
        url = re.sub(r"\.git$", "", url)
        return url.rstrip("/").lower()

    def remembered_url(self, url: str, state_url: str) -> str:
        if "://" in url or re.search(r"@.*:", url):
            return url
        return state_url or self.upstream_url

    def git_ok(self, *args: str) -> bool:
        return capture(["git", *args])[0] == 0

    def detect_base(self, tip: str) -> Optional[Tuple[str, int]]:
        """The QCDX commit whose kit is nearest to the one here (HEAD), and how
        many lines differ: path by path, so a kit that lives elsewhere still
        compares. In as few git processes as it takes, Windows starts them slowly."""
        commits = lines(["git", "rev-list", "--max-count=500", tip, "--", *[up for up, _ in self.sync_pairs]])
        found = git_objects([f"HEAD:{here}" for _, here in self.sync_pairs]
                            + [f"{commit}:{up}" for commit in commits for up, _ in self.sync_pairs])
        count = len(self.sync_pairs)
        best: Optional[Tuple[str, int]] = None
        for start, commit in enumerate(commits, 1):
            changed = 0
            for theirs, ours in zip(found[start * count:], found[:count]):
                changed += lines_between(theirs, ours)
                if best is not None and changed >= best[1]:
                    break
            if best is None or changed < best[1]:
                best = (commit, changed)
            if changed == 0:
                break
        return best

    def differing_kit_files(self, commit: str) -> List[str]:
        found = []
        for up, here in self.sync_pairs:
            folder = output(["git", "cat-file", "-t", f"HEAD:{here}"]) == "tree"
            for name in lines(["git", "diff", "--name-only", f"{commit}:{up}", f"HEAD:{here}"]):
                found.append(f"{here}/{name}" if folder and name else here)
        return sorted(set(found))

    def map_patch(self, patch: str) -> None:
        """Rewrite the QCDX paths in a 'git diff' to where the kit lives here."""
        def mapped(path: str) -> str:
            for up, here in sorted(self.sync_pairs, key=lambda pair: -len(pair[0])):
                if path == up or path.startswith(up + "/"):
                    return here + path[len(up):]
            return path

        header = re.compile(rb"^(diff --git a/)(\S+)( b/)(\S+)$|^(--- a/|\+\+\+ b/)(\S+)$|"
                            rb"^(rename from |rename to |copy from |copy to )(\S+)$")
        with open(patch, "rb") as file:
            text = file.read().split(b"\n")
        result = []
        for line in text:
            match = header.match(line)
            if match is None:
                result.append(line)
            elif match.group(1):
                result.append(match.group(1) + mapped(match.group(2).decode()).encode() + match.group(3)
                              + mapped(match.group(4).decode()).encode())
            elif match.group(5):
                result.append(match.group(5) + mapped(match.group(6).decode()).encode())
            else:
                result.append(match.group(7) + mapped(match.group(8).decode()).encode())
        with open(patch, "wb") as file:
            file.write(b"\n".join(result))

    def short_log(self, commit: str) -> str:
        return output(["git", "log", "-1", "--format=%h %s", commit])

    def sync_plain(self) -> int:
        """pk sync with no version control: plainsync's 3-way merge against
        .pk/sync-base.zip, from --from or the QCDX running pk."""
        source = None
        try:
            source = plainsync.open_source(self.sync_from, os.environ.get("PK_QCDX_KIT", ""))
            theirs_files = plainsync.files_of(source.folder, self.sync_pairs, local=False)
            theirs = plainsync.read_files(theirs_files)
            base = plainsync.read_base(self.root)
            with open(os.path.join(self.layout.path(self.root, "kit"), "VERSION"), encoding="utf-8") as file:
                kit_version = file.read().strip()
            if base is None and self.sync_base:
                given = plainsync.open_source(self.sync_base, "")
                try:
                    base = plainsync.read_files(plainsync.files_of(given.folder, self.sync_pairs, local=False))
                finally:
                    if given.cleanup:
                        shutil.rmtree(given.cleanup, ignore_errors=True)
            if base is None and source.version == kit_version:
                base = theirs  # the kit here came from this very QCDX
                self.info(f"recorded {source.label} as the kit's base ({plainsync.BASE_FILE})")
            if base is None:
                self.die(f"no record of the QCDX this kit came from ({plainsync.BASE_FILE})", "PK802",
                         f"the kit here is QCDX {kit_version}'s, not {source.label}'s; without git, pk "
                         f"needs QCDX {kit_version} itself to tell your changes from QCDX's",
                         [fix_hint(f"{self.self_name} sync --base=qcdx-{kit_version}.tar.gz    (that release's "
                                   "archive, from QCDX's GitHub releases, or a folder of it)")], status=2)
                return 2
            self.step(f"{source.label} into the kit here (no version control: a 3-way merge against "
                      f"{plainsync.BASE_FILE})")
            changes = plainsync.plan(self.root, self.sync_pairs, base, theirs, source.label)
            marks = {"add": "A", "update": "M", "delete": "D", "conflict": "C", "keep": "-"}
            for change in changes:
                note = {"conflict": f"  ({change.conflicts} conflict{'s' if change.conflicts > 1 else ''})",
                        "keep": "  (QCDX changed or removed it; the project's own stays)"}.get(change.kind, "")
                out(f"  {marks[change.kind]} {change.local}{note}")
            if self.dry_run:
                self.info("dry run: nothing changed")
                return 0
            plainsync.perform(self.root, changes, theirs_files)
            plainsync.write_base(self.root, theirs)
            self.state_write(self.remembered_url(self.sync_from, self.state_get("url")),
                             self.state_get("branch") or self.upstream_branch, f"v{source.version}")
        except plainsync.SyncError as error:
            self.die(str(error), "PK801", status=2)
            return 2
        finally:
            if source is not None and source.cleanup:
                shutil.rmtree(source.cleanup, ignore_errors=True)
        conflicts = [change for change in changes if change.kind == "conflict"]
        if not changes:
            self.info(f"kit is up to date with {source.label}")
        elif conflicts:
            out(f"\n{C.red}conflicts{C.reset}: both sides changed the same lines in:")
            for change in conflicts:
                out(f"  {change.local}")
            out("\nfix the <<<<<<< ======= >>>>>>> blocks in those files; the next sync starts from "
                f"{source.label}")
            return 1
        else:
            self.info(f"synced to {source.label}; {self.sync_state} and {plainsync.BASE_FILE} record it")
        return 0

    def in_git(self) -> bool:
        return capture(["git", "rev-parse", "--is-inside-work-tree"])[1].strip() == "true"

    def git_refuses(self) -> bool:
        """git won't work in a folder another user owns (a container's volume,
        /mnt/c in WSL, sudo) until it is told to: that is no missing repository."""
        code, text = capture(["git", "rev-parse", "--is-inside-work-tree"], merge=True)
        return code != 0 and "safe.directory" in text

    def trust_fix(self) -> List[str]:
        return ["git", "config", "--global", "--add", "safe.directory", native_path(self.root)]

    def sync_run(self, patch: str) -> int:
        if not self.in_git():
            if self.git_refuses():
                self.die("git refuses to work here: another user owns this folder", "PK800",
                         "a repository only does what its owner put in its configuration, so git asks first",
                         [fix_run(self.trust_fix(), "trust this folder")])
            return self.sync_plain()
        paths = [up for up, _ in self.sync_pairs]
        here = [local for _, local in self.sync_pairs]
        if not self.git_ok("rev-parse", "--verify", "-q", "HEAD"):
            self.die("sync needs at least one commit in this repository", "PK800",
                     fixes=[fix_hint('git add -A && git commit -m "First commit"')])
        if self.git_ok("rev-parse", "--verify", "-q", "MERGE_HEAD"):
            self.die("a merge is in progress", "PK800",
                     fixes=[fix_hint("finish it (git commit) or drop it (git merge --abort)")])
        if not self.git_ok("diff", "--cached", "--quiet"):
            self.die("you have staged changes", "PK800", "the sync commit must hold only the kit",
                     [fix_hint("commit them, or unstage them: git restore --staged .")])
        dirty = lines(["git", "status", "--porcelain", "--", *here, self.sync_state])
        if dirty:
            self.die("uncommitted changes in synced paths", "PK800", details=[f"  {line}" for line in dirty],
                     fixes=[fix_run(["git", "stash", "push", "--", *here, self.sync_state],
                                    "stash them ('git stash pop' brings them back)"),
                            fix_hint("or commit them")])

        state_url = self.state_get("url")
        url = self.sync_from or state_url or self.upstream_url
        branch = self.sync_branch or self.state_get("branch") or self.upstream_branch
        name = re.split(r"[/\\]", re.sub(r"\.git$", "", url).rstrip("/"))[-1] or "template"

        origin = output(["git", "remote", "get-url", "origin"])
        if origin and self.normalize_url(origin) == self.normalize_url(url):
            self.info(f"this repository is the template ({url}); there is nothing to sync from")
            return 0

        self.step(f"fetch {url} ({branch})")
        fetch = [*GIT, "fetch", "--no-tags", "--quiet", url, f"+refs/heads/{branch}:{UPSTREAM_REF}"]
        self.show(fetch)
        if run(fetch) != 0:
            self.die(f"could not fetch branch '{branch}' of {url}", "PK801",
                     fixes=[fix_hint(f"{self.self_name} sync --from /path/to/a/QCDX/clone")])

        tip = output(["git", "rev-parse", f"{UPSTREAM_REF}^0"])
        if self.git_ok("merge-base", "--is-ancestor", "HEAD", tip):
            self.info(f"HEAD is already part of {name}'s history: this is the template or an unchanged copy of it")
            return 0

        state_commit = self.state_get("commit")
        if self.sync_base:
            base = output(["git", "rev-parse", "--verify", "-q", f"{self.sync_base}^0"])
            if not base:
                self.die(f"--base {self.sync_base} is not a commit in {name}", "PK802", status=2)
            self.info(f"base: {self.sync_base} (--base)")
        elif state_commit and self.git_ok("merge-base", "--is-ancestor", state_commit, tip):
            base = state_commit
            self.info(f"base: {self.short_log(base)} (last sync)")
        else:
            if state_commit:
                self.warn(f"last synced commit {state_commit[:7]} is not in {url} {branch} "
                          "(not pushed yet, or history rewritten); searching instead")
            self.step(f"find the {name} commit this kit matches")
            found = self.detect_base(tip)
            if found is None:
                self.die(f"no commit in {name} touches: {' '.join(paths)}", "PK802",
                         fixes=[fix_hint(f"{self.self_name} sync --base COMMIT    (the {name} commit the kit is)")])
                return 1
            base, changed = found
            self.info(f"base: {self.short_log(base)}")
            if changed > 0:
                self.info("1 line of the kit here differs from it and is kept, in:" if changed == 1 else
                          f"{changed} lines of the kit here differ from it and are kept, in:")
                for path in self.differing_kit_files(base):
                    out(f"    {path}")
                self.info(f"if that base is wrong, pass --base with the right {name} commit")

        short = output(["git", "rev-parse", "--short", tip])
        remembered = self.remembered_url(url, state_url)

        if self.git_ok("diff", "--quiet", base, tip, "--", *paths):
            self.info(f"kit is up to date with {name} {short}")
            if state_commit and not self.git_ok("merge-base", "--is-ancestor", state_commit, tip):
                self.info(f"{self.sync_state} keeps {state_commit[:7]}, which is newer than {url} {branch}")
                return 0
            if state_commit != tip or state_url != remembered:
                if self.dry_run:
                    self.info(f"dry run: would record {name} {short} in {self.sync_state}")
                    return 0
                self.state_write(remembered, branch, tip)
                run(["git", "add", self.sync_state])
                if not self.no_commit:
                    if self.run([*GIT, "commit", "-q", "-m", f"Record projectkit upstream {name} {short}"]):
                        self.die("commit failed; the change is staged, commit it yourself", "PK803")
                    self.info(f"recorded {name} {short} in {self.sync_state}")
                else:
                    self.info(f"staged {self.sync_state}; commit it when ready")
            return 0

        self.step(f"{name} changes since {output(['git', 'rev-parse', '--short', base])}")
        run(["git", "log", "--format=  %h %s", f"{base}..{tip}", "--", *paths])
        flush()
        with open(patch, "wb") as file:
            subprocess.run(["git", "diff", "--full-index", "--binary", base, tip, "--", *paths], stdout=file)
        self.map_patch(patch)
        for line in capture(["git", "apply", "--stat", patch])[1].splitlines():
            out(f" {line}")

        if self.dry_run:
            self.info("dry run: nothing changed")
            return 0

        self.step("apply as a 3-way merge")
        self.info("git apply --3way with the changes listed above")
        apply_failed = run(["git", "apply", "--3way", "--whitespace=nowarn", patch]) != 0

        self.state_write(remembered, branch, tip)
        run(["git", "add", self.sync_state])
        message = f"Sync projectkit from {name} {short}"

        conflicts = lines(["git", "diff", "--name-only", "--diff-filter=U"])
        if apply_failed or conflicts:
            out(f"\n{C.red}conflicts{C.reset}: both sides changed the same lines in:")
            for path in conflicts:
                out(f"  {path}")
            out("\nfix the <<<<<<< ======= >>>>>>> blocks in those files, then:")
            out(f"  git add {' '.join(conflicts)}")
            out(f'  git commit -m "{message}"')
            out("or undo the whole sync (your other uncommitted work is kept): git reset --merge")
            return 1

        if self.no_commit:
            self.info(f"staged: review with 'git diff --cached', then: git commit -m \"{message}\"")
            return 0

        self.step("commit")
        full_tip = output(["git", "rev-parse", tip])
        if self.run([*GIT, "commit", "-q", "-m", message, "-m", f"Upstream: {url} {branch} {full_tip}"]):
            self.die("commit failed; the sync is staged", "PK803",
                     fixes=[fix_hint(f'git commit -m "{message}"')])
        for line in capture(["git", "show", "--stat", "--format=  %h %s", "HEAD"])[1].splitlines():
            out(f" {line}")
        return 0

    def cmd_sync(self) -> int:
        self.no_positionals()
        shared = pktree.shared_kit(self.root)
        if shared:
            self.die(f"this project is on the shared kit {shared}: there is no kit in it to sync", "PK209",
                     "a shared kit is updated by moving the project to another one",
                     [fix_hint("pk kit use VERSION    (a newer kit; 'pk kit list' shows them)"),
                      fix_hint("pk kit vendor    (the kit back in the tree, then sync)")],
                     docs=["kit:KIT.md"], status=2)
        handle, patch = tempfile.mkstemp(prefix="pk-sync.")
        os.close(handle)
        try:
            return self.sync_run(patch)
        finally:
            os.remove(patch)

    def source_files(self) -> List[str]:
        """The project's C and C++ files: git's tracked and new ones, or with no
        git every one outside what the build makes and the kit."""
        suffixes = tuple(f".{ext}" for ext in pktree.CODE_EXTS)
        if self.in_git():
            return [name for name in lines(["git", "ls-files", "-co", "--exclude-standard", "--",
                                            *[f"*{s}" for s in suffixes]]) if not self.is_input(name)]
        skip = {".git", ".pk", "build", self.stage_dir, "_install", "node_modules"}
        found = []
        for directory, dirs, names in os.walk(self.root):
            rel = os.path.relpath(directory, self.root).replace(os.sep, "/")
            dirs[:] = sorted(d for d in dirs if not (rel == "." and d in skip) and not d.startswith("cmake-build-")
                             and d != "__pycache__")
            for name in sorted(names):
                path = name if rel == "." else f"{rel}/{name}"
                if name.endswith(suffixes) and not self.is_input(path):
                    found.append(path)
        return found

    def is_input(self, path: str) -> bool:
        """Whether a file is what a fuzz test is given (corpus/fuzz_NAME/, next to it), which stays as it is."""
        given = re.match(r"(.*/|)corpus/([^/]+)/", path)
        return given is not None and any(os.path.isfile(os.path.join(self.root, f"{given[1]}{given[2]}.{ext}"))
                                         for ext in pktree.SOURCE_EXTS)

    def format_needs(self) -> str:
        """The clang-format version .clang-format is written for, by the newest setting of the template's in it."""
        try:
            with open(os.path.join(self.root, ".clang-format"), encoding="utf-8", errors="replace") as file:
                newer = re.search(r"^(InsertNewlineAtEOF|LineEnding)[ \t]*:", file.read(), re.MULTILINE)
        except OSError:
            newer = None
        if newer:
            tools.need("clang-format", (16,))
        return newer.group(1) if newer else ""

    def format_fixes(self) -> List[Dict[str, object]]:
        argv = tools.python_install("clang-format")
        return ([fix_run(argv, "installs a new one")] if argv else [fix_hint(f"{systems.hint('pipx')} && "
                                                                            "pipx install clang-format")]) + [
            fix_hint("PK_CLANG_FORMAT=PATH    (a newer one that is here already)")]

    def check_clang_format(self, path: str) -> None:
        setting = self.format_needs()
        self.require_tools("clang-format")
        old = tools.too_old("clang-format")
        if old:
            self.die(f".clang-format has {setting}, which needs clang-format 16 or newer, and this one is "
                     f"{spelled(old)}", "PK300", f"{tools.find('clang-format')} is the newest one pk found",
                     self.format_fixes())
        code, said = capture(["clang-format", "--dump-config", path], merge=True)
        wrong = re.search(r"\.clang-format:(\d+):\d+: error: (.*)", said)
        if code and wrong:
            self.die(f".clang-format line {wrong.group(1)}: {wrong.group(2)}", "PK202",
                     "clang-format can't read it: a word it doesn't know is misspelled or from a newer clang-format",
                     [fix_hint(f"correct .clang-format line {wrong.group(1)}"), *self.format_fixes()])

    def cmd_format(self) -> int:
        self.format_needs()
        self.require_tools("clang-format")
        if self.positional:
            files = list(self.positional)
        else:
            files = [f for f in self.source_files() if not f.startswith(tuple(self.format_exclude))]
        if not files:
            self.info("no C or C++ files to format")
            return 0
        self.check_clang_format(files[0])

        if self.check:
            self.step(f"check formatting of {len(files)} files")
            bad = [f for f in files if capture(["clang-format", "--dry-run", "--Werror", f])[0] != 0]
            if bad:
                for path in bad:
                    out(f"  needs formatting: {path}")
                out(f"fix with: {self.self_name} format")
                return 1
            self.info(f"all {len(files)} files are formatted")
            return 0

        self.step(f"format {len(files)} files")
        for path in files:
            argv = ["clang-format", "-i", path]
            if self.run(argv) if self.loud else run(argv):
                return 1
        return 0

    def cmd_status(self) -> int:
        self.no_positionals()
        describe = output(["git", "describe", "--always", "--dirty"]) or "-"
        out(f"{C.bold}{self.project}{C.reset} {describe}  ({self.root}, prefix {self.prefix})")
        version = kits.version_of(KIT_DIR) or "?"
        shared = pktree.shared_kit(self.root)
        where = f"shared {shared}" if shared else f"in {self.layout.rel('kit')}/"
        newer = self.newer_qcdx(version)
        out(f"kit {version} {where}" + (f"    {C.yellow}{newer}: '{self.self_name} sync'{C.reset}"
                                        if newer and "pipx" not in newer else f"    {newer}" if newer else ""))

        local = self.of_workspace(lambda: workspace.of(self.root))
        if local:
            out(f"workspace {local.workspace.name}" + (f": {local.said()}" if local.taken else ""))

        out(f"\n{C.bold}build trees{C.reset}")
        caches = sorted(glob.glob(os.path.join("build", "*", "CMakeCache.txt")))
        for cache in caches:
            tree = os.path.dirname(cache).replace(os.sep, "/")
            line = f"  {tree:<34} {cache_get(tree, 'CMAKE_BUILD_TYPE') or '-':<15}"
            generator = cache_get(tree, "CMAKE_GENERATOR") or ""
            if generator and generator != "Ninja":
                line += f" [{generator}]"
            compiler = os.path.basename(cache_get(tree, "CMAKE_CXX_COMPILER") or "")
            if compiler:
                line += f" {compiler}"
            for option in STATUS_OPTIONS:
                value = cache_get(tree, f"{self.prefix}_{option}") or ""
                state = normalize_value(value)
                if option == "BUILD_TESTS" and state == "ON":
                    line += " tests"
                elif option == "BUILD_APPS" and state == "OFF":
                    line += " no-apps"
                elif option == "LIBRARY_TYPE" and state != "OFF":
                    line += f" lib={value.lower()}"
                elif option == "SANITIZE" and state != "OFF":
                    line += f" sanitize={value}"
                elif state == "ON" and option in ("WERROR", "SA_ALL", "LTO", "COVERAGE", "VALGRIND"):
                    line += " " + {"WERROR": "werror", "SA_ALL": "analyze", "LTO": "lto",
                                   "COVERAGE": "coverage", "VALGRIND": "valgrind"}[option]
            out(line)
        if not caches:
            out(f"  none yet, '{self.self_name} build' creates one")

        out(f"\n{C.bold}Conan output{C.reset}")
        toolchains = sorted(glob.glob(os.path.join("build", "*", "generators", "conan_toolchain.cmake")))
        for toolchain in toolchains:
            directory = os.path.dirname(os.path.dirname(toolchain))
            if stamp_get(directory, "key") is not None:
                with_tests = stamp_get(directory, "tests") == "1"
                state = "installed by pk, " + ("with Catch2" if with_tests else "without Catch2")
            else:
                state = "installed outside pk (next pk use reinstalls once)"
            out(f"  {directory.replace(os.sep, '/'):<34} {state}")
        if not toolchains:
            out("  none")

        out(f"\n{C.bold}{self.stage_dir}/{C.reset}")
        report = os.path.join(self.stage_dir, "pk-stage.txt")
        if os.path.isfile(report):
            with open(report, encoding="utf-8", errors="surrogateescape") as file:
                records = [line.rstrip("\n") for line in file if not line.startswith("#")]
            meta = {r.split("|")[1]: r.split("|", 2)[2] for r in records if r.startswith("meta|") and r.count("|") >= 2}
            checks = sum(1 for r in records if r.startswith("check|"))
            result = next((r[len("result|"):] for r in records if r.startswith("result|")), "")
            out(f"  {meta.get('type', '')} from {meta.get('preset', '')}, {meta.get('date', '')}, "
                f"{checks} checks, {result}")
        elif os.path.isdir(self.stage_dir):
            out("  present, not made by stage (no pk-stage.txt)")
        else:
            out("  none")

        out(f"\n{C.bold}compile_commands.json{C.reset}")
        if os.path.islink("compile_commands.json"):
            out(f"  -> {os.readlink('compile_commands.json')}")
        elif os.path.isfile("compile_commands.json"):
            out("  copy (not a link)")
        else:
            out("  none")
        return 0

    def cmd_list(self) -> int:
        self.no_positionals()
        out(f"{C.bold}build types{C.reset}  {' '.join(BUILD_TYPES)} (default {self.default_type})")

        out(f"\n{C.bold}apps{C.reset} (pk run NAME)")
        apps = self.app_names()
        for app in apps or ["none"]:
            out(f"  {app}")

        out(f"\n{C.bold}libraries{C.reset}")
        libraries = self.library_names()
        for library in libraries or ["none"]:
            out(f"  {library}")

        out(f"\n{C.bold}cross targets{C.reset} (pk build -x NAME)")
        names = self.cross_names()
        for name in names:
            result = targets.availability(f"cross-{name}", self.root, "strict")
            if result is None:
                out(f"  {name}")
            elif result[0]:
                self.cross, self._emulator = name, None
                out(f"  {name:<28} {C.green}ready{C.reset}{self.emulator.runs}")
            else:
                out(f"  {name:<28} {result[1] or 'not available'}")
        if not names:
            out(f"  none ({self.self_name} cross add NAME)")

        out(f"\n{C.bold}native presets{C.reset}")
        crossed = {self.naming.cross(name, build_type) for name in names for build_type in BUILD_TYPES}
        for preset in preset_query("configure-presets"):
            if preset not in crossed:
                out(f"  {preset}")
        return 0

    def tool_line(self, tool: str, need: str) -> bool:
        if have(tool):
            code, said = capture([tool, "--version"])
            text = [line.strip() for line in said.splitlines() if line.strip()]
            version = next((line for line in text if re.search(r"\d+\.\d+", line)), text[0] if text else "")
            if code and not version:  # a script whose Python is gone (pipx after an upgrade), another system's program
                told = capture([tool, "--version"], merge=True)[1].strip().splitlines()
                return self.check_line(False, tool, f"{tools.find(tool)} does not run: "
                                       f"{told[-1].strip() if told else f'exit code {code}'}",
                                       "install it again", warn=need != "required")
            source = tools.where(tool)
            found = "" if source == "PATH" else f"  {C.dim}({tools.find(tool)}, from {source}){C.reset}"
            out(f"  {C.green}OK{C.reset}    {tool:<13} {version}{found}")
            return True
        if need == "required":
            out(f"  {C.red}MISS{C.reset}  {tool:<13} required")
            return False
        out(f"  {C.yellow}--{C.reset}    {tool:<13} optional: {need}")
        return True

    def compiler_in_use(self) -> Tuple[str, str]:
        """The C compiler the native profile picks: the tool, and its kind
        (gcc, clang, apple-clang) for the version table."""
        wanted = self.default_toolchain or ("msvc" if self.only_visual_studio() else "")
        if wanted and wanted != "auto":
            if os.name == "nt" and toolchains.msvc_family(wanted) in toolchains.MSVC_KINDS:
                try:
                    env, _batch = msvc.environment(self.root)
                    msvc.apply(env)
                except msvc.MsvcError:
                    return "", ""
            try:
                picked = toolchains.resolve(wanted)
            except toolchains.ToolchainError:
                return "", ""
            text = "" if picked.kind else capture([picked.cc, "--version"], merge=True)[1]
            return picked.cc, toolchains.kind_of(picked, text)
        return toolchains.detected()

    def check_line(self, ok: bool, label: str, detail: str, fix: str = "", warn: bool = False) -> bool:
        if ok:
            out(f"  {C.green}OK{C.reset}    {label:<13} {detail}")
            return True
        mark = f"{C.yellow}WARN{C.reset}" if warn else f"{C.red}BAD{C.reset} "
        out(f"  {mark}  {label:<13} {detail}")
        if fix:
            out(f"  {C.dim}      {'':<13} fix: {fix}{C.reset}")
        return warn

    def doctor_kit(self) -> bool:
        """The kit's lines of 'pk doctor': where it comes from, and whether a
        shared one is installed and unchanged."""
        version = kits.version_of(KIT_DIR) or "?"
        ref = pktree.shared_kit(self.root)
        newer = self.newer_qcdx(version)
        if not ref:
            ok = self.check_line(True, "kit", f"{version} in {self.layout.rel('kit')}/ "
                                 f"(vendored; 'pk kit share' shares it)")
            if newer:
                self.check_line(False, "update", newer, f"{self.self_name} sync", warn=True)
            return ok
        found = kits.find(ref)
        if found is None:
            return self.check_line(False, "kit", f"shared kit {ref} is not installed", f"pk kit install "
                                   f"{ref}" if kits.is_version(ref) else "pk kit import FILE")
        problems_ = kits.check(found)
        pulled = kits.pulled(self.root)
        ok = self.check_line(not problems_, "kit", f"shared {ref} ({kits.kind_of(ref)}, {version}) in {found}"
                             + (f"; {len(pulled)} pulled file{'s' if len(pulled) != 1 else ''}" if pulled else ""),
                             "pk kit install --force" if kits.is_version(ref) else
                             f"pk kit save {ref} --force    (where it was made)", warn=True)
        for problem in problems_:
            out(f"  {C.dim}      {'':<13} {problem}{C.reset}")
        if newer and kits.is_version(ref):
            installed = os.environ.get("PK_QCDX_VERSION", "")
            self.check_line(False, "update", newer, f"pk kit use {installed}", warn=True)
        return ok

    def doctor_managers(self) -> bool:
        """Where the packages come from, and whether what each manager needs
        is here."""
        broken = managers.broken(self.root)
        if broken:
            return self.check_line(False, "deps.json", broken, "correct it there    (git diff deps.json)")
        ok = True
        try:
            self.plan.toolchain
        except managers.ManagerError as error:
            ok = self.check_line(False, "managers", str(error).split("; move")[0],
                                 f"{self.self_name} dep set NAME --manager MANAGER") and ok
        several = len(self.plan.managers) > 1
        for manager in self.plan.managers:
            names = f" ({', '.join(self.plan.names(manager))})" if several else ""
            out(f"  {C.green}OK{C.reset}    {'manager':<13} {manager}: {managers.MEANING[manager]}{names}")
        used = self.plan.managers
        if "vcpkg" in used:
            root, why = managers.find_vcpkg_root()
            ok = self.check_line(bool(root), "vcpkg", root or why,
                                 "git clone https://github.com/microsoft/vcpkg.git ~/vcpkg && "
                                 "~/vcpkg/bootstrap-vcpkg.sh   (or set VCPKG_ROOT)") and ok
        if "conda" in used:
            tool, kind = managers.find_conda()
            ok = self.check_line(bool(tool), "conda", f"{tool} ({kind})" if tool else kind,
                                 "\"${SHELL}\" <(curl -L micro.mamba.pm/install.sh)   (micromamba)") and ok
            if tool and os.name == "nt" and self.compiler_in_use()[1] == "gcc":
                self.check_line(False, "conda", "conda-forge's Windows packages are built with MSVC, and C++ "
                                "ones don't link with MinGW's g++", "keep C libraries on conda, or use "
                                "vcpkg (x64-mingw-dynamic) or MSYS2's own packages (system)", warn=True)
        if "spack" in used:
            spack, why = managers.find_spack()
            ok = self.check_line(bool(spack), "spack", spack or why,
                                 "git clone --depth=2 https://github.com/spack/spack.git ~/spack") and ok
        if "xrepo" in used:
            xmake = tools.find("xmake")
            ok = self.check_line(bool(xmake), "xmake", xmake or "not found, xrepo needs it",
                                 "https://xmake.io (its installer), or -DXMAKE_CMD=/path/to/xmake") and ok
        if "conan" not in used:
            self.tool_line("conan", "cross builds, verify, package and release")
        others = [name for name, manager in self.plan.of.items() if manager != "conan"]
        if "conan" in used and others and not managers.conanfile_filters(self.root):
            self.check_line(False, "conanfile.py", f"installs every package with Conan, {', '.join(others)} too",
                            "give it the template's _pk_deps() (PK_DEP.md, 'Mixing managers')", warn=True)
        presets = os.path.join(self.root, "CMakePresets.json")
        try:
            wanted = self.plan.toolchain
        except managers.ManagerError:
            return ok
        have_toolchain = managers.presets_toolchain(presets)
        if os.path.isfile(presets) and have_toolchain != wanted:
            ok = self.check_line(False, "presets", f"native presets have {have_toolchain or 'no'} toolchain, "
                                 f"deps.json needs {wanted or 'none'}", f"{self.self_name} dep switch") and ok
        return ok

    @staticmethod
    def newer_qcdx(version: str) -> str:
        """What 'pk doctor' says when the global pk (QCDX) that ran this is
        another version than the kit: '' when they are the same."""
        installed = os.environ.get("PK_QCDX_VERSION", "")

        def key(text: str) -> Tuple[int, ...]:
            return tuple(int(part) for part in re.findall(r"\d+", text.split("-")[0])[:3])

        if not installed or not version or installed == version or not key(installed) or not key(version):
            return ""
        if key(installed) > key(version):
            return f"QCDX {installed} is installed, the kit is {version}"
        return f"the kit ({version}) is newer than QCDX {installed}: 'pipx upgrade qcdx'"

    def cmd_doctor(self) -> int:
        self.no_positionals()
        failed = False
        system = host_platform()
        msystem = os.environ.get("MSYSTEM", "")
        host = f"{C.bold}host{C.reset}     {system} {host_arch()}"
        if msystem:
            host += f" (MSYSTEM={msystem})"
        out(f"{host}, python {sys.version.split()[0]}")
        out(f"{C.bold}project{C.reset}  {self.project} at {self.root}\n")

        out(f"{C.bold}required{C.reset}")
        build_tool = generators.tool(self.default_generator()) or "ninja"
        required = ("conan", "cmake", "ctest", build_tool) if "conan" in self.plan.managers else \
            ("cmake", "ctest", build_tool)
        in_git = self.in_git()
        if in_git:
            required += ("git",)
        picked = self.compilers
        self.format_needs()
        every = [*required, "conan", "clang-format", "clang-tidy", "cppcheck", "ccache", "pkg-config", "valgrind",
                 "abidiff", *([picked.cc, picked.cxx] if picked else []), "gcc", "cc", "clang"]
        found = [tool for tool in dict.fromkeys(every) if have(tool)]
        compilers = {"gcc", "cc", "clang", *([picked.cc, picked.cxx] if picked else [])}
        prefetch_versions([([tool, "--version"], False) for tool in found] +
                          [([tool, "--version"], True) for tool in found if tool in compilers])
        for tool in required:
            if not self.tool_line(tool, "required"):
                failed = True
                hint = self.install_hint(tool)
                out(f"  {C.dim}      {'':<13} fix: {hint}{C.reset}")
        compiler, kind = self.compiler_in_use()
        if compiler:
            self.tool_line(compiler, "required")
        else:
            out(f"  {C.red}MISS{C.reset}  {'compiler':<13} required: gcc, clang or cc")
            out(f"  {C.dim}      {'':<13} fix: {self.install_hint('gcc')}{C.reset}")
            failed = True

        out(f"\n{C.bold}optional{C.reset}")
        if tools.too_old("clang-format"):
            self.check_line(False, "clang-format", f"{spelled(tools.too_old('clang-format'))} is older than "
                            ".clang-format needs (16)", problems.fix_text(self.format_fixes()[0], self.self_name),
                            warn=True)
        else:
            self.tool_line("clang-format", "pk format")
        self.tool_line("clang-tidy", "pk analyze")
        self.tool_line("cppcheck", "pk analyze")
        self.tool_line("ccache", "faster rebuilds (sccache works too)")
        self.tool_line("pkg-config", "verify's pkg-config check")
        if system == "linux":
            self.tool_line("valgrind", "pk memcheck")
        if system not in ("macos", "windows"):
            self.tool_line("abidiff", "pk abi, to see types too")

        out(f"\n{C.bold}versions{C.reset}")
        python_ok = sys.version_info >= (3, 9)
        failed = not self.check_line(python_ok, "python", f"{sys.version.split()[0]}" + (
            "" if python_ok else ", pk needs 3.9+"), "install Python 3.9 or newer") or failed

        if have("cmake"):
            found = re.search(r"(\d+)\.(\d+)(?:\.\d+)?", output(["cmake", "--version"]))
            if found:
                ok = not tools.too_old("cmake")
                wanted = spelled(self.cmake_needed)
                failed = not self.check_line(ok, "cmake", found.group(0) + ("" if ok else f", the project needs "
                                             f"{wanted}+"), self.install_hint("cmake", wanted)) or failed

        if have("conan"):
            found = re.search(r"(\d+)\.(\d+)(?:\.\d+)?", output(["conan", "--version"]))
            if found:
                version = (int(found.group(1)), int(found.group(2)))
                ok = (2, 4) <= version < (3, 0)
                failed = not self.check_line(
                    ok, "conan", found.group(0) + ("" if ok else ", QCDX needs 2.4 or newer, below 3"),
                    self.install_hint("conan")) or failed

        profiles = self.layout.path(self.root, "profiles")
        wanted, source = standards.current(self.root, profiles, self.native_profile)
        if self.sets_own_standards():
            mine = standards.own(self.root)
            wanted, source = standards.Standards(*(mine[language][0][0] if mine[language] else ""
                                                   for language in ("cxx", "c"))), "own"
        wants = f" for {standards.said(wanted)}" if any(wanted) else ""
        if compiler and kind and standards.unsupported(kind, wanted):
            fits = standards.fitting(kind, wanted)
            self.check_line(False, "compiler", f"{kind}{wants}, built as {standards.said(fits)} where it has no flag "
                            "for them", f"{self.self_name} std {fits.cxx} {fits.c}   (what {kind} always has)",
                            warn=True)
        elif compiler and kind in toolchains.MSVC_KINDS:
            self.check_line(True, "compiler", f"{kind}{wants}")
        elif compiler and kind:
            text = capture([compiler, "-dumpversion"], merge=True)[1].strip()
            found = re.match(r"(\d+)", text) or re.search(r"version (\d+)", capture([compiler, "--version"])[1])
            if found:
                major = int(found.group(1))
                short = standards.compiler_too_old(kind, major, wanted)
                detail = f"{kind} {text or found.group(1)}{wants}"
                fits = standards.newest_for(kind, major, wanted)
                lower = f"{self.self_name} std {fits.cxx} {fits.c}".rstrip() + f"   (what this {kind} takes)"
                failed = not self.check_line(not short, "compiler", detail + (f": {'; '.join(short)}" if short else ""),
                                             f"a newer {kind}, or {lower}") or failed

        if msystem:
            ok = msystem in ("UCRT64", "CLANG64", "CLANGARM64")
            failed = not self.check_line(ok, "msys2", msystem + ("" if ok else " is not supported"),
                                         "open the MSYS2 UCRT64 (or CLANG64, CLANGARM64) shell instead") or failed

        if not in_git and self.git_refuses():
            self.check_line(False, "git", "refuses this folder: another user owns it", shown(self.trust_fix()),
                            warn=True)
        if spare_home():
            self.check_line(False, "home", f"{os.path.expanduser('~')} can't be written: the tools use {spare_home()}",
                            "HOME=DIR, a folder you can write to", warn=True)

        for bad in tools.bad_overrides():
            failed = not self.check_line(False, "override", bad, "point it at the program, or unset it") or failed

        out(f"\n{C.bold}kit{C.reset}")
        failed = not self.doctor_kit() or failed

        out(f"\n{C.bold}dependencies{C.reset}")
        failed = not self.doctor_managers() or failed

        out(f"\n{C.bold}standards{C.reset}")
        where = self.layout.rel("profiles", standards.PROFILE_NAME)
        drift = standards.disagreement(self.root, profiles)
        if source == "own":
            self.check_line(True, "standards", (standards.said(wanted) if any(wanted) else
                                                "none for the whole project") + " in CMakeLists.txt")
        elif source == "profile":
            self.check_line(not drift, "standards", f"C++{wanted.cxx} / C{wanted.c} in {where}" if not drift else
                            drift, f"{self.self_name} std {wanted.cxx} {wanted.c}", warn=True)
        else:
            self.check_line(False, "standards", f"C++{wanted.cxx} / C{wanted.c}, no {where} (an older project)",
                            f"{self.self_name} std {wanted.cxx} {wanted.c}   (creates it)", warn=True)

        out(f"\n{C.bold}Conan{C.reset}")
        if "conan" not in self.plan.managers:
            out(f"  {C.yellow}--{C.reset}    not used: no package in deps.json is on Conan ({self.plan.label()})")
        elif have("conan"):
            default_profile = output(["conan", "profile", "path", "default"])
            if default_profile:
                out(f"  {C.green}OK{C.reset}    default profile {default_profile}")
            elif self.fix:
                failed = self.run(["conan", "profile", "detect", "--exist-ok"]) != 0 or failed
            else:
                out(f"  {C.yellow}--{C.reset}    no default profile yet: the first build makes it")
            if os.path.isfile(self.layout.rel("profiles", self.native_profile)):
                out(f"  {C.green}OK{C.reset}    {self.layout.rel('profiles', self.native_profile)}")
            else:
                out(f"  {C.yellow}--{C.reset}    no {self.layout.rel('profiles', self.native_profile)}, "
                    "the default profile is used")

        out(f"\n{C.bold}native verify targets here{C.reset}")
        for name, kind_, *_rest in targets.RECORDS:
            if kind_ == "native" and targets.runnable(name, self.root):
                out(f"  {name}")

        out()
        if failed:
            out(f"{C.red}not ready{C.reset}: fix the MISS and BAD lines above")
            return 1
        out(f"{C.green}ready{C.reset}: try '{self.self_name} build'")
        return 0

    def cmd_fix(self) -> int:
        self.no_positionals()
        script = os.path.join(self.root, *self.layout.rel("scripts", "pk.py").split("/"))
        return problems.apply_fix(self.root, [sys.executable, script], self.assume_yes, self.dry_run, self.self_name)

    def default_generator(self) -> str:
        return generators.preset_generator(self.root, presets.native_base(self.naming, "Debug")) or "Ninja"

    def cmd_generator(self, args: List[str]) -> int:
        self.cmd = "generator"
        dry = False
        given: List[str] = []
        for arg in args:
            if arg in ("-h", "--help"):
                return self.help_command("generator")
            if arg in ("-n", "--dry-run"):
                dry = True
            elif arg.startswith("-"):
                self.usage_die(f"generator: unknown option {arg}", "PK102")
            else:
                given.append(arg)
        current = self.default_generator()
        if not given:
            out(f"{C.bold}{current}{C.reset}   the project's default (CMakePresets.json)")
            for cache in sorted(glob.glob(os.path.join(self.root, "build", "*", "CMakeCache.txt"))):
                tree = os.path.relpath(os.path.dirname(cache), self.root).replace(os.sep, "/")
                out(f"  {tree:<34} {cache_get(os.path.dirname(cache), 'CMAKE_GENERATOR') or '?'}")
            return 0
        name = " ".join(given)
        wanted = generators.resolve(name)
        if not wanted:
            self.bad_value(f"unknown generator '{name}': {', '.join(generators.known())}", name,
                           [item.lower() for item in generators.known()] + list(generators.ALIASES))
            return 2
        tool = generators.tool(wanted)
        if dry:
            out(f"would make {wanted} the default (CMakePresets.json), Conan building with "
                f"{generators.conan_generator(wanted)} (every profile)")
            return 0
        changed = generators.set_project(self.root, self.layout.path(self.root, "profiles"), wanted)
        for path in changed:
            self.info(f"wrote {os.path.relpath(path, self.root).replace(os.sep, '/')}")
        if not changed:
            out(f"already {wanted}")
            return 0
        out(f"{C.green}{wanted}{C.reset}: new build trees use it; an existing tree keeps its own until "
            f"'{self.self_name} build -G {wanted.split()[0].lower()}' or '{self.self_name} rebuild'")
        if tool and not have(tool):
            self.warn(f"{wanted} needs {tool}, which is not on PATH: {self.install_hint(tool)}")
        if wanted not in generators.TESTED:
            self.warn(f"{wanted} hasn't been tested with QCDX yet; tell us how it goes")
        return 0

    def ide_project(self):
        from . import ide

        return ide.Project(self.root, self.layout.rel("scripts", "pk.py"), self.app_names(),
                           toolchains.msvc_family(self.project_toolchain) in ("msvc", "clang-cl", "intel-cl"),
                           self.debug_folders())

    def debug_folders(self) -> Dict[str, str]:
        """Where a native Debug build is, and on the systems where that has another name."""
        def folder(machine: Optional[presets.Machine]) -> str:
            return presets.tree(self.root, self.naming.native("Debug", machine))

        if not self.naming.machines:
            return {"": folder(None)}
        mine, found = self.machine(), {}
        for system, word in (("linux", "linux"), ("macos", "osx"), ("windows", "windows")):
            found[word] = folder(mine if mine.os == system else
                                 next(machine for machine in presets.MACHINES if machine.os == system))
        return {"": folder(mine), **found}

    def cmd_ide(self, args: List[str]) -> int:
        from . import ide

        self.cmd = "ide"
        if args and args[0] in ("-h", "--help"):
            return self.help_command("ide")
        return ide.main(args, self.ide_project(), self.self_name, self.project)

    def cmd_dep_switch(self, args: List[str]) -> int:
        self.cmd = "dep"
        dry = False
        given: List[str] = []
        for arg in args:
            if arg in ("-h", "--help"):
                out(f"usage: {self.self_name} dep switch [MANAGER] [-n]\n\n"
                    f"Moves the project's default package manager to another one:\n"
                    + "".join(f"  {name:<8} {managers.MEANING[name]}\n" for name in managers.MANAGERS)
                    + f"\nNow: {self.plan.label()}. Writes \"manager\" in deps.json, fills in the entries QCDX "
                      "knows\n(Catch2, GoogleTest, doctest), and gives the native presets the toolchain the\n"
                      "managers need (Conan's, vcpkg's or none), and vcpkg.json when vcpkg is used.\n"
                      "A package's own \"manager\" stays: 'pk dep set NAME --manager M' moves one package.\n"
                      "Without MANAGER it only does the last part, after deps.json was edited by hand.\n"
                      "Details: PK_DEP.md, 'Package managers'.")
                return 0
            if arg in ("-n", "--dry-run"):
                dry = True
            elif arg.startswith("-"):
                self.usage_die(f"dep switch: unknown option {arg}", "PK102")
            else:
                given.append(arg)
        if len(given) > 1:
            self.usage_die(f"dep switch takes one package manager: {', '.join(managers.MANAGERS)}", "PK106")
        presets = os.path.join(self.root, "CMakePresets.json")
        broken = managers.broken(self.root)
        if broken:
            self.die(broken, "PK414")
        if not given:
            if dry:
                out(f"would give the presets the toolchain {self.plan.label()} needs, and write vcpkg.json if "
                    "vcpkg is used")
                return 0
            data = managers.load(self.root)
            commit, where = managers.ensure_vcpkg_baseline(data)
            if commit:
                text = json.dumps(managers.ordered(data), indent=2) + "\n"
                managers.write_text(managers.manifest_path(self.root), text)
                self.info(f"vcpkg baseline {commit[:12]} ({where})")
            elif where:
                self.warn(f"no vcpkg baseline ({where}): Visual Studio's vcpkg needs one")
            try:
                changed = managers.apply(self.root, presets, force=True)
            except managers.ManagerError as error:
                self.die(f"dep switch: {error}", "PK412", status=2)
                return 2
            if commit:
                changed.insert(0, managers.manifest_path(self.root))
            for path in changed:
                self.info(f"wrote {os.path.relpath(path, self.root).replace(os.sep, '/')}")
            out(f"{self.plan.label()}: " + ("the presets and vcpkg.json follow deps.json now" if changed
                                            else "the presets and vcpkg.json already follow deps.json"))
            return 0
        wanted = given[0].lower()
        if wanted not in managers.MANAGERS:
            right = problems.closest(wanted, list(managers.MANAGERS))
            self.usage_die(f"dep switch: '{given[0]}' is not one of {', '.join(managers.MANAGERS)}", "PK105",
                           [fix_hint(f"{self.self_name} dep switch {right}")] if right else [])
        if dry:
            toolchain = managers.TOOLCHAINS
            out(f"would move {self.project} from {self.manager} to {wanted}: deps.json \"manager\", "
                + (f"the native presets get {wanted}'s toolchain" if wanted in toolchain
                   else "the native presets keep the toolchain other packages need, or lose it"))
            return 0
        try:
            changed, unknown = managers.switch(self.root, presets, wanted)
        except managers.EditedError as error:
            self.die(f"dep switch: {error}", "PK413", status=2,
                     fixes=[fix_hint(fix) for fix in managers.edited_fixes(error)], docs=["kit:PK_DEP.md#vcpkg"])
            return 2
        except managers.ManagerError as error:
            self.die(f"dep switch: {error}", "PK412" if "toolchain" in str(error) else "PK105", status=2)
            return 2
        for path in changed:
            self.info(f"wrote {os.path.relpath(path, self.root).replace(os.sep, '/')}")
        if wanted == self.manager and not changed:
            out(f"already {wanted}")
            return 0
        after = managers.plan(self.root)
        out(f"{C.green}{wanted}{C.reset}: {managers.MEANING[wanted]}. The next build configures from scratch.")
        if "conan" not in after.managers:
            self.info("cross builds, verify, package and release need Conan: they stop with PK301 meanwhile")
        for name in unknown:
            manager = after.of.get(name, wanted)
            example = '{"git": URL, "tag": TAG} or {"url": URL, "sha256": HASH}' if manager == "fetch" else \
                '{"source": "gh:OWNER/REPO@VERSION"}'
            self.warn(f"'{name}' has no \"{manager}\" entry in deps.json: add \"{manager}\": {example}")
        return 0

    def cmd_std(self, args: List[str]) -> int:
        profiles = self.layout.path(self.root, "profiles")
        shown_profile = self.layout.rel("profiles", standards.PROFILE_NAME)
        cxx = c = ""
        given: List[str] = []
        for arg in args:
            key, sep, value = arg.partition("=")
            if arg in ("-h", "--help"):
                return self.help_command("std")
            if sep and key == "--cxx":
                cxx = value
            elif sep and key == "--c":
                c = value
            elif arg in ("-n", "--dry-run"):
                self.dry_run = True
            elif arg.startswith("-"):
                right = problems.closest(key, ["--cxx", "--c", "--dry-run", "--help"])
                self.usage_die(f"std: unknown option {arg}", "PK102",
                               [fix_hint(f"{right}, not {key}")] if right else [])
            else:
                given.append(arg)
        if len(given) > 2:
            self.usage_die(f"std takes at most two standards (C++ then C), not {len(given)}", "PK106")

        def plain(value: str) -> str:
            return re.sub(r"^(c\+\+|cxx|cpp|c)", "", value.strip().lower())

        cxx = plain(cxx or (given[0] if given else ""))
        c = plain(c or (given[1] if len(given) > 1 else ""))
        if self.sets_own_standards():
            return self.own_standards(standards.own(self.root), cxx, c)
        now, source = standards.current(self.root, profiles, self.native_profile)
        where = {"profile": shown_profile,
                 "native": f"{self.layout.rel('profiles', self.native_profile)} (no {shown_profile} yet)",
                 "cmake": "pk_project_setup() in CMakeLists.txt", "default": "QCDX's defaults"}[source]

        if not cxx and not c:
            out(f"{C.bold}C++{now.cxx}{C.reset}  {C.bold}C{now.c}{C.reset}   from {where}")
            drift = standards.disagreement(self.root, profiles)
            if drift:
                self.warn(f"{drift}; '{self.self_name} std {now.cxx} {now.c}' makes them agree")
            if source == "native":
                self.info(f"older project: '{self.self_name} std {now.cxx} {now.c}' moves them into {shown_profile}")
            return 0

        wanted = standards.Standards(cxx or now.cxx, c or now.c)
        try:
            standards.check(wanted.cxx, wanted.c)
        except standards.StandardsError as error:
            self.usage_die(f"std: {error}", "PK105")
        if self.dry_run:
            out(f"would set C++{wanted.cxx} and C{wanted.c} in {shown_profile} and pk_project_setup()")
            for name in standards.profiles_to_adopt(profiles):
                out(f"would make {self.layout.rel('profiles', name)} include {shown_profile}")
            return 0
        changed = standards.write(self.root, profiles, wanted)
        if not changed:
            out(f"already C++{wanted.cxx} and C{wanted.c}")
            return 0
        for path in changed:
            self.info(f"wrote {os.path.relpath(path, self.root).replace(os.sep, '/')}")
        profiles_changed = any(os.path.dirname(os.path.abspath(path)) == os.path.abspath(profiles) for path in changed)
        then = "reinstalls the dependencies and configures again" if profiles_changed else "configures again"
        out(f"{C.green}C++{wanted.cxx} and C{wanted.c}{C.reset}: the next build {then}")
        return 0

    def sets_own_standards(self) -> bool:
        """The standards are CMakeLists.txt's business alone: it doesn't call pk_project_setup(), and
        sets them itself or no Conan toolchain does."""
        return (standards.from_cmake(self.root) is None and os.path.isfile("CMakeLists.txt")
                and (any(standards.own(self.root).values()) or "conan" not in self.plan.managers))

    def own_standards(self, mine: Dict[str, List[Tuple[str, int]]], cxx: str, c: str) -> int:
        """pk std where CMakeLists.txt has no pk_project_setup() (an adopted project)."""
        labels = {"cxx": "C++", "c": "C"}
        if not cxx and not c:
            for language, found in mine.items():
                for value, line in found:
                    out(f"{C.bold}{labels[language]}{value}{C.reset}   from CMakeLists.txt line {line}")
            if not any(mine.values()):
                out("CMakeLists.txt sets no standard for the whole project: each target has its own, or the "
                    "compiler's default")
            return 0
        try:
            standards.check(cxx or standards.DEFAULT_CXX, c or standards.DEFAULT_C)
        except standards.StandardsError as error:
            self.usage_die(f"std: {error}", "PK105")
        wanted = {"cxx": cxx, "c": c}
        sets = " and ".join(f"set(CMAKE_{language.upper()}_STANDARD {value})"
                            for language, value in wanted.items() if value)
        lines = [str(line) for language, value in wanted.items() if value for _value, line in mine[language]]
        if not any(mine.values()) or any(len(found) > 1 for found in mine.values()):
            self.die("CMakeLists.txt sets no standard for the whole project" if not lines else
                     f"CMakeLists.txt sets the standard more than once (lines {', '.join(lines)})", "PK105",
                     fixes=[fix_hint(f"put {sets} in it, after project()" if not lines else
                                     "change those lines by hand")], status=2)
        shown_now = " and ".join(f"{labels[language]}{value}" for language, value in wanted.items() if value)
        if all(not value or (mine[language] and mine[language][0][0] == value) for language, value in wanted.items()):
            out(f"already {shown_now}")
            return 0
        if self.dry_run:
            out(f"would write {sets} in CMakeLists.txt")
            return 0
        standards.set_own(self.root, cxx, c)
        self.info("wrote CMakeLists.txt")
        out(f"{C.green}{shown_now}{C.reset}: the next build configures again")
        return 0

    def cmd_words(self, args: List[str]) -> int:
        command = args[0][1:] if args and args[0].startswith(":") else (args[0] if args else "")
        current = args[1][1:] if len(args) > 1 and args[1].startswith(":") else (args[1] if len(args) > 1 else "")
        if not command:
            out("\n".join(NAMES))
            return 0
        resolved, _ = resolve_command(command)
        if not resolved:
            return 0

        if current.startswith("-"):
            words = []
            for flag in COMMAND_FLAGS.get(resolved, []):
                for part in FLAG_SPELLING[flag].replace(",", " ").split():
                    if part.startswith("-"):
                        words.append(part.split("=", 1)[0])
            out("\n".join(words + ["--help"]))
        elif resolved == "help":
            out("\n".join(NAMES))
        elif resolved == "verify":
            out("\n".join(["list", "list-possible", "run", "run-possible", "clean", "help"]))
        elif resolved == "release":
            out("\n".join(["plan", "stage", "pack", "finalize", "list", "help"]))
        elif resolved == "package":
            out("\n".join(["reference", "install", "create", "build", "export", "export-pkg", "list", "info",
                           "path", "editable", "remove", "upload", "cache-clean", "help"]))
        elif resolved == "dep":
            words = ["ls", "add", "search", "set", "rm", "update", "lock", "check", "why", "tree", "switch", "help"]
            if os.path.isfile(self.layout.rel("deps")):
                with open(self.layout.rel("deps"), encoding="utf-8", errors="surrogateescape") as file:
                    words += re.findall(r'^    "([a-z0-9_.+-]*)": \{$', file.read(), re.MULTILINE)
            out("\n".join(words))
        elif resolved == "shell-init":
            out("\n".join([*shells.NAMES, "--install"]))
        elif resolved == "ide":
            out("\n".join(["add", "update", "remove", "help", "vscode", "vs", "clion", "xcode"]))
        elif resolved == "ci":
            out("\n".join(["add", "remove", "run", "release", "setup", "help", "github", "gitlab", "azure", "native",
                           *(record[0] for record in targets.RECORDS)]))
        elif resolved == "add":
            out("\n".join(["lib", "app", "test", "fuzz", "bench", "class", "file", "help", "--link=", "--header-only",
                           "--private",
                           "--namespace=", "--lang=c", "--no-tests", "--dry-run", *self.library_names()]))
        elif resolved == "generator":
            out("\n".join(["ninja", "make", "mingw", "msys", "multi", "nmake", "xcode", "vs"]))
        elif resolved == "cross":
            out("\n".join(["add", "remove", "list", "help", *crosses.KNOWN]))
        elif resolved == "presets":
            out("\n".join(["names", "add", "list", "help", presets.DEFAULT, "[{target}-]{type}",
                           "{os}-{arch}-{compiler}-{type}"]))
        elif resolved == "std":
            out("\n".join(standards.CXX_STANDARDS + ("--cxx=", "--c=", "-n", "--help")))
        elif resolved == "tree":
            out("\n".join(["show", "check", "draw", "move", "layout", "apply", "reset", "list", "help",
                           *pktree.preset_names(), *pktree.layout_names()]))
        elif resolved == "explain":
            out("\n".join(problems.CATALOG))
        elif resolved == "abi":
            out("\n".join(lines(["git", "tag", "--list"])))
        elif resolved not in ("format", "status", "doctor", "list", "rename", "full-clean", "sync", "tree", "fix"):
            words = ["debug", "release", "relwithdebinfo", "minsizerel"]
            if resolved == "run":
                words += self.app_names()
            out("\n".join(words))
        return 0


def main(argv: List[str], root: Optional[str] = None) -> int:
    status = entry(_main, argv, root)
    problems.end(status)
    return status


def _main(argv: List[str], given_root: Optional[str]) -> int:
    setup_output()
    root = repo_root(given_root, has_file("CMakeLists.txt", "CMakePresets.json"),
                     "no project here: no CMakeLists.txt with a CMakePresets.json in {cwd} or above")
    mend_encoding(root, *SETTINGS)
    if argv and resolve_command(argv[0])[0] in CHANGES:
        finish_unread()
    if argv and resolve_command(argv[0])[0] not in ("", "fix", "explain", "help", "shell-init"):
        problems.begin(root, argv)
    # 'pk tree' works on a broken tree too (that is what 'reset' is for), so
    # it runs before Pk reads the tree.
    if argv and resolve_command(argv[0])[0] == "tree":
        from . import treecmd

        name = os.environ.get("PK_SELF_NAME") or "pk"
        return treecmd.main(argv[1:], root, f"{name} tree")
    if len(argv) >= 2 and argv[0] == "help" and resolve_command(argv[1])[0] == "tree":
        from . import treecmd

        return treecmd.main(["help"], root, f"{os.environ.get('PK_SELF_NAME') or 'pk'} tree")
    pk = Pk(root)
    os.chdir(root)

    if not argv or argv[0] in ("-h", "--help"):
        return pk.help_overview()
    word, args = argv[0], argv[1:]
    if word == "__words":
        return pk.cmd_words(args)

    pk.argv = list(argv)
    resolved, problem = resolve_command(word)
    if not resolved:
        if problem.startswith("ambiguous: "):
            pk.usage_die(f"'{word}' could be: {problem[len('ambiguous: '):]}", "PK101",
                         [fix_hint(f"{pk.self_name} {name}") for name in problem[len("ambiguous: "):].split()[:4]])
        right = problems.closest(word.lower(), [*NAMES, *INSTALLED, *(w for row in COMMANDS
                                                                      for w in (row[2] + " " + row[3]).split())])
        if word.lower() in MEANT:
            fixes = [fix_hint(f"{pk.self_name} {meant}") for meant in MEANT[word.lower()]]
        elif right in INSTALLED:
            fixes = [fix_hint(f"{pk.self_name} {right}    (a command of the installed pk: pipx install qcdx)")]
        else:
            right = resolve_command(right)[0] if right else ""
            fixes = [fix_run(pk.corrected(word, right), f"{right}, not {word}", rerun=False)] if right else []
        pk.usage_die(f"unknown command '{word}'", "PK100", fixes)
    pk.cmd = resolved

    if resolved in ("verify", "package", "release"):
        outside = [f"{name} ({manager})" for name, manager in pk.plan.of.items()
                   if manager not in ("conan", "fetch", "cpm", "system")]
        if outside:  # with no package at all, or none on Conan, Conan still builds the project itself
            pk.die(f"'pk {resolved}' builds the project inside Conan, which can't get {', '.join(outside)}", "PK301",
                   why="inside Conan, packages come from Conan, fetch, cpm or the system",
                   fixes=[fix_run(["pk", "dep", "switch", "conan"], "move the project to Conan", rerun=False)],
                   docs=["kit:PK_DEP.md#mixing-managers"], status=2)
    if resolved in ("verify", "package", "release") and args and args[0] not in ("help", "-h", "--help", "list"):
        local = pk.of_workspace(lambda: workspace.of(root))
        if local and local.taken:
            pk.info(f"workspace {local.workspace.name}: {resolved} takes released packages, as others will: not "
                    f"{', '.join(local.relative(each.member) for each in local.taken.values())}")
    if resolved == "verify":
        from . import verify

        return verify.main(args, root)
    if resolved == "package":
        return pk.package_tool(args)
    if resolved == "release":
        from . import release

        return release.main(args, root)
    if resolved == "add":
        from . import add

        return add.main(args, root, f"{pk.self_name} add")
    if resolved == "watch":
        from . import watch

        if args and args[0] in ("-h", "--help"):
            return pk.help_command("watch")
        return watch.main(args, root, pk.self_name)
    if resolved == "ci":
        from . import ci

        return ci.main(args, root, f"{pk.self_name} ci", pk.project)
    if resolved in ("cross", "presets"):
        from . import crosscmd

        return crosscmd.main(resolved, args, pk)
    if resolved == "rename":
        from . import bootstrap

        return bootstrap.main(args, root)
    if resolved == "dep":
        if args and args[0] == "switch":
            return pk.cmd_dep_switch(args[1:])
        return pk.deps_tool(args)
    if resolved == "explain":
        return problems.explain(args, root, pk.self_name)
    if resolved == "help":
        if not args:
            return pk.help_overview()
        topic, _ = resolve_command(args[0])
        if args[0] in INSTALLED:
            pk.usage_die(f"'{args[0]}' is a command of the installed pk, not of a project's", "PK100",
                         [fix_hint(f"{pk.self_name} {args[0]} --help    (pipx install qcdx)")])
        if not topic:
            pk.usage_die(f"no command '{args[0]}'", "PK100")
        if topic == "dep":
            return pk.deps_tool(["help", *args[1:]])
        if topic == "add":
            from . import add

            return add.main(["help"], root, f"{pk.self_name} add")
        if topic == "ci":
            from . import ci

            return ci.main(["help"], root, f"{pk.self_name} ci", pk.project)
        if topic in ("cross", "presets"):
            from . import crosscmd

            return crosscmd.main(topic, ["help"], pk)
        pk.cmd = topic
        return pk.help_command(topic)
    if resolved == "shell-init":
        if args and args[0] in ("-h", "--help"):
            return pk.help_command("shell-init")
        return shells.main(args, pk.self_name)
    if resolved == "std":
        return pk.cmd_std(args)
    if resolved == "generator":
        return pk.cmd_generator(args)
    if resolved == "ide":
        return pk.cmd_ide(args)

    pk.parse_args(args)
    if not pk.verbose and pk.verbose_default:
        pk.verbose = True
    started = time.monotonic()
    handler = getattr(pk, "cmd_" + resolved.replace("-", "_"))
    status = handler()
    if status == 0 and resolved not in ("fix", "status", "list", "doctor") and not pk.dry_run:
        problems.forget(root)

    if resolved in ("build", "test", "configure", "deps", "install", "stage", "rebuild", "analyze",
                    "memcheck", "sanitize"):
        seconds = time.monotonic() - started
        gap = "\n" if pk.loud else ""
        if status == 0:
            out(f"{gap}{C.green}done{C.reset} in {seconds:.1f}s")
        else:
            out(f"{gap}{C.red}failed{C.reset} after {seconds:.1f}s")
    return status
