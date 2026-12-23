"""The machine the global pk runs on (qcdx/system.py): files of other
programs, no home, a deleted folder, git's hook variables, other pk's."""

import os
import subprocess
import sys
import threading

import pytest

from conftest import ROOT, requires_git
from qcdx import registry, system

posix = pytest.mark.skipif(os.name == "nt", reason="POSIX only")


# UTF-8 with and without a mark, PowerShell 5.1's UTF-16 and an old Notepad's ANSI
def test_decode():
    text = "new.author=Zo\u00eb\r\n"
    for data in (text.encode("utf-8"), b"\xef\xbb\xbf" + text.encode("utf-8"), b"\xff\xfe" + text.encode("utf-16-le"),
                 b"\xfe\xff" + text.encode("utf-16-be"), text.encode("cp1252")):
        assert system.decode(data) == text, data
    assert "\ufffd" in system.decode(b"\x81\xff\x9d") or system.decode(b"\x81\xff\x9d")  # never an exception


# The config is read whichever editor saved it, and written as UTF-8
@pytest.mark.parametrize("encoding", ["utf-16", "utf-8-sig", "cp1252"])
def test_config_of_another_editor(pk, tmp_path, encoding):
    home = tmp_path / "pk-home"
    home.mkdir()
    (home / "config").write_bytes("# r\u00e9glages\r\nnew.license=MIT\r\n".encode(encoding))
    assert pk("config", "get", "new.license")[1].strip() == "MIT"
    assert pk("config", "set", "new.cxx-std", "20")[0] == 0
    text = (home / "config").read_text(encoding="utf-8")
    assert "new.license=MIT" in text and "new.cxx-std=20" in text and "r\u00e9glages" in text


# A user id with no passwd entry and no HOME: a folder of its own, not someone else's
@posix
def test_ensure_home(monkeypatch, tmp_path):
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path))
    monkeypatch.setattr(system.os.path, "expanduser", lambda path: path.replace("~", os.environ.get("HOME", "~")))
    monkeypatch.setenv("HOME", str(tmp_path))
    system.ensure_home()
    assert os.environ["HOME"] == str(tmp_path)
    monkeypatch.delenv("HOME")
    system.ensure_home()
    home = os.environ["HOME"]
    assert home == str(tmp_path / f"pk-home-{os.getuid()}") and os.stat(home).st_mode & 0o777 == 0o700
    monkeypatch.delenv("HOME")
    os.chmod(home, 0o777)
    system.ensure_home()
    assert os.environ["HOME"] != home and os.path.isdir(os.environ["HOME"])


# Every command says that the folder is gone, or works without one
@posix
def test_a_deleted_folder(tmp_path):
    env = dict(os.environ, PYTHONPATH=str(ROOT / "src"), PK_HOME=str(tmp_path / "pk-home"))

    def from_a_deleted_folder(*args):
        gone = tmp_path / "gone"
        gone.mkdir()
        return subprocess.run(["sh", "-c", 'cd "$1" && rmdir "$1" && shift && exec "$@"', "sh", str(gone),
                               sys.executable, "-m", "qcdx", *args], cwd=tmp_path, env=env, capture_output=True,
                              text=True)

    for args in (["build"], ["new", "rocket"], ["tree"]):
        done = from_a_deleted_folder(*args)
        assert done.returncode == 2 and "error[PK213]" in done.stderr, done.stderr
    for args in (["--version"], ["list"], ["help"], ["explain", "PK213"]):
        assert from_a_deleted_folder(*args).returncode == 0, args


# cron, daemons and build systems start pk with streams closed
@posix
@pytest.mark.parametrize("closed", ["<&-", ">&-", "2>&-", "<&- >&- 2>&-"])
def test_closed_streams(tmp_path, closed):
    env = dict(os.environ, PYTHONPATH=str(ROOT / "src"), PK_HOME=str(tmp_path / "pk-home"))
    done = subprocess.run(["sh", "-c", f'exec "$@" {closed}', "sh", sys.executable, "-m", "qcdx", "new", "rocket",
                           "--vcs=none"], cwd=tmp_path, env=env, capture_output=True, text=True)
    assert done.returncode == 0 and "Traceback" not in done.stdout + done.stderr, done.stderr
    assert (tmp_path / "rocket" / "CMakeLists.txt").is_file()
    done = subprocess.run(["sh", "-c", f'exec "$@" {closed}', "sh", sys.executable, "-m", "qcdx", "status"],
                          cwd=tmp_path / "rocket", env=env, capture_output=True, text=True)
    assert done.returncode == 0 and "Traceback" not in done.stdout + done.stderr, done.stderr


# 'y' | pk ... from Windows PowerShell 5.1 with a UTF-8 console: a byte order mark comes first, and Python
# reads it in its own code page
@pytest.mark.parametrize("encoding", ["utf-8", "cp1252", "cp437"])
def test_a_piped_answer(encoding):
    env = dict(os.environ, PYTHONIOENCODING=encoding, PYTHONPATH=os.pathsep.join(
        [str(ROOT / "src"), str(ROOT / "cmake" / "projectkit" / "scripts")]))
    for module in ("qcdx import kit", "pklib import common"):
        code = f"from {module} as module\nprint(module.confirm('sure?'), module.confirm('sure?'))"
        ran = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True,
                             input=b"\xef\xbb\xbfy\r\nno\r\n")
        assert ran.stdout.split()[-2:] == [b"True", b"False"], (module, ran)


# Half a file is never seen: the old one stays when writing fails
def test_write_atomic(tmp_path, monkeypatch):
    path = tmp_path / "folder" / "file"
    system.write_atomic(path, "one\n")
    assert path.read_bytes() == b"one\n"

    def full_disk(*_args):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(system.os, "replace", full_disk)
    with pytest.raises(OSError):
        system.write_atomic(path, "two\n")
    assert path.read_bytes() == b"one\n" and [item.name for item in path.parent.iterdir()] == ["file"]


# Many pk's at once lose no project
def test_registry_with_many_at_once(tmp_path, monkeypatch):
    monkeypatch.setenv("PK_HOME", str(tmp_path / "pk-home"))
    projects = [tmp_path / f"p{number}" for number in range(12)]
    threads = [threading.Thread(target=registry.remember, args=(project,)) for project in projects]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(entry["path"] for entry in registry.load()) == sorted(str(project) for project in projects)


# git's hook variables: pk new in a hook makes a repository of its own
@requires_git
def test_new_in_a_git_hook(pk, tmp_path, monkeypatch):
    assert pk("new", "rocket")[0] == 0
    project = tmp_path / "rocket"

    def head(folder):
        env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
        return subprocess.run(["git", "rev-parse", "HEAD"], cwd=str(folder), env=env, capture_output=True,
                              text=True).stdout

    before = head(project)
    monkeypatch.setenv("GIT_DIR", str(project / ".git"))
    monkeypatch.setenv("GIT_INDEX_FILE", str(project / ".git" / "index"))
    assert pk("new", "satellite")[0] == 0
    assert head(project) == before and (tmp_path / "satellite" / ".git").is_dir()
    assert head(tmp_path / "satellite") not in ("", before)
