"""pk ci and pk new --ci: the files GitHub, GitLab and Azure read, what their jobs run ('pk ci run', 'release.py'), and
how the scripts talk to the three."""

import filecmp
import hashlib
import http.server
import json
import os
import re
import shutil
import subprocess
import sys
import threading

import pytest

from conftest import ROOT, program

sys.path.insert(0, str(ROOT / "cmake" / "projectkit" / "scripts"))

from pklib import ci, cihost, release, targets, treecmd  # noqa: E402

KIT_CI = ROOT / "cmake" / "projectkit" / "ci"
VARIABLES = ("GITHUB_ACTIONS", "GITHUB_OUTPUT", "GITHUB_STEP_SUMMARY", "GITHUB_ENV", "GITHUB_PATH", "GITHUB_REPOSITORY",
             "GITHUB_REF_TYPE", "GITHUB_REF_NAME", "GITLAB_CI", "TF_BUILD", "CI")


@pytest.fixture(autouse=True)
def no_ci(monkeypatch):
    """These tests run on a CI too."""
    for name in VARIABLES:
        monkeypatch.delenv(name, raising=False)


def yaml(path):
    """The file as GitLab and Azure read it, when there is something here to read it with."""
    parser = pytest.importorskip("yaml")
    return parser.safe_load(path.read_text(encoding="utf-8"))


# The kit has GitHub's files too, for 'pk ci add github'; the template and .github/ are where they are edited
def test_the_kits_copies():
    for ours, kept in ((ROOT / "template/.github/workflows/verify.yml", "github/verify.yml"),
                       (ROOT / "template/.github/workflows/release.yml", "github/release.yml"),
                       (ROOT / ".github/actions/pk-setup/action.yml", "github/pk-setup.yml")):
        assert filecmp.cmp(ours, KIT_CI / kept, shallow=False), f"copy {ours.relative_to(ROOT)} to {kept}"
    kept = {path.relative_to(KIT_CI).as_posix() for path in KIT_CI.rglob("*") if path.is_file()}
    assert kept == {kept for files in cihost.FILES.values() for _path, kept in files}


# pk-setup and 'pk ci setup' install the same versions
def test_the_same_versions():
    text = (ROOT / ".github/actions/pk-setup/action.yml").read_text(encoding="utf-8")

    def default(name):
        return re.search(rf"^  {name}:\n(?:    .*\n)*?    default: '?([^'\n]*)", text, re.MULTILINE).group(1)

    assert ci.CONAN == default("conan-version") and ci.EMSDK == default("emsdk-version")
    assert ci.LLVM_MINGW == default("llvm-mingw-tag")
    build, digest = ci.LLVM_MINGW_BUILDS["linux", "x86_64"]
    assert default("llvm-mingw-asset") == f"llvm-mingw-{ci.LLVM_MINGW}-{build}.tar.xz"
    assert digest == default("llvm-mingw-sha256")


def test_every_target_of_a_file_is_one():
    known = {record[0] for record in targets.RECORDS}
    for name in ("gitlab-ci.yml", "azure-pipelines.yml", "github/verify.yml"):
        named = set(re.findall(r"(?<![\w-])(?:linux|macos|windows|cross)-[a-z0-9_-]+(?=\s*[\],}\n])",
                               (KIT_CI / name).read_text(encoding="utf-8")))
        named = {each for each in named if not re.match(r"macos-15|windows-2022", each)}
        assert named and named <= known, named - known
    for table in release.MACHINES.values():
        assert set(table) <= known
    for ci_name, wanted in release.CI_TARGETS.items():
        assert set(wanted.split()) <= set(release.MACHINES[ci_name])


@pytest.mark.parametrize("wanted", ["none", "gitlab", "azure,gitlab", "github,azure"])
def test_new(pk, tmp_path, wanted):
    code, out = pk("new", "rocket", "--no-git", f"--ci={wanted}")
    assert code == 0, out
    project = tmp_path / "rocket"
    names = [] if wanted == "none" else wanted.split(",")
    for name, files in cihost.FILES.items():
        for path, _kept in files:
            assert (project / path).is_file() == (name in names), path
    assert cihost.present(str(project)) == [name for name in cihost.CIS if name in names]
    if "github" not in names:
        assert "verify-ci" in (project / ".pk/tree.conf").read_text() and not (project / ".github").exists()
    readme = (project / "README.md").read_text()
    says = {"gitlab": "its `publish` job makes the GitLab release", "azure": "the run's `release` artifact",
            "github": "a draft GitHub release"}
    for name, words in says.items():
        assert (words in readme) == (next((each for each in cihost.CIS if each in names), "") == name)
    assert ("## Releases" in readme) == bool(names)


def test_new_with_a_ci_there_is_none_of(pk, tmp_path):
    code, out = pk("new", "rocket", "--no-git", "--ci=gitlab,jenkins")
    assert code == 1 and "--ci: no CI 'jenkins'" in out and not (tmp_path / "rocket").exists()


# Written with the project's own paths, kept when it has changes, and gone again without a trace
def test_add_and_remove(pk, tmp_path):
    assert pk("new", "rocket", "--no-git", "--tree=minimal", "--ci=none")[0] == 0
    project = tmp_path / "rocket"
    shutil.copytree(project, tmp_path / "before")
    code, out = pk("ci", "add", "gitlab", "azure", cwd=project)
    assert code == 0, out
    for name in (".gitlab-ci.yml", "azure-pipelines.yml"):
        text = (project / name).read_text()
        assert "python3 .pk/scripts/pk.py ci run" in text or "python .pk/scripts/pk.py ci run" in text
        assert not re.search(r"(?<!\.pk/)\bscripts/|(?<!\.pk/)\bcmake/projectkit", text), name
    code, out = pk("ci", "add", "gitlab", cwd=project)
    assert code == 0 and "gitlab: up to date" in out
    with open(project / ".gitlab-ci.yml", "a", encoding="utf-8") as file:
        file.write("\nmine:\n  script: [make coffee]\n")
    code, out = pk("ci", cwd=project)
    assert code == 0 and re.search(r"gitlab .*\.gitlab-ci\.yml: not this kit's text", out), out
    for command in ("add", "remove"):
        code, out = pk("ci", command, "gitlab", cwd=project)
        assert code == 1 and "[PK911]" in out and "make coffee" in (project / ".gitlab-ci.yml").read_text()
    assert pk("ci", "add", "gitlab", "--force", cwd=project)[0] == 0
    assert "make coffee" not in (project / ".gitlab-ci.yml").read_text()
    assert pk("ci", "add", "github", cwd=project)[0] == 0
    assert (project / ".github/actions/pk-setup/action.yml").is_file()
    assert "omit         = tools clangd pre-commit\n" in (project / ".pk/tree.conf").read_text()
    assert "run: ./.pk/scripts/verify.py run" in (project / ".github/workflows/verify.yml").read_text()
    code, out = pk("ci", "remove", "github", "gitlab", "azure", cwd=project)
    assert code == 0 and "no CI files are left" in out, out
    for path in (tmp_path / "before").rglob("*"):
        rel = path.relative_to(tmp_path / "before")
        if path.is_file() and "__pycache__" not in rel.parts and rel.as_posix() != "README.md":
            assert filecmp.cmp(path, project / rel, shallow=False), rel


# A tree that moves takes the files' paths along
def test_the_files_follow_the_tree(pk, tmp_path):
    assert pk("new", "rocket", "--no-git", "--ci=gitlab,azure")[0] == 0
    project = tmp_path / "rocket"
    before = {name: (project / name).read_text() for name in (".gitlab-ci.yml", "azure-pipelines.yml")}
    assert pk("tree", "apply", "--place=scripts=.pk/scripts,helpers=ci,kit=.pk/kit", "--yes", cwd=project)[0] == 0
    text = (project / ".gitlab-ci.yml").read_text()
    assert "python3 .pk/scripts/release.py plan" in text and "# ci/release/release.conf" in text
    assert ".pk/kit/docs/CI.md" in text
    code, out = pk("ci", cwd=project)
    assert "not this kit's text" not in out, out
    assert pk("tree", "apply", "--place=scripts=scripts,helpers=scripts/helpers,kit=cmake/projectkit", "--yes",
              cwd=project)[0] == 0
    assert before == {name: (project / name).read_text() for name in before}


def conf(project, text):
    path = project / "scripts/helpers/release/release.conf"
    path.write_text(text)


def plan(project, *flags, **env):
    done = subprocess.run([sys.executable, "scripts/release.py", "plan", *flags], cwd=project, capture_output=True,
                          text=True, encoding="utf-8", env={**os.environ, "NO_COLOR": "1", **env})
    return done.returncode, done.stdout + done.stderr


# A job for every target, on the machine that has its system, and one that releases when somebody starts it
def test_gitlabs_pipeline(pk, tmp_path):
    assert pk("new", "rocket", "--no-git", "--ci=gitlab")[0] == 0
    project = tmp_path / "rocket"
    on_gitlab = {"GITLAB_CI": "true", "CI_COMMIT_TAG": "v0.0.0", "CI_CONFIG_PATH": "ci/gitlab.yml"}
    code, out = plan(project, "--pipeline=build/release/pipeline.yml", **on_gitlab)
    assert code == 0 and "tag v0.0.0" in out, out
    jobs = json.loads((project / "build/release/pipeline.yml").read_text())
    assert jobs["include"] == [{"local": "/ci/gitlab.yml"}] and jobs["variables"] == {"PK_RELEASE": "true"}
    assert jobs["linux-x86_64"]["extends"] == ".linux" and "tags" not in jobs["linux-x86_64"]
    assert jobs["windows-ucrt64"]["extends"] == ".windows"
    assert jobs["windows-ucrt64"]["script"] == ["python scripts/pk.py ci release windows-ucrt64"]
    assert jobs["linux-armv8"]["tags"] == ["saas-linux-small-arm64"]
    assert jobs["publish"]["rules"] == [{"when": "manual", "allow_failure": True}]
    assert jobs["publish"]["script"][-1] == "python3 scripts/release.py publish --tag=v0.0.0"
    # its own settings, one target, no draft; a branch releases nothing
    conf(project, 'PK_RELEASE_TARGETS="macos-armv8"\nPK_RELEASE_TARGETS_GITLAB="linux-x86_64"\nPK_RELEASE_DRAFT=OFF\n'
                  'PK_RELEASE_RUNNERS_GITLAB="linux-x86_64=big@debian:12"\n')
    assert plan(project, "--pipeline=p.yml", **on_gitlab)[0] == 0
    jobs = json.loads((project / "p.yml").read_text())
    assert jobs["linux-x86_64"]["tags"] == ["big"] and jobs["linux-x86_64"]["image"] == "debian:12"
    assert jobs["linux-x86_64"]["script"] == ["python3 scripts/pk.py ci release linux-x86_64 --plain"]
    assert "macos-armv8" not in jobs and jobs["publish"]["rules"] == [{"when": "on_success"}]
    assert plan(project, "--pipeline=p.yml", **{**on_gitlab, "CI_COMMIT_TAG": ""})[0] == 0
    assert "publish" not in json.loads((project / "p.yml").read_text())
    # a tag that isn't the project's version, and a target GitLab has no machine for
    code, out = plan(project, "--pipeline=p.yml", **{**on_gitlab, "CI_COMMIT_TAG": "v9.9.9"})
    assert code == 1 and "tag 'v9.9.9' but project(VERSION) is 0.0.0" in out
    conf(project, 'PK_RELEASE_TARGETS="macos-x86_64"\n')
    code, out = plan(project, **on_gitlab)
    assert code == 1 and "no CI runner for 'macos-x86_64', add it to PK_RELEASE_RUNNERS_GITLAB" in " ".join(out.split())


# The child pipeline includes .gitlab-ci.yml for its machines, and none of that file's own jobs start in it
def test_the_child_pipeline_starts_no_other_job():
    text = yaml(KIT_CI / "gitlab-ci.yml")
    for name in (".linux", ".macos", ".windows"):
        assert text[name]["extends"] == ".machine"
    for name, job in text.items():
        if isinstance(job, dict) and "stage" in job or name in ("plan", "release"):
            first = job.get("rules", text[".release"]["rules"])[0]
            assert first["when"] == "never", name
            assert '$PK_RELEASE == "true"' in first["if"] or "parent_pipeline" in first["if"], name


def test_azures_matrix(pk, tmp_path):
    assert pk("new", "rocket", "--no-git", "--ci=azure")[0] == 0
    project = tmp_path / "rocket"
    code, out = plan(project, TF_BUILD="True", BUILD_SOURCEBRANCH="refs/tags/v0.0.0")
    assert code == 0, out
    given = dict(re.findall(r"^##vso\[task\.setvariable variable=(\w+);isOutput=true\](.*)$", out, re.MULTILINE))
    assert given["tag"] == "v0.0.0" and given["version"] == "0.0.0"
    assert json.loads(given["matrix"])["linux_x86_64"] == {
        "target": "linux-x86_64", "image": "ubuntu-24.04", "flags": ""}
    summary = re.search(r"^##vso\[task\.uploadsummary\](.*)$", out, re.MULTILINE).group(1)
    assert "| `linux-x86_64` | `ubuntu-24.04` |" in open(summary, encoding="utf-8").read()
    code, out = plan(project, TF_BUILD="True", BUILD_SOURCEBRANCH="refs/tags/v1.0.0")
    assert code == 1 and "##vso[task.logissue type=error]tag 'v1.0.0' but project(VERSION) is 0.0.0" in out


def test_githubs_is_as_it_was(pk, tmp_path):
    assert pk("new", "rocket", "--no-git")[0] == 0
    project = tmp_path / "rocket"
    output, summary = tmp_path / "output", tmp_path / "summary"
    code, out = plan(project, "--tag=v0.0.0", GITHUB_ACTIONS="true", GITHUB_OUTPUT=str(output),
                     GITHUB_STEP_SUMMARY=str(summary))
    assert code == 0, out
    given = dict(line.split("=", 1) for line in output.read_text().splitlines())
    assert json.loads(given["matrix"])["include"][0] == {
        "target": "linux-x86_64", "runner": "ubuntu-24.04", "shell": "bash", "msystem": "", "signable": False,
        "timeout": 60, "plain": False}
    assert "| `linux-x86_64` | `ubuntu-24.04` |" in summary.read_text()
    code, out = plan(project, "--tag=v1.0.0", GITHUB_ACTIONS="true")
    assert code == 1 and "::error::tag 'v1.0.0'" in out


class GitLab(http.server.BaseHTTPRequestHandler):
    """The three calls of GitLab's API a release takes."""
    calls: list = []
    there = False

    def answer(self, code, text="{}"):
        self.send_response(code)
        self.send_header("Content-Length", str(len(text)))
        self.end_headers()
        self.wfile.write(text.encode())

    def do_GET(self):
        self.calls.append(("GET", self.path, self.headers["JOB-TOKEN"], b""))
        self.answer(200 if self.there else 404)

    def do_PUT(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        self.calls.append((self.command, self.path, self.headers["JOB-TOKEN"], body))
        self.answer(201 if self.headers["JOB-TOKEN"] == "secret" else 401, '{"message":"401 Unauthorized"}')

    do_POST = do_PUT

    def log_message(self, *_args):
        pass


def test_the_gitlab_release(pk, tmp_path):
    assert pk("new", "notepad++", "--no-git", "--ci=gitlab")[0] == 0
    project = tmp_path / "notepad++"
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), GitLab)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    GitLab.calls, GitLab.there = [], False
    env = {**os.environ, "NO_COLOR": "1", "GITLAB_CI": "true", "CI_COMMIT_TAG": "v0.0.0", "CI_JOB_TOKEN": "secret",
           "CI_API_V4_URL": f"http://127.0.0.1:{server.server_port}/api/v4", "CI_PROJECT_ID": "42",
           "CI_PROJECT_URL": "https://gitlab.com/me/notepad", "CI_PROJECT_PATH": "me/notepad", "NO_PROXY": "127.0.0.1"}

    def run(command, **more):
        done = subprocess.run([sys.executable, "scripts/release.py", command], cwd=project, capture_output=True,
                              text=True, encoding="utf-8", env={**env, **more})
        return done.returncode, done.stdout + done.stderr

    try:
        code, out = run("publish")
        assert code == 1 and "finalize' comes first" in " ".join(out.split()), out
        dist = project / "build/release/dist"
        dist.mkdir(parents=True)
        (dist / "notepad++-0.0.0-linux-x86_64.tar.gz").write_bytes(b"an archive")
        assert run("finalize")[0] == 0
        code, out = run("publish")
        assert code == 0 and "released https://gitlab.com/me/notepad/-/releases/v0.0.0" in out, out
        methods = [(method, path) for method, path, _token, _body in GitLab.calls]
        files = "/api/v4/projects/42/packages/generic/notepadpp/0.0.0/"
        assert methods == [("GET", "/api/v4/projects/42/releases/v0.0.0"), ("PUT", f"{files}SHA256SUMS"),
                           ("PUT", f"{files}notepad%2B%2B-0.0.0-linux-x86_64.tar.gz"),
                           ("POST", "/api/v4/projects/42/releases")]
        assert GitLab.calls[2][3] == b"an archive" and {call[2] for call in GitLab.calls} == {"secret"}
        made = json.loads(GitLab.calls[-1][3])
        assert made["tag_name"] == "v0.0.0" and made["name"] == "notepad++ 0.0.0"
        assert hashlib.sha256(b"an archive").hexdigest() in made["description"]
        assert made["assets"]["links"][1]["direct_asset_path"] == "/notepad++-0.0.0-linux-x86_64.tar.gz"
        # Homebrew's formula has the links that never change
        assert run("manifests")[0] == 0
        formula = (project / "build/release/manifests/homebrew/notepad.rb").read_text()
        assert "https://gitlab.com/me/notepad/-/releases/v0.0.0/downloads/notepad++-0.0.0-linux" in formula
        GitLab.there = True
        code, out = run("publish")
        assert code == 1 and "already published" in out
        GitLab.there = False
        code, out = run("publish", CI_JOB_TOKEN="wrong")
        assert code == 1 and "401 Unauthorized" in out
    finally:
        server.shutdown()
        server.server_close()


def test_only_gitlab_publishes(pk, tmp_path):
    assert pk("new", "rocket", "--no-git")[0] == 0
    code, out = pk("release", "publish", cwd=tmp_path / "rocket")
    assert code == 1 and "in a GitLab job" in " ".join(out.split())


# A value for the next step, in each CI's own words
def test_the_environment_of_the_next_steps(tmp_path, monkeypatch, capsys):
    variables, folders = {"CC": "gcc-14", "TEXT": "50% it's"}, ["/first", "/second"]
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("GITHUB_ENV", str(tmp_path / "env"))
    monkeypatch.setenv("GITHUB_PATH", str(tmp_path / "path"))
    assert cihost.environment(variables, folders, str(tmp_path)) == ""
    assert (tmp_path / "env").read_text() == "CC=gcc-14\nTEXT=50% it's\n"
    assert (tmp_path / "path").read_text() == "/second\n/first\n"  # the last one is the first on PATH
    monkeypatch.delenv("GITHUB_ACTIONS")
    monkeypatch.setenv("TF_BUILD", "True")
    capsys.readouterr()
    assert cihost.environment(variables, folders, str(tmp_path)) == ""
    assert capsys.readouterr().out.splitlines() == [
        "##vso[task.setvariable variable=CC]gcc-14", "##vso[task.setvariable variable=TEXT]50%AZP25 it's",
        "##vso[task.prependpath]/second", "##vso[task.prependpath]/first"]
    monkeypatch.delenv("TF_BUILD")
    line = cihost.environment(variables, folders, str(tmp_path / "work"))
    power = (tmp_path / "work/env.ps1").read_text().splitlines()
    assert line.startswith(". ") and power[1] == "$env:TEXT = '50% it''s'"
    if os.name != "nt":
        done = subprocess.run(["sh", "-c", f'{line}; echo "$CC|$TEXT|$PATH"'], capture_output=True, text=True)
        assert done.stdout.startswith("gcc-14|50% it's|/first:/second:"), done.stderr


def test_a_failed_step_is_folded(monkeypatch, capsys):
    for name, value, first in (("GITHUB_ACTIONS", "true", "::group::build"), ("TF_BUILD", "True", "##[group]build"),
                               ("GITLAB_CI", "true", "\033[0Ksection_start:")):
        monkeypatch.setenv(name, value)
        cihost.group("build", "all of it")
        out = capsys.readouterr().out
        assert out.startswith(first) and "all of it" in out
        monkeypatch.delenv(name)
    cihost.group("build", "all of it")
    assert capsys.readouterr().out == "build\nall of it\n"


# What a job does, with programs that only write down how they were called
@pytest.mark.skipif(sys.platform != "linux", reason="a Linux machine is set up here")
def test_setup_of_a_machine(pk, tmp_path, monkeypatch):
    assert pk("new", "rocket", "--no-git", "--deps=none")[0] == 0
    project, tools, log = tmp_path / "rocket", tmp_path / "tools", tmp_path / "log"
    record = """
import os, sys
with open(os.environ["CALLS"], "a") as log:
    log.write(" ".join([os.path.basename(sys.argv[0]).replace(".py", ""), *sys.argv[1:]]) + "\\n")
if sys.argv[1:2] == ["pkgnames"]:
    print("g++-9\\ng++-12\\ng++-12-aarch64-linux-gnu\\ng++-14")
if sys.argv[1:] == ["--version"]:
    print("cmake version 3.31.0" if "cmake" in sys.argv[0] else "2.33.0")
"""
    for name in ("apt-get", "apt-cache", "conan", "cmake", "ninja", "ccache", "make", "git", "pkg-config", "sudo"):
        program(tools, name, record)
    monkeypatch.setenv("CALLS", str(log))
    monkeypatch.setenv("PATH", f"{tools}{os.pathsep}/usr/bin{os.pathsep}/bin")
    monkeypatch.setenv("CI", "true")
    monkeypatch.delenv("CXX", raising=False)
    monkeypatch.delenv("CC", raising=False)
    monkeypatch.setattr(ci, "linux_distro", lambda: "debian")
    monkeypatch.setattr(ci.systems, "manager", lambda: (ci.systems.LINUX["debian"], True))
    monkeypatch.setattr(ci, "have", lambda tool: (tools / tool).exists())
    monkeypatch.setattr(ci.targets, "missing_compiler", lambda name, probe: "" if name == "linux-x86_64" else "none")
    monkeypatch.setattr(ci.targets, "availability", lambda name, root, mode="strict": (True, ""))
    for name in ("CONAN_HOME", "CCACHE_DIR", "CCACHE_MAXSIZE"):
        monkeypatch.delenv(name, raising=False)
    machine = ci.Machine(str(project), "cross-aarch64-linux-gnu")
    machine.setup()
    said = log.read_text().splitlines()
    installed = next(line for line in said if "install" in line)
    assert installed.endswith("install -y -qq --no-install-recommends g++-14 g++-aarch64-linux-gnu"), said
    assert machine.variables["CXX"] == "g++-14"
    assert machine.variables["CONAN_HOME"] == str(project / ".cache/pk-ci/cache/conan2")
    assert "conan profile detect --force" in said and not (project / ".cache/pk-ci/venv").exists()


def test_what_ci_says_about_mistakes(pk, tmp_path):
    assert pk("new", "rocket", "--no-git", "--deps=none")[0] == 0
    project = tmp_path / "rocket"
    for typed, code, words in (
            ("ci add jenkins", "PK105", "no CI 'jenkins'"), ("ci add", "PK106", "which CI?"),
            ("ci run", "PK106", "which target?"), ("ci run linux-x86", "PK105", "ci run linux-x86_64"),
            ("ci run a b", "PK106", "one target at a time"), ("ci relase", "PK105", "ci release"),
            ("ci gitlab", "PK105", "ci add gitlab"), ("ci release native --fast", "PK102", "unknown flag '--fast'"),
            ("ci add gitlab --yes", "PK102", "unknown flag '--yes'")):
        status, out = pk(*typed.split(), cwd=project)
        assert status == 2 and f"[{code}]" in out and words in out, (typed, out)
    status, out = pk("ci", "help", cwd=project)
    assert status == 0 and "run TARGET" in out and pk("help", "ci", cwd=project)[1] == out


# The files' text is what the CIs' own schemas allow
def test_the_schemas(pk, tmp_path):
    check = shutil.which("check-jsonschema") or pytest.skip("no check-jsonschema here")
    done = subprocess.run([check, "--builtin-schema", "vendor.gitlab-ci", "--data-transform", "gitlab-ci",
                           str(KIT_CI / "gitlab-ci.yml")], capture_output=True, text=True)
    assert done.returncode == 0, (done.stdout + done.stderr)[-2000:]
    # Azure reads every value as text, and its schema knows no other
    data = yaml(KIT_CI / "azure-pipelines.yml")

    def text(value):
        if isinstance(value, dict):
            return {key: text(each) for key, each in value.items()}
        if isinstance(value, list):
            return [text(each) for each in value]
        return str(value).lower() if isinstance(value, bool) else str(value)

    (tmp_path / "azure.json").write_text(json.dumps(text(data)))
    done = subprocess.run([check, "--builtin-schema", "vendor.azure-pipelines", "--data-transform", "azure-pipelines",
                           "--regex-variant", "python", str(tmp_path / "azure.json")], capture_output=True, text=True)
    assert done.returncode == 0, (done.stdout + done.stderr)[-2000:]


def test_rewriting_keeps_the_rest():
    text = (KIT_CI / "gitlab-ci.yml").read_text(encoding="utf-8")
    moves = {"scripts": ".pk/scripts", "cmake/projectkit": ".pk/projectkit"}
    there = treecmd.rewrite_references(text, moves)
    assert treecmd.rewrite_references(there, {new: old for old, new in moves.items()}) == text


# MSYS2 is found or downloaded, brought up to date, and first on PATH; Conan is told to use it
@pytest.mark.skipif(os.name == "nt", reason="these are not Windows programs")
def test_setup_of_a_windows_machine(pk, tmp_path, monkeypatch):
    assert pk("new", "rocket", "--no-git", "--deps=none")[0] == 0
    project, msys, log = tmp_path / "rocket", tmp_path / "msys64", tmp_path / "log"
    for name in ("usr/bin/bash.exe", "clang64/bin/python.exe", "clang64/bin/conan"):
        path = msys / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f'#!/bin/sh\necho "{path.name} $*" >> "{log}"\n')
        path.chmod(0o755)
    monkeypatch.setenv("PATH", os.environ["PATH"])
    for name in ("CONAN_HOME", "CCACHE_DIR", "CCACHE_MAXSIZE", "CC", "CXX", "MSYSTEM", "CHERE_INVOKING"):
        monkeypatch.setenv(name, "")
    monkeypatch.setattr(ci, "host_platform", lambda: "windows")
    monkeypatch.setattr(ci, "MSYS2_ROOTS", (str(msys),))
    machine = ci.Machine(str(project), "windows-clang64")
    machine.setup()
    said = log.read_text().splitlines()
    assert said[:3] == ["bash.exe -lc  ", *["bash.exe -lc pacman --noconfirm -Syuu"] * 2]
    assert "mingw-w64-clang-x86_64-toolchain" in said[3] and " git base-devel " in said[3]
    assert said[4].startswith("python.exe -m pip install") and said[4].endswith(f"conan=={ci.CONAN}")
    assert said[-1] == "conan profile detect --force"
    assert machine.folders == [str(msys / "clang64/bin"), str(msys / "usr/bin")]
    assert machine.python == str(msys / "clang64/bin/python.exe") and machine.variables["CXX"] == "clang++"
    settings = (project / ".cache/pk-ci/cache/conan2/global.conf").read_text()
    assert f"tools.microsoft.bash:path={msys}/usr/bin/bash.exe" in settings and "/clang64/bin/clang++.exe" in settings


def test_adopted_and_ejected(pk, tmp_path):
    project = tmp_path / "old"
    project.mkdir()
    (project / "CMakeLists.txt").write_text("cmake_minimum_required(VERSION 3.25)\nproject(old CXX)\n"
                                            "add_executable(old main.cpp)\n")
    (project / "main.cpp").write_text("int main() {}\n")
    (project / "azure-pipelines.yml").write_text("steps: [{script: make}]\n")
    before = {path.name: path.read_bytes() for path in project.iterdir()}
    code, out = pk("adopt", "--ci=gitlab,azure", "--yes", cwd=project)
    assert code == 0 and "keeps yours: azure-pipelines.yml" in out, out
    assert "scripts/pk.py ci run" in (project / ".gitlab-ci.yml").read_text() and not (project / ".github").exists()
    assert pk("eject", "--yes", cwd=project)[0] == 0
    assert {path.name: path.read_bytes() for path in project.iterdir() if path.is_file()} == before
    # a new project's go too: what they run is gone
    assert pk("new", "rocket", "--no-git", "--deps=none", "--ci=gitlab,github,azure")[0] == 0
    project = tmp_path / "rocket"
    code, out = pk("eject", "--yes", cwd=project)
    assert code == 0, out
    assert not [path for files in cihost.FILES.values() for path, _kept in files if (project / path).exists()]


# A job of a project on a shared kit installs that kit, with no version to say
def test_the_shared_kit_of_a_project(pk, tmp_path, monkeypatch):
    assert pk("new", "rocket", "--no-git", "--deps=none", "--kit=shared", "--ci=gitlab")[0] == 0
    project = tmp_path / "rocket"
    code, out = pk("kit", "install", cwd=project)
    assert code == 0 and "already installed" in out, out
    conf = project / ".pk/kit.conf"
    conf.write_text(re.sub(r"^(\s*kit\s*=\s*)\S+", r"\g<1>0.1.0", conf.read_text(), flags=re.MULTILINE))
    monkeypatch.setenv("PK_KIT_INDEX", "http://127.0.0.1:9/none")
    code, out = pk("kit", "install", cwd=project)
    assert code == 1 and "downloading QCDX 0.1.0" in out, out
