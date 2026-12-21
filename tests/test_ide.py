"""'pk ide' and 'pk new --ide': the files VS Code and Visual Studio need, kept
apart from the user's own entries in them."""

import json
import subprocess

from conftest import requires_git
from test_tree_apply import project_pk


def read(project, path):
    return json.loads((project / path).read_text(encoding="utf-8"))


def names(project, path, inner, key):
    return [entry[key] for entry in read(project, path)[inner]]


# pk new --ide writes VS Code's and Visual Studio's files, and git keeps them
@requires_git
def test_new_with_ide(pk, tmp_path):
    code, out = pk("new", "probe", "--ide=vscode,vs")
    assert code == 0, out
    assert "ide: vscode, vs" in out
    project = tmp_path / "probe"
    tracked = subprocess.run(["git", "ls-files", ".vscode", ".vs"], cwd=project, capture_output=True,
                             text=True).stdout.split()
    assert sorted(tracked) == [".vs/launch.vs.json", ".vscode/extensions.json", ".vscode/launch.json",
                               ".vscode/settings.json", ".vscode/tasks.json"]
    ignore = (project / ".gitignore").read_text()
    assert "\n.vscode/*\n!.vscode/settings.json\n" in ignore and "\n.vs/*\n!.vs/launch.vs.json\n" in ignore
    assert "\n.vscode/\n" not in ignore

    settings = read(project, ".vscode/settings.json")
    assert settings["cmake.useCMakePresets"] == "always" and settings["cmake.configureOnOpen"] is False
    tasks = read(project, ".vscode/tasks.json")["tasks"]
    build = tasks[0]
    assert build["label"] == "pk: build" and build["group"] == {"kind": "build", "isDefault": True}
    assert build["command"] == "python3" and build["windows"] == {"command": "python"}
    assert build["args"] == ["${workspaceFolder}/scripts/pk.py", "build"]
    assert build["problemMatcher"] == ["$gcc"]
    launch = read(project, ".vscode/launch.json")["configurations"]
    assert [c["name"] for c in launch] == ["pk: probe"]
    assert launch[0]["type"] == "cppdbg" and launch[0]["program"] == "${workspaceFolder}/build/native-debug/bin/probe"
    assert launch[0]["windows"]["program"].endswith("/bin/probe.exe") and launch[0]["osx"] == {"MIMode": "lldb"}
    assert launch[0]["preLaunchTask"] == "pk: build"
    assert "llvm-vs-code-extensions.vscode-clangd" in read(project, ".vscode/extensions.json")["recommendations"]
    vs = read(project, ".vs/launch.vs.json")
    assert vs["version"] == "0.2.1" and vs["configurations"][0]["projectTarget"] == "probe.exe"

    code, out = project_pk(project, "ide")
    assert code == 0 and "vscode  files" in out and "clion   ready" in out, out
    assert "build/native-debug/probe.xcodeproj" in out


# pk new --ide refuses an IDE it doesn't know, before making anything
def test_new_unknown_ide(pk, tmp_path):
    code, out = pk("new", "probe", "--no-git", "--ide=vim")
    assert code != 0 and "no IDE 'vim'" in out, out
    assert not (tmp_path / "probe").exists()


# update keeps the user's entries and settings, and follows the apps
def test_update_keeps_the_users_entries(pk, tmp_path):
    assert pk("new", "probe", "--no-git")[0] == 0
    project = tmp_path / "probe"
    code, out = project_pk(project, "ide", "add", "code")
    assert code == 0 and "wrote .vscode/tasks.json" in out, out

    launch = read(project, ".vscode/launch.json")
    launch["configurations"].insert(0, {"name": "attach", "type": "cppdbg", "request": "attach"})
    (project / ".vscode/launch.json").write_text(json.dumps(launch, indent=2))
    settings = read(project, ".vscode/settings.json")
    settings["editor.tabSize"] = 4
    (project / ".vscode/settings.json").write_text(json.dumps(settings, indent=2))
    tasks = read(project, ".vscode/tasks.json")
    tasks["tasks"].append({"label": "lint", "type": "shell", "command": "make lint"})
    (project / ".vscode/tasks.json").write_text(json.dumps(tasks, indent=2))

    (project / "apps" / "second").mkdir()
    code, out = project_pk(project, "ide", "update")
    assert code == 0, out
    assert names(project, ".vscode/launch.json", "configurations", "name") == ["attach", "pk: probe", "pk: second"]
    assert read(project, ".vscode/settings.json")["editor.tabSize"] == 4
    assert names(project, ".vscode/tasks.json", "tasks", "label")[-1] == "lint"

    (project / "apps" / "second").rmdir()
    assert project_pk(project, "ide", "update")[0] == 0
    assert names(project, ".vscode/launch.json", "configurations", "name") == ["attach", "pk: probe"]
    code, out = project_pk(project, "ide", "update")
    assert code == 0 and "up to date" in out, out


# remove takes out only what pk wrote; a file left empty goes
def test_remove(pk, tmp_path):
    assert pk("new", "probe", "--no-git")[0] == 0
    project = tmp_path / "probe"
    assert project_pk(project, "ide", "add", "vscode", "vs")[0] == 0
    settings = read(project, ".vscode/settings.json")
    settings["editor.tabSize"] = 4
    (project / ".vscode/settings.json").write_text(json.dumps(settings))

    code, out = project_pk(project, "ide", "remove", "vscode", "vs")
    assert code == 0, out
    assert sorted(p.name for p in (project / ".vscode").iterdir()) == ["settings.json"]
    assert read(project, ".vscode/settings.json") == {"editor.tabSize": 4}
    assert not (project / ".vs/launch.vs.json").exists()


# a file with comments is left alone, with a message saying why
def test_jsonc_is_left_alone(pk, tmp_path):
    assert pk("new", "probe", "--no-git")[0] == 0
    project = tmp_path / "probe"
    (project / ".vscode").mkdir()
    text = '{\n  // mine\n  "editor.tabSize": 4,\n}\n'
    (project / ".vscode/settings.json").write_text(text)
    code, out = project_pk(project, "ide", "add", "vscode")
    assert code == 1 and "not plain JSON" in out, out
    assert (project / ".vscode/settings.json").read_text() == text


# a project on MSVC gets Visual Studio's debugger and problem matcher
def test_msvc_project(pk, tmp_path):
    assert pk("new", "probe", "--no-git")[0] == 0
    project = tmp_path / "probe"
    conf = project / "scripts/helpers/pk/pk.conf"
    conf.write_text("PK_TOOLCHAIN=msvc\n")
    assert project_pk(project, "ide", "add", "vscode")[0] == 0
    launch = read(project, ".vscode/launch.json")["configurations"][0]
    assert launch["type"] == "cppvsdbg" and launch["program"].endswith("/bin/probe.exe")
    assert read(project, ".vscode/tasks.json")["tasks"][0]["problemMatcher"] == ["$msCompile"]


# pk tree apply moves pk.py, and the tasks follow it in the same commit
@requires_git
def test_tree_apply_updates_the_tasks(pk, tmp_path):
    assert pk("new", "probe", "--ide=vscode")[0] == 0
    project = tmp_path / "probe"
    code, out = project_pk(project, "tree", "apply", "minimal", "--yes", env_dir=tmp_path)
    assert code == 0 and "committed: pk tree: minimal" in out, out
    assert read(project, ".vscode/tasks.json")["tasks"][0]["args"][0] == "${workspaceFolder}/.pk/scripts/pk.py"
    status = subprocess.run(["git", "status", "--porcelain"], cwd=project, capture_output=True, text=True).stdout
    assert ".vscode" not in status, status
