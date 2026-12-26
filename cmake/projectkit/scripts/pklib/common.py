from __future__ import annotations

import atexit
import contextlib
import errno
import json
import os
import pathlib
import platform
import re
import shlex
import shutil
import signal
import stat
import subprocess
import sys
import time
from typing import IO, Callable, Dict, Iterator, List, Optional, Tuple

SCRIPTS_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KIT_DIR = os.path.dirname(SCRIPTS_DIR)
BUILD_TYPES = ("Debug", "Release", "RelWithDebInfo", "MinSizeRel")


class Colors:
    """ANSI terminal escape sequences used to format/style text output."""

    def __init__(self) -> None:
        """Initializes empty styling strings, ensuring colorless text safe
        fallbacks."""
        self.bold = self.red = self.green = self.yellow = self.cyan = self.dim = self.reset = ""


C = Colors()


def _console_ansi() -> bool:
    """Checks for ANSI color capabilities; force virtual terminal processing on
    32-bit Windows systems."""
    if sys.platform != "win32":
        return True

    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32
        handle = kernel32.GetStdHandle(-11)
        mode = ctypes.c_uint32()
        if not kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            return False
        return bool(kernel32.SetConsoleMode(handle, mode.value | 0x0004))
    except (AttributeError, OSError):
        return False


def setup_output() -> None:
    """Configures stream encoding error handlers and initializes the global
    ANSI color codes if supported."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass

    if os.environ.get("PK_TOOLS_PATH", "1") != "0":
        from . import tools

        tools.setup_path()
    if C.reset or os.environ.get("NO_COLOR") or not sys.stdout.isatty() or not _console_ansi():
        return

    C.bold, C.red, C.green, C.yellow, C.cyan, C.dim, C.reset = (
        "\033[1m", "\033[31m", "\033[32m", "\033[33m", "\033[36m", "\033[2m", "\033[0m")


def link(text: str, target: str = "") -> str:
    """Makes `text` a clickable terminal hyperlink (OSC 8) to `target`, a URL
    or a file path, when colors are on. Terminals without OSC 8 support show
    just the text; PK_LINKS=0 turns the links off."""
    if not C.reset or os.environ.get("PK_LINKS") == "0":
        return text
    target = target or text
    if "://" not in target:
        try:
            target = pathlib.Path(os.path.abspath(target)).as_uri()
        except ValueError:
            return text
    return f"\033]8;;{target}\033\\{text}\033]8;;\033\\"


def out(text: str = "") -> None:
    """Custom/Extendable wrapper for standard output printing.

    Default implementation is simply:
    ```
    print(text)
    ```"""
    print(text)


def err(text: str) -> None:
    """Custom/Extendable wrapper for standard error printing.

    Default implementation is simply:
    ```
    print(text, file=sys.stderr)
    ```"""
    print(text, file=sys.stderr)


# What git sets for its hooks: they tie git to the hook's repository, also
# for a build's own 'git clone' in another folder (CMake's FetchContent).
GIT_LOCAL = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_PREFIX", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY",
             "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_IMPLICIT_WORK_TREE", "GIT_GRAFT_FILE", "GIT_SHALLOW_FILE",
             "GIT_NO_REPLACE_OBJECTS", "GIT_REPLACE_REF_BASE", "GIT_CONFIG", "GIT_CONFIG_PARAMETERS",
             "GIT_CONFIG_COUNT")
_spare_home = ""


def spare_home() -> str:
    """A home for the tools when the user has none they can write to ('docker
    run --user 1234', a read-only home, a service without USERPROFILE): Conan
    and ccache fail without one. '' when the real one is fine."""
    global _spare_home
    home = os.path.expanduser("~")
    if _spare_home or (os.path.isdir(home) and os.access(home, os.W_OK | os.X_OK)):
        return _spare_home
    import tempfile

    if os.name == "nt":  # its temporary folder is the user's own
        _spare_home = os.path.join(tempfile.gettempdir(), "pk-home")
        os.makedirs(_spare_home, exist_ok=True)
        return _spare_home
    user = os.getuid()
    folder = os.path.join(tempfile.gettempdir(), f"pk-home-{user}")
    try:
        os.mkdir(folder, 0o700)
    except FileExistsError:
        info = os.lstat(folder)
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != user or info.st_mode & 0o022:  # someone else's
            folder = tempfile.mkdtemp(prefix="pk-home-")
    _spare_home = folder
    return folder


def child_env() -> Dict[str, str]:
    """The environment of the tools pk runs (not of your program: pk run)."""
    env = {name: value for name, value in os.environ.items() if name not in GIT_LOCAL}
    env["LANGUAGE"] = "en"  # the readers know GCC's and binutils' own messages, not their translations
    if os.name == "nt":
        # MinGW's ld gets a path in Windows' code page and reads it in the locale's encoding, which MSYS2's
        # shells set to UTF-8: "cannot find C:/Users/J?rgen/.conan2/..."
        if env.get("LC_ALL"):
            env["LANG"] = env.pop("LC_ALL")
        env["LC_CTYPE"] = "C"
    if spare_home():
        home = os.path.expanduser("~")
        for name, path in (("GIT_CONFIG_GLOBAL", ".gitconfig"), ("PYTHONUSERBASE", ".local")):  # still the real one's
            if os.path.exists(os.path.join(home, path)):
                env.setdefault(name, os.path.join(home, path))
        env["USERPROFILE" if os.name == "nt" else "HOME"] = spare_home()
    return env


def flush() -> None:
    """Custom/Extendable wrapper for standard out/err flushing.

    Default implementation is simply:
    ```
    sys.stdout.flush()
    sys.stderr.flush()
    ```"""
    sys.stdout.flush()
    sys.stderr.flush()


def _quiet_stdout() -> int:
    """Nobody reads the output any more ('pk ... | head'): the rest of it, and
    Python's own flush at exit, go nowhere."""
    os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
    return 141


def finish_unread() -> None:
    """For what changes files: 'pk rename app | head -1' closes the pipe after
    a line, and half a change helps nobody. What nobody reads is dropped."""
    write = sys.stdout.write

    def careful(text: str) -> int:
        try:
            write(text)
            sys.stdout.flush()
        except OSError as error:
            if error.errno not in (errno.EPIPE, errno.EINVAL):  # EINVAL: a broken pipe on Windows
                raise
            _quiet_stdout()
        return len(text)

    sys.stdout.write = careful  # type: ignore[method-assign]


def open_streams() -> None:
    """A daemon, cron or a build system can start pk with stdin, stdout or
    stderr closed: Python has None for it then, and the next file that is
    opened would take its number."""
    for name, mode in (("stdin", "r"), ("stdout", "w"), ("stderr", "w")):
        if getattr(sys, name) is None:
            setattr(sys, name, open(os.devnull, mode, encoding="utf-8"))


def entry(function: Callable[[List[str], Optional[str]], int], argv: List[str], root: Optional[str]) -> int:
    """Custom/Extendable wrapper for executing a target function (the entry
    point to a script), catching Ctrl+C (130) and broke pipes (141) by default,
    returning the functions return code. What no command handled is reported
    like every other error (problems.crashed), never as a traceback."""
    open_streams()
    try:
        status = function(argv, root)
        sys.stdout.flush()
        return status
    except KeyboardInterrupt:
        return 130
    except BrokenPipeError:
        return _quiet_stdout()
    except Exception as error:
        if os.name == "nt" and isinstance(error, OSError) and error.errno == errno.EINVAL and not error.filename:
            return _quiet_stdout()  # Windows' broken pipe
        from . import problems

        return problems.crashed(error, argv, root or os.environ.get("PK_REPO_ROOT"),
                                os.environ.get("PK_SELF_NAME") or "pk")


def exit_code(stop: SystemExit) -> int:
    """Extracts an `int` exit code from a `SystemExit` exception, defaulting to
    0 for None and 1 for string or invalid statuses."""
    if stop.code is None:
        return 0
    return stop.code if isinstance(stop.code, int) else 1


@contextlib.contextmanager
def ctrl_break() -> Iterator[None]:
    """Makes Windows' Ctrl+Break a Ctrl+C: pk waits for what it started, which
    can work in the build tree a moment longer than pk itself."""
    if not hasattr(signal, "SIGBREAK"):
        yield
        return
    before = signal.signal(signal.SIGBREAK, signal.default_int_handler)
    try:
        yield
    finally:
        signal.signal(signal.SIGBREAK, before)


_PLAIN = re.compile(r"[A-Za-z0-9_./:=,+@%\\ -]+")


def shown(argv: List[str]) -> str:
    """Formats command-line arguments in a human-readable string for display or
    logging via selective double-quoting."""
    parts = []
    for arg in argv:
        if arg == "":
            parts.append("''")
        elif not _PLAIN.fullmatch(arg):
            parts.append(shlex.quote(arg))
        elif " " in arg:
            parts.append(f'"{arg}"')
        else:
            parts.append(arg)
    return " ".join(parts)


# For the commits and fetches pk makes itself. Git packs a repository in the
# background after one, and on Windows the next git command can fail on a file
# that is just being packed. Your own next commit packs it instead.
GIT = ["git", "-c", "gc.auto=0", "-c", "maintenance.auto=false"]


def _resolve(argv: List[str]) -> List[str]:
    """Resolves the base command to its absolute file system path: PK_<TOOL>,
    PATH, or where installers put it (tools.py)."""
    from . import tools

    return [tools.find(argv[0]) or argv[0], *argv[1:]]


def run(argv: List[str], cwd: Optional[str] = None, env: Optional[Dict[str, str]] = None) -> int:
    """Executes a command directly to the terminal, returning the exit code or
    127 if the executable cannot be found."""
    flush()
    try:
        return subprocess.run(_resolve(argv), cwd=cwd, env=child_env() if env is None else env).returncode
    except OSError as error:
        err(f"{argv[0]}: {error.strerror or error}")
        return 127


_VERSIONS: Dict[Tuple[Tuple[str, ...], bool], Tuple[int, str]] = {}


def capture(argv: List[str], cwd: Optional[str] = None, merge: bool = False,
            env: Optional[Dict[str, str]] = None, given: Optional[str] = None) -> Tuple[int, str]:
    """Executes a command silently and grabs its stdout, optionally merging
    stderr (`merge` parameter) or returning 127 on execution failure. `given`
    is its stdin. A tool's version (--version, -dumpversion) is asked once
    per run."""
    key = (tuple(argv), merge)
    version = len(argv) == 2 and argv[1] in ("--version", "-dumpversion") and cwd is None and env is None
    if version and key in _VERSIONS:
        return _VERSIONS[key]
    flush()
    try:
        stdin = {"stdin": subprocess.DEVNULL} if given is None else {"input": given.encode("utf-8")}
        result = subprocess.run(_resolve(argv), cwd=cwd, env=child_env() if env is None else env,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT if merge else subprocess.DEVNULL,
                                **stdin)  # type: ignore[arg-type]
    except OSError:
        return 127, ""
    answer = (result.returncode, result.stdout.decode("utf-8", "replace"))
    if version:
        _VERSIONS[key] = answer
    return answer


def graph_tests(expanded: bool, conan: str = "conan") -> List[str]:
    """Whether Conan's graph has what only tests need, whatever the user's own
    configuration says. Conan has the setting since 2.9 and refuses it before."""
    found = re.search(r"(\d+)\.(\d+)", capture([conan, "--version"])[1])
    known = not found or (int(found.group(1)), int(found.group(2))) >= (2, 9)
    return ["-c", f"tools.graph:skip_test={not expanded}"] if known else []


def prefetch_versions(asks: List[Tuple[List[str], bool]]) -> None:
    """Asks the tools for their versions all at once (threads), for the
    capture(argv, merge=...) calls that follow: 'pk doctor' waits for the
    slowest one instead of all of them in a row."""
    from concurrent.futures import ThreadPoolExecutor

    wanted = [(argv, merge) for argv, merge in asks if (tuple(argv), merge) not in _VERSIONS]
    if len(wanted) < 2:
        return
    with ThreadPoolExecutor(max_workers=min(8, len(wanted))) as pool:
        list(pool.map(lambda ask: capture(ask[0], merge=ask[1]), wanted))


def output(argv: List[str], cwd: Optional[str] = None) -> str:
    """Executes a command silently and returns its stripped stdout, or an empty
    string if the execution fails."""
    code, text = capture(argv, cwd=cwd)
    return text.strip() if code == 0 else ""


def lines(argv: List[str], cwd: Optional[str] = None) -> List[str]:
    """Executes a command silently and splits its stdout into a list of the
    outputted lines (non-empty), or an empty list if the execution fails."""
    code, text = capture(argv, cwd=cwd)
    return [line for line in text.splitlines() if line] if code == 0 else []


def tee(argv: List[str], cwd: Optional[str] = None, env: Optional[Dict[str, str]] = None) -> Tuple[int, str]:
    """Executes a command and streams the output to the terminal in real time,
    also tracking and returning the full captured text and exit code."""
    flush()
    try:
        process = subprocess.Popen(_resolve(argv), cwd=cwd, env=child_env() if env is None else env,
                                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    except OSError as error:
        err(f"{argv[0]}: {error.strerror or error}")
        return 127, ""

    sink = getattr(sys.stdout, "buffer", None)
    pieces: List[bytes] = []
    with process:
        for line in process.stdout or ():
            pieces.append(line)
            if sink is not None:
                sink.write(line)
                sink.flush()
            else:
                sys.stdout.write(line.decode("utf-8", "replace"))
    return process.returncode, b"".join(pieces).decode("utf-8", "replace")


def conan_default_profile(conan: str = "conan") -> bool:
    """Makes Conan's default profile, which profiles/native includes (not on
    Windows), on a machine where Conan never ran; True when it did."""
    if os.name == "nt" or os.environ.get("CONAN_DEFAULT_PROFILE"):
        return False
    home = os.environ.get("CONAN_HOME") or os.path.join(os.path.expanduser("~"), ".conan2")
    path = os.path.join(home, "profiles", "default")
    if os.path.isfile(path):
        return False
    capture([conan, "profile", "detect", "--exist-ok"])
    return os.path.isfile(path)


def have(tool: str) -> bool:
    """Checks if a cmd-line executable can be found: PK_<TOOL>, PATH, or where
    installers put it (tools.py)."""
    from . import tools

    return tools.find(tool) is not None


def _retry_writable(function: Callable[[str], object], path: str, _info: object) -> None:
    """Fallback handler to force file write permissions to retry a failed
    deletion during directory tree removal."""
    os.chmod(path, stat.S_IWRITE)
    function(path)


def below(path: str, folder: str) -> bool:
    """Whether `path` is `folder` or in it, as text. Big and small letters are the same, as on Windows and macOS."""
    path, folder = (os.path.abspath(each).lower() for each in (path, folder))
    if os.name == "nt":  # os.sep is / in MSYS2's Python
        path, folder = path.replace("\\", "/"), folder.replace("\\", "/")
    return (path + "/").startswith(folder.rstrip("/") + "/")


def is_relative(path: str) -> bool:
    """Whether `path` stays below the folder it is joined to, '..' aside. os.path.isabs() doesn't say that on Windows:
    D:file isn't absolute, and since Python 3.13 /usr isn't either."""
    return path[:1] not in ("/", "\\" if os.name == "nt" else "/") and not os.path.splitdrive(path)[0]


def remove(path: str, failed: Optional[List[OSError]] = None) -> bool:
    """Safely removes a file, symlink, or directory tree, overriding read-only
    permissions on failure, returning True if successful. What went wrong is
    printed, or added to `failed` for a caller that reports it."""
    try:
        if os.path.islink(path):
            try:
                os.remove(path)
            except OSError:
                os.rmdir(path)
        elif os.path.isdir(path):
            if sys.version_info >= (3, 12):
                shutil.rmtree(path, onexc=_retry_writable)
            else:
                shutil.rmtree(path, onerror=_retry_writable)
        elif os.path.exists(path):
            os.remove(path)
        return True

    except OSError as error:
        if failed is None:
            err(f"cannot remove {path}: {error.strerror or error}")
        else:
            failed.append(error)
        return False


def walk_files(top: str) -> Iterator[str]:
    """Recursively traverses a directory tree, yielding the full path of every
    file found."""
    for directory, _dirs, files in os.walk(top):
        for name in files:
            yield os.path.join(directory, name)


def host_platform() -> str:
    """Identifies the current operating system. Variations normalized to
    'linux', 'macos', 'windows', 'freebsd', 'openbsd', 'netbsd', 'dragonfly',
    or 'unknown'."""
    system = platform.system()
    if system in ("Linux", "Android"):  # Termux: Python 3.13 and newer say Android
        return "linux"
    if system == "Darwin":
        return "macos"
    if system == "Windows" or system.startswith(("MINGW", "MSYS", "CYGWIN")):
        return "windows"
    if system in ("FreeBSD", "OpenBSD", "NetBSD", "DragonFly"):
        return system.lower()
    return "unknown"


def linux_distro(path: str = "/etc/os-release") -> str:
    """The Linux distribution's family by its package manager: debian, fedora,
    rhel (less in its own repositories), alpine, arch, suse, gentoo, void,
    nixos, solus, or '' when /etc/os-release doesn't say."""
    try:
        with open(path, encoding="utf-8", errors="replace") as file:
            fields = dict(line.rstrip("\n").split("=", 1) for line in file if "=" in line)
    except OSError:
        return ""
    names = (fields.get("ID", "") + " " + fields.get("ID_LIKE", "")).replace('"', "").replace("'", "").lower().split()
    for family, members in (("alpine", ("alpine", "wolfi", "chainguard", "postmarketos")),
                            ("arch", ("arch", "archlinux", "manjaro", "artix", "cachyos", "endeavouros", "steamos")),
                            ("suse", ("suse", "opensuse", "opensuse-leap", "opensuse-tumbleweed", "sles")),
                            ("rhel", ("rhel", "centos", "rocky", "almalinux", "ol")), ("fedora", ("fedora", "amzn")),
                            ("debian", ("debian", "ubuntu", "raspbian", "linuxmint", "kali", "devuan")),
                            ("gentoo", ("gentoo",)), ("void", ("void",)), ("nixos", ("nixos",)),
                            ("solus", ("solus",))):
        if any(name in members for name in names):
            return family
    return ""


def host_arch() -> str:
    """Returns the CPU architecture of the *host machine*, by Conan's names:
    'x86_64', 'x86', 'armv8', 'armv7', 'riscv64', 'ppc64le', 's390x', ...; the
    system's own word for one Conan has no name for."""
    machine = platform.machine().lower()
    if machine in ("x86_64", "amd64", "x64"):
        return "x86_64"
    if machine in ("aarch64", "arm64", "arm64e") or machine.startswith("armv8"):
        return "armv8"
    if re.fullmatch(r"i[3-6]86|x86|i86pc", machine):
        return "x86"
    if machine.startswith("armv7"):
        return "armv7"
    return machine or "unknown"


def tool_env(tool: str) -> str:
    """Extracts the uppercase grandparent directory (two levels up) name of a
    tool's path to get its installation environment prefix."""
    from . import tools

    found = tools.find(tool)
    if not found:
        return ""
    return os.path.basename(os.path.dirname(os.path.dirname(os.path.realpath(found)))).upper()


def native_path(path: str) -> str:
    """Normalizes a file path to use forward slashes on Windows and converts
    POSIX-style paths to Windows paths inside MSYS/Cygwin environments."""
    if sys.platform in ("msys", "cygwin") and have("cygpath"):
        return output(["cygpath", "-m", path]) or path
    if os.name == "nt":
        return path.replace("\\", "/")
    return path


def exe_suffix() -> str:
    """Returns '.exe' if the host is Windows; an empty string on Unix-like
    OSs."""
    return ".exe" if host_platform() == "windows" else ""


def current_folder(otherwise: str) -> str:
    """The folder pk was started in, or `otherwise` when it was deleted."""
    try:
        return os.getcwd()
    except OSError:
        return otherwise


def repo_root(given: Optional[str], check: Callable[[str], bool], missing: str) -> str:
    """Discover the repo root via configuration or by traversing upward from
    the *current directory*; updates PK_REPO_ROOT on success."""
    root = os.environ.get("PK_REPO_ROOT") or given
    if not root:
        from . import problems

        here = directory = current_folder("")
        if not here:
            problems.report(problems.Problem("PK213", "the current folder is not there any more"))
            raise SystemExit(2)
        while not check(directory):
            parent = os.path.dirname(directory)
            if parent == directory:
                problems.report(problems.Problem("PK200", missing.format(cwd=here)))
                raise SystemExit(2)

            directory = parent
        root = directory

    root = os.path.abspath(root)
    os.environ["PK_REPO_ROOT"] = root
    return root


# Byte order marks: PowerShell 5.1's '>' and Out-File save UTF-16, Notepad and
# 'Set-Content -Encoding UTF8' start a file with UTF-8's.
_MARKS = ((b"\xef\xbb\xbf", "utf-8", "UTF-8 with a byte order mark"), (b"\xff\xfe", "utf-16-le", "UTF-16"),
          (b"\xfe\xff", "utf-16-be", "UTF-16"))


def mend_encoding(root: str, *names: str) -> None:
    """Saves the project's settings files that another program wrote as UTF-16
    or with a byte order mark as plain UTF-8, and says so: pk could read them,
    but CMake, Conan and Python read them too and can't."""
    for name in names:
        path = os.path.join(root, *name.split("/"))
        try:
            with open(path, "rb") as file:
                data = file.read(3)
                found = next((mark for mark in _MARKS if data.startswith(mark[0])), None)
                if found is None:
                    continue
                data += file.read()
            text = data[len(found[0]):].decode(found[1])
            with open(path, "wb") as file:
                file.write(text.encode("utf-8"))
        except (OSError, UnicodeError):  # not a text file after all: whoever reads it says what is wrong
            continue
        err(f"{C.yellow}note:{C.reset} {name} was saved as {found[2]}, which CMake and Conan can't read; it is "
            "UTF-8 now")


def disk_time(folder: str) -> float:
    """What time it is for the drive the folder is on: a file server or a
    virtual machine's shared folder dates files by a clock of its own."""
    path = os.path.join(folder, f".pk-time-{os.getpid()}")
    try:
        with open(path, "wb") as file:
            file.write(b"now")
        now = os.path.getmtime(path)
        os.remove(path)
        return now
    except OSError:
        return time.time()


def mend_times(root: str) -> None:
    """Gives files dated in the future the time it is now, and says so: a
    project out of a zip made in another time zone, or on a computer whose
    clock was ahead. Everything built from them would be older than they are,
    so the build tool would do it again and again (Ninja gives up after 100)."""
    built = os.path.join(root, "build")
    now = disk_time(built if os.path.isdir(built) else root)
    ahead: List[Tuple[float, str]] = []
    folders, seen = [root], 0
    while folders and seen < 50000:  # 1 ms for a new project
        folder = folders.pop()
        try:
            with os.scandir(folder) as entries:
                for entry in entries:
                    seen += 1
                    if entry.is_symlink():
                        continue
                    if entry.is_dir():
                        if entry.name not in (".git", "__pycache__", "node_modules") and not (
                                folder == root and entry.name.startswith(("build", "cmake-build-", "stage"))):
                            folders.append(entry.path)
                    elif entry.stat().st_mtime > now + 5:
                        ahead.append((entry.stat().st_mtime - now, entry.path))
        except OSError:
            continue
    count, most = 0, 0.0
    for seconds, path in ahead:
        try:
            os.utime(path, (now, now))
        except OSError:
            continue
        count, most = count + 1, max(most, seconds)
    if count:
        far = f"{most / 86400:.0f} days" if most >= 172800 else f"{most / 3600:.0f} hours" if most >= 7200 else \
            f"{most / 60:.0f} minutes" if most >= 120 else f"{most:.0f} seconds"
        files = "1 file of the project was" if count == 1 else f"{count} files of the project were"
        err(f"{C.yellow}note:{C.reset} {files} dated in the future (by up to {far}), and a build of that never ends; "
            "dated now instead")


class Lock:
    """One pk at a time in a build tree: an IDE's build task and a test run in
    a terminal would write the same files. The system frees it when pk ends,
    however it does. Where files can't be locked it does nothing."""

    def __init__(self, path: str) -> None:
        self.path = path
        self.file: Optional[IO[bytes]] = None

    def _try(self) -> bool:
        assert self.file is not None
        try:
            if os.name == "nt":
                import msvcrt

                self.file.seek(0)
                msvcrt.locking(self.file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(self.file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except (BlockingIOError, PermissionError):
            return False
        except (OSError, ImportError) as error:
            return getattr(error, "errno", None) != 0  # Wine's way to say that it is taken
        return True

    def take(self, waiting: Callable[[], None]) -> bool:
        """Waits for the lock, saying so first; True when it had to wait."""
        if self.file is not None:
            return False
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            self.file = open(self.path, "a+b")
            atexit.register(self.free)
        except OSError:
            return False
        if self._try():
            return False
        waiting()
        while not self._try():
            time.sleep(0.1)
        return True

    def free(self) -> None:
        if self.file is not None:
            self.file.close()
            self.file = None


def has_file(*names: str) -> Callable[[str], bool]:
    """Generates a validator function to check if a directory contains all
    specified file `names`."""
    return lambda directory: all(os.path.isfile(os.path.join(directory, n)) for n in names)


def detect_project(root: str) -> str:
    """Grabs the project name from a root CMakeLists.txt file using a regex
    match; returns an empty string on failure."""
    from .names import project_name

    try:
        with open(os.path.join(root, "CMakeLists.txt"), encoding="utf-8", errors="replace") as file:
            return project_name(file.read())
    except OSError:
        return ""


def typed(prompt: str) -> str:
    """input() without the byte order mark: Windows PowerShell 5.1 pipes one
    ahead of the answer ('y' | pk ...) when its console is on UTF-8, and Python
    reads it in its own code page."""
    answer = input(prompt).strip()
    encoding = sys.stdin.encoding or "utf-8"
    data = answer.encode(encoding, "replace")
    return data[3:].decode(encoding, "replace") if data[:3] == b"\xef\xbb\xbf" else answer


def confirm(prompt: str, accept: Tuple[str, ...] = ("y", "yes")) -> bool:
    """Print an interactive cmd prompt and check if the user response matches
    any value in the allowed `accept` tuple. """
    try:
        answer = typed(f"{prompt} [y/N] " if "y" in accept else f"{prompt} ")
    except EOFError:
        return False
    return answer.lower() in accept


def script_env(script: str) -> Optional[Dict[str, str]]:
    """Evaluates a batch script or shell script inside of an isolated
    subprocess to capture and export final environment variables it outputs."""
    script = os.path.abspath(script)
    try:
        if script.endswith(".bat"):
            command = f'cmd /d /u /s /c "call "{os.path.normpath(script)}" >nul 2>&1 && set"'
            raw = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL).stdout
            pairs = [line.split("=", 1) for line in raw.decode("utf-16-le", "replace").splitlines()
                     if "=" in line and not line.startswith("=")]
            return {name: value for name, value in pairs}
        if not have("sh"):
            return None
        code = "import json, os; print(json.dumps(dict(os.environ)))"
        result = subprocess.run(
            ["sh", "-c", '. "$1" >/dev/null 2>&1 && exec "$2" -c "$3"', "sh", script, sys.executable, code],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        data = json.loads(result.stdout.decode("utf-8", "replace"))
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


_ASSIGN = re.compile(r"(?:export[ \t]+)?([A-Za-z_][A-Za-z0-9_]*)=(.*)", re.DOTALL)
_DEFAULT = re.compile(r':[ \t]+"\$\{([A-Za-z_][A-Za-z0-9_]*):=(.*)\}"', re.DOTALL)
_VARIABLE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::-([^}]*))?\}|\$([A-Za-z_][A-Za-z0-9_]*)")


class Config:
    """Light configuration parser that processes shell-like variable
    assignments, default fallbacks, and multi-line string expansions."""

    def __init__(self, extra: Optional[Dict[str, str]] = None) -> None:
        """Initializes an empty configuration container with optional fallback
        variables."""
        self.values: Dict[str, str] = {}
        self.extra = extra or {}

    def load(self, path: str) -> "Config":
        """Parse a configuration file line-by-line, handling escaped multiline
        quotes, default definitions, and standard NAME=value assignments."""
        if not os.path.isfile(path):
            return self

        with open(path, "rb") as binary:
            data = binary.read()
        encoding = "utf-16" if data[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig"
        raw_lines = data.decode(encoding, "replace").splitlines()

        index = 0
        while index < len(raw_lines):
            number = index + 1
            line = raw_lines[index].strip()
            index += 1
            while (line.count('"') - line.count('\\"')) % 2 and index < len(raw_lines):
                line += "\n" + raw_lines[index]
                index += 1
            if not line or line.startswith("#"):
                continue

            match = _DEFAULT.fullmatch(line)
            if match:
                if not self.lookup(match.group(1)):
                    self.values[match.group(1)] = self.expand(match.group(2))
                continue

            match = _ASSIGN.fullmatch(line)
            if match:
                self.values[match.group(1)] = self.parse_value(match.group(2))
                continue
            err(f"{path}:{number}: ignored, only NAME=value lines are read: {line.splitlines()[0]}")
        return self

    def lookup(self, name: str) -> str:
        """Finds a variable name by checking parsed configuration values,
        explicit fallback extras, and the host environment variables."""
        if name in self.values:
            return self.values[name]
        return self.extra.get(name) or os.environ.get(name, "")

    def expand(self, text: str) -> str:
        """Expands env style variables (e.g., ${NAME} or $NAME) and handles
        standard shell fallback values (${NAME:-default})."""
        return _VARIABLE.sub(
            lambda m: self.lookup(m.group(1) or m.group(3)) or (m.group(2) or ""), text)

    def parse_value(self, text: str) -> str:
        """Parses shell style string formatting rules, keeping literal single
        quotes, expanding double quotes, and resolving unquoted spands."""
        parts = []
        index = 0
        while index < len(text):
            char = text[index]
            if char == "'":
                end = text.find("'", index + 1)
                end = len(text) if end < 0 else end
                parts.append(text[index + 1:end])
                index = end + 1
            elif char == '"':
                end = index + 1
                while end < len(text) and text[end] != '"':
                    end += 2 if text[end] == "\\" else 1
                parts.append(self.expand(text[index + 1:end].replace('\\"', '"')))
                index = end + 1
            elif char.isspace():
                break
            else:
                end = index
                while end < len(text) and text[end] not in "'\" \t":
                    end += 1
                parts.append(self.expand(text[index:end]))
                index = end
        return "".join(parts)

    def is_set(self, name: str) -> bool:
        """Checks if a variable name has been set in the parsed file values or
        in the active system environment."""
        return name in self.values or name in os.environ

    def get(self, name: str, default: str = "") -> str:
        """Gets a configuration or environment value by `name`, falling back to
        the provided `default` if empty or unset."""
        value = self.values[name] if name in self.values else os.environ.get(name, "")
        return value or default


def load_conf(root: str, relative: str) -> Config:
    """Creates a `Config` class instance bounded to a repository root path and
    loads its settings from a normalized forward-slash relative target file."""
    return Config({"PK_REPO_ROOT": root}).load(os.path.join(root, *relative.split("/")))
