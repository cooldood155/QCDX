import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

# release.yml runs these for a tag of QCDX, which isn't one of the projects made here
for name in ("GITHUB_REF_TYPE", "GITHUB_REF_NAME", "CI_COMMIT_TAG", "BUILD_SOURCEBRANCH"):
    os.environ.pop(name, None)


# pk folds its messages at the terminal's width, which some machines' shells and CI export
@pytest.fixture(autouse=True)
def wide(monkeypatch):
    monkeypatch.setenv("COLUMNS", "100")


# pytest's folders have your user name in their path, and some have a space in it: here every quick test's has
# one. Not everything that the slow ones start can take that, and dev/stress.py builds in such a folder
@pytest.fixture
def tmp_path(tmp_path, request):
    if request.node.get_closest_marker("slow"):
        return tmp_path
    folder = tmp_path / "a b"
    folder.mkdir()
    return folder


@pytest.fixture
def pk(tmp_path, monkeypatch):
    """Run the global pk CLI from source in tmp_path; returns (code, output)."""
    monkeypatch.chdir(tmp_path)

    def run(*args, cwd=None):
        env = dict(os.environ, PYTHONPATH=str(ROOT / "src"), GIT_CONFIG_GLOBAL=str(tmp_path / "gitconfig"),
                   PK_HOME=str(tmp_path / "pk-home"),
                   # no network for vcpkg's baseline unless a test asks ('' finds one)
                   PK_VCPKG_BASELINE=os.environ.get("PK_VCPKG_BASELINE", "none"))
        result = subprocess.run([sys.executable, "-m", "qcdx", *args], cwd=str(cwd or tmp_path), env=env,
                                capture_output=True, text=True)
        return result.returncode, result.stdout + result.stderr

    (tmp_path / "gitconfig").write_text("[user]\n\tname = Test User\n\temail = test@example.com\n"
                                        "[commit]\n\tgpgsign = false\n[init]\n\tdefaultBranch = main\n"
                                        # packing in the background gets in the next commit's way on Windows
                                        "[gc]\n\tauto = 0\n[maintenance]\n\tauto = false\n")
    return run


def program(folder, name, code):
    """A Python program named `name` (name.cmd on Windows) running `code`."""
    folder.mkdir(parents=True, exist_ok=True)
    script = folder / f"{name}.py"
    script.write_text(code, encoding="utf-8")
    if os.name == "nt":
        launcher = folder / f"{name}.cmd"
        launcher.write_text(f'@"{sys.executable}" "{script}" %*\r\n', encoding="utf-8")
    else:
        launcher = folder / name
        launcher.write_text(f"#!/bin/sh\nexec '{sys.executable}' '{script}' \"$@\"\n", encoding="utf-8")
        launcher.chmod(launcher.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return launcher


requires_git = pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")
requires_cmake = pytest.mark.skipif(shutil.which("cmake") is None, reason="cmake not installed")
