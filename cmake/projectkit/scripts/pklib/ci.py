"""pk ci: the project on GitHub Actions, GitLab CI, Azure Pipelines, or any CI
that can run a command.

  add, remove   the files these three read. All they say is which machine does
                what: the work is 'pk ci run' and 'pk ci release'
  setup         installs what a target needs, on this machine
  run           setup, then verifies the target (scripts/verify.py)
  release       setup, then builds and packs its release (scripts/release.py)

A CI's machine is gone after the job, so setup asks nothing. GitHub's files use
.github/actions/pk-setup instead, which does the same with GitHub's caches.
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import sys
import tarfile
import tempfile
import time
import urllib.request
from typing import Dict, List, Sequence

from . import cihost, crosses, systems, targets, tools, treecmd
from . import tree as pktree
from .cihost import ALIASES, CIS, FILES, PARTS, parse, present
from .common import C, capture, flush, have, host_arch, host_platform, linux_distro, out, run, shown
from .problems import Problem, closest, fix_hint, fix_run
from .problems import report as report_problem
from .tree import Tree, TreeError

USAGE = """\
usage: {self}                         the CI files this project has
       {self} add CI...               write them: github, gitlab, azure
       {self} remove CI...            delete them
       {self} run TARGET [flag...]    install what TARGET needs, then verify it
       {self} release TARGET [--plain]
                                    install what TARGET needs, then build, test
                                    and pack its release into build/release/dist/
       {self} setup TARGET            only install what it needs

run, release and setup are what the jobs do, on a machine that is thrown away
after it: they install compilers and packages without asking. On any other CI a
job is one line: {self} run native

TARGET is one of '{pk} verify list', or native: this machine's own system. The
flags of run are 'verify.py run' flags, like --build_type=Release.

add keeps a file that is there and not the same; --force writes it anyway. What
your code needs and pk doesn't know about goes into the job before {self}."""

TITLES = {"github": "GitHub Actions", "gitlab": "GitLab CI", "azure": "Azure Pipelines"}

# What the jobs of a CI keep for the next run is one folder. Git ignores it, and 'pk full-clean' leaves it.
WORK = ".cache/pk-ci"
CACHE = f"{WORK}/cache"

# The same versions as in .github/actions/pk-setup
CONAN = "2.33.0"
EMSDK = "7.0.5"
LLVM_MINGW = "20260616"
LLVM_MINGW_BUILDS = {
    ("linux", "x86_64"): ("ucrt-ubuntu-22.04-x86_64",
                          "534b92e067b22a6b4441f48ae9240a3341b17825d04d577eab0cf85c44b4deda"),
    ("linux", "armv8"): ("ucrt-ubuntu-22.04-aarch64",
                         "e7e5d135d93d3f2a3beaaea633a5b0e66ac75391a53feae654391913dd76102b"),
    ("macos", ""): ("ucrt-macos-universal", "2cab02a2e964bd4aae981150a45985d07c657cfa8d244959eb9e2dcc5eedd7b1"),
}
MSYS2 = "https://github.com/msys2/msys2-installer/releases/download/nightly-x86_64/msys2-base-x86_64-latest.sfx.exe"
MSYS2_ROOTS = ("C:\\msys64", "C:\\tools\\msys64")
PREFIXES = {"UCRT64": "mingw-w64-ucrt-x86_64", "CLANG64": "mingw-w64-clang-x86_64",
            "CLANGARM64": "mingw-w64-clang-aarch64"}

# How a system's package manager installs without a question
QUIET = {"apt-get": ("-y", "-qq", "--no-install-recommends"), "dnf": ("-y", "-q"), "zypper": ("-y",),
         "pacman": ("--noconfirm", "--needed"), "apk": ("-q",), "xbps-install": ("-y",), "eopkg": ("-y",)}


class Failed(Exception):
    def __init__(self, message: str, why: str = "", fixes: Sequence[Dict[str, object]] = (), status: int = 1,
                 code: str = "PK911") -> None:
        super().__init__(message)
        self.why, self.fixes, self.status, self.code = why, list(fixes), status, code


# -- a machine for a target ------------------------------------------------------

class Machine:
    """What setup did: programs are installed, os.environ has what they need,
    and `variables` and `folders` say what that was, for the job's next steps."""

    def __init__(self, root: str, target: str) -> None:
        self.root, self.target = root, target
        self.variables: Dict[str, str] = {}
        self.folders: List[str] = []
        self.python = sys.executable
        self.sudo = [] if not hasattr(os, "geteuid") or os.geteuid() == 0 or not shutil.which("sudo") else ["sudo"]

    def work(self, *names: str) -> str:
        return os.path.join(self.root, *WORK.split("/"), *names)

    def set(self, name: str, value: str) -> None:
        self.variables[name] = os.environ[name] = value

    def first(self, *folders: str) -> None:
        """Puts folders in front of PATH."""
        self.folders = [*folders, *self.folders]
        os.environ["PATH"] = os.pathsep.join([*folders, os.environ.get("PATH", "")])
        tools.lookup.cache_clear()

    def do(self, argv: Sequence[str], tries: int = 1, cwd: str = "") -> bool:
        """Runs a step and shows it. A mirror that doesn't answer gets a second and a third chance."""
        for left in range(tries - 1, -1, -1):
            out(f"{C.bold}$ {shown(list(argv))}{C.reset}")
            if run(list(argv), cwd=cwd or self.root) == 0:
                tools.lookup.cache_clear()  # what was missing before it can be there now
                return True
            if left:
                out(f"trying again in {30 // left} seconds")
                time.sleep(30 // left)
        return False

    def must(self, argv: Sequence[str], tries: int = 1, cwd: str = "", fixes: Sequence[Dict[str, object]] = ()) -> None:
        if not self.do(argv, tries, cwd):
            raise Failed(f"'{shown(list(argv))}' failed, and {self.target} needs it", "its own output is above", fixes)

    def setup(self) -> None:
        out(f"{C.bold}setup for {self.target}{C.reset} ({host_platform()} {host_arch()})")
        os.makedirs(self.work("cache"), exist_ok=True)
        if not os.environ.get("CONAN_HOME"):
            self.set("CONAN_HOME", self.work("cache", "conan2"))
        self.set("CCACHE_DIR", os.environ.get("CCACHE_DIR") or self.work("cache", "ccache"))
        self.set("CCACHE_MAXSIZE", os.environ.get("CCACHE_MAXSIZE") or "500M")
        os.makedirs(os.environ["CCACHE_DIR"], exist_ok=True)
        if host_platform() == "windows":
            self.windows()
        else:
            self.macos() if host_platform() == "macos" else self.packages()
            self.programs()
            self.cross()
        self.repository()
        self.must(["conan", "profile", "detect", "--force"])

    # -- Linux and macOS --------------------------------------------------------

    def packages(self) -> None:
        """The system's own packages: a compiler, and what the recipes of Conan packages build with."""
        family, (manager, known) = linux_distro(), systems.manager()
        command = [*self.sudo, *re.sub(r"^(sudo|doas) ", "", manager.command).split()]
        if manager.program == "apt-get":
            command = [*self.sudo, "apt-get", "install"]
        command += QUIET.get(manager.program, ())
        names = manager.packages
        wanted = [names.get(tool, tool) for tool in ("make", "git") if not have(tool)]
        if not have("pkg-config") and not have("pkgconf"):
            wanted.append(names.get("pkg-config", "pkg-config"))
        update = {"apt-get": ["apt-get", "update", "-qq"], "pacman": ["pacman", "-Syu", "--noconfirm"]}.get(
            manager.program)
        if update:
            # one of the machine's extra sources can be down, the system's own are all this takes
            self.do([*self.sudo, *update], tries=3)
        if os.environ.get("CXX"):
            out(f"compiler: CC={os.environ.get('CC', '')} CXX={os.environ['CXX']}, from the job")
        elif family == "debian":
            newest = max((int(number) for number in re.findall(
                r"^g\+\+-([0-9]+)$", capture(["apt-cache", "pkgnames", "g++-"])[1], re.MULTILINE)), default=0)
            if newest:
                wanted += [] if have(f"g++-{newest}") else [f"g++-{newest}"]
                self.set("CC", f"gcc-{newest}")
                self.set("CXX", f"g++-{newest}")
            elif not have("g++"):
                wanted.append("g++")
        elif not have("g++") and not have("clang++"):
            wanted.append(names.get("gcc", "gcc"))
        if family == "debian" and capture([sys.executable, "-c", "import ensurepip"])[0] != 0:
            wanted.append("python3-venv")
        cross = self.compiler(family)
        if cross:
            wanted.append(cross)
        if wanted:
            if not known:
                raise Failed("no package manager pk knows on this system", f"{self.target} needs {' '.join(wanted)}", [
                    fix_hint("install them in the job before this, or use an image like ubuntu:24.04")])
            self.must([*command, *dict.fromkeys(wanted)], tries=3)
        if not have("ccache"):  # makes the next run faster, no more
            self.do([*command, "ccache"])
        for tool in ("gcc", "g++") if family == "debian" else ():
            posix = f"/usr/bin/{self.target[len('cross-'):].split('-')[0]}-w64-mingw32-{tool}-posix"
            if self.target.endswith("-mingw-w64") and os.path.exists(posix):
                self.do([*self.sudo, "update-alternatives", "--set", posix[len("/usr/bin/"):-len("-posix")], posix])

    def compiler(self, system: str) -> str:
        """The system's package with the cross target's compiler, when that isn't here."""
        cross = crosses.find(self.target[len("cross-"):]) if self.target.startswith("cross-") else None
        missing = cross and targets.missing_compiler(self.target, cross.compiler)
        return crosses.package(cross, system) if cross and missing else ""

    def macos(self) -> None:
        """Xcode has the compiler. Homebrew has no packages for an Intel Mac any more and would build them."""
        wanted = [] if have("ccache") or host_arch() != "armv8" else ["ccache"]
        if self.compiler("macos"):
            wanted.append(self.compiler("macos"))
        if wanted and have("brew"):
            os.environ.update(HOMEBREW_NO_AUTO_UPDATE="1", HOMEBREW_NO_INSTALL_CLEANUP="1")
            self.do(["brew", "install", *wanted], tries=2)

    def programs(self) -> None:
        """CMake, Ninja and Conan from PyPI: no system has a Conan, and older ones an old CMake."""
        cmake = tools.find("cmake")
        wanted = [] if cmake and tools.version_of(cmake) >= (3, 25) else ["cmake>=3.25,<5"]
        wanted += [] if have("ninja") else ["ninja"]
        wanted += [] if have("conan") else [f"conan=={CONAN}"]
        if not wanted:
            return
        venv = self.work("venv")
        python = os.path.join(venv, "bin", "python")
        if capture([python, "-m", "pip", "--version"])[0] != 0:
            shutil.rmtree(venv, ignore_errors=True)
            self.must([sys.executable, "-m", "venv", venv], fixes=[
                fix_hint("install Python's venv in the job before this    (Debian, Ubuntu: python3-venv)")])
        self.must([python, "-m", "pip", "install", "-q", "--disable-pip-version-check", "--only-binary=cmake,ninja",
                   *wanted], tries=3, fixes=[fix_hint("a system PyPI has no CMake for: install the system's cmake and "
                                                      "ninja in the job before this")])
        self.first(os.path.join(venv, "bin"))

    def cross(self) -> None:
        """The toolchains that come from their makers, and whether this machine can build the target now."""
        if self.target == "cross-aarch64-mingw-llvm-w64" and not have("aarch64-w64-mingw32-clang"):
            self.first(os.path.join(self.llvm_mingw(), "bin"))
        if self.target == "cross-wasm32-emscripten" and not have("emcc"):
            folder = self.work("emsdk")
            if not os.path.isdir(folder):
                self.must(["git", "clone", "-q", "--depth", "1", "--branch", EMSDK,
                           "https://github.com/emscripten-core/emsdk.git", folder], tries=3)
            for step in ("install", "activate"):
                self.must([os.path.join(folder, "emsdk"), step, EMSDK], tries=2)
            self.set("EMSDK", folder)
            self.first(os.path.join(folder, "upstream", "emscripten"))
        if self.target.endswith("-android") and not os.environ.get("ANDROID_NDK_HOME") and \
                os.environ.get("ANDROID_NDK_LATEST_HOME"):
            self.set("ANDROID_NDK_HOME", os.environ["ANDROID_NDK_LATEST_HOME"])
        able, reason = targets.availability(self.target, self.root) or (False, "")
        if not able:
            alpine = "musl" in self.target
            raise Failed(f"{self.target} can't be built here", reason, [
                fix_hint("run the job in the image alpine:3.22, whose own compilers build for musl") if alpine else
                fix_hint(f"install it in the job before '{SELF[0]} run {self.target}'")])

    def llvm_mingw(self) -> str:
        system = host_platform()
        build = LLVM_MINGW_BUILDS.get((system, "" if system == "macos" else host_arch()))
        if not build:
            raise Failed(f"there is no llvm-mingw for {system} {host_arch()}", "", [
                fix_hint("put your own on PATH in the job before this")])
        folder = self.work("llvm-mingw")
        if not os.path.isfile(os.path.join(folder, "bin", "aarch64-w64-mingw32-clang")):
            shutil.rmtree(folder, ignore_errors=True)
            name = f"llvm-mingw-{LLVM_MINGW}-{build[0]}"
            archive = download(f"https://github.com/mstorsjo/llvm-mingw/releases/download/{LLVM_MINGW}/{name}.tar.xz",
                               build[1])
            with tarfile.open(archive) as file:
                file.extractall(self.work(), **({"filter": "tar"} if hasattr(tarfile, "tar_filter") else {}))
            os.remove(archive)
            os.rename(self.work(name), folder)
        return folder

    # -- Windows ----------------------------------------------------------------

    def windows(self) -> None:
        """MSYS2 with the target's environment. GitHub's and Azure's machines have one, GitLab's don't."""
        environment = (targets.record(self.target) or ("",) * 5)[4]
        prefix = PREFIXES.get(environment)
        if not prefix:
            raise Failed(f"{self.target} isn't set up on Windows", "pk only knows how on Linux and macOS", [
                fix_hint(f"install it in the job, then: {SELF[1]} verify run {self.target}")])
        root = next((each for each in (os.environ.get("MSYS2_ROOT", ""), *MSYS2_ROOTS)
                     if each and os.path.isfile(os.path.join(each, "usr", "bin", "bash.exe"))), "")
        if not root:
            root = MSYS2_ROOTS[0]
            installer = download(MSYS2, "")
            self.must([installer, "-y", f"-o{os.path.dirname(root)}"])
            os.remove(installer)
        self.set("MSYSTEM", environment)
        self.set("CHERE_INVOKING", "1")
        bash = os.path.join(root, "usr", "bin", "bash.exe")
        self.must([bash, "-lc", " "])  # the first start sets MSYS2 up
        for _turn in range(2):  # the first turn ends with MSYS2's own files, the second does the others
            self.must([bash, "-lc", "pacman --noconfirm -Syuu"], tries=3)
        # base-devel: make, diffutils and autotools for the recipes that need them, and no compiler, that is the
        # toolchain's. python-yaml, python-markupsafe: Conan needs them, and pip has none for MinGW
        names = ["toolchain", "cmake", "ninja", "python-pip", "python-yaml", "python-markupsafe", "pkgconf", "ccache"]
        self.must([bash, "-lc", "pacman --noconfirm --needed -S git base-devel " +
                   " ".join(f"{prefix}-{name}" for name in names)], tries=3)
        self.first(os.path.join(root, environment.lower(), "bin"), os.path.join(root, "usr", "bin"))
        self.python = os.path.join(root, environment.lower(), "bin", "python.exe")
        compilers = ("clang", "clang++") if environment.startswith("CLANG") else ("gcc", "g++")
        # Visual Studio is there too, and would be Conan's first choice
        self.set("CC", compilers[0])
        self.set("CXX", compilers[1])
        self.must([self.python, "-m", "pip", "install", "-q", "--disable-pip-version-check", "--break-system-packages",
                   f"conan=={CONAN}"], tries=3)

        def there(*parts: str) -> str:
            return os.path.join(root, *parts).replace("\\", "/")

        # Recipes with autotools run in this MSYS2 and its compiler. Without these Conan gets an MSYS2 of its own,
        # whose gcc builds for msys-2.0.dll
        c, cxx = (there(environment.lower(), "bin", f"{name}.exe") for name in compilers)
        os.makedirs(os.environ["CONAN_HOME"], exist_ok=True)
        with open(os.path.join(os.environ["CONAN_HOME"], "global.conf"), "w", encoding="utf-8") as file:
            file.write("tools.microsoft.bash:subsystem=msys2\n"
                       f"tools.microsoft.bash:path={there('usr', 'bin', 'bash.exe')}\n"
                       f'tools.build:compiler_executables={{"c": "{c}", "cpp": "{cxx}"}}\n')

    # -- both -------------------------------------------------------------------

    def repository(self) -> None:
        """In a container the files can belong to somebody else, and git refuses those."""
        code, text = capture(["git", "-C", self.root, "rev-parse", "--git-dir"], merge=True)
        if code != 0 and "dubious ownership" in text:
            self.do(["git", "config", "--global", "--add", "safe.directory", self.root.replace("\\", "/")])

    def tidy(self) -> None:
        """What the CI keeps for the next run: packages this one used, no sources and builds of them."""
        flush()
        capture(["conan", "cache", "clean", "*"])
        capture(["conan", "remove", "*", "--lru=1d", "-c"])
        if have("ccache"):
            run(["ccache", "--show-stats"])


def download(url: str, sha256: str) -> str:
    """The file in a temporary place, checked when its hash is known."""
    out(f"downloading {url}")
    for left in (2, 1, 0):
        handle, path = tempfile.mkstemp(suffix=os.path.splitext(url)[1])
        try:
            digest = hashlib.sha256()
            with os.fdopen(handle, "wb") as file, urllib.request.urlopen(url, timeout=60) as answer:
                for block in iter(lambda: answer.read(1 << 20), b""):
                    digest.update(block)
                    file.write(block)
            if sha256 and digest.hexdigest() != sha256:
                raise OSError(f"its SHA-256 is {digest.hexdigest()}, not {sha256}")
            return path
        except OSError as error:
            os.remove(path)
            if not left:
                raise Failed(f"{url} did not download", str(error))
            time.sleep(10)
    return ""


# -- the jobs --------------------------------------------------------------------

SELF = ["pk ci", "pk"]  # how the user calls this command, and pk


def native() -> str:
    """This machine's own target, '' when verify has none for it."""
    return next((name for name, kind, system, arch, *_rest in targets.RECORDS
                 if kind == "native" and system == host_platform() and arch == host_arch()), "")


def target_of(words: List[str], command: str, root: str = "") -> str:
    if len(words) != 1:
        raise Failed(f"ci {command}: {'one target at a time' if words else 'which target?'}", status=2, code="PK106",
                     fixes=[fix_hint(f"{SELF[0]} {command} native    (this machine's system)"),
                            fix_hint(f"{SELF[1]} verify list-possible    (every target)")])
    target = words[0]
    if target == "native" and not native():
        raise Failed(f"there is no target for {host_platform()} {host_arch()}", "verify.py and release.py have none", [
            fix_hint(f"build and test in the job instead: {SELF[1]} test && {SELF[1]} test release")])
    if target != "native" and targets.record(target, root) is None:
        right = closest(target, [record[0] for record in targets.RECORDS])
        raise Failed(f"no target '{target}'", status=2, code="PK105", fixes=[
            *([fix_hint(f"{SELF[0]} {command} {right}")] if right else []),
            fix_hint(f"{SELF[1]} verify list-possible    (every target)")])
    return native() if target == "native" else target


def prepared(root: str, target: str) -> Machine:
    machine = Machine(root, target)
    started = time.monotonic()
    machine.setup()
    out(f"{C.green}{target} can be built here{C.reset} ({time.monotonic() - started:.0f}s)\n")
    flush()
    return machine


def cmd_setup(root: str, words: List[str]) -> int:
    machine = prepared(root, target_of(words, "setup", root))
    line = cihost.environment(machine.variables, machine.folders, os.path.join(root, *WORK.split("/")))
    if line:
        out(f"for the rest of the job: {line}")
    return 0


def script(root: str, name: str) -> str:
    return pktree.load_or_exit(root).path(root, "scripts", name)


def cmd_run(root: str, words: List[str], flags: List[str]) -> int:
    target = target_of(words, "run", root)
    machine = prepared(root, target)
    status = 0
    if target == "linux-x86_64" and os.path.isfile(pktree.load_or_exit(root).path(root, "deps")):
        status = run([machine.python, script(root, "pk.py"), "dep", "check"], cwd=root)
    status = run([machine.python, script(root, "verify.py"), "run", target, *flags], cwd=root) or status
    machine.tidy()
    return status


def cmd_release(root: str, words: List[str], flags: List[str]) -> int:
    target = target_of(words, "release", root)
    if [flag for flag in flags if flag != "--plain"]:
        raise Failed(f"ci release: unknown flag '{flags[0]}'", status=2, code="PK102")
    machine = prepared(root, target)
    release = script(root, "release.py")
    status = run([machine.python, release, "stage", target], cwd=root) or \
        run([machine.python, release, "pack", target, *flags], cwd=root)
    machine.tidy()
    return status


# -- the files -------------------------------------------------------------------

def rendered(tree: Tree, kept: str, root: str = "") -> str:
    """One of the kit's files with this project's paths in it."""
    text = treecmd.read_file(os.path.join(pktree.KIT_DIR, "ci", *kept.split("/")))
    moves = {part.default: tree.rel(part.key) for part in pktree.PARTS
             if part.movable and part.key not in pktree.ITEMS and tree.has(part.key)
             and tree.rel(part.key) != part.default}
    gone = [name for name in crosses.STANDARD if root and not os.path.isfile(tree.path(root, "profiles", name))]
    text = without(text, gone)
    return treecmd.rewrite_references(text, moves) if moves else text


def without(text: str, names: Sequence[str]) -> str:
    """A CI's file without the jobs of cross targets the project doesn't have."""
    for name in names:
        word = re.escape(f"cross-{name}") + r"(?![\w-])"
        text = re.sub(rf"^[^\n#]*\btarget: {word}[^\n]*\n", "", text, flags=re.MULTILINE)  # a line for each target
        text = re.sub(rf",[ ]*{word}|(?<=\[){word},[ ]*", "", text)  # a list of them
    return text


RELEASES = """\
## Releases

Push a tag that matches `project(VERSION)` in `CMakeLists.txt` and CI builds,
tests and archives every target, then {then} Set
the `project(VERSION)` to 0.1.0 before pushing tag 0.1.0:

```bash
git tag -s v0.1.0 -m "{name} 0.1.0"
git push origin v0.1.0
```

Settings: `{conf}`, details in
[`RELEASE.md`]({docs}/RELEASE.md).

"""
THEN = {"github": "creates a draft GitHub release.",
        "gitlab": "waits: its `publish` job makes the GitLab release.",
        "azure": "keeps them as the run's `release` artifact."}


def fit_readme(text: str, cis: Sequence[str], tree: Tree, name: str) -> str:
    """The README's 'Releases' section for the CIs the project has now."""
    then = next((THEN[ci] for ci in CIS if ci in cis), "")
    if not then:
        return text
    if "\n## Releases\n" in text:
        return re.sub(r"(?<=tests and archives every target, then )(?:" +
                      "|".join(re.escape(each) for each in THEN.values()) + ")", lambda _match: then, text, count=1)
    where = text.find("\n## Documentation\n")
    if where < 0 or "`pk " not in text and "pk build" not in text:
        return text
    section = RELEASES.format(then=then, name=name, conf=tree.rel("helpers", "release/release.conf"),
                              docs=tree.rel("kit", "docs"))
    return text[:where + 1] + section + text[where + 1:]


def chosen(words: List[str], command: str) -> List[str]:
    try:
        cis = parse(",".join(words))
    except ValueError as error:
        right = closest(str(error), [*CIS, *ALIASES])
        raise Failed(f"no CI '{error}': {', '.join(CIS)}", status=2, code="PK105", fixes=[
            *([fix_hint(f"{SELF[0]} {command} {ALIASES.get(right, right)}")] if right else []),
            fix_hint(f"any other CI: a job that runs '{SELF[0]} run native'    (CI.md has examples)")])
    if not cis:
        raise Failed(f"ci {command}: which CI?", status=2, code="PK106",
                     fixes=[fix_hint(f"{SELF[0]} {command} gitlab    ({', '.join(CIS)})")])
    return cis


def cmd_add(root: str, words: List[str], flags: List[str], project: str) -> int:
    cis = chosen(words, "add")
    unknown = [flag for flag in flags if flag != "--force"]
    if unknown:
        raise Failed(f"ci add: unknown flag '{unknown[0]}'", status=2, code="PK102",
                     fixes=[fix_hint(f"{SELF[0]} add {' '.join(cis)} --force")])
    old = pktree.load(root)
    tree = Tree(old.paths, old.omit - set(PARTS), old.origin) if "github" in cis else old
    journal, wrote, differ = treecmd.Journal(root), [], []
    files = {path: rendered(tree, kept, root) for ci in cis for path, kept in FILES[ci]}
    for path, text in list(files.items()):
        there = os.path.join(root, *path.split("/"))
        if os.path.isfile(there):
            if treecmd.read_file(there).replace("\r\n", "\n") == text:
                del files[path]
            else:
                differ.append(path)
    if differ and "--force" not in flags:
        raise Failed(f"{' and '.join(differ)} {'is' if len(differ) == 1 else 'are'} there already, and not what pk "
                     "would write", "it can have jobs of yours", [
                         fix_run(["pk", "ci", "add", *cis, "--force"], "writes it anyway"),
                         fix_hint("git diff    shows what that changed")])
    if tree != old and (not tree.is_classic() or os.path.isfile(os.path.join(root, *pktree.TREE_FILE.split("/")))):
        files[pktree.TREE_FILE] = tree.to_conf()
    readme = os.path.join(root, "README.md")
    if os.path.isfile(readme):
        text = treecmd.read_file(readme)
        fitted = fit_readme(text, sorted({*present(root), *cis}, key=CIS.index), tree, project)
        if fitted != text:
            files["README.md"] = fitted
    try:
        for path, text in files.items():
            data = text.encode("utf-8", "surrogateescape")
            if os.path.isfile(os.path.join(root, *path.split("/"))):
                journal.write(path, data)
            else:
                journal.create(path, data)
            wrote.append(path)
    except BaseException:
        journal.undo()
        raise
    journal.done()
    for path in wrote:
        out(f"  wrote {path}")
    for ci in cis:
        out(f"{ci}: {'up to date' if not any(path in wrote for path, _kept in FILES[ci]) else HOW[ci]}")
    return 0


HOW = {
    "github": "commit and push them, GitHub starts by itself",
    "gitlab": "commit and push it, GitLab starts by itself",
    "azure": "commit and push it, then in Azure DevOps: Pipelines > New pipeline > this repository",
}


def cmd_remove(root: str, words: List[str], flags: List[str]) -> int:
    cis = chosen(words, "remove")
    tree = pktree.load(root)
    if [flag for flag in flags if flag != "--force"]:
        raise Failed(f"ci remove: unknown flag '{flags[0]}'", status=2, code="PK102")
    files = [(path, kept) for ci in cis if ci != "github" for path, kept in FILES[ci]
             if os.path.isfile(os.path.join(root, *path.split("/")))]
    yours = [path for path, kept in files if treecmd.read_file(os.path.join(root, *path.split("/"))).replace(
        "\r\n", "\n") != rendered(tree, kept, root)]
    if yours and "--force" not in flags:
        raise Failed(f"{' and '.join(yours)} {'is' if len(yours) == 1 else 'are'} not as pk wrote "
                     f"{'it' if len(yours) == 1 else 'them'}", "it can have jobs of yours", [
                         fix_run(["pk", "ci", "remove", *cis, "--force"], "deletes it anyway")])
    if "github" in cis and "github" in present(root):
        status = treecmd.main(["apply", f"--omit={','.join(PARTS)}", "--yes", "--no-commit"], root, f"{SELF[1]} tree")
        if status != 0:
            return status
    for path, _kept in files:
        os.remove(os.path.join(root, *path.split("/")))
        out(f"  deleted {path}")
    left = present(root)
    out(f"CI: {', '.join(left)}" if left else "no CI files are left")
    return 0


def cmd_list(root: str) -> int:
    tree, here = pktree.load(root), present(root)
    for ci in CIS:
        paths = [path for path, _kept in FILES[ci] if os.path.isfile(os.path.join(root, *path.split("/")))]
        changed = [path for path, kept in FILES[ci] if path in paths and treecmd.read_file(
            os.path.join(root, *path.split("/"))).replace("\r\n", "\n") != rendered(tree, kept, root)]
        note = f"    ({', '.join(os.path.basename(path) for path in changed)}: not this kit's text)" if changed else ""
        out(f"  {ci:<7} {TITLES[ci]:<16} {(', '.join(paths) + note) if ci in here else '-'}")
    if len(here) < len(CIS):
        out(f"\n{SELF[0]} add {next(ci for ci in CIS if ci not in here)}    writes its files; any other CI runs "
            f"'{SELF[0]} run native'")
    return 0


def main(args: List[str], root: str, self_name: str, project: str = "") -> int:
    """`self_name` is how the user calls this command: 'pk ci'."""
    SELF[:] = [self_name, self_name.rsplit(" ", 1)[0]]
    command = args[0] if args else ""
    if command in ("help", "-h", "--help") or "--help" in args or "-h" in args:
        out(USAGE.format(self=SELF[0], pk=SELF[1]))
        return 0
    words = [arg for arg in args[1:] if not arg.startswith("-")]
    flags = [arg for arg in args[1:] if arg.startswith("-") and arg != "--"]
    try:
        if command in ("", "list", "status", "show"):
            return cmd_list(root)
        if command == "add":
            return cmd_add(root, words, flags, project)
        if command in ("remove", "rm"):
            return cmd_remove(root, words, flags)
        if command == "setup":
            return cmd_setup(root, words)
        if command in ("run", "verify"):
            return cmd_run(root, words, flags)
        if command == "release":
            return cmd_release(root, words, flags)
        right = closest(command, ["add", "remove", "run", "release", "setup", *CIS, *ALIASES])
        fix = f"{SELF[0]} add {ALIASES.get(right, right)}" if right in CIS or right in ALIASES else \
            f"{SELF[0]} {right}" if right else ""
        raise Failed(f"ci: unknown command '{command}'", status=2, code="PK105",
                     fixes=[*([fix_hint(fix)] if fix else []), fix_hint(f"{SELF[0]} help")])
    except TreeError as error:
        failure = Failed("the project tree (.pk/tree.conf) is broken", str(error), code="PK201")
    except Failed as failed:
        failure = failed
    if cihost.host() and failure.code == "PK911":
        cihost.error(str(failure))
    report_problem(Problem(failure.code, str(failure), failure.why, failure.fixes, status=failure.status))
    return failure.status
