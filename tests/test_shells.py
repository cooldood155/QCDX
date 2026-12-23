"""pk shell-init (pklib/shells.py): the 'pk' function and completion of every
shell, and --install, which has the shell's own file load them. dev/stress.py
runs them in every shell of a machine."""

import os
import shutil
import subprocess
import sys

import pytest

from conftest import ROOT, program

sys.path.insert(0, str(ROOT / "cmake" / "projectkit" / "scripts"))

from pklib import shells  # noqa: E402


@pytest.fixture
def home(tmp_path, monkeypatch):
    for name in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(name, str(tmp_path))
    for name in ("XDG_CONFIG_HOME", "ZDOTDIR", "PK_HOME", "MSYSTEM", "NU_VERSION", "SHELL"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("APPDATA", str(tmp_path / "AppData"))
    return tmp_path


# A shell by any of its names, or by the path of its program
def test_resolve():
    for name, shell in (("bash", "bash"), ("/usr/bin/zsh", "zsh"), ("-zsh", "zsh"), ("pwsh.exe", "powershell"),
                        ("nushell", "nu"), ("C:\\Program Files\\Git\\bin\\bash.exe", "bash"), ("dash", "sh"),
                        ("mksh", "sh"), ("tcsh", ""), ("cmd", "")):
        assert shells.resolve(name) == shell, name


# Windows' Python can't open MSYS' own paths, and MSYS leaves one with a ' in it as it is
@pytest.mark.skipif(os.name == "nt", reason="with a stand-in cygpath")
@pytest.mark.parametrize("name", ["sh", "bash", "zsh", "fish"])
def test_the_path_of_the_script(home, name):
    shell = shutil.which(name)
    if not shell:
        pytest.skip(f"no {name}")
    project = home / "it's here"
    (project / "scripts").mkdir(parents=True)
    (project / "scripts" / "pk.py").touch()
    program(home / "bin", "cygpath", "import sys\nprint('C:' + sys.argv[-1])\n")
    python = program(home / "bin", "show", "import sys\nprint(sys.argv[1:])\n")
    (home / "pk.script").write_text(shells.script(name), encoding="utf-8")
    env = dict(os.environ, PATH=f"{home / 'bin'}{os.pathsep}/usr/bin{os.pathsep}/bin", PK_PYTHON=str(python))
    result = subprocess.run([shell, "-c", f". '{home / 'pk.script'}'; pk build"], cwd=project, env=env,
                            capture_output=True, text=True)
    assert result.stdout.strip() == str([f"C:{project}/scripts/pk.py", "build"]), result.stdout + result.stderr


# Without a name it is the shell pk was started from
def test_current_shell(home, monkeypatch):
    monkeypatch.setattr(shells, "_parent", lambda: "python3")
    for name in ("SHELL", "MSYSTEM", "NU_VERSION"):  # the tests run in a shell too
        monkeypatch.delenv(name, raising=False)
    assert shells.current() == ("powershell" if os.name == "nt" else "bash")
    monkeypatch.setenv("SHELL", "/usr/bin/fish")
    assert shells.current() == "fish"
    if os.name == "nt":
        monkeypatch.delenv("SHELL")
        monkeypatch.setenv("MSYSTEM", "UCRT64")
        assert shells.current() == "bash"
    else:
        monkeypatch.setattr(shells, "_parent", lambda: "-zsh")
        assert shells.current() == "zsh"
        monkeypatch.setenv("NU_VERSION", "0.100.0")  # a zsh that nu started has it too
        assert shells.current() == "zsh"
        monkeypatch.setattr(shells, "_parent", lambda: "/bin/tcsh")
        assert shells.current() == "tcsh" and shells.main([]) == 2
        monkeypatch.setattr(shells, "_parent", lambda: "python3")
    monkeypatch.setenv("NU_VERSION", "0.100.0")
    assert shells.current() == "nu"


# Every script calls this Python, asks pk for the words, and runs a pk on PATH first
@pytest.mark.parametrize("name", shells.NAMES)
def test_scripts(name, monkeypatch):
    monkeypatch.setattr(sys, "executable", "/opt/it's/python3")
    script = shells.script(name)
    assert "@PYTHON@" not in script and "pk.py" in script and "PK_PYTHON" in script
    assert {"fish": "/opt/it\\'s/python3", "powershell": "/opt/it''s/python3",
            "nu": "/opt/it's/python3"}.get(name, "/opt/it's/python3") in script
    assert ("__words" in script) == (name != "sh")


# --install saves the script and adds one line to the shell's file, once
@pytest.mark.parametrize("name, rc", [("bash", ".bash_profile" if sys.platform == "darwin" else ".bashrc"),
                                      ("zsh", ".zshrc"), ("fish", ".config/fish/config.fish"), ("sh", ".profile")])
def test_install(home, capsys, name, rc):
    path = home / rc
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"# mine, saved as latin-1: \xe9\nalias ll='ls -l'")
    assert shells.main([name, "--install"]) == 0
    saved = home / ".pk" / "shell" / shells.SHELLS[name].file
    assert "pk.py" in saved.read_text(encoding="utf-8")
    lines = path.read_bytes().splitlines()
    assert lines[:2] == [b"# mine, saved as latin-1: \xe9", b"alias ll='ls -l'"] and len(lines) == 3
    assert saved.name.encode() in lines[2] and b"# pk shell-init" in lines[2]
    assert shells.main([name, "--install"]) == 0
    assert path.read_bytes().splitlines() == lines and "already" in capsys.readouterr().out


# PowerShell's profile can be UTF-16 (5.1's own Out-File), and stays so
def test_install_in_a_utf16_profile(home, monkeypatch):
    profile = home / "Documents" / "profile.ps1"
    profile.parent.mkdir()
    profile.write_bytes("Set-Alias g git\r\n".encode("utf-16"))
    monkeypatch.setattr(shells, "_powershells", lambda: [("powershell", str(profile), "RemoteSigned")])
    assert shells.main(["pwsh", "--install"]) == 0
    text = profile.read_bytes().decode("utf-16")
    assert text.startswith("Set-Alias g git") and "pk.ps1" in text


# With no profile to be found the line is printed instead
def test_install_without_a_profile(home, monkeypatch, capsys):
    monkeypatch.setattr(shells, "_powershells", lambda: [])
    assert shells.main(["powershell", "--install"]) == 0
    assert "add this line to your powershell profile" in capsys.readouterr().out


# PowerShell 7 and Windows' own 5.1 have a profile each, and a policy that may load neither
def test_install_in_both_powershells(home, monkeypatch, capsys):
    profiles = [home / "PowerShell" / "profile.ps1", home / "WindowsPowerShell" / "profile.ps1"]
    monkeypatch.setattr(shells, "_powershells", lambda: [("pwsh", str(profiles[0]), "RemoteSigned"),
                                                         ("powershell", str(profiles[1]), "Restricted")])
    assert shells.main(["powershell", "--install"]) == 0
    assert all("pk.ps1" in profile.read_text(encoding="utf-8") for profile in profiles)
    assert "Set-ExecutionPolicy -Scope CurrentUser RemoteSigned" in capsys.readouterr().out


# 5.1 reads the profile in the system's code page: a user name with an accent isn't written into it
def test_profile_line_on_windows(home, monkeypatch):
    profile = home / "profile.ps1"
    monkeypatch.setattr(shells, "_powershells", lambda: [("powershell", str(profile), "RemoteSigned")])
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setattr(shells.os, "name", "nt")
    assert shells.main(["powershell", "--install"]) == 0
    line = profile.read_text(encoding="utf-8")
    assert line.startswith('. "$env:USERPROFILE' + os.sep) and str(home) not in line


# 7 gives its module folders to the 5.1 it starts, where they break Get-ExecutionPolicy
@pytest.mark.skipif(os.name == "nt", reason="a shell script for a powershell")
def test_each_powershell_has_its_own_modules(home, monkeypatch):
    stub = home / "powershell"
    stub.write_text('#!/bin/sh\n[ -z "$PSModulePath" ] || exit 1\necho /p/profile.ps1\necho RemoteSigned\n')
    stub.chmod(0o755)
    monkeypatch.setenv("PATH", f"{home}{os.pathsep}/usr/bin{os.pathsep}/bin")
    monkeypatch.setenv("PSModulePath", "/opt/powershell/7/Modules")
    assert ("powershell", "/p/profile.ps1", "RemoteSigned") in shells._powershells()


# MSYS2's shells have a home of their own, which HOME names and Windows doesn't know
def test_msys2_home(home, monkeypatch):
    monkeypatch.setattr(shells.os, "name", "nt")
    monkeypatch.setattr(shells.os.path, "expanduser", lambda path: path.replace("~", "C:/Users/me"))
    monkeypatch.setenv("HOME", "C:/msys64/home/me")
    assert shells.rc_file("bash").replace("\\", "/") == "C:/msys64/home/me/.bashrc"
    assert shells.rc_file("zsh").replace("\\", "/") == "C:/msys64/home/me/.zshrc"
    monkeypatch.delenv("HOME")
    assert shells.rc_file("bash").replace("\\", "/") == "C:/Users/me/.bashrc"


# macOS' Terminal starts login shells: the line goes where they look, and what was read before still is
def test_bash_on_macos(home, monkeypatch):
    monkeypatch.setattr(shells.sys, "platform", "darwin")
    monkeypatch.setattr(shells.os, "name", "posix")
    (home / ".profile").write_text("export MINE=1\n")
    assert shells.main(["bash", "--install"]) == 0
    lines = (home / ".bash_profile").read_text().splitlines()
    assert ".profile" in lines[0] and "pk.bash" in lines[1] and len(lines) == 2
    assert shells.main(["bash", "--install"]) == 0
    assert (home / ".bash_profile").read_text().splitlines() == lines

    (home / ".bashrc").write_text("alias ll='ls -l'\n")
    assert shells.rc_file("bash").endswith(".bash_profile")  # nothing loads that .bashrc
    (home / ".bash_profile").write_text("source ~/.bashrc\n")
    assert shells.rc_file("bash").endswith(".bashrc")
    os.remove(home / ".bash_profile")
    os.remove(home / ".bashrc")
    (home / ".bash_login").write_text("export MINE=2\n")
    assert shells.rc_file("bash").endswith(".bash_login")


# Git Bash starts login shells: conda's .bash_profile there doesn't load .bashrc, the usual one does
def test_bash_on_windows(home, monkeypatch):
    monkeypatch.setattr(shells.os, "name", "nt")
    monkeypatch.setenv("HOME", str(home))
    assert shells.rc_file("bash").endswith(".bashrc")
    (home / ".bash_profile").write_text("# conda initialize\n")
    assert shells.rc_file("bash").endswith(".bash_profile")
    (home / ".bash_profile").write_text("test -f ~/.bashrc && . ~/.bashrc\n")
    assert shells.rc_file("bash").endswith(".bashrc")


# macOS' own ksh: 'unset -f' does nothing in $(...), so 'command -v pk' finds the function itself
@pytest.mark.skipif(os.name == "nt", reason="a POSIX shell with a PATH of its own")
@pytest.mark.parametrize("installed", [True, False])
def test_a_shell_that_unsets_nothing(home, tmp_path, installed):
    script = shells.script("sh").replace("unset -f pk; command -v pk", "echo pk")
    (tmp_path / "pk.sh").write_text(script)
    programs = tmp_path / "programs"
    programs.mkdir()
    if installed:
        (programs / "pk").write_text("#!/bin/sh\necho installed\n")
        (programs / "pk").chmod(0o755)
    whence = 'whence() { [ -x "$PROGRAMS/pk" ] && echo "$PROGRAMS/pk"; }'
    env = dict(os.environ, PROGRAMS=str(programs), PATH=f"{programs}{os.pathsep}/usr/bin{os.pathsep}/bin")
    result = subprocess.run(["sh", "-c", f"{whence}; . ./pk.sh; pk list"], cwd=str(tmp_path), env=env,
                            capture_output=True, text=True)
    assert ("installed" in result.stdout) if installed else ("no project" in result.stderr), result


# An unknown shell, a second one or a flag it doesn't take
def test_refusals(capsys):
    assert shells.main(["tcsh"]) == 2
    assert "error[PK105]" in capsys.readouterr().err
    assert shells.main(["bash", "zsh"]) == 2 and shells.main(["bash", "--nope"]) == 2


# It works without a project too, printed for the shell that is named
def test_outside_a_project(pk):
    code, out = pk("shell-init", "fish")
    assert code == 0 and "function pk" in out
    assert pk("shell-init", "tcsh")[0] == 2


# In a real bash: the project's pk.py from a folder below it, 'no project' above it
@pytest.mark.skipif(os.name == "nt" or not shutil.which("bash"), reason="needs a POSIX system with bash")
def test_bash_runs_it(pk, tmp_path):
    assert pk("new", "rocket", "--vcs=none")[0] == 0
    project = tmp_path / "rocket"
    script = tmp_path / "pk.bash"
    script.write_text(pk("shell-init", "bash", cwd=project)[1], encoding="utf-8")
    env = dict(os.environ, PATH="/usr/bin:/bin", PK_HOME=str(tmp_path / "pk-home"))
    if shutil.which("pk", path=env["PATH"]):
        pytest.skip("a pk is installed for the whole system")

    def bash(line, cwd):
        return subprocess.run(["bash", "--norc", "-c", f". '{script}'; {line}"], cwd=str(cwd), env=env,
                              capture_output=True, text=True)

    assert "rocket" in bash("pk list", project / "src" / "rocket").stdout
    words = bash('COMP_WORDS=(pk bu); COMP_CWORD=1; _pk_complete; echo "${COMPREPLY[@]}"', project).stdout.split()
    assert "build" in words
    outside = bash("pk list", tmp_path)
    assert outside.returncode == 2 and "no project" in outside.stderr


# Prints the words it is given: what a pk on PATH gets from the function
@pytest.fixture
def words(home, monkeypatch):
    folder = home / "bin"
    folder.mkdir()
    show = folder / "show.py"
    # Windows PowerShell 5.1 pipes a byte order mark ahead of the text when its console is on UTF-8
    show.write_text("import sys\nread = lambda: sys.stdin.buffer.read().decode('utf-8-sig').split()\n"
                    "words = sys.argv[1:] + (read() if '-' in sys.argv else [])\n"
                    "print(' '.join(f'<{word}>' for word in words))\n", encoding="utf-8")
    if os.name == "nt":
        (folder / "pk.cmd").write_text(f'@"{sys.executable}" "{show}" %*\n', encoding="utf-8")
    else:
        (folder / "pk").write_text(f'#!/bin/sh\nexec "{sys.executable}" "{show}" "$@"\n', encoding="utf-8")
        (folder / "pk").chmod(0o755)
    monkeypatch.setenv("PATH", f"{folder}{os.pathsep}{os.environ['PATH']}")

    def ask(shell, name, *lines, before=""):
        suffix = "ps1" if name == "powershell" else "sh"
        script, test = home / f"init.{suffix}", home / f"test.{suffix}"
        script.write_text(shells.script(name), encoding="utf-8")
        test.write_text("\n".join([before, f". '{script}'", *lines, ""]), encoding="utf-8")
        ran = subprocess.run([*shell, str(test)], capture_output=True, text=True, cwd=str(home), timeout=120)
        assert ran.stderr.strip() == "", ran.stderr
        return ran.stdout.split("\n")[:-1]
    return ask


# An alias of yours called pk doesn't get in the way of the function, nor do a strict shell's options
@pytest.mark.skipif(os.name == "nt", reason="POSIX shells")
@pytest.mark.parametrize("shell, name, options", [
    (["bash", "--norc"], "bash", "shopt -s expand_aliases; set -eu"),
    (["zsh", "-f"], "zsh", "setopt ksh_arrays; set -eu"), (["dash"], "sh", "set -eu"), (["ksh"], "sh", "set -eu"),
    (["mksh"], "sh", "set -eu")])
def test_aliases_and_options(words, shell, name, options):
    if not shutil.which(shell[0]):
        pytest.skip(f"no {shell[0]}")
    before = f"{options}\nalias pk='echo aliased'"
    assert words(shell, name, 'pk run -- --help "a b"', before=before) == ["<run> <--> <--help> <a b>"]


# With no pk installed and no project above, not even in /, it says so and ends
@pytest.mark.parametrize("program", ["pwsh", "powershell"])
def test_powershell_outside_a_project(home, monkeypatch, program):
    path = shutil.which(program)
    if not path:
        pytest.skip(f"no {program}")
    script = home / "init.ps1"
    script.write_text(shells.script("powershell"), encoding="utf-8")
    monkeypatch.setenv("PATH", os.pathsep.join(folder for folder in os.environ["PATH"].split(os.pathsep)
                                               if not shutil.which("pk", path=folder)))
    top = os.path.splitdrive(str(home))[0] + os.sep
    for folder in (str(home), top):
        ran = subprocess.run([path, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command",
                              f". '{script}'; pk list; 'still here'"], capture_output=True, text=True, cwd=folder,
                             timeout=60)
        assert "no project" in ran.stderr and "still here" in ran.stdout, ran.stdout + ran.stderr


# PowerShell keeps '--' from a function, reads 1.10 as a number and splits a,b: pk gets what was typed,
# from an installed pk (no function then) and from a clone's
@pytest.mark.parametrize("installed", [True, False])
@pytest.mark.parametrize("program", ["pwsh", "powershell"])
def test_powershell_arguments(words, home, monkeypatch, program, installed):
    if not shutil.which(program):
        pytest.skip(f"no {program}")
    shell = [shutil.which(program), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File"]
    if not installed:
        (home / "scripts").mkdir()
        os.replace(home / "bin" / "show.py", home / "scripts" / "pk.py")
        monkeypatch.setenv("PATH", os.pathsep.join(folder for folder in os.environ["PATH"].split(os.pathsep)
                                                   if not shutil.which("pk", path=folder)))
    typed = {
        "pk run -- --help": "<run> <--> <--help>",
        "pk kit install 1.10": "<kit> <install> <1.10>",
        "$x = 1; pk test -R x -- --repeat until-fail:5": "<test> <-R> <x> <--> <--repeat> <until-fail:5>",
        "$list = 'one', 'two'; pk @list -- @list": "<one> <two> <--> <one> <two>",
        "if ($true) { pk run app -- 007 }": "<run> <app> <--> <007>",
        "pk run '--' x -- y": "<run> <--> <x> <--> <y>",
        "pk build": "<build>",
        "'piped', 'in' | pk run -- -": "<run> <--> <-> <piped> <in>",
        "pk new sat --omit=tools,clangd": "<new> <sat> <--omit=tools,clangd>",
        "pk build --sanitize=address,undefined -j 2": "<build> <--sanitize=address,undefined> <-j> <2>",
        "pk build -DNAME:STRING=x -DB=C:\\a\\b.cmake": "<build> <-DNAME:STRING=x> <-DB=C:\\a\\b.cmake>",
        "$n = 'x y'; pk new sat --description=$n --url=\"a b\"": "<new> <sat> <--description=x y> <--url=a b>",
        "function t { pk test @args -- -V }; t -R one": "<test> <-R> <one> <--> <-V>",
        "$words = 'a', 'b'; function u { pk @words -- c }; u": "<a> <b> <--> <c>",
        "pk dep add fmt/11.0@me/one zlib": "<dep> <add> <fmt/11.0@me/one> <zlib>"}
    said = words(shell, "powershell", *typed,
                 before="Set-StrictMode -Version Latest; $ErrorActionPreference = 'Stop'; Set-Alias pk Get-Date")
    assert dict(zip(typed, (line.strip() for line in said))) == typed
