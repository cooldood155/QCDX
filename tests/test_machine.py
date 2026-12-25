"""A machine that is short of something, or in the way: no memory, a full disk,
a program that still runs, a clock that is behind, files of another user, a
drive nothing runs from (pklib/readers/machine.py, crash.py, common.py)."""

import errno
import os
import re
import sys
import time

import pytest

from conftest import ROOT, requires_cmake

sys.path.insert(0, str(ROOT / "cmake" / "projectkit" / "scripts"))

from pklib import common, crash, names, problems, readers  # noqa: E402
from pklib.pk import Pk  # noqa: E402
from pklib.readers import machine  # noqa: E402

posix = pytest.mark.skipif(os.name == "nt", reason="POSIX only")
NINJA = "[3/9] Building CXX object a.o\nFAILED: [code=1] a.o\n/usr/bin/c++ -c a.cpp\n"


def read(step, text, tool="ninja", **context):
    found, _ = readers.read(step, tool, text, dict(context))
    return found


# What each compiler, linker and build tool says when memory runs out
@pytest.mark.parametrize("said", [
    "c++: fatal error: Killed signal terminated program cc1plus\ncompilation terminated.",
    "g++: internal compiler error: Killed (program cc1plus)",
    "virtual memory exhausted: Cannot allocate memory",
    "cc1plus: out of memory allocating 65536 bytes after a total of 14942208 bytes",
    "collect2: fatal error: ld terminated with signal 9 [Killed]",
    "/usr/bin/ld: final link failed: memory exhausted",
    "clang++: error: unable to execute command: Killed",
    "LLVM ERROR: out of memory",
    "a.cpp(3): fatal error C1060: compiler is out of heap space",
    "LINK : fatal error LNK1102: out of memory",
    "/bin/sh: line 1: 4711 Killed                  /usr/bin/c++ -c a.cpp",
    "ninja: fatal: posix_spawn: Cannot allocate memory",
])
def test_out_of_memory(said):
    found = read("build", NINJA + said + "\n", argv=["build", "-j", "8", "--werror"])
    assert found.code == "PK607", said
    assert found.fixes[0]["run"] == ["pk", "build", "--werror", "-j4"]


# Half the jobs, until one is left; your program's own arguments stay where they are
def test_fewer_jobs():
    def fix(*argv):
        found = machine.fewer_jobs({"step": "build", "argv": list(argv)})
        return found[0]["run"] if found else None

    assert fix("build", "-j4") == ["pk", "build", "-j2"]
    assert fix("run", "app", "--jobs=3", "--", "-j8") == ["pk", "run", "app", "-j1", "--", "-j8"]
    assert fix("build", "-j1") is None
    default = (os.cpu_count() or 1) + 2
    assert fix("test", "release") == ["pk", "test", "release", f"-j{default // 2}"]
    assert machine.fewer_jobs({"step": "configure", "argv": ["build"]}) == []


def test_the_system_stopped_it():
    for status in (-9, 137, 247):
        found = read("build", "[3/9] Building CXX object a.o\n", status=status, argv=["build"])
        assert found.code == "PK607" and "killed ninja" in found.why
    assert read("build", "", status=1, argv=["build"]) is None


# A tool that crashes says nothing itself (250: a signal, through PyPI's cmake)
@posix
def test_a_tool_that_crashed():
    for status in (-6, 250):
        code, why, *_ = problems.diagnose("configure", "cmake", "-- Detecting CXX compiler ABI info\n",
                                          {"status": status})
        assert code == "PK500" and why == "cmake itself crashed: aborted (SIGABRT)"
    assert "crashed" not in problems.diagnose("configure", "cmake", "-- The C compiler\n", {"status": 1})[1]


def test_few_open_files():
    assert "ulimit -n" in str(read("build", "ninja: fatal: pipe: Too many open files").fixes)


def test_no_processes():
    for said in ("ninja: fatal: posix_spawn: Resource temporarily unavailable",
                 "make: fork: Resource temporarily unavailable"):
        assert read("build", said).code == "PK607"


@pytest.mark.parametrize("said", [
    "/tmp/ccGpX1.s: Fatal error: can't write 57 bytes to section .text of a.o: 'No space left on device'",
    "ninja: error: WriteFile(a.rsp): There is not enough space on the disk.",
    "LINK : fatal error LNK1180: insufficient disk space to complete link",
    "cp: error writing 'x': Disk quota exceeded",
])
def test_full_disk(said):
    for step in ("deps", "configure", "build", "install", "test"):
        found = read(step, said, root=str(ROOT))
        assert found.code == "PK215" and "full" in found.why, said


# Windows does not replace a program that runs
@pytest.mark.parametrize("said, name", [
    ("C:/msys64/ucrt64/bin/ld.exe: cannot open output file bin\\rocket.exe: Permission denied", "rocket.exe"),
    ("LINK : fatal error LNK1168: cannot open bin\\rocket.exe for writing", "rocket.exe"),
    ("LINK : fatal error LNK1104: cannot open file 'bin\\rocket.exe'", "rocket.exe"),
    ("ld.lld: error: failed to write output 'bin/rocket.dll': permission denied", "rocket.dll"),
    ("/usr/bin/ld: cannot open output file bin/rocket: Text file busy", "rocket"),
])
def test_still_running(said, name):
    found = read("build", NINJA + said + "\n")
    assert found.code == "PK608" and name in found.why, said


@posix
def test_not_running_but_not_yours():
    assert read("build", "/usr/bin/ld: cannot open output file bin/rocket: Permission denied\n") is None


# Windows' Smart App Control, and Defender
def test_blocked():
    for said in ("CreateProcess failed: An Application Control policy has blocked this file.",
                 "Operation did not complete successfully because the file contains a virus or potentially unwanted "
                 "software."):
        for step in ("configure", "build", "test"):
            assert read(step, said).code == "PK216", said


@pytest.mark.skipif(not hasattr(os, "ST_NOEXEC"), reason="only Linux tells")
def test_noexec(monkeypatch):
    said = "/bin/sh: 1: /media/stick/rocket/build/bin/rocket_codegen: Permission denied\n"
    assert read("build", said) is None

    class Mounted:
        f_flag = os.ST_NOEXEC

    monkeypatch.setattr(os, "statvfs", lambda _path: Mounted)
    found = read("build", said)
    assert found.code == "PK215" and "noexec" in found.why


def test_clock(tmp_path):
    found = read("build", "ninja: error: manifest 'build.ninja' still dirty after 100 tries, perhaps system time is "
                          "not set\n")
    assert found.code == "PK603" and time.strftime("%Y-%m-%d") in found.why


# A zip made in another time zone: the project's files are dated now, its build trees are left alone
def test_files_of_the_future(tmp_path, capsys):
    later = time.time() + 5 * 3600
    for name in ("CMakeLists.txt", "src/a.cpp", "build/x/build.ninja", ".git/index"):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("")
        os.utime(path, (later, later))
    (tmp_path / "old.txt").write_text("")
    os.utime(tmp_path / "old.txt", (1000, 1000))
    common.mend_times(str(tmp_path))
    assert "2 files of the project were dated in the future (by up to 5 hours)" in capsys.readouterr().err
    assert (tmp_path / "src" / "a.cpp").stat().st_mtime <= time.time()
    assert (tmp_path / "build" / "x" / "build.ninja").stat().st_mtime > time.time()
    assert (tmp_path / ".git" / "index").stat().st_mtime > time.time()
    assert (tmp_path / "old.txt").stat().st_mtime == 1000
    common.mend_times(str(tmp_path))
    assert capsys.readouterr().err == ""


# A file server's clock is ahead of this machine's: what was just saved there is not of the future
def test_a_drive_with_a_clock_of_its_own(tmp_path, monkeypatch, capsys):
    assert abs(common.disk_time(str(tmp_path)) - time.time()) < 5 and not os.listdir(tmp_path)
    assert abs(common.disk_time(str(tmp_path / "missing")) - time.time()) < 5
    monkeypatch.setattr(common, "disk_time", lambda folder: time.time() + 30)
    saved = tmp_path / "a.cpp"
    saved.write_text("")
    later = time.time() + 30
    os.utime(saved, (later, later))
    common.mend_times(str(tmp_path))
    assert saved.stat().st_mtime == pytest.approx(later) and capsys.readouterr().err == ""


# Windows without long paths: the system only says that it found nothing
def test_a_path_too_long_for_windows(monkeypatch):
    monkeypatch.setattr(problems.os, "name", "nt")
    error = FileNotFoundError(errno.ENOENT, "No such file or directory", "C:\\" + "a" * 270)
    found = problems.refused(error)
    assert "273 characters" in found.why and "shorter folder" in str(found.fixes)


# Another user's file: whose it is, and how to get it back
@posix
def test_another_users_file(tmp_path, monkeypatch):
    path = tmp_path / "build" / "pk-logs" / "x.log"
    path.parent.mkdir(parents=True)
    path.write_text("")
    error = PermissionError(errno.EACCES, "Permission denied", str(path))
    assert problems.owner_of(str(path)) == ("", "")
    assert "chown" not in str(problems.refused(error, str(tmp_path)).fixes)
    monkeypatch.setattr(os, "getuid", lambda: 54321)
    found = problems.refused(error, str(tmp_path), "could not do it")
    assert found.code == "PK215" and "and you are 54321" in found.why and found.message.startswith("could not do it: ")
    assert re.search(r'sudo chown -R 54321 ".*/a b/build" ', str(found.fixes[0]["say"]))


# What 'pk clean' can't delete is an error, and not "removed"
@posix
def test_clean_that_fails(tmp_path, monkeypatch):
    failed = []
    (tmp_path / "tree").mkdir()

    def refuse(*_args, **_kwargs):
        raise PermissionError(errno.EPERM, "Operation not permitted", str(tmp_path / "tree"))

    monkeypatch.setattr(common.shutil, "rmtree", refuse)
    assert common.remove(str(tmp_path / "tree"), failed) is False
    assert failed[0].errno == errno.EPERM


# The signals and Windows' codes a program ends with when it crashes
def test_crash():
    if os.name == "nt":
        assert crash.explain(0xC0000005)[0] == "access violation (0xC0000005)"
        assert crash.explain(-1073741819)[0] == "access violation (0xC0000005)"
        assert "DLL" in crash.explain(0xC0000135)[0]
        assert crash.explain(1) == crash.explain(0) == ("", "")
        assert crash.exit_status(0xC0000005) == -1073741819
    else:
        assert crash.explain(-11)[0] == "segmentation fault (SIGSEGV)"
        assert crash.explain(-6)[0] == "aborted (SIGABRT)"
        assert crash.explain(-15) == crash.explain(-2) == crash.explain(1) == crash.explain(0) == ("", "")
        assert crash.exit_status(-11) == 139
    assert crash.exit_status(3) == 3


def test_missing_dlls(tmp_path):
    dump = "\tDLL Name: KERNEL32.dll\n\tDLL Name: api-ms-win-crt-heap-l1-1-0.dll\n\tDLL Name: zlib1.dll\n" \
           "\tDLL Name: libstdc++-6.dll\n\tDLL Name: my library.dll\n"
    exe = tmp_path / "bin" / "rocket.exe"
    there = tmp_path / "there"
    there.mkdir()
    exe.parent.mkdir()
    for name in ("KERNEL32.dll", "zlib1.dll"):
        (there / name).write_text("")
    assert crash.missing_dlls(str(exe), dump, [str(there)]) == ["libstdc++-6.dll", "my library.dll"]


# PowerShell cuts '-DSIZE=1.5' at the dot
def test_powershells_dots():
    assert Pk.joined(["build", "-DSIZE=1", ".5", "-j4"]) == ["build", "-DSIZE=1.5", "-j4"]
    assert Pk.joined(["-OA=1", ".2", "-DB=x", ".ico"]) == ["-OA=1.2", "-DB=x.ico"]
    for args in (["-R", ".*core"], ["-DA=1", "./x"], ["-DA=1", "..\\x"], ["--", "-DA=1", ".5"], [".5"]):
        assert Pk.joined(args) == args


# \\server\share has no drive letter, which cmd needs; \\wsl$ is WSL's own disk
def test_network_folders():
    def share(path):
        return names.network_folder(path, windows=True)

    assert share("\\\\server\\share\\rocket") == "\\\\server\\share" and share("//server/share/x") == "//server/share"
    for path in ("C:\\x", "\\\\?\\C:\\x", "\\\\.\\pipe", "/home/x", "Z:/a"):
        assert share(path) == "", path
    assert names.network_folder("//server/share/x", windows=False) == ""
    assert names.path_fixes("\\\\server\\share\\my rocket", windows=True)[0].startswith("net use P: \\\\server\\share ")
    assert "cd P:\\my rocket" in names.path_fixes("\\\\server\\share\\my rocket", windows=True)[0]
    for path in ("\\\\wsl$\\Ubuntu\\home\\me", "\\\\wsl.localhost\\Ubuntu\\home\\me"):
        assert "WSL" in names.path_fixes(path, windows=True)[0]


@pytest.fixture
def project(pk, tmp_path):
    assert pk("new", "rocket", "--vcs=none", "--deps=none", "--tests=none")[0] == 0
    return tmp_path / "rocket"


# A project of tomorrow builds, and so does what changes in a tree that was built tomorrow
@pytest.mark.slow
@requires_cmake
def test_a_build_with_the_wrong_time(pk, project):
    def tomorrow(top):
        for path in top.rglob("*"):
            if path.is_file() and not path.is_symlink():
                os.utime(path, (time.time() + 86400, time.time() + 86400))

    tomorrow(project)
    assert "future" not in pk("build", "-n", cwd=project)[1]
    assert (project / "CMakeLists.txt").stat().st_mtime > time.time()
    code, out = pk("build", "--werror", cwd=project)
    assert code == 0 and "dated in the future (by up to 24 hours)" in out, out
    tomorrow(project / "build")
    main = project / "apps" / "rocket" / "main.cpp"
    main.write_text(main.read_text(encoding="utf-8").replace("rocket ", "satellite "), encoding="utf-8")
    code, out = pk("run", cwd=project)
    assert code == 0 and "is dated in the future" in out and "satellite 0.0.0" in out, out
    cache = (project / "build" / "native-debug" / "CMakeCache.txt").read_text(encoding="utf-8")
    assert "ROCKET_WERROR:BOOL=ON" in cache
    assert "future" not in pk("build", cwd=project)[1]


# A crash is said, as the shell says it, and is the program's own exit code
@pytest.mark.slow
@requires_cmake
def test_run_a_program_that_crashes(pk, project):
    main = project / "apps" / "rocket" / "main.cpp"
    main.write_text("#include <cstdlib>\nint main(int argc, char**) { if (argc > 1) return 7; std::abort(); }\n",
                    encoding="utf-8")
    code, out = pk("run", cwd=project)
    if os.name == "nt":
        assert code not in (0, 7), out  # which code abort() ends with depends on the C library
    else:
        assert code == 134 and "error[PK703]: rocket crashed: aborted (SIGABRT)" in out, out
        assert "pk run --variant=asan --sanitize=address,undefined" in out, out
    code, out = pk("run", "--", "x", cwd=project)
    assert code == 7 and "PK703" not in out, out
