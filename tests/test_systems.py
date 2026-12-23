"""How each system installs a tool (pklib/systems.py), and what pk names as the fix."""

import sys

import pytest

from conftest import ROOT

sys.path.insert(0, str(ROOT / "cmake" / "projectkit" / "scripts"))

from pklib import systems, tools  # noqa: E402


@pytest.fixture
def machine(monkeypatch):
    """A system by its platform, distribution and the programs it has."""
    def set_up(platform, distro="", programs=(), root=False):
        monkeypatch.setattr(systems, "host_platform", lambda: platform)
        monkeypatch.setattr(systems, "linux_distro", lambda: distro)
        monkeypatch.setattr(systems.shutil, "which", lambda name: f"/bin/{name}" if name in programs else None)
        monkeypatch.setattr(systems.os, "geteuid", lambda: 0 if root else 1000, raising=False)
        monkeypatch.delenv("MSYSTEM", raising=False)
        monkeypatch.delenv("PREFIX", raising=False)
    return set_up


# Every distribution's own command and package names
@pytest.mark.parametrize("distro, tool, hint", [
    ("debian", "ninja", "sudo apt install ninja-build"), ("debian", "gcc", "sudo apt install build-essential"),
    ("fedora", "ninja", "sudo dnf install ninja-build"), ("fedora", "g++", "sudo dnf install gcc-c++"),
    ("fedora", "clang-tidy", "sudo dnf install clang-tools-extra"), ("arch", "clang-format", "sudo pacman -S clang"),
    ("alpine", "gcc", "sudo apk add build-base"), ("suse", "clang-tidy", "sudo zypper install clang-tools"),
    ("void", "cmake", "sudo xbps-install -S cmake"), ("gentoo", "ninja", "sudo emerge dev-build/ninja"),
    ("nixos", "clang-tidy", "nix-shell -p clang-tools"), ("solus", "ninja", "sudo eopkg install ninja"),
    ("debian", "ctest", "sudo apt install cmake"), ("nixos", "make", "nix-shell -p gnumake"),
    ("rhel", "cmake", "sudo dnf install cmake"),
    ("rhel", "ninja", "sudo dnf install ninja-build    (after: sudo dnf config-manager --set-enabled crb)"),
    ("rhel", "ccache", "sudo dnf install ccache    (after: sudo dnf install epel-release)"),
])
def test_linux(machine, distro, tool, hint):
    machine("linux", distro)
    assert systems.hint(tool) == hint


# A distribution pk doesn't know is told by the package manager it has
def test_unknown_linux(machine):
    machine("linux", "", ["apk"])
    assert systems.hint("ninja") == "sudo apk add ninja"
    machine("linux")
    assert systems.hint("ninja").startswith("sudo apt install ninja-build    (or your system's")


# root (a container) needs no sudo, and then pk fix may run it
def test_root(machine):
    machine("linux", "alpine", ["apk"], root=True)
    words, _note = systems.install("ninja")
    assert words == ["apk", "add", "ninja"] and systems.can_run(words)
    machine("linux", "alpine", ["apk"])
    assert not systems.can_run(systems.install("ninja")[0])
    machine("linux", "nixos", ["nix-shell"])  # it opens a shell and installs nothing
    assert not systems.can_run(systems.install("ninja")[0])


# Windows: MSYS2's pacman in its shells, else the package manager that is there
def test_windows(machine, monkeypatch):
    machine("windows", programs=["scoop"])
    assert systems.hint("cmake") == "scoop install cmake"
    machine("windows", programs=["winget"])
    assert systems.hint("cmake") == "winget install Kitware.CMake"
    monkeypatch.setenv("MSYSTEM", "CLANG64")
    monkeypatch.setenv("MINGW_PACKAGE_PREFIX", "mingw-w64-clang-x86_64")
    assert systems.hint("cmake") == "pacman -S mingw-w64-clang-x86_64-cmake"
    assert systems.hint("clang-tidy") == "pacman -S mingw-w64-clang-x86_64-clang-tools-extra"
    assert systems.hint("git") == "pacman -S git"


# macOS, the BSDs and Termux
def test_others(machine, monkeypatch):
    machine("macos", programs=["port"])
    assert systems.hint("ninja") == "sudo port install ninja"
    assert systems.hint("gcc").startswith("xcode-select --install")
    machine("macos")
    assert systems.hint("ninja") == "brew install ninja    (Homebrew: https://brew.sh)"
    machine("freebsd")
    assert systems.hint("make") == "sudo pkg install gmake"
    machine("openbsd")
    assert systems.hint("cmake") == "doas pkg_add cmake"
    machine("linux", "", ["apt-get"])
    monkeypatch.setenv("PREFIX", "/data/data/com.termux/files/usr")
    assert systems.hint("gcc") == "pkg install clang"


# pip, pipx, uv or nothing: what this Python lets install a program
def test_python_install(monkeypatch, tmp_path):
    monkeypatch.setattr(tools.shutil, "which", lambda name: None)
    monkeypatch.setattr(tools, "has_wheels", lambda: True)
    for prefix, command in (("/home/me/.local/share/pipx/venvs/qcdx", ["pipx", "inject", "qcdx", "cmake"]),
                            ("/home/me/.local/share/uv/tools/qcdx", ["uv", "tool", "install", "cmake"]),
                            ("/work/.venv", [sys.executable, "-m", "pip", "install", "-U", "cmake"])):
        monkeypatch.setattr(sys, "prefix", prefix)
        monkeypatch.setattr(sys, "base_prefix", "/usr")
        assert tools.python_install("cmake") == command
    monkeypatch.setattr(sys, "prefix", "/usr")
    monkeypatch.setattr("sysconfig.get_path", lambda name: str(tmp_path))
    assert tools.python_install("cmake")[-3:] == ["--user", "-U", "cmake"]
    (tmp_path / "EXTERNALLY-MANAGED").write_text("[externally-managed]\n")
    assert tools.python_install("cmake") == []
    monkeypatch.setattr(tools.shutil, "which", lambda name: "/bin/pipx" if name == "pipx" else None)
    assert tools.python_install("cmake") == ["pipx", "install", "cmake"]


# Debian's python3 has no pip, and neither has an environment that uv made
def test_python_without_pip(monkeypatch, tmp_path):
    monkeypatch.setattr(tools.shutil, "which", lambda name: None)
    monkeypatch.setattr(tools, "has_wheels", lambda: True)
    monkeypatch.setattr(tools.importlib.util, "find_spec", lambda name: None)
    monkeypatch.setattr("sysconfig.get_path", lambda name: str(tmp_path))
    monkeypatch.setattr(sys, "base_prefix", "/usr")
    for prefix in ("/usr", "/work/.venv"):
        monkeypatch.setattr(sys, "prefix", prefix)
        assert tools.python_install("cmake") == []
    monkeypatch.setattr(tools.shutil, "which", lambda name: "/bin/uv" if name == "uv" else None)
    assert tools.python_install("cmake") == ["uv", "pip", "install", "--python", sys.executable, "-U", "cmake"]


# MSYS2's Python, the BSDs and Termux have no wheel of cmake or ninja
def test_wheels(monkeypatch):
    monkeypatch.delenv("PREFIX", raising=False)
    monkeypatch.setattr(sys, "prefix", "/work/.venv")
    monkeypatch.setattr(sys, "base_prefix", "/usr")
    for name, there in (("linux-x86_64", True), ("macosx-14.0-arm64", True), ("win-amd64", True),
                        ("mingw_x86_64_ucrt_gnu", False), ("freebsd-14.1-release-amd64", False)):
        monkeypatch.setattr("sysconfig.get_platform", lambda name=name: name)
        assert tools.has_wheels() is there, name
    assert tools.python_install("cmake") == [] != tools.python_install("conan")
