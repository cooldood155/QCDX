"""pk new's first commit when the user's commit hooks fix files (pre-commit
from git's template directory runs in every new repository), the generated
code already as clang-format wants it, and 'pk -version'."""

import shutil
import subprocess

import pytest

from conftest import requires_git

FIXING_HOOK = """#!/bin/sh
# fixes a file and fails the first time, as pre-commit's formatters do
if [ ! -f .git/hooked ]; then
    touch .git/hooked
    printf 'fixed by the hook\\n' >> README.md
    exit 1
fi
exit 0
"""

FAILING_HOOK = """#!/bin/sh
printf 'fixed again\\n' >> README.md
exit 1
"""


def with_hook(tmp_path, text):
    hooks = tmp_path / "git-template" / "hooks"
    hooks.mkdir(parents=True)
    hook = hooks / "pre-commit"
    with open(hook, "w", encoding="utf-8", newline="\n") as file:  # write_text's newline= is Python 3.10+
        file.write(text)
    hook.chmod(0o755)
    with open(tmp_path / "gitconfig", "a") as config:
        config.write(f"[init]\n\ttemplateDir = {(tmp_path / 'git-template').as_posix()}\n")


def git(project, *args):
    return subprocess.run(["git", *args], cwd=project, capture_output=True, text=True).stdout


# a hook that fixes files and fails: the commit is made again with its fixes
@requires_git
def test_first_commit_takes_the_hooks_fixes(pk, tmp_path):
    with_hook(tmp_path, FIXING_HOOK)
    code, out = pk("new", "rocket")
    assert code == 0, out
    assert "git: first commit 'Create rocket with QCDX" in out and "with the commit hooks' fixes" in out, out
    project = tmp_path / "rocket"
    assert git(project, "status", "--porcelain") == ""
    assert git(project, "show", "HEAD:README.md").endswith("fixed by the hook\n")


# a hook that keeps failing: the files stay staged, and the message says why
@requires_git
def test_first_commit_with_a_hook_that_keeps_failing(pk, tmp_path):
    with_hook(tmp_path, FAILING_HOOK)
    code, out = pk("new", "rocket")
    assert code == 0, out
    assert "the commit hooks failed twice" in out, out
    assert git(tmp_path / "rocket", "rev-parse", "--verify", "-q", "HEAD") == ""


# a longer project name leaves the code as clang-format wants it
@pytest.mark.skipif(shutil.which("clang-format") is None, reason="clang-format not installed")
def test_generated_code_is_formatted(pk, tmp_path):
    assert pk("new", "telemetryservice", "--no-git")[0] == 0
    project = tmp_path / "telemetryservice"
    sources = sorted(path for path in project.rglob("*") if path.suffix in (".c", ".cpp", ".h", ".hpp")
                     and "projectkit" not in path.parts)
    assert sources
    bad = [str(path.relative_to(project)) for path in sources
           if subprocess.run(["clang-format", "--dry-run", "--Werror", str(path)], cwd=project,
                             capture_output=True).returncode != 0]
    assert bad == []


# 'pk -version' is --version, outside a project too
def test_single_dash_version(pk, tmp_path):
    code, out = pk("-version")
    assert code == 0 and out.startswith("QCDX "), out
