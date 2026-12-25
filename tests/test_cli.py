from conftest import requires_cmake

from qcdx import __version__, cli


# pk --version prints the QCDX version
def test_version(pk):
    code, out = pk("--version")
    assert code == 0 and out.startswith(f"QCDX {__version__}")


# pk runs outside a project but refuses project commands like build
def test_outside_a_project(pk, tmp_path):
    assert pk()[0] == 0
    code, out = pk("build")
    assert code == 2 and "pk new NAME" in out and f"there is none in {tmp_path} or above" in out


# pk hands commands to the project's own pk.py, even from a subfolder
def test_delegates_inside_a_project(pk, tmp_path):
    assert pk("new", "probe", "--no-git")[0] == 0
    code, out = pk("help", cwd=tmp_path / "probe" / "src")
    assert code == 0 and "install and ship" in out
    code, out = pk("--version", cwd=tmp_path / "probe")
    assert f"kit {__version__}" in out


# A folder only counts as a project when it has CMakePresets.json
def test_find_project_needs_presets(tmp_path):
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "pk.py").write_text("")
    assert cli.find_project(tmp_path) is None
    (tmp_path / "CMakePresets.json").write_text("{}")
    assert cli.find_project(tmp_path / "scripts") == tmp_path


# pk cmake-dir points at a folder with the QCDX CMake package
@requires_cmake
def test_cmake_dir_is_a_package(pk):
    code, out = pk("cmake-dir")
    assert code == 0
    from pathlib import Path

    folder = Path(out.strip())
    assert (folder / "QCDXConfig.cmake").is_file()
    assert (folder / "projectkit" / "ProjectKit.cmake").is_file()


# Messages name the command pk was run as: pk, or pk_dev for an editable install
def test_self_name(monkeypatch):
    from qcdx import cli

    for argv0, name in (("/usr/bin/pk", "pk"), ("C:\\pipx\\pk_dev.exe", "pk_dev"), ("pk.pyz", "pk"),
                        ("/x/qcdx_dev", "qcdx_dev"), ("/x/__main__.py", "pk")):
        monkeypatch.setattr(cli.sys, "argv", [argv0])
        assert cli.self_name() == name, argv0


# What people type instead of what pk calls it: the right command is offered, and never one that deletes
def test_slips_of_the_tongue(pk, tmp_path):
    assert pk("new", "rocket", "--no-git", "--deps=none")[0] == 0
    project = tmp_path / "rocket"
    for typed, fix in (
            ("build --release", "pk build release"), ("build --relase", "pk build release"),
            ("build debug release", "pk build debug && pk build release"), ("build --revbose", "pk build --verbose"),
            ("biuld", "pk build"), ("rnu", "pk run"), ("remove", "pk dep rm NAME"), ("compile", "pk build"),
            ("conifg", "pk config"), ("clean build/native-release", "'pk help clean'"),
            ("clean -- build/native-release", "'pk help clean'"), ("test realease", "pk test release")):
        code, out = pk(*typed.split(), cwd=project)
        assert code == 2 and fix in out and "--reset" not in out, f"{typed}\n{out}"
    for typed in ("uninstall", "delete", "remove"):
        out = pk(typed, cwd=project)[1]
        assert "pk install " not in out and "pk rename" not in out and "pk release" not in out, out
    code, out = pk("clean", "release", cwd=project)
    assert code == 0 and "there is no build/native-release" in out
    for topic in ("kit", "config", "new", "adopt", "eject"):
        code, out = pk("help", topic, cwd=project)
        assert code == 0 and f"usage: pk {topic}" in out, out


# 'pk fix' works on the command that failed last, whichever it was
def test_fix_knows_the_last_error(pk, tmp_path):
    assert pk("new", "rocket", "--no-git", "--deps=none")[0] == 0
    project = tmp_path / "rocket"
    for typed, code in (("build --relase", "PK102"), ("dep add nosuch", "PK410"), ("tree apply nosuch", "PK900"),
                        ("rename Bad--Name", "PK901"), ("kit pull nope", "PK209"), ("ide add nope", "PK105"),
                        ("add lib test", "PK910")):
        assert pk(*typed.split(), cwd=project)[0] != 0
        assert f"[{code}]" in pk("fix", "-n", cwd=project)[1], typed
        assert pk("status", cwd=project)[0] == 0
        assert f"{code}: " in pk("explain", cwd=project)[1], typed
    assert pk("verify", "nope", cwd=project)[0] != 0  # prints its own words, and an older error isn't the last one
    assert "nothing to fix" in pk("fix", cwd=project)[1]


# A filter that no test's name has is a mistake, not a success
@requires_cmake
def test_a_filter_that_matches_nothing(pk, tmp_path):
    assert pk("new", "rocket", "--no-git", "--deps=none")[0] == 0
    project = tmp_path / "rocket"
    assert pk("test", cwd=project)[0] == 0
    code, out = pk("test", "-R", "nosuch", cwd=project)
    assert code == 1 and "no test matches -R nosuch" in out, out
    code, out = pk("test", "--", "-N", cwd=project)
    assert code == 0 and "Test #1: rocket_tests" in out, out
