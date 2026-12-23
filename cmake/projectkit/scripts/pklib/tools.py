"""Where pk finds the tools it runs (cmake, ctest, ninja, conan, git,
clang-format, ...), in this order:

  PK_<TOOL>        an environment variable naming the tool or its path:
                   PK_CMAKE, PK_CTEST, PK_NINJA, PK_CONAN, PK_GIT, PK_MAKE,
                   PK_CLANG_FORMAT, PK_CLANG_TIDY, PK_CPPCHECK, PK_CCACHE, ...
  next to cmake    ctest and cpack come from the folder cmake came from, so
                   one CMake's ctest never runs another's tests
  PATH             as always
  clang-format-NN  the newest versioned name on PATH (Debian, Ubuntu)
  known places     where installers put tools without adding them to PATH:
                   the Python running pk (pip/pipx's cmake, ninja, conan),
                   ~/.local/bin, Homebrew (llvm is keg-only), MacPorts,
                   CMake.app, /snap/bin, /usr/lib/llvm-*/bin, Program Files
                   (CMake, LLVM, Git, Cppcheck), the CMake and Ninja that
                   Visual Studio carries, Scoop, Chocolatey, WinGet

setup_path() puts the folders of tools found outside PATH on PATH, so what pk
runs (Conan builds with cmake, CMake runs ninja) finds the same tools. A
PK_<TOOL> folder goes first, a known place last: tools on PATH still win.

need() names the version a project needs of a tool: one on PATH that is older
(Ubuntu's own CMake next to the one 'qcdx[tools]' brought) is passed over for
the first one that is new enough, in the same order.

Standard library only; imports nothing from pklib.
"""

from __future__ import annotations

import glob
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
from functools import lru_cache
from typing import Dict, List, Optional, Tuple

SIBLINGS = {"ctest": "cmake", "cpack": "cmake"}
VERSIONED = ("clang-format", "clang-tidy", "clangd", "clang", "clang++", "run-clang-tidy")
# What setup_path() makes reachable: the tools pk, Conan and CMake run.
PK_TOOLS = ("cmake", "ctest", "ninja", "conan", "git", "make", "clang-format", "clang-tidy", "cppcheck", "ccache",
            "valgrind", "pkg-config")


# tool -> the version the project needs of it, by need()
NEEDED: Dict[str, Tuple[int, ...]] = {}


def variable(tool: str) -> str:
    """PK_CMAKE, PK_CLANG_FORMAT, PK_CXX for c++ ..."""
    return "PK_" + re.sub(r"[^A-Z0-9]", "_", tool.upper().replace("++", "XX"))


def _expand(pattern: str) -> List[str]:
    pattern = os.path.expandvars(os.path.expanduser(pattern))
    if "$" in pattern or "%" in pattern:  # a variable that is not set
        return []
    found = glob.glob(pattern) if any(char in pattern for char in "*?[") else [pattern]
    return sorted((path for path in found if os.path.isdir(path)), key=_version_key, reverse=True)


def _version_key(path: str) -> Tuple[int, ...]:
    return tuple(int(number) for number in re.findall(r"\d+", path)) or (0,)


def known_places() -> List[str]:
    """Folders installers put tools in without putting them on PATH, for this
    system only (no Windows folders on Linux or macOS, and the other way
    round); folders that do not exist are left out."""
    places = [os.path.dirname(os.path.abspath(sys.executable))]
    if os.name == "nt":
        import sysconfig

        places.append(os.path.join(os.path.dirname(os.path.abspath(sys.executable)), "Scripts"))
        if "nt_user" in sysconfig.get_scheme_names():  # pip --user: Microsoft Store's Python has a place of its own
            places.append(sysconfig.get_path("scripts", "nt_user"))
        patterns = [
            "%USERPROFILE%/.local/bin",
            "%ProgramFiles%/CMake/bin", "%ProgramFiles(x86)%/CMake/bin",
            "%ProgramFiles%/LLVM/bin", "%ProgramFiles%/Git/cmd", "%ProgramFiles%/Cppcheck",
            "%ProgramFiles%/Microsoft Visual Studio/*/*/Common7/IDE/CommonExtensions/Microsoft/CMake/CMake/bin",
            "%ProgramFiles%/Microsoft Visual Studio/*/*/Common7/IDE/CommonExtensions/Microsoft/CMake/Ninja",
            "%ProgramFiles(x86)%/Microsoft Visual Studio/*/*/Common7/IDE/CommonExtensions/Microsoft/CMake/CMake/bin",
            "%ProgramFiles(x86)%/Microsoft Visual Studio/*/*/Common7/IDE/CommonExtensions/Microsoft/CMake/Ninja",
            "%USERPROFILE%/scoop/shims", "%ChocolateyInstall%/bin", "%ProgramData%/chocolatey/bin",
            "%LOCALAPPDATA%/Microsoft/WinGet/Links",
            "%APPDATA%/Python/Python3*/Scripts", "%LOCALAPPDATA%/Programs/Python/Python3*/Scripts",
        ]
    elif sys.platform == "darwin":
        patterns = ["~/.local/bin", "/opt/homebrew/bin", "/usr/local/bin", "/opt/local/bin",
                    "/Applications/CMake.app/Contents/bin", "/opt/homebrew/opt/llvm/bin", "/usr/local/opt/llvm/bin",
                    "~/Library/Python/3.*/bin"]
    else:
        patterns = ["~/.local/bin", "/usr/local/bin", "/snap/bin", "/home/linuxbrew/.linuxbrew/bin",
                    "~/.linuxbrew/bin", "/usr/lib/llvm-*/bin"]
    for pattern in patterns:
        places += _expand(pattern)
    seen, unique = set(), []
    for place in places:
        key = os.path.normcase(os.path.abspath(place))
        if key not in seen:
            seen.add(key)
            unique.append(place)
    return unique


def _in(folder: str, tool: str) -> Optional[str]:
    found = shutil.which(tool, path=folder)
    return os.path.normpath(found) if found else None


def _which(tool: str) -> Optional[str]:
    found = shutil.which(tool)
    if not found and os.name == "nt" and os.path.dirname(tool):  # a path without its .exe, until Python 3.12
        found = shutil.which(f"{tool}.exe")
    return os.path.normpath(found) if found else None


def _versioned(tool: str) -> Optional[str]:
    """clang-format-19 (MacPorts: clang-format-mp-19) for clang-format: the newest one on PATH."""
    best: Tuple[Tuple[int, ...], str] = ((-1,), "")
    pattern = re.compile(re.escape(tool) + r"(?:-mp)?-(\d+)(?:\.exe)?$", re.IGNORECASE)
    for folder in os.environ.get("PATH", "").split(os.pathsep):
        try:
            names = os.listdir(folder)
        except OSError:
            continue
        for name in names:
            match = pattern.match(name)
            if match:
                key = (int(match.group(1)),)
                path = os.path.join(folder, name)
                if key > best[0] and os.access(path, os.X_OK):
                    best = (key, path)
    return best[1] or None


def _versions_file() -> str:
    home = os.environ.get("PK_HOME") or os.path.join(os.path.expanduser("~"), ".pk")
    return os.path.join(home, "cache", "versions.json")


_asked: Dict[str, List[object]] = {}


def version_of(path: str, ask: bool = False) -> Tuple[int, ...]:
    """What '<path> --version' says, as three numbers; () when it says none.
    Kept in ~/.pk/cache until the program changes (or always asked): pip's
    cmake takes 0.1 s to answer."""
    try:
        info = os.stat(path)
    except OSError:
        return ()
    stamp = [info.st_mtime_ns, info.st_size]
    if not _asked:
        try:
            with open(_versions_file(), encoding="utf-8") as file:
                known = json.load(file)
            _asked.update({str(key): value for key, value in known.items() if isinstance(value, list)})
        except (OSError, ValueError, AttributeError):
            pass
    known = _asked.get(path)
    if known and not ask and known[:2] == stamp and all(isinstance(number, int) for number in known[2:]):
        return tuple(known[2:])  # type: ignore[arg-type]
    try:
        said = subprocess.run([path, "--version"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, timeout=60).stdout.decode("utf-8", "replace")
    except (OSError, subprocess.SubprocessError):
        return ()
    found = re.search(r"(\d+)\.(\d+)(?:\.(\d+))?", said)
    version = tuple(int(number or 0) for number in found.groups()) if found else ()
    _asked[path] = [*stamp, *version]
    try:
        os.makedirs(os.path.dirname(_versions_file()), exist_ok=True)
        temporary = f"{_versions_file()}.{os.getpid()}"
        with open(temporary, "w", encoding="utf-8", newline="\n") as file:
            json.dump(_asked, file)
        os.replace(temporary, _versions_file())
    except OSError:
        pass
    return version


def _older(path: str, wanted: Tuple[int, ...]) -> bool:
    """Not by what was kept alone: a shim of Scoop's stays the same file when the program it starts is updated."""
    return version_of(path) < wanted and version_of(path, ask=True) < wanted


def need(tool: str, version: Tuple[int, ...]) -> None:
    """The project needs at least this version of `tool`."""
    version = (*version, 0, 0)[:3]
    if NEEDED.get(tool) != version:
        NEEDED[tool] = version
        lookup.cache_clear()


def too_old(tool: str) -> Tuple[int, ...]:
    """The version of the tool found, when it is older than need() asked for."""
    path, wanted = find(tool), NEEDED.get(tool, ())
    return version_of(path) if path and wanted and _older(path, wanted) else ()


def _everywhere(tool: str) -> List[Tuple[str, str]]:
    """Every (path, where) of the tool, PATH's folders first."""
    found = [(_in(folder, tool), "PATH") for folder in os.environ.get("PATH", "").split(os.pathsep) if folder]
    found += [(_in(folder, tool), folder) for folder in known_places()]
    return [(path, where) for path, where in found if path]


@lru_cache(maxsize=None)
def lookup(tool: str) -> Tuple[Optional[str], str]:
    """(path, where it came from) of a tool; (None, why) when not found."""
    override = os.environ.get(variable(tool), "").strip()
    if override:
        found = _which(override) if not os.path.dirname(override) else \
            (os.path.normpath(override) if os.path.isfile(override) else _which(override))
        if found:
            return found, variable(tool)
        return None, f"{variable(tool)}={override} is not a program"
    on_path = _which(tool)
    if tool in NEEDED and on_path and _older(on_path, NEEDED[tool]):
        for path, where_ in _everywhere(tool):
            if not _older(path, NEEDED[tool]):
                return path, where_
        newest = _versioned(tool) if tool in VERSIONED else None
        if newest and not _older(newest, NEEDED[tool]):
            return newest, "PATH, versioned"
    if tool in SIBLINGS:
        partner, _ = lookup(SIBLINGS[tool])
        if partner:
            found = _in(os.path.dirname(partner), tool)
            if found:
                same = on_path and os.path.normcase(on_path) == os.path.normcase(found)
                return found, "PATH" if same else f"next to {SIBLINGS[tool]}"
    if on_path:
        return on_path, "PATH"
    if tool in VERSIONED:
        found = _versioned(tool)
        if found:
            return found, "PATH, versioned"
    for folder in known_places():
        found = _in(folder, tool)
        if found:
            return found, folder
    return None, "not found"


def find(tool: str) -> Optional[str]:
    """The tool's path, or None. A name with a folder in it is checked as it is."""
    if os.path.dirname(tool):
        return tool if os.path.isfile(tool) else shutil.which(tool)
    return lookup(tool)[0]


def where(tool: str) -> str:
    """Where find() found the tool: 'PATH', 'PK_CMAKE', 'next to cmake', a
    folder, or why it did not."""
    return lookup(tool)[1]


def has_wheels() -> bool:
    """PyPI has cmake and ninja for this system: not for MSYS2's own Python,
    the BSDs or Termux, where pip would compile them."""
    import sysconfig

    return sysconfig.get_platform().startswith(("linux", "macosx", "win")) and \
        "com.termux" not in os.environ.get("PREFIX", "")


def python_install(*names: str) -> List[str]:
    """The command that installs Python programs (cmake, ninja, conan) where
    pk finds them, the way this machine's Python lets it: pip alone refuses on
    a system Python of Debian, Ubuntu, Fedora, Arch or Homebrew. [] when there
    is none to run here."""
    if not has_wheels() and names != ("conan",):
        return []
    folder = sys.prefix.replace("\\", "/")
    if "/pipx/venvs/" in folder:
        return ["pipx", "inject", folder.rsplit("/", 1)[-1], *names]
    if "/uv/tools/" in folder:
        return ["uv", "tool", "install", names[0]]
    has_pip = importlib.util.find_spec("pip") is not None  # Debian and Fedora have it in a package of its own
    if sys.prefix != sys.base_prefix and has_pip:
        return [sys.executable, "-m", "pip", "install", "-U", *names]
    if sys.prefix != sys.base_prefix and shutil.which("uv"):  # uv makes environments without pip
        return ["uv", "pip", "install", "--python", sys.executable, "-U", *names]
    for program, words in (("pipx", ["install"]), ("uv", ["tool", "install"])):
        if shutil.which(program):
            return [program, *words, names[0]]
    import sysconfig

    if not has_pip or os.path.isfile(os.path.join(sysconfig.get_path("stdlib"), "EXTERNALLY-MANAGED")):
        return []  # nothing pk may run by itself
    return [sys.executable, "-m", "pip", "install", "--user", "-U", *names]


def bad_overrides() -> List[str]:
    """PK_<TOOL> variables of pk's tools that name nothing."""
    found = []
    for tool in PK_TOOLS:
        path, why = lookup(tool)
        if path is None and why.startswith("PK_"):
            found.append(why)
    return found


_added: List[str] = []  # what setup_path() put behind PATH


def yours(tool: str) -> bool:
    """Whether the tool is on the PATH pk was started with. LLVM's installer leaves its clang off it, and
    pk puts that folder there for clang-format."""
    found = _which(tool)
    return bool(found) and os.path.normcase(os.path.dirname(os.path.abspath(found))) not in _added


def setup_path(env: Optional[Dict[str, str]] = None) -> List[str]:
    """Puts the folders of pk's tools that are not on PATH on it (env, default
    os.environ); returns the folders added."""
    env = os.environ if env is None else env
    if os.name == "nt" and env.get("MSYSTEM") and not shutil.which("pacman", path=env.get("PATH")):
        del env["MSYSTEM"]  # Git Bash says MINGW64 too, with none of MSYS2's packages: it is Windows as in PowerShell
    if os.name == "nt" and '"' in env.get("PATH", ""):
        env["PATH"] = env["PATH"].replace('"', "")  # cmd takes "C:\\a b" in PATH, no other program does
        lookup.cache_clear()
    paths = env.get("PATH", "").split(os.pathsep)
    keys = {os.path.normcase(os.path.abspath(path)) for path in paths if path}
    first: List[str] = []
    last: List[str] = []
    for tool in PK_TOOLS:
        path, why = lookup(tool)
        if not path or why in ("PATH", "PATH, versioned", "next to cmake"):
            continue
        folder = os.path.dirname(os.path.abspath(path))
        key = os.path.normcase(folder)
        if key in keys:
            continue
        keys.add(key)
        (first if why.startswith("PK_") else last).append(folder)
    _added.extend(os.path.normcase(folder) for folder in last)
    if first or last:
        env["PATH"] = os.pathsep.join(first + [path for path in paths if path] + last)
    return first + last
