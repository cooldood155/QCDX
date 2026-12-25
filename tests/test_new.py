import os
import re
import shutil
import subprocess
import sys

import pytest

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
    assert pk("new", "my project", "--no-git")[0] == 1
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
    answers = "Bad Name\nrocket\n\n\n2\n2\n\nfetch\n3\n\ngitlab\n\n17\nclass\nacme::rocket\nMIT\nA rocket\n"
    result = subprocess.run([sys.executable, "-m", "qcdx", "new", "--no-git"], cwd=str(tmp_path), env=env,
                            input=answers, capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
    project = tmp_path / "rocket"
    assert (project / ".pk" / "tree.conf").is_file()
    assert (project / "src" / "core.cpp").is_file() and (project / "app" / "main.cpp").is_file()  # layout 2, single
    assert '"manager": "fetch"' in (project / "deps.json").read_text()
    assert "FRAMEWORK doctest" in (project / "tests" / "CMakeLists.txt").read_text()
    assert "&:compiler.cstd=17" in next(project.rglob("standards")).read_text()
    recipe = (project / "conanfile.py").read_text()
    assert 'license = "MIT"' in recipe and 'description = "A rocket"' in recipe
    assert "namespace acme::rocket {" in (project / "src" / "core.cpp").read_text()
    assert (project / ".gitlab-ci.yml").is_file() and not (project / ".github").exists()

    # A . keeps the defaults of the questions that would come
    result = subprocess.run([sys.executable, "-m", "qcdx", "new", "--no-git"], cwd=str(tmp_path), env=env,
                            input="comet\n\n\n2\n.\n", capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
    assert (tmp_path / "comet" / ".pk" / "tree.conf").is_file() and "package manager" not in result.stdout
    assert (tmp_path / "comet" / "src" / "comet" / "core.cpp").is_file()

    # An application has no tests to ask about, and is right in src/ when no layout is chosen
    result = subprocess.run([sys.executable, "-m", "qcdx", "new", "--no-git"], cwd=str(tmp_path), env=env,
                            input="tail\napp\nc\n\n\n\n\n2\n.\n", capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
    assert (tmp_path / "tail" / "src" / "main.c").is_file() and "test framework" not in result.stdout
    assert '"generator": "Unix Makefiles"' in (tmp_path / "tail" / "CMakePresets.json").read_text()


# The wizard looks at the folder with the name, not after its last question
def test_new_wizard_with_a_folder_that_is_there(tmp_path):
    (tmp_path / "rocket").mkdir()
    (tmp_path / "rocket" / "mine.txt").write_text("mine\n")
    env = dict(os.environ, PYTHONPATH=str(ROOT / "src"), PK_HOME=str(tmp_path / "pk-home"), PK_INTERACTIVE="1")
    result = subprocess.run([sys.executable, "-m", "qcdx", "new", "--no-git"], cwd=str(tmp_path), env=env,
                            input="rocket\nrocket2\n" + "\n" * 11, capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
    said = result.stdout.replace("\n", " ")
    assert "rocket exists and is not empty project name" in said.replace("  ", " "), said
    assert (tmp_path / "rocket2" / "CMakeLists.txt").is_file()


# Without a terminal, a missing NAME is still an error (scripts and CI never hang)
def test_new_without_name_is_an_error(pk):
    code, out = pk("new", "--no-git")
    assert code == 2 and "missing NAME" in out


# --force in a folder with files of yours: none is lost or changed, also when the project can't be made
def test_force_keeps_your_files(pk, tmp_path):
    mine = tmp_path / "mine"
    (mine / "docs").mkdir(parents=True)
    yours = {"README.md": "my notes on qcdx\n", "CMakeLists.txt": "project(old)\n", "docs/qcdx.txt": "qcdx\n",
             "src": "a file, not a folder\n"}
    for name, text in yours.items():
        (mine / name).write_text(text)
    code, out = pk("new", "mine", "--force", "--vcs=none", "--tests=nope")
    assert code != 0 and sorted(path.name for path in mine.iterdir()) == ["CMakeLists.txt", "README.md", "docs", "src"]
    code, out = pk("new", "mine", "--force", "--vcs=none", "--deps=none")
    assert code == 0 and "yours is kept as README.md.old" in out and "CMakeLists.txt.old" in out, out
    assert (mine / "README.md.old").read_text() == yours["README.md"]
    assert (mine / "CMakeLists.txt.old").read_text() == yours["CMakeLists.txt"]
    assert (mine / "src.old").read_text() == yours["src"] and (mine / "src" / "mine").is_dir()
    assert (mine / "docs" / "qcdx.txt").read_text() == "qcdx\n"
    assert "project(" in (mine / "CMakeLists.txt").read_text()
    assert pk("list", cwd=mine)[0] == 0
    assert not [path.name for path in tmp_path.iterdir() if path.name.startswith(".mine")]


# 'pk new app | head -1': nobody reads the rest, and the project is whole all the same
def test_new_finishes_without_a_reader(tmp_path):
    env = dict(os.environ, PYTHONPATH=str(ROOT / "src"), PK_HOME=str(tmp_path / "pk-home"))
    new = subprocess.Popen([sys.executable, "-m", "qcdx", "new", "rocket", "--vcs=none"], cwd=str(tmp_path), env=env,
                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    assert new.stdout.readline().startswith(b"pk new: rocket")
    new.stdout.close()
    assert new.wait(120) == 0
    project = tmp_path / "rocket"
    assert (project / "scripts" / "pk.py").is_file() and (project / ".pk").is_dir()

    rename = subprocess.Popen([sys.executable, "scripts/pk.py", "rename", "comet", "--yes"], cwd=str(project), env=env,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    rename.stdout.close()
    assert rename.wait(120) == 0
    assert (project / "src" / "comet").is_dir() and not (project / "src" / "rocket").exists()


# clang-format has nothing to say about a new project, whatever its name's length and place in the alphabet
@pytest.mark.skipif(shutil.which("clang-format") is None, reason="clang-format not installed")
@pytest.mark.parametrize("name", ["ab", "rocket", "zebra", "a_name_with_a_good_many_words_in_it_and_then_some"])
@pytest.mark.parametrize("flags", [[], ["--tests=gtest", "--tree=minimal", "--kit=shared"]])
def test_new_project_is_formatted(pk, tmp_path, name, flags):
    assert pk("new", name, "--no-git", *flags)[0] == 0
    code, out = pk("format", "--check", cwd=tmp_path / name)
    assert code == 0 and "are formatted" in out, out


# A clang-format too old for .clang-format, or a word in it none knows: said once, with what to do, not a list of
# files that "need formatting"
@pytest.mark.skipif(os.name == "nt", reason="a shell script for a clang-format")
def test_format_with_a_config_it_cannot_read(pk, tmp_path, monkeypatch):
    assert pk("new", "rocket", "--no-git")[0] == 0
    project = tmp_path / "rocket"
    fake = tmp_path / "clang-format"
    fake.write_text("#!/bin/sh\necho 'Ubuntu clang-format version 14.0.0-1ubuntu1.1'\n")
    fake.chmod(0o755)
    monkeypatch.setenv("PK_CLANG_FORMAT", str(fake))
    code, out = pk("format", "--check", cwd=project)
    assert code == 1 and "PK300" in out and "needs clang-format 16 or newer, and this one is 14.0" in out, out
    assert re.search(r"WARN +clang-format +14\.0 is older than \.clang-format needs", pk("doctor", cwd=project)[1])
    fake.write_text("#!/bin/sh\n[ \"$1\" = --version ] && echo 'clang-format version 19.1.7' && exit 0\n"
                    "echo \"$PWD/.clang-format:8:1: error: unknown key 'ColumLimit'\" >&2; exit 1\n")
    code, out = pk("format", cwd=project)
    assert code == 1 and "PK202" in out and ".clang-format line 8: unknown key 'ColumLimit'" in out, out


# README.md says what the project has: its tests, its package manager, its parts
def test_readme_follows_the_choices(pk, tmp_path):
    assert pk("new", "one", "--no-git", "--deps=none", "--tests=gtest", "--omit=apps,tools,release-ci")[0] == 0
    readme = (tmp_path / "one" / "README.md").read_text()
    assert "| GoogleTest tests |" in readme and "Conan 2.4+" not in readme and "install dependencies" not in readme
    for gone in ("pk run", "`apps/", "`tools/`", "## Releases", "debug the application", "Catch2"):
        assert gone not in readme, gone
    assert "## Documentation" in readme and "Created with [QCDX]" in readme
    assert "conan install" not in readme and "cmake --preset native-debug\ncmake --build" in readme
    assert pk("new", "two", "--no-git", "--deps=vcpkg", "--kit=shared", "--omit=tests")[0] == 0
    project = tmp_path / "two"
    readme = (project / "README.md").read_text()
    assert "Ninja, vcpkg, Python" in readme and "](cmake/projectkit" not in readme
    assert "as well (with `VCPKG_ROOT` set), from" in readme and "ctest" not in readme and "conan install" not in readme
    assert "/cmake/projectkit/docs/PK.md) |" in readme and "| `.pk/kit.conf`, `scripts/*.py` | the shared kit" in readme
    assert pk("kit", "vendor", cwd=project)[0] == 0
    readme = (project / "README.md").read_text()
    assert "[`PK.md`](cmake/projectkit/docs/PK.md)" in readme
    assert "| `cmake/projectkit/`, `scripts/*.py` | the kit, updated with `pk sync` |" in readme
