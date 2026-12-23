"""'pk new --tree', 'pk tree apply', 'pk tree reset' and 'pk sync' on projects
whose parts live somewhere else than the classic tree."""

import os
import re
import shutil
import subprocess
import sys

import pytest
from conftest import ROOT, requires_git

MINIMAL_ROOT = sorted([".clang-format", ".clang-tidy", ".gitattributes", ".github", ".gitignore", ".pk",
                       "AGENTS.md", "CMakeLists.txt", "CMakePresets.json", "README.md", "apps", "conan.lock",
                       "conanfile.py", "deps.json", "include", "src", "tests"])


def project_pk(project, *args, scripts="scripts", env_dir=None):
    """Run the project's own pk.py (as 'pk' does), wherever its tree puts it."""
    env = dict(os.environ, PK_SELF_NAME="pk")
    if env_dir is not None:
        env.update(GIT_CONFIG_GLOBAL=str(env_dir / "gitconfig"), PK_HOME=str(env_dir / "pk-home"))
    env.pop("PK_REPO_ROOT", None)
    result = subprocess.run([sys.executable, str(project / scripts / "pk.py"), *args], cwd=str(project), env=env,
                            capture_output=True, text=True, stdin=subprocess.DEVNULL)
    return result.returncode, result.stdout + result.stderr


def files(root):
    """The project's own: not what a build, or a failed command for 'pk fix', leaves in build/."""
    found = {}
    for path in sorted(root.rglob("*")):
        relative = path.relative_to(root).as_posix()
        if path.is_file() and ".git/" not in relative + "/" and "__pycache__" not in relative and \
                not relative.startswith("build/"):
            found[relative] = path.read_bytes()
    return found


# pk new --tree=minimal makes the right tree and points everything at it
def test_new_minimal_tree(pk, tmp_path):
    code, out = pk("new", "probe", "--no-git", "--tree=minimal")
    assert code == 0, out
    assert "still name" not in out
    project = tmp_path / "probe"
    assert sorted(os.listdir(project)) == MINIMAL_ROOT
    assert sorted(os.listdir(project / ".pk")) == ["cmake", "profiles", "projectkit", "scripts", "settings",
                                                   "sync-base.zip", "toolchains", "tree.conf"]
    assert (project / ".pk/settings/pk/upstream.conf").is_file()
    cmake = (project / "CMakeLists.txt").read_text()
    assert '"${CMAKE_CURRENT_LIST_DIR}/.pk/projectkit"' in cmake
    assert "add_subdirectory(tools)" not in cmake and "pk_require_host_tools" not in cmake
    recipe = (project / "conanfile.py").read_text()
    for entry in ('".pk/tree.conf"', '".pk/projectkit/*"', '".pk/cmake/*"', '"src/*"', '"tests/*"'):
        assert entry in recipe, entry
    assert '"tools/*"' not in recipe
    profile = (project / ".pk/profiles/x86_64-mingw-w64").read_text()
    assert 'os.path.join(profile_dir, "..", "toolchains", "x86_64-mingw-w64.cmake")' in profile
    assert "next:" in out and "pk tree" in out

    code, out = project_pk(project, "tree", "check", scripts=".pk/scripts")
    assert code == 0 and "matches the files" in out, out
    code, out = pk("--version", cwd=project / "src")
    version = (ROOT / "cmake/projectkit/VERSION").read_text().strip()
    assert f"kit {version} in" in out, out


# --omit alone leaves the parts out and keeps the classic paths
def test_new_with_only_omissions_keeps_classic_paths(pk, tmp_path):
    code, out = pk("new", "probe", "--no-git", "--omit=tools,clangd")
    assert code == 0, out
    project = tmp_path / "probe"
    assert not (project / "tools").exists() and not (project / ".clangd").exists()
    assert (project / "cmake/projectkit/VERSION").is_file()
    assert "omit         = tools clangd" in (project / ".pk/tree.conf").read_text()
    assert "add_subdirectory(tools)" not in (project / "CMakeLists.txt").read_text()


# pk new refuses a broken tree before creating any files
def test_new_refuses_a_broken_tree_before_creating_anything(pk, tmp_path):
    (tmp_path / "bad.tree").write_text("demo/\n|-- src/  <sources>\n")
    code, out = pk("new", "probe", "--tree=bad.tree")
    assert code == 1 and "<kit> is missing" in out
    assert not (tmp_path / "probe").exists()
    code, out = pk("new", "probe", "--omit=kit")
    assert code == 1 and ("cannot be left out" in out or "not a part" in out)
    assert not (tmp_path / "probe").exists()


# pk new works with a user tree and with a drawing file
def test_new_from_a_user_tree_and_a_drawing(pk, tmp_path):
    trees = tmp_path / "pk-home" / "trees"
    trees.mkdir(parents=True)
    (trees / "mine.conf").write_text("profiles = conan/profiles\nomit = pre-commit\n")
    code, out = pk("new", "one", "--no-git", "--tree=mine")
    assert code == 0, out
    assert (tmp_path / "one/conan/profiles/native").is_file()

    code, drawing = pk("tree", "minimal")
    assert code == 0 and "<kit>" in drawing
    drawing = drawing.replace("|-- src/ ", "|-- code/\n|   `-- src/ ")
    (tmp_path / "my.tree").write_text(drawing)
    code, out = pk("new", "two", "--no-git", "--tree=my.tree")
    assert code == 0, out
    assert (tmp_path / "two/code/src/two/core.cpp").is_file()
    assert "add_subdirectory(code/src)" in (tmp_path / "two/CMakeLists.txt").read_text()


# pk tree lists the available trees
def test_global_tree_lists_the_trees(pk):
    code, out = pk("tree")
    assert code == 0 and "classic" in out and "minimal" in out


# pk tree apply gives the same files as pk new with that tree
@requires_git
def test_apply_is_the_same_as_new(pk, tmp_path):
    assert pk("new", "probe")[0] == 0
    project = tmp_path / "probe"
    code, out = project_pk(project, "tree", "apply", "minimal", "--yes", env_dir=tmp_path)
    assert code == 0, out
    assert "committed" in out
    assert subprocess.run(["git", "status", "--porcelain"], cwd=str(project), capture_output=True,
                          text=True).stdout == ""
    assert pk("new", "probe", "fresh", "--no-git", "--tree=minimal")[0] == 0
    applied, fresh = files(project), files(tmp_path / "fresh")
    fresh.pop(".pk/sync-base.zip")  # no git: pk sync's base
    differ = sorted(k for k in set(applied) | set(fresh) if applied.get(k) != fresh.get(k))
    assert differ == [], differ


# Going minimal and back to classic only loses the omitted parts
@requires_git
def test_apply_round_trip(pk, tmp_path):
    assert pk("new", "probe")[0] == 0
    project = tmp_path / "probe"
    before = files(project)
    assert project_pk(project, "tree", "apply", "minimal", "--yes", env_dir=tmp_path)[0] == 0
    code, out = project_pk(project, "tree", "apply", "classic", "--yes", scripts=".pk/scripts", env_dir=tmp_path)
    assert code == 1 and "cannot bring its files back" in out
    assert "fix  pk tree apply classic --omit=clangd,pre-commit,tools" in out, out
    code, out = project_pk(project, "tree", "apply", "classic", "--omit=tools,clangd,pre-commit", "--yes",
                           scripts=".pk/scripts", env_dir=tmp_path)
    assert code == 0, out
    after = files(project)
    gone = {k for k in before if k not in after}
    assert gone == {".clangd", ".pre-commit-config.yaml", "tools/CMakeLists.txt", "tools/codegen.cpp"}
    changed = sorted(k for k in after if before.get(k) != after[k])
    assert changed == [".pk/tree.conf", "CMakeLists.txt", "README.md", "conanfile.py"], changed


# A broken tree changes nothing and pk tree reset fixes it
@requires_git
def test_a_broken_tree_changes_nothing_and_reset_brings_it_back(pk, tmp_path):
    assert pk("new", "probe", "--tree=minimal")[0] == 0
    project = tmp_path / "probe"
    code, out = project_pk(project, "tree", "draw", scripts=".pk/scripts", env_dir=tmp_path)
    assert code == 0, out
    drawing = project / ".pk/tree.txt"
    good = drawing.read_text()
    drawing.write_text(good.replace("<kit>", "<kitt>"))
    before = files(project)
    code, out = project_pk(project, "tree", "apply", ".pk/tree.txt", "--yes", scripts=".pk/scripts",
                           env_dir=tmp_path)
    assert code == 1 and "nothing changed" in out and "<kitt>" in out
    assert files(project) == before
    assert project_pk(project, "tree", "reset", scripts=".pk/scripts", env_dir=tmp_path)[0] == 0
    assert drawing.read_text() == good

    conf = project / ".pk/tree.conf"
    conf.write_text(conf.read_text().replace(".pk/profiles", "nowhere"))
    code, out = project_pk(project, "status", scripts=".pk/scripts", env_dir=tmp_path)
    assert code == 2 and "pk tree reset" in out
    code, out = project_pk(project, "tree", "reset", scripts=".pk/scripts", env_dir=tmp_path)
    assert code == 0 and "committed tree.conf" in out, out
    assert project_pk(project, "tree", "check", scripts=".pk/scripts", env_dir=tmp_path)[0] == 0


@pytest.fixture
def upstream(tmp_path):
    """A repository with this checkout's kit as commit A: (its folder, git)."""
    folder = tmp_path / "upstream"
    for relative in ("cmake/projectkit", "scripts", ".github/actions/pk-setup"):
        source = ROOT / relative
        if source.is_dir():
            shutil.copytree(source, folder / relative, ignore=shutil.ignore_patterns("__pycache__"))
    env = dict(os.environ, GIT_CONFIG_GLOBAL=str(tmp_path / "gitconfig"))

    def git(*args, cwd=folder, given=None):
        result = subprocess.run(["git", *args], cwd=str(cwd), env=env, input=given, capture_output=True)
        assert result.returncode == 0, f"git {args[0]}: " + result.stderr.decode("utf-8", "replace")

    git("init", "-q", "-b", "main")
    git("add", "-A")
    git("commit", "-q", "-m", "A")
    return folder, git


# pk sync updates a kit that lives in .pk/
@requires_git
def test_sync_follows_the_tree(pk, tmp_path, upstream):
    """QCDX keeps the classic tree; a kit that lives in .pk/ still syncs."""
    upstream, git = upstream
    assert pk("new", "probe", "--tree=minimal")[0] == 0
    project = tmp_path / "probe"

    with open(upstream / "cmake/projectkit/Layout.cmake", "a") as file:
        file.write("# B\n")
    (upstream / "cmake/projectkit/NEW.md").write_text("B\n")
    git("add", "-A")
    git("commit", "-q", "-m", "B")
    code, out = project_pk(project, "sync", f"--from={upstream}", "--branch=main", scripts=".pk/scripts",
                           env_dir=tmp_path)
    assert code == 0, out
    assert (project / ".pk/projectkit/Layout.cmake").read_text().endswith("# B\n")
    assert (project / ".pk/projectkit/NEW.md").is_file()
    assert not (project / "cmake").exists()


# After a commit or a fetch git packs the repository in the background, and on Windows the next command fails on it
# now and then: not after pk's own
@requires_git
def test_nothing_is_packed_in_the_background(pk, tmp_path, upstream, monkeypatch):
    upstream, git = upstream
    (tmp_path / "gitconfig").write_text("[user]\n\tname = T\n\temail = t@t\n")
    monkeypatch.setenv("GIT_TRACE", str(tmp_path / "trace.txt"))
    assert pk("new", "probe")[0] == 0
    (upstream / "cmake/projectkit/NEW.md").write_text("B\n")
    git("add", "-A")
    git("commit", "-q", "-m", "B")
    code, out = project_pk(tmp_path / "probe", "sync", f"--from={upstream}", "--branch=main", env_dir=tmp_path)
    assert code == 0, out
    code, out = project_pk(tmp_path / "probe", "tree", "apply", "minimal", "--yes", env_dir=tmp_path)
    assert code == 0 and "committed" in out, out
    trace = (tmp_path / "trace.txt").read_text(encoding="utf-8", errors="replace")
    assert trace.count("built-in: git commit") == 3 and "built-in: git fetch" in trace
    assert not re.search(r"git (maintenance run|gc) .*--auto", trace)


# A kit of a commit that was never pushed, with changes of its own: the nearest commit is its base
@requires_git
def test_sync_finds_the_base(pk, tmp_path, upstream, monkeypatch):
    upstream, git = upstream
    assert pk("new", "probe")[0] == 0
    project = tmp_path / "probe"
    with open(project / "cmake/projectkit/Layout.cmake", "a") as file:
        file.write("# mine\n")
    git("commit", "-q", "-a", "-m", "mine", cwd=project)
    # thirty more commits in the upstream, by one git
    content, commits = (upstream / "cmake/projectkit/Layout.cmake").read_bytes(), b""
    for number in range(2, 32):
        content += b"# %d\n" % number * number
        commits += b"commit refs/heads/main\ncommitter T <t@t> %d +0000\ndata %d\nA%d\n%s" % (
            2000000000 + number, len(b"A%d" % number), number, b"from refs/heads/main^0\n" if number == 2 else b"")
        commits += b"M 100644 inline cmake/projectkit/Layout.cmake\ndata %d\n%s\n" % (len(content), content)
    git("fast-import", "--quiet", given=commits)

    monkeypatch.setenv("GIT_TRACE", str(tmp_path / "trace.txt"))
    code, out = project_pk(project, "sync", "-n", f"--from={upstream}", "--branch=main", env_dir=tmp_path)
    assert code == 0 and re.search(r"base: \w+ A$", out, re.MULTILINE), out
    assert "1 line of the kit here differs" in out and "cmake/projectkit/Layout.cmake" in out
    # not three processes for every commit and path: Windows takes its time to start each one
    trace = (tmp_path / "trace.txt").read_text()
    assert trace.count("built-in: git cat-file") < 10 and trace.count("built-in: git diff --numstat") <= 31
