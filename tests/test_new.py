import re
import subprocess

from conftest import ROOT, requires_git

from qcdx import __version__


def files_mentioning(root, word):
    hits = []
    for path in root.rglob("*"):
        parts = set(path.relative_to(root).parts)
        # the kit and pk-setup are QCDX's own (pk-setup installs the qcdx package)
        if path.is_dir() or ".git" in parts or "projectkit" in parts or "pk-setup" in parts:
            continue
        if path.name == "upstream.conf" or path.name == "README.md":
            continue
        try:
            if word in path.read_text(encoding="utf-8").lower():
                hits.append(str(path.relative_to(root)))
        except UnicodeDecodeError:
            pass
    return hits


# pk new creates every file, renames everything and fills in the options
def test_new_project_is_renamed_and_complete(pk, tmp_path):
    code, out = pk("new", "rocket", "--no-git", "--description=Rocket sim", "--license=MIT",
                   "--author=Ada <ada@example.com>", "--url=https://example.com/rocket")
    assert code == 0, out
    project = tmp_path / "rocket"
    for relative in ("CMakeLists.txt", "CMakePresets.json", "conanfile.py", "deps.json", "conan.lock",
                     "include/rocket/core.hpp", "src/rocket/core.cpp", "apps/rocket/main.cpp",
                     "tests/rocket/tests_core.cpp",
                     "cmake/projectkit/VERSION", "scripts/pk.py", "scripts/release.py",
                     ".github/actions/pk-setup/action.yml", ".github/workflows/verify.yml",
                     ".gitignore", ".gitattributes", "README.md", "scripts/helpers/pk/upstream.conf"):
        assert (project / relative).exists(), relative
    assert files_mentioning(project, "qcdx") == []
    cmake = (project / "CMakeLists.txt").read_text()
    assert re.search(r"project\(rocket\s+VERSION\s+0\.0\.0", cmake)
    assert 'DESCRIPTION "Rocket sim"' in cmake
    recipe = (project / "conanfile.py").read_text()
    assert 'license = "MIT"' in recipe
    assert 'author = "Ada <ada@example.com>"' in recipe
    assert 'url = "https://example.com/rocket"' in recipe
    readme = (project / "README.md").read_text()
    assert readme.startswith("# rocket\n\nRocket sim\n")
    assert "Created with [QCDX]" in readme
    state = (project / "scripts/helpers/pk/upstream.conf").read_text()
    assert "url=https://github.com/cooldood155/QCDX.git" in state
    assert "`pipx install qcdx`" in readme
    action = ".github/actions/pk-setup/action.yml"
    assert (project / action).read_text() == (ROOT / action).read_text()


# The new project's kit is an exact copy of the source kit
def test_new_kit_is_identical_to_the_source_kit(pk, tmp_path):
    assert pk("new", "probe", "--no-git")[0] == 0
    project = tmp_path / "probe"
    for source in (ROOT / "cmake/projectkit").rglob("*"):
        if source.is_file() and "__pycache__" not in source.parts:
            copy = project / source.relative_to(ROOT)
            assert copy.read_bytes() == source.read_bytes(), str(copy)


# The description defaults to the project name
def test_new_default_description_is_the_name(pk, tmp_path):
    assert pk("new", "probe", "--no-git")[0] == 0
    assert 'DESCRIPTION "probe"' in (tmp_path / "probe/CMakeLists.txt").read_text()


# The recipe gets the git user as author and none of the template's identity
def test_new_keeps_nothing_of_the_template_recipe_identity(pk, tmp_path):
    assert pk("new", "probe", "--no-git")[0] == 0
    recipe = (tmp_path / "probe/conanfile.py").read_text()
    assert 'author = "Test User <test@example.com>"' in recipe
    assert not re.search(r"^\s*(url|license)\s*=", recipe, re.MULTILINE)
    assert "Reumann" not in recipe


# pk new makes the first commit
@requires_git
def test_new_makes_a_first_commit(pk, tmp_path):
    code, out = pk("new", "probe")
    assert code == 0, out
    log = subprocess.run(["git", "log", "--format=%s"], cwd=tmp_path / "probe", capture_output=True, text=True)
    assert log.stdout.strip() == f"Create probe with QCDX {__version__}"


# pk new refuses bad names, and non-empty folders unless --force
def test_new_refuses_bad_names_and_full_directories(pk, tmp_path):
    assert pk("new", "My-Project", "--no-git")[0] == 1
    (tmp_path / "taken").mkdir()
    (tmp_path / "taken" / "file.txt").write_text("x")
    assert pk("new", "probe", "taken", "--no-git")[0] == 1
    assert pk("new", "probe", "taken", "--no-git", "--force")[0] == 0


# --description and --version still apply when the name is qcdx
def test_new_with_the_template_name_still_applies_description_and_version(pk, tmp_path):
    code, out = pk("new", "qcdx", "--no-git", "--description=Template project built on ProjectKit",
                   "--version=0.3.0")
    assert code == 0, out
    cmake = (tmp_path / "qcdx/CMakeLists.txt").read_text()
    assert re.search(r"project\(qcdx\s+VERSION\s+0\.3\.0", cmake)
    assert 'DESCRIPTION "Template project built on ProjectKit"' in cmake
    assert 'description = "Template project built on ProjectKit"' in (tmp_path / "qcdx/conanfile.py").read_text()
    assert (tmp_path / "qcdx/include/qcdx/core.hpp").is_file()


# The scripts stay executable (skipped on Windows)
def test_new_keeps_scripts_executable(pk, tmp_path):
    import os

    if os.name == "nt":
        return
    assert pk("new", "probe", "--no-git")[0] == 0
    for relative in ("scripts/pk.py", "scripts/release.py", "cmake/projectkit/scripts/analyser_launcher.py"):
        assert os.access(tmp_path / "probe" / relative, os.X_OK), relative


# 'pk new' with no NAME on a terminal asks for everything; Enter keeps the defaults
def test_new_wizard(tmp_path):
    import os
    import sys

    env = dict(os.environ, PYTHONPATH=str(ROOT / "src"), PK_HOME=str(tmp_path / "pk-home"), PK_INTERACTIVE="1",
               GIT_CONFIG_GLOBAL=str(tmp_path / "gitconfig"))
    answers = "Bad Name\nrocket\n2\n\nfetch\n3\n\n\n17\nMIT\nA rocket\n"
    result = subprocess.run([sys.executable, "-m", "qcdx", "new", "--no-git"], cwd=str(tmp_path), env=env,
                            input=answers, capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
    project = tmp_path / "rocket"
    assert (project / ".pk" / "tree.conf").is_file()
    assert '"manager": "fetch"' in (project / "deps.json").read_text()
    assert "FRAMEWORK doctest" in (project / "tests" / "CMakeLists.txt").read_text()
    assert "&:compiler.cstd=17" in next(project.rglob("standards")).read_text()
    recipe = (project / "conanfile.py").read_text()
    assert 'license = "MIT"' in recipe and 'description = "A rocket"' in recipe


# Without a terminal, a missing NAME is still an error (scripts and CI never hang)
def test_new_without_name_is_an_error(pk):
    code, out = pk("new", "--no-git")
    assert code == 2 and "missing NAME" in out
