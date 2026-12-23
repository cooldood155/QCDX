"""The machine pk runs on, where it can be other than expected: no home folder,
a current folder that was deleted, text files another program wrote, and the
variables git gives its hooks. Every module of the global pk asks here."""

from __future__ import annotations

import contextlib
import errno
import os
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING, Dict, Iterator, List, Optional, Sequence

if TYPE_CHECKING:
    import subprocess

# PowerShell 5.1's '>' and Out-File write UTF-16, Notepad and 'Set-Content
# -Encoding UTF8' start a file with UTF-8's byte order mark.
MARKS = ((b"\xef\xbb\xbf", "utf-8"), (b"\xff\xfe", "utf-16-le"), (b"\xfe\xff", "utf-16-be"))

# What 'git rev-parse --local-env-vars' lists. A hook runs with them set: they
# tie git to the hook's repository, also when it runs in another folder.
GIT_LOCAL = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_PREFIX", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY",
             "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_IMPLICIT_WORK_TREE", "GIT_GRAFT_FILE", "GIT_SHALLOW_FILE",
             "GIT_NO_REPLACE_OBJECTS", "GIT_REPLACE_REF_BASE", "GIT_CONFIG", "GIT_CONFIG_PARAMETERS",
             "GIT_CONFIG_COUNT")


def cwd() -> Optional[Path]:
    """The current folder, or None when it was deleted."""
    try:
        return Path.cwd()
    except OSError:
        return None


def full_path(path: Path) -> Path:
    """The whole path, through every symlink. On Windows only the whole path:
    resolve() names what is behind a network drive (H:) or one of 'subst',
    where cmd can't work or which is too long, the reason to have the drive."""
    return Path(os.path.abspath(path)) if os.name == "nt" else path.resolve()


def open_streams() -> None:
    """A daemon, cron or a build system can start pk with stdin, stdout or
    stderr closed: Python has None for it then, and the next file that is
    opened would take its number."""
    for name, mode in (("stdin", "r"), ("stdout", "w"), ("stderr", "w")):
        if getattr(sys, name) is None:
            setattr(sys, name, open(os.devnull, mode, encoding="utf-8"))


def typed(prompt: str) -> str:
    """input() without the byte order mark: Windows PowerShell 5.1 pipes one
    ahead of the answer ('y' | pk ...) when its console is on UTF-8, and Python
    reads it in its own code page."""
    answer = input(prompt).strip()
    encoding = sys.stdin.encoding or "utf-8"
    data = answer.encode(encoding, "replace")
    return data[3:].decode(encoding, "replace") if data[:3] == MARKS[0][0] else answer


def finish_unread() -> None:
    """For what changes files: 'pk new app | head -1' closes the pipe after a
    line, and half a project helps nobody. What nobody reads is dropped."""
    write = sys.stdout.write

    def careful(text: str) -> int:
        try:
            write(text)
            sys.stdout.flush()
        except OSError as error:
            if error.errno not in (errno.EPIPE, errno.EINVAL):  # EINVAL: a broken pipe on Windows
                raise
            os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return len(text)

    sys.stdout.write = careful  # type: ignore[method-assign]


def ensure_home() -> None:
    """A user id with no passwd entry and no HOME ('docker run --user 1234')
    has no home, and Conan and ccache need one as much as pk does: a folder
    of this user's own in the temporary one."""
    if os.path.isabs(os.path.expanduser("~")):
        return
    import stat
    import tempfile

    user = os.getuid() if hasattr(os, "getuid") else 0
    folder = os.path.join(tempfile.gettempdir(), f"pk-home-{user}")
    try:
        os.mkdir(folder, 0o700)
    except FileExistsError:
        info = os.lstat(folder)
        mine = os.name == "nt" or (info.st_uid == user and not info.st_mode & 0o022)  # %TEMP% is the user's own
        if not stat.S_ISDIR(info.st_mode) or not mine:
            folder = tempfile.mkdtemp(prefix="pk-home-")
    os.environ["USERPROFILE" if os.name == "nt" else "HOME"] = folder


def decode(data: bytes) -> str:
    """A text file's content, whichever program saved it: without a mark it
    is UTF-8, or else Windows' own code page (an old Notepad's 'ANSI')."""
    for mark, encoding in MARKS:
        if data.startswith(mark):
            return data[len(mark):].decode(encoding, "replace")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("mbcs" if os.name == "nt" else "cp1252", "replace")


def read_text(path: Path) -> str:
    return decode(path.read_bytes()).replace("\r\n", "\n").replace("\r", "\n")


def run(argv: Sequence[str], folder: Optional[Path] = None, env: Optional[Dict[str, str]] = None
        ) -> "subprocess.CompletedProcess[str]":
    """Runs a program and captures its output. It is read as UTF-8, which git
    and pk write whatever this system's own encoding is."""
    import subprocess

    return subprocess.run(list(argv), cwd=str(folder) if folder else None, env=env, stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8", errors="replace")


def git_env() -> Dict[str, str]:
    return {key: value for key, value in os.environ.items() if key not in GIT_LOCAL}


def git(args: List[str], folder: Optional[Path] = None) -> "subprocess.CompletedProcess[str]":
    return run(["git", *args], folder, git_env())


def shown(path: Path) -> str:
    """The path as it is typed here: relative when it is below the current
    folder, whole when it isn't (or is on another drive)."""
    here = cwd()
    try:
        return str(path.relative_to(here)) if here and path != here else str(path)
    except ValueError:
        return str(path)


def write_atomic(path: Path, text: str) -> None:
    """Writes all of the file or nothing, also while other pk's write it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{os.getpid()}-{time.monotonic_ns()}")
    try:
        with open(temporary, "x", encoding="utf-8", newline="\n") as file:
            file.write(text)
        for wait in (0.01, 0.05, 0.1, 0.2, 0.4, 0):
            try:
                os.replace(temporary, path)
                break
            except PermissionError:  # Windows, while an antivirus or another pk has it open
                if os.name != "nt" or not wait:
                    raise
                time.sleep(wait)
    except BaseException:
        with contextlib.suppress(OSError):
            os.remove(temporary)
        raise


@contextlib.contextmanager
def locked(path: Path, seconds: float = 5.0) -> Iterator[None]:
    """One pk at a time from reading `path` to writing it. A file system that
    has no locks goes on without one."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        file = open(path.with_name(f".{path.name}.lock"), "a+b")
    except OSError:
        yield
        return
    with file:
        deadline = time.monotonic() + seconds
        held = False
        while not held and time.monotonic() < deadline:
            try:
                _lock(file, True)
                held = True
            except (BlockingIOError, PermissionError):
                time.sleep(0.02)
            except (OSError, ImportError) as error:
                if getattr(error, "errno", None) != 0:  # 0: taken, as Wine says it
                    break
                time.sleep(0.02)
        try:
            yield
        finally:
            if held:
                with contextlib.suppress(OSError):
                    _lock(file, False)


def _lock(file, take: bool) -> None:
    if os.name == "nt":
        import msvcrt

        file.seek(0)
        msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK if take else msvcrt.LK_UNLCK, 1)
    else:
        import fcntl

        fcntl.flock(file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB if take else fcntl.LOCK_UN)
