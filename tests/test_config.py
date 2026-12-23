import re

import pytest


def config_file(tmp_path):
    return tmp_path / "pk-home" / "config"


# Nothing is set until something is
def test_config_starts_empty(pk, tmp_path):
    code, out = pk("config")
    assert code == 0 and "nothing set yet" in out, out
    assert pk("config", "get", "new.tree")[0] == 1


# set, get, list and unset; the file keeps its comments
def test_config_set_get_unset(pk, tmp_path):
    assert pk("config", "set", "new.license", "MIT")[0] == 0
    assert pk("config", "set", "new.author", "Ada", "<ada@example.com>")[0] == 0
    code, out = pk("config", "get", "new.author")
    assert code == 0 and out.strip() == "Ada <ada@example.com>", out
    text = config_file(tmp_path).read_text(encoding="utf-8")
    assert text.startswith("#") and "new.license=MIT\n" in text
    code, out = pk("config", "list")
    assert code == 0 and re.search(r"new\.license\s+MIT", out), out
    assert pk("config", "unset", "new.license")[0] == 0
    assert "new.license" not in config_file(tmp_path).read_text(encoding="utf-8")
    assert config_file(tmp_path).read_text(encoding="utf-8").startswith("#")


# Unknown keys and wrong values are refused, with the key meant
def test_config_refuses_bad_input(pk, tmp_path):
    code, out = pk("config", "set", "new.tre", "minimal")
    assert code == 2 and "did you mean new.tree?" in out, out
    code, out = pk("config", "set", "new.cxx-std", "21")
    assert code == 2 and "PK906" in out, out
    code, out = pk("config", "set", "new.git", "maybe")
    assert code == 2, out
    assert not config_file(tmp_path).exists()


# pk new takes its defaults from the file, and flags win
def test_new_uses_the_defaults(pk, tmp_path):
    for key, value in (("new.license", "MIT"), ("new.url", "https://example.com/{name}"), ("new.git", "off"),
                       ("new.c-std", "17"), ("new.omit", "tools,clangd")):
        assert pk("config", "set", key, value)[0] == 0
    code, out = pk("new", "rocket", "--license=Apache-2.0")
    assert code == 0, out
    project = tmp_path / "rocket"
    recipe = (project / "conanfile.py").read_text(encoding="utf-8")
    assert 'license = "Apache-2.0"' in recipe
    assert 'url = "https://example.com/rocket"' in recipe
    assert not (project / ".git").exists()
    assert "&:compiler.cstd=17" in (project / "profiles" / "standards").read_text(encoding="utf-8")
    assert not (project / ".clangd").exists()
    assert not (project / "tools").exists()


# A broken config never stops pk new; it is skipped with a warning
def test_new_with_a_broken_config(pk, tmp_path):
    config_file(tmp_path).parent.mkdir(parents=True)
    config_file(tmp_path).write_text("new.cxx-std=99\nnew.license=MIT\n", encoding="utf-8")
    code, out = pk("new", "rocket", "--no-git")
    assert code == 0, out
    assert "new.cxx-std is one of" in out and "ignored" in out
    assert 'license = "MIT"' in (tmp_path / "rocket" / "conanfile.py").read_text(encoding="utf-8")


# pk config works inside a project too, as the global pk's
def test_config_inside_a_project(pk, tmp_path):
    assert pk("new", "rocket", "--no-git")[0] == 0
    code, out = pk("config", "path", cwd=tmp_path / "rocket")
    assert code == 0 and out.strip().endswith("config"), out


# A value nothing can use is refused where it is typed, not blamed on a flag by a later pk new
@pytest.mark.parametrize("key, value, good", [
    ("new.tree", "nosuch", "minimal"), ("new.kit", "nosuch", "shared"), ("new.omit", "tools,nosuch", "tools,.clangd"),
    ("new.generator", "nosuch", "make"), ("new.ide", "vscode,nosuch", "vscode,vs")])
def test_config_checks_the_value(pk, tmp_path, key, value, good):
    code, out = pk("config", "set", key, value)
    assert code == 2 and "PK906" in out and value in out, out
    code, out = pk("config", "set", key, good)
    assert code == 0 and f"{key}={good}" in out, out
    text = config_file(tmp_path).read_text(encoding="utf-8")
    config_file(tmp_path).write_text(text.replace(good, value), encoding="utf-8")
    code, out = pk("new", "rocket", "--no-git")
    assert code == 0 and f"warning: {config_file(tmp_path)}: {key}" in out and "ignored" in out, out


# A tree file is kept with its whole path, a compiler that isn't here is said to be missing
def test_config_values_of_this_machine(pk, tmp_path):
    (tmp_path / "mine.conf").write_text("tools = helpers\n")
    code, out = pk("config", "set", "new.tree", "mine.conf")
    assert code == 0 and f"new.tree={tmp_path / 'mine.conf'}" in out, out
    code, out = pk("config", "set", "build.toolchain", "nosuch-cc")
    assert code == 0 and "note: no C compiler 'nosuch-cc'" in out and "pk config unset build.toolchain" in out, out
    code, out = pk("config", "set", "new.kit", "0.4.9")
    assert code == 0, out
    code, out = pk("new", "rocket", "--no-git")
    assert code == 1 and "new.kit: kit '0.4.9' is not installed" in out and "--kit" not in out, out
