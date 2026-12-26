"""The workflows in .github: what they need from each other, and what pk-setup makes of .pk/kit.conf."""

import json
import os
import re
import shutil
import subprocess

import pytest

from conftest import ROOT

yaml = pytest.importorskip("yaml")

WORKFLOWS = ROOT / ".github" / "workflows"
if not WORKFLOWS.is_dir():
    pytest.skip("no workflows here (the sdist leaves them out)", allow_module_level=True)


def workflow(name):
    return yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))


# A job of a called workflow can't have more than the job that calls it. GitHub refuses the whole run
# then, and with release.yml that only shows once the tag is pushed
def test_a_release_gives_ci_what_its_jobs_ask_for():
    levels = ("none", "read", "write")
    ci = workflow("ci.yml")
    given = workflow("release.yml")["jobs"]["ci"]["permissions"]
    for name, job in ci["jobs"].items():
        for scope, level in job.get("permissions", ci["permissions"]).items():
            assert levels.index(given.get(scope, "none")) >= levels.index(level), f"{name}: {scope}"


def test_ci_gate_waits_for_every_job():
    jobs = workflow("ci.yml")["jobs"]
    assert set(jobs["ci-gate"]["needs"]) == set(jobs) - {"ci-gate"}


def of_changes(name):
    """What a step of ci's first job runs."""
    return next(step["run"] for step in workflow("ci.yml")["jobs"]["changes"]["steps"] if step.get("id") == name)


def machines(name):
    """The rows of every job's matrix, and what the job runs on."""
    for job in workflow(name)["jobs"].values():
        rows = job.get("strategy", {}).get("matrix", {}).get("include", [{"os": job["runs-on"]}])
        if isinstance(rows, str):  # smoke's, which the first job writes
            rows = [json.loads(row) for row in re.findall(r"{[^}]*}", of_changes("smoke"))]
        for row in rows:
            yield row, job["runs-on"]


# GitHub often has no arm64 Mac free for hours, and every job waits for one of its own
def test_a_ci_run_needs_one_mac():
    macs = [row["os"] for row, _ in machines("ci.yml") if "macos" in row.get("os", "")]
    assert len(macs) == 1 and macs[0].endswith("-intel")


@pytest.mark.parametrize("name", ["ci.yml", "stress.yml"])
def test_the_next_try_takes_the_other_kind_of_mac(name):
    for row, runs_on in machines(name):
        if "macos" in row.get("os", ""):
            assert row["os"].endswith("-intel") != row["again"].endswith("-intel")
            assert runs_on == "${{ contains('2468', github.run_attempt) && matrix.again || matrix.os }}"


# What ci doesn't test is listed twice, for a push and for a pull request. The other workflows are in it:
# docs.yml checks them
def test_ci_skips_the_same_files_for_a_push_and_a_pull_request():
    ci = workflow("ci.yml")
    push = ci[True]["push"]["paths-ignore"]  # YAML reads the key 'on' as true
    step = next(step for step in ci["jobs"]["changes"]["steps"] if step.get("id") == "filter")
    pull_request = yaml.safe_load(step["with"]["filters"])["code"]
    assert pull_request == ["**"] + ["!" + path.replace("**.md", "**/*.md") for path in push]
    others = {f".github/workflows/{path.name}" for path in WORKFLOWS.glob("*.yml")} - {".github/workflows/ci.yml"}
    assert others <= set(push)


needs_bash = pytest.mark.skipif(os.name == "nt" or not shutil.which("bash"), reason="needs bash")


def step(run, folder, **env):
    """Runs a step the way GitHub does: its output, and what it hands on."""
    handed = folder / "output"
    handed.write_text("")
    result = subprocess.run(["bash", "-e", "-c", run], cwd=folder, text=True, capture_output=True,
                            env=dict(os.environ, GITHUB_OUTPUT=str(handed), **env))
    assert result.returncode == 0, result.stdout + result.stderr
    return result.stdout, dict(line.split("=", 1) for line in handed.read_text().splitlines())


# A release's own run tests the files it publishes. When its pull request passed, it waits for no Mac
@needs_bash
@pytest.mark.skipif(not shutil.which("jq"), reason="needs jq")
@pytest.mark.parametrize("tested, names", [("true", {"smoke linux", "smoke windows"}),
                                           ("", {"smoke linux", "smoke windows", "macos"})])
def test_what_smoke_runs_on(tmp_path, tested, names):
    _, handed = step(of_changes("smoke"), tmp_path, TESTED=tested)
    rows = json.loads(handed["rows"])
    assert {row["name"] for row in rows} == names and all(row["os"] for row in rows)
    jobs = workflow("ci.yml")["jobs"]
    assert "github.ref_type == 'tag'" in jobs["dist"]["if"]
    assert "needs.changes.outputs.smoke" in jobs["smoke"]["strategy"]["matrix"]["include"]


@needs_bash
@pytest.mark.skipif(not shutil.which("git"), reason="needs git")
@pytest.mark.parametrize("merged", [False, True])
@pytest.mark.parametrize("passed, tested", [("1", True), ("0", False)])
def test_a_release_goes_by_its_pull_request(tmp_path, merged, passed, tested):
    def git(*args):
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", *args],
                              cwd=tmp_path, check=True, text=True, capture_output=True).stdout.strip()

    git("init", "-q")
    git("commit", "-q", "--allow-empty", "-m", "Before")
    before = git("rev-parse", "HEAD")
    git("commit", "-q", "--allow-empty", "-m", "Release")
    head = git("rev-parse", "HEAD")
    if merged:  # main takes nothing but merged pull requests
        git("reset", "-q", "--hard", before)
        git("merge", "-q", "--no-ff", "-m", "Merge", head)
    tool = tmp_path / "bin" / "gh"
    tool.parent.mkdir()
    tool.write_text('#!/bin/sh\ncase "$2" in *"head_sha=$HEAD_SHA&"*) echo "$PASSED" ;; *) echo 0 ;; esac\n')
    tool.chmod(0o755)
    said, handed = step(of_changes("tested"), tmp_path, REPO="o/r", BEFORE="0" * 40, GITHUB_REF_TYPE="tag",
                        HEAD_SHA=head, PASSED=passed, PATH=f"{tool.parent}{os.pathsep}{os.environ['PATH']}")
    assert (handed.get("tested") == "true") == tested, said
    assert head in said


def shared_kit(folder, conf):
    """pk-setup's step that reads .pk/kit.conf: its exit code, output and what it hands to the others."""
    action = yaml.safe_load((ROOT / ".github" / "actions" / "pk-setup" / "action.yml").read_text(encoding="utf-8"))
    step = next(step for step in action["runs"]["steps"] if step.get("id") == "kit")
    if conf is not None:
        (folder / ".pk").mkdir()
        (folder / ".pk" / "kit.conf").write_text(conf, encoding="utf-8")
    found = folder / "found"
    found.touch()
    result = subprocess.run(["bash", "-e", "-o", "pipefail", "-c", step["run"]], cwd=folder, text=True,
                            env=dict(os.environ, GITHUB_OUTPUT=str(found)), capture_output=True)
    return result.returncode, result.stdout, found.read_text()


def distributions():
    """stress.yml's job for the containers: its matrix, and the step that runs them."""
    job = workflow("stress.yml")["jobs"]["distributions"]
    step = next(step for step in job["steps"] if step.get("name") == "Stress")
    return {row["name"]: row for row in job["strategy"]["matrix"]["include"]}, step["run"]


# A distribution's package servers fail at times, and pk has no part in that
@needs_bash
@pytest.mark.parametrize("codes, tries, error", [
    ("0", 1, False),
    ("1", 1, False),            # pk failed, which the next container wouldn't change
    ("99 125 0", 3, False),     # a package server, Docker Hub, then all is well
    ("99 99 1", 3, False),
    ("99 99 99 99", 4, True),
    ("125 125 125 125", 4, True),
])
def test_stress_gets_a_new_container_when_the_packages_fail(tmp_path, codes, tries, error):
    _, run = distributions()
    tools = {
        "docker": 'echo "$INSTALL" >> "$RUNNER_TEMP/runs"\necho "404: gcc" > "$RUNNER_TEMP/stress/install.log"\n'
                  'set -- $CODES\nshift $(($(wc -l < "$RUNNER_TEMP/runs") - 1))\nexit "$1"\n',
        "sleep": 'echo "slept $1"\n',
        "sudo": 'exec "$@"\n',
    }
    for name, text in tools.items():
        path = tmp_path / "bin" / name
        path.parent.mkdir(exist_ok=True)
        path.write_text("#!/bin/sh\n" + text)
        path.chmod(0o755)
    env = dict(os.environ, PATH=f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}", RUNNER_TEMP=str(tmp_path),
               GITHUB_STEP_SUMMARY=str(tmp_path / "summary"), CODES=codes, IMAGE="some/image", CASES="",
               INSTALL="install it", AGAIN="change the server")
    result = subprocess.run(["bash", "-e", "-c", run], cwd=tmp_path, env=env, text=True, capture_output=True)
    assert result.returncode == int(codes.split()[-1]), result.stdout + result.stderr
    later = ["change the server; install it"] * (tries - 1)
    assert (tmp_path / "runs").read_text().splitlines() == ["install it"] + later
    assert result.stdout.count("slept") == tries - 1
    assert result.stdout.count("404: gcc") == codes.split().count("99")
    assert ("::error::some/image" in result.stdout) == error


# Its mirrors lack files of a new snapshot, GitHub's machines get sent to such a one for hours
def test_opensuse_leaves_its_mirrors_on_the_next_try():
    rows, _ = distributions()
    _, old, new, _ = re.search("'(.*)'", rows["opensuse"]["again"]).group(1).split(",")
    for host in ("http://download.opensuse.org", "https://cdn.opensuse.org"):
        moved = re.sub(old, new, f"baseurl={host}/tumbleweed/repo/oss/")
        assert moved == "baseurl=https://downloadcontent.opensuse.org/tumbleweed/repo/oss/"


@needs_bash
@pytest.mark.parametrize("conf, found", [
    (None, ""),
    ("# the kit\nkit = 0.6.0\n", "version=0.6.0\n"),
    ("  kit=1.0.0-rc.1   # until 1.0 is out\n", "version=1.0.0-rc.1\n"),
])
def test_pk_setup_reads_the_shared_kit(tmp_path, conf, found):
    assert shared_kit(tmp_path, conf) == (0, "", found)


@needs_bash
def test_pk_setup_stops_at_a_saved_kit(tmp_path):
    code, out, found = shared_kit(tmp_path, "kit = mykit\n")
    assert (code, found) == (1, "")
    assert "names the saved kit 'mykit'" in out and "pk kit pull --changes" in out


# The cache of Conan's packages is made again when a file that says which packages changes, wherever the tree has it
@needs_bash
@pytest.mark.parametrize("conf, expected", [
    ("", ("profiles", "conanfile.py", "deps.json", "conan.lock")),
    ("deps = conan\nlock=conan/conan.lock   # both\nPK_TREE_RECIPE = \"conan\"\nprofiles = conan/profiles\r\n",
     ("conan/profiles", "conan/conanfile.py", "conan/deps.json", "conan/conan.lock")),
    ("deps = .\nomit = tools\n", ("profiles", "conanfile.py", "deps.json", "conan.lock"))])
def test_the_cache_key_follows_the_tree(tmp_path, conf, expected):
    action = yaml.safe_load((ROOT / ".github/actions/pk-setup/action.yml").read_text(encoding="utf-8"))
    step = next(step for step in action["runs"]["steps"] if step.get("id") == "tree")
    if conf:
        (tmp_path / ".pk").mkdir()
        (tmp_path / ".pk/tree.conf").write_bytes(conf.encode())
    done = subprocess.run(["bash", "-eo", "pipefail", "-c", step["run"]], cwd=tmp_path, capture_output=True, text=True,
                          env={**os.environ, "GITHUB_OUTPUT": str(tmp_path / "output")})
    assert done.returncode == 0, done.stderr
    outputs = dict(line.split("=", 1) for line in (tmp_path / "output").read_text().splitlines())
    assert (outputs["profiles"], outputs["recipe"], outputs["deps"], outputs["lock"]) == expected
    key = next(step for step in action["runs"]["steps"] if step.get("id") == "conan-key")
    for name in outputs:
        assert f"steps.tree.outputs.{name}" in key["env"]["HASH"]
