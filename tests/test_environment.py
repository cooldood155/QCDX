"""The machine a project's pk runs on (the kit's common.py, problems.crashed
and the launchers): encodings, homes, git's hooks, odd folders, old Pythons."""

import json
import os
import shutil
import signal
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from conftest import ROOT, requires_cmake

sys.path.insert(0, str(ROOT / "cmake" / "projectkit" / "scripts"))

from pklib import common, names, problems  # noqa: E402

posix = pytest.mark.skipif(os.name == "nt", reason="POSIX only")


@pytest.fixture
def project(pk, tmp_path):
    assert pk("new", "rocket", "--vcs=none", "--deps=none", "--tree=minimal")[0] == 0
    return tmp_path / "rocket"


# What pk runs speaks English (its readers know GCC's own words) and is not tied to a hook's repository
def test_child_env(monkeypatch):
    monkeypatch.setenv("GIT_DIR", "/elsewhere/.git")
    monkeypatch.setenv("GIT_AUTHOR_NAME", "Zoe")
    monkeypatch.setenv("LANGUAGE", "de")
    env = common.child_env()
    assert "GIT_DIR" not in env and env["GIT_AUTHOR_NAME"] == "Zoe" and env["LANGUAGE"] == "en"
    assert os.environ["LANGUAGE"] == "de"  # your own program still gets yours


# Ctrl+Break is a Ctrl+C: pk waits for the tool it runs, here one that takes its time, and ends with 130
@pytest.mark.skipif(os.name != "nt", reason="a key of Windows")
def test_ctrl_break(tmp_path):
    tool = ("import signal, time; signal.signal(signal.SIGBREAK, signal.SIG_IGN); print(6 * 7, flush=True); "
            "time.sleep(2); open('done', 'w').close()")
    code = ("import sys\nsys.path.insert(0, sys.argv[1])\nfrom pklib import common, steps\n"
            "run = lambda argv, root: steps.Runner(root, True, False).run(argv, 'a step', 'a tool', 'step').status\n"
            "sys.exit(common.entry(run, [sys.executable, '-c', sys.argv[2]], '.'))\n")
    process = subprocess.Popen([sys.executable, "-c", code, str(ROOT / "cmake" / "projectkit" / "scripts"), tool],
                               cwd=str(tmp_path), stdout=subprocess.PIPE,
                               creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)
    while process.stdout.readline().strip() != b"42":
        assert process.poll() is None
    try:
        process.send_signal(signal.CTRL_BREAK_EVENT)
    except OSError:
        process.kill()
        pytest.skip("no console to press it in")
    process.communicate(timeout=30)
    assert process.returncode == 130 and (tmp_path / "done").exists()


# MinGW's ld reads a path in the locale's encoding, and Windows gives it one in its code page
def test_child_env_on_windows(monkeypatch):
    monkeypatch.setattr(common.os, "name", "nt")
    monkeypatch.setattr(common, "spare_home", lambda: "")
    monkeypatch.setenv("LC_ALL", "de_DE.UTF-8")
    env = common.child_env()
    assert "LC_ALL" not in env and (env["LANG"], env["LC_CTYPE"]) == ("de_DE.UTF-8", "C")
    assert os.environ["LC_ALL"] == "de_DE.UTF-8"


# A home that can't be written: the tools get a spare one, with your git identity
@posix
def test_spare_home(monkeypatch, tmp_path):
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path))
    monkeypatch.setattr(common, "_spare_home", "")
    home = tmp_path / "home"
    home.mkdir()
    (home / ".gitconfig").write_text("[user]\n\tname = Zoe\n")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("GIT_CONFIG_GLOBAL", raising=False)
    assert common.spare_home() == "" and common.child_env()["HOME"] == str(home)
    monkeypatch.setattr(common.os, "access", lambda path, mode: False)
    env = common.child_env()
    assert env["HOME"] == str(tmp_path / f"pk-home-{os.getuid()}") and os.path.isdir(env["HOME"])
    assert env["GIT_CONFIG_GLOBAL"] == str(home / ".gitconfig") and os.environ["HOME"] == str(home)


# Settings saved by PowerShell or Notepad are saved again as UTF-8; anything else stays as it is
def test_mend_encoding(tmp_path, capsys):
    text = '{\r\n  "schema": 1\r\n}\r\n'
    (tmp_path / "deps.json").write_bytes(b"\xff\xfe" + text.encode("utf-16-le"))
    (tmp_path / "CMakePresets.json").write_bytes(b"\xef\xbb\xbf" + text.encode("utf-8"))
    (tmp_path / "conan.lock").write_bytes(b"\xff\xfe\x00")
    common.mend_encoding(str(tmp_path), "deps.json", "CMakePresets.json", "conan.lock", "missing.json")
    assert (tmp_path / "deps.json").read_bytes() == (tmp_path / "CMakePresets.json").read_bytes() == text.encode()
    assert (tmp_path / "conan.lock").read_bytes() == b"\xff\xfe\x00"
    said = capsys.readouterr().err
    assert "deps.json was saved as UTF-16" in said and "conan.lock" not in said


# Conan's names for the CPUs, whatever the system calls them
def test_host_arch(monkeypatch):
    for machine, arch in (("AMD64", "x86_64"), ("arm64", "armv8"), ("aarch64", "armv8"), ("i686", "x86"),
                          ("armv7l", "armv7"), ("riscv64", "riscv64"), ("ppc64le", "ppc64le"), ("", "unknown")):
        monkeypatch.setattr(common.platform, "machine", lambda machine=machine: machine)
        assert common.host_arch() == arch, machine


# A bug in pk is an error like every other one, with the traceback in a log
def test_a_crash(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("PK_DEBUG", raising=False)
    monkeypatch.setenv("PK_REPO_ROOT", str(tmp_path))

    def bug(_argv, _root):
        raise KeyError("oops")

    assert common.entry(bug, ["build"], str(tmp_path)) == 1
    said = capsys.readouterr().err
    assert "error[PK999]" in said and "KeyError" in said and "Traceback" not in said
    log = (tmp_path / "build" / "pk-logs" / "pk-crash.log").read_text(encoding="utf-8")
    assert "Traceback" in log and "KeyError: 'oops'" in log
    monkeypatch.setenv("PK_DEBUG", "1")
    common.entry(bug, ["build"], str(tmp_path))
    assert "Traceback" in capsys.readouterr().err


# A file the system refuses is not a bug: what it was and why
def test_a_refused_file(tmp_path, capsys):
    def no_space(_argv, _root):
        raise OSError(28, "No space left on device", str(tmp_path / "x"))

    assert common.entry(no_space, ["build"], str(tmp_path)) == 1
    said = capsys.readouterr().err
    assert "error[PK215]" in said and "the disk is full" in said and str(tmp_path / "x") in said


# deps.json that can't be read stops the commands that need it, where the message says
def test_broken_deps_json(pk, project):
    (project / "deps.json").write_text('{ "schema": 1,\n  "packages": {,} }\n')
    code, out = pk("build", cwd=project)
    assert code == 1 and "error[PK414]: deps.json is not valid JSON" in out and "line 2" in out, out
    code, out = pk("doctor", cwd=project)
    assert code == 1 and "deps.json is not valid JSON" in out
    assert "Traceback" not in pk("dep", "ls", cwd=project)[1]


# Settings files of another editor
@pytest.mark.parametrize("encoding", ["utf-16", "utf-8-sig"])
def test_a_project_saved_by_another_editor(pk, project, encoding):
    for name in ("deps.json", ".pk/tree.conf"):
        path = project / name
        path.write_bytes(path.read_text(encoding="utf-8").replace("\n", "\r\n").encode(encoding))
    code, out = pk("status", cwd=project)
    assert code == 0 and "note: deps.json was saved as" in out, out
    json.loads((project / "deps.json").read_text(encoding="utf-8"))
    assert "note:" not in pk("status", cwd=project)[1]


# Folders CMake can't build in are named before anything is made
def test_path_problem(pk, tmp_path):
    assert names.path_problem("/home/zoe/my projects/r\u00f6cket [2] & co") == ""
    assert "';'" in names.path_problem("/home/a;b/rocket")
    folder = tmp_path / "a;b"
    folder.mkdir()
    code, out = pk("new", "rocket", "--vcs=none", cwd=folder)
    assert code == 1 and "';'" in out and not (folder / "rocket").exists(), out


# Names C++, CMake, git or windows.h have a use for already
def test_names_with_another_meaning():
    for name, why in (("time", "C library"), ("sinf", "C library"), ("main", "keyword"), ("off", "false in CMake"),
                      ("debug", "target_link_libraries"), ("build", "git ignores"), ("small", "windows.h"),
                      ("options", "a target the kit makes")):
        assert why in names.problem(name), name
    for name in ("timer", "logger", "window", "string", "vector", "math", "engine"):
        assert names.problem(name) == "", name


# 'pk rename' away from a name is refused where the project's files use the word themselves
def test_words_of_the_template():
    kit, template = str(ROOT / "cmake" / "projectkit"), names.template_folder(str(ROOT))
    assert template == str(ROOT / "template") and names.template_folder("") == ""
    for name in ("version", "client", "author", "tests"):
        assert names.kit_uses(name, kit, template), name
    for name in ("server", "engine", "window", "rocket"):
        assert not names.kit_uses(name, kit, template), name


# An older Python than pk needs says so, in words that Python can read
@posix
def test_an_old_python(project, tmp_path):
    script = project / ".pk" / "scripts" / "pk.py"
    if not script.is_file():
        script = next(path for path in project.rglob("pk.py") if "pklib" not in str(path))
    code = ("import sys; sys.version_info = (3, 6, 8); sys.argv = ['pk.py', 'build']; "
            f"exec(open({str(script)!r}).read())")
    told = subprocess.run([sys.executable, "-c", code], cwd=project, env={"PATH": str(tmp_path)}, capture_output=True,
                          text=True)
    assert told.returncode == 2 and "error[PK300]: pk needs Python 3.9 or newer, and this is 3.6" in told.stderr
    newer, shim = tmp_path / "bin" / "python3.12", tmp_path / "bin" / "python3.13"
    newer.parent.mkdir()
    newer.write_text('#!/bin/sh\n[ "$1" = -c ] || echo "newer: $*"\n')
    shim.write_text('#!/bin/sh\necho "pyenv: python3.13: command not found" >&2\nexit 127\n')
    for program in (newer, shim):
        program.chmod(0o755)
    told = subprocess.run([sys.executable, "-c", code], cwd=project, env={"PATH": str(newer.parent)},
                          capture_output=True, text=True)
    assert told.stdout.strip() == "newer: pk.py build" and "pyenv" not in told.stderr


# A CMake too old for the project is named before anything runs, and pk fix can install a newer one
@posix
@requires_cmake
def test_an_old_cmake(pk, project, tmp_path, monkeypatch):
    old = tmp_path / "old" / "cmake"
    old.parent.mkdir()
    old.write_text("#!/bin/sh\necho 'cmake version 3.22.1'\n")
    old.chmod(0o755)
    monkeypatch.setenv("PK_CMAKE", str(old))
    code, out = pk("build", cwd=project)
    assert code == 1 and "error[PK502]: the project needs CMake 3.25 or newer, and this one is 3.22.1" in out, out
    assert "cmake" in next(line for line in out.splitlines() if line.strip().startswith("fix"))
    monkeypatch.delenv("PK_CMAKE")
    monkeypatch.setenv("PATH", os.pathsep.join([str(old.parent), os.environ["PATH"]]))
    assert pk("status", cwd=project)[0] == 0


# Every error names a fix, also those that come from the system
def test_every_code_is_documented():
    for code in ("PK213", "PK214", "PK215", "PK414", "PK702", "PK999"):
        assert problems.CATALOG[code].explain and problems.DEFAULT_FIX[code]


# One pk at a time in a build tree: the second one says it waits, then goes on
def test_lock(tmp_path):
    path = str(tmp_path / "locks" / "tree.lock")
    first, second = common.Lock(path), common.Lock(path)
    said = []
    assert first.take(lambda: said.append("first")) is False
    assert first.take(lambda: said.append("again")) is False  # its own lock is no obstacle
    waited = []
    thread = threading.Thread(target=lambda: waited.append(second.take(lambda: (said.append("second"), first.free()))))
    thread.start()
    thread.join(30)
    assert waited == [True] and said == ["second"]
    second.free()
    assert common.Lock(path).take(lambda: said.append("third")) is False


# A folder nothing can be written in needs no lock either
def test_lock_that_cannot_be(tmp_path):
    (tmp_path / "file").write_text("")
    assert common.Lock(str(tmp_path / "file" / "tree.lock")).take(lambda: pytest.fail("waited")) is False


# conan.lock that can't be read is named, with what to do, by every pk dep command that needs it
@pytest.mark.parametrize("content", ["", "{ not json", "[1, 2]"])
def test_broken_conan_lock(pk, project, content):
    (project / "conan.lock").write_text(content)
    code, out = pk("dep", "ls", cwd=project)
    assert "Traceback" not in out and (code == 0 or "error[PK404]: conan.lock" in out and "pk dep lock" in out), out


# What pk dep's own argument parser refuses has pk's shape too
def test_dep_usage_errors(pk, project):
    code, out = pk("dep", "add", cwd=project)
    assert code == 2 and "error[PK106]: pk dep add: the following arguments are required: ref" in out, out
    code, out = pk("dep", "ls", "--nope", cwd=project)
    assert code == 2 and "error[PK102]" in out and "pk dep help" in out, out


# 'pk tree minimal' draws that tree inside a project as well, and a typo is one
def test_tree_by_name_in_a_project(pk, project):
    code, out = pk("tree", "classic", cwd=project)
    assert code == 0 and "rocket/" in out and "scripts/" in out, out
    code, out = pk("tree", "clasic", cwd=project)
    assert code == 2 and "error[PK105]" in out and "tree classic" in out, out
    (project / ".pk" / "tree.conf").write_text("{ not a tree")
    code, out = pk("tree", "check", cwd=project)
    assert code == 1 and "error[PK201]" in out and "reset" in out, out
    assert "error[PK201]" in pk("build", cwd=project)[1]  # and not that there is no project
    assert pk("tree", "reset", cwd=project)[0] == 0
    assert pk("tree", "check", cwd=project)[0] == 0 and (project / ".pk" / "scripts" / "pk.py").is_file()


# The kit deleted by accident: where it was, and how to put it back
def test_the_kit_is_gone(pk, project):
    shutil.rmtree(project / ".pk" / "projectkit")
    code, out = pk("build", cwd=project)
    assert code == 2 and "error[PK201]: the kit is gone" in out and "git restore .pk/projectkit" in out, out
    shutil.copytree(Path(pk("cmake-dir")[1].strip()) / "projectkit", project / ".pk" / "projectkit")
    assert pk("status", cwd=project)[0] == 0
