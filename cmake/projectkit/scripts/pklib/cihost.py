"""The CIs pk has files for, the one this runs on, and how to talk to it: folded
output, an error in the run's summary, values and the environment for the steps
after this one.

GitHub Actions, GitLab CI and Azure Pipelines each have words of their own for
these. Any other CI, and a terminal, gets the plain text. 'pk new' loads this
file on its own.
"""

from __future__ import annotations

import os
import re
import shlex
import time
from typing import Dict, List, Sequence, Tuple

CIS = ("github", "gitlab", "azure")
ALIASES = {"gh": "github", "github-actions": "github", "actions": "github", "gl": "gitlab", "gitlab-ci": "gitlab",
           "azure-pipelines": "azure", "azure-devops": "azure", "devops": "azure", "ado": "azure"}
PARTS = ("verify-ci", "release-ci")  # GitHub's two, as the tree calls them
# Where a CI looks for its files, and where the kit keeps them (ci/)
FILES: Dict[str, Tuple[Tuple[str, str], ...]] = {
    "github": ((".github/workflows/verify.yml", "github/verify.yml"),
               (".github/workflows/release.yml", "github/release.yml"),
               (".github/actions/pk-setup/action.yml", "github/pk-setup.yml")),
    "gitlab": ((".gitlab-ci.yml", "gitlab-ci.yml"),),
    "azure": (("azure-pipelines.yml", "azure-pipelines.yml"),),
}


def parse(text: str) -> List[str]:
    """The CIs in 'github,gitlab': ValueError with the word that is none of
    them. 'none' is an empty list."""
    found: List[str] = []
    for word in re.split(r"[,\s]+", text.strip().lower()):
        name = ALIASES.get(word, word)
        if name not in CIS and name not in ("none", ""):
            raise ValueError(word)
        if name in CIS and name not in found:
            found.append(name)
    return found


def out(text: str) -> None:
    from .common import out as say

    say(text)


def present(root: str) -> List[str]:
    """The CIs the project has files for."""
    return [ci for ci in CIS if any(os.path.isfile(os.path.join(root, *path.split("/")))
                                    for path, _kept in FILES[ci] if "pk-setup" not in path)]


def host() -> str:
    """github, gitlab, azure, or '' (another CI, or none)."""
    if os.environ.get("GITLAB_CI") == "true":
        return "gitlab"
    if os.environ.get("TF_BUILD", "").lower() == "true":
        return "azure"
    return "github" if os.environ.get("GITHUB_ACTIONS") == "true" else ""


def tag() -> str:
    """The tag this runs for, '' for a branch."""
    here = host()
    if here == "gitlab":
        return os.environ.get("CI_COMMIT_TAG", "")
    if here == "azure":
        ref = os.environ.get("BUILD_SOURCEBRANCH", "")
        return ref[len("refs/tags/"):] if ref.startswith("refs/tags/") else ""
    return os.environ.get("GITHUB_REF_NAME", "") if here and os.environ.get("GITHUB_REF_TYPE") == "tag" else ""


def repository() -> str:
    """OWNER/NAME, as this CI calls the project."""
    name = {"gitlab": "CI_PROJECT_PATH", "azure": "BUILD_REPOSITORY_NAME"}.get(host(), "GITHUB_REPOSITORY")
    return os.environ.get(name, "")


def _append(variable: str, lines: Sequence[str]) -> bool:
    """Adds lines to the file one of GitHub's variables names."""
    path = os.environ.get(variable)
    if not path:
        return False
    with open(path, "a", encoding="utf-8", errors="surrogateescape", newline="\n") as file:
        file.writelines(f"{line}\n" for line in lines)
    return True


def _azure(text: str) -> str:
    """A value inside one of Azure's ##vso commands."""
    return text.replace("%", "%AZP25").replace("\r", "%0D").replace("\n", "%0A")


def group(title: str, text: str) -> None:
    """Output that only matters to somebody who looks for it: folded."""
    here = host()
    if here == "github":
        out(f"::group::{title}\n{text}\n::endgroup::")
    elif here == "azure":
        out(f"##[group]{title}\n{text}\n##[endgroup]")
    elif here == "gitlab":
        name, now = re.sub(r"[^a-z0-9]+", "_", title.lower())[:40].strip("_"), int(time.time())
        out(f"\033[0Ksection_start:{now}:{name}[collapsed=true]\r\033[0K{title}\n{text}\n"
            f"\033[0Ksection_end:{now}:{name}\r\033[0K")
    else:
        out(f"{title}\n{text}")


def error(message: str) -> bool:
    """The error as the CI marks one, False where it is up to the caller."""
    first, _, rest = message.partition("\n")
    here = host()
    if here == "github":
        from .common import err

        err(f"::error::{first}" + (f"%0A{rest.replace(chr(10), '%0A')}" if rest else ""))
    elif here == "azure":
        # one line each: a command's text ends with its line
        out(f"##vso[task.logissue type=error]{_azure(first)}")
        for line in rest.splitlines():
            out(line)
    else:
        return False
    return True


def outputs(**values: str) -> None:
    """Values for the jobs and steps after this one: steps.ID.outputs.NAME on
    GitHub, dependencies.JOB.outputs['STEP.NAME'] on Azure."""
    if _append("GITHUB_OUTPUT", [f"{name}={value}" for name, value in values.items()]) or host() != "azure":
        return
    for name, value in values.items():
        out(f"##vso[task.setvariable variable={name};isOutput=true]{_azure(value)}")


def summary(text: str, folder: str) -> None:
    """Markdown for the run's page. Azure takes it from a file, kept in folder."""
    if _append("GITHUB_STEP_SUMMARY", [text.rstrip("\n"), ""]) or host() != "azure":
        return
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, f"summary-{len(os.listdir(folder))}-{int(time.time())}.md")
    with open(path, "w", encoding="utf-8", errors="surrogateescape", newline="\n") as file:
        file.write(text)
    out(f"##vso[task.uploadsummary]{path}")


def environment(variables: Dict[str, str], folders: List[str], folder: str) -> str:
    """Hands variables, and folders to put first on PATH, on to the steps after
    this one. Where the CI has no word for that (or a job is one shell, like
    GitLab's), two files do it, and this is the line that reads them."""
    here = host()
    if here == "github" and os.environ.get("GITHUB_ENV"):
        _append("GITHUB_ENV", [f"{name}={value}" for name, value in variables.items()])
        _append("GITHUB_PATH", list(reversed(folders)))
        return ""
    if here == "azure":
        for name, value in variables.items():
            out(f"##vso[task.setvariable variable={name}]{_azure(value)}")
        for each in reversed(folders):
            out(f"##vso[task.prependpath]{each}")
        return ""
    os.makedirs(folder, exist_ok=True)

    def quoted(text: str) -> str:
        return "'" + text.replace("'", "'\\''") + "'"

    def powershell(text: str) -> str:
        return "'" + text.replace("'", "''") + "'"

    shell = [f"export {name}={quoted(value)}" for name, value in variables.items()]
    power = [f"$env:{name} = {powershell(value)}" for name, value in variables.items()]
    if folders:
        shell.append(f"export PATH={quoted(os.pathsep.join(folders))}\"{os.pathsep}$PATH\"")
        power.append(f"$env:PATH = {powershell(os.pathsep.join(folders) + os.pathsep)} + $env:PATH")
    for name, lines in (("env.sh", shell), ("env.ps1", power)):
        with open(os.path.join(folder, name), "w", encoding="utf-8", newline="\n") as file:
            file.writelines(f"{line}\n" for line in lines)
    if os.name == "nt":
        return f". {powershell(os.path.join(folder, 'env.ps1'))}"
    return f". {shlex.quote(os.path.join(folder, 'env.sh'))}"
