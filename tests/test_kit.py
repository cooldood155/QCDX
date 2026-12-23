"""Shared kits: the store (pklib/kits.py), 'pk kit', 'pk new --kit', and the
launchers and .pk/kit.cmake that find a shared kit."""

import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import zipfile

import pytest

from conftest import ROOT, requires_cmake

from qcdx import __version__

KIT = ROOT / "cmake" / "projectkit"


def load_kits():
    spec = importlib.util.spec_from_file_location("test_kits", str(KIT / "scripts" / "pklib" / "kits.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def kits(tmp_path, monkeypatch):
    monkeypatch.setenv("PK_HOME", str(tmp_path / "pk-home"))
    monkeypatch.delenv("PK_KITS", raising=False)
    return load_kits()


def store(tmp_path):
    return tmp_path / "pk-home" / "kits"


# -- the store --------------------------------------------------------------------

# A kit is a version (a stock kit) or a saved kit's name; other words are refused
def test_kit_names(kits):
    assert kits.is_version("0.5.0") and kits.is_version("1.0.0-rc.1")
    assert kits.kind_of("0.5.0") == "stock" and kits.kind_of("mykit") == "saved"
    assert kits.ref_problem("mykit") == "" and kits.ref_problem("0.5.0") == ""
    for bad in ("", "1bad", "a/b", "..", "shared", "x" * 70):
        assert kits.ref_problem(bad), bad


# PK_KITS moves the store; without it, it is $PK_HOME/kits
def test_store_location(kits, tmp_path, monkeypatch):
    assert kits.store() == str(store(tmp_path))
    monkeypatch.setenv("PK_KITS", str(tmp_path / "elsewhere"))
    assert kits.kit_dir("0.5.0") == str(tmp_path / "elsewhere" / "stock" / "0.5.0")
    assert kits.kit_dir("mine") == str(tmp_path / "elsewhere" / "saved" / "mine")


# A kit is stored whole, with a hash of its content that check() compares
def test_store_and_check(kits):
    path = kits.store_kit(str(ROOT), "9.9.9", {"origin": "test"}, force=False)
    assert kits.find("9.9.9") == path
    assert (os.path.isfile(os.path.join(path, "cmake", "projectkit", "ProjectKit.cmake")))
    assert os.path.isfile(os.path.join(path, "scripts", "pk.py"))
    assert os.path.isfile(os.path.join(path, ".github", "actions", "pk-setup", "action.yml"))
    assert os.path.isfile(os.path.join(path, "cmake", "QCDXConfig.cmake"))
    data = kits.read_manifest(path)
    assert data["kind"] == "stock" and data["origin"] == "test" and data["hash"] == kits.tree_hash(str(ROOT))
    assert kits.check(path) == []
    with open(os.path.join(path, "cmake", "projectkit", "Layout.cmake"), "a") as file:
        file.write("# changed\n")
    assert kits.check(path)
    with pytest.raises(kits.KitError):
        kits.store_kit(str(ROOT), "9.9.9", {}, force=False)


# Two pk's storing one kit: the second finds it there, and leaves it alone
def test_two_store_one_kit(kits, monkeypatch):
    replace, others = os.replace, []

    def another_pk_was_first(source, target):
        if ".new-" in str(source) and not others:
            others.append(shutil.copytree(source, target))
        return replace(source, target)

    monkeypatch.setattr(os, "replace", another_pk_was_first)
    path = kits.store_kit(str(ROOT), "9.9.9", {"origin": "test"})
    assert others == [path] and kits.check(path) == []
    assert os.listdir(os.path.dirname(path)) == ["9.9.9"]


# A kit that is still being copied, or was left half copied, is not a kit yet
def test_half_a_kit_is_not_listed(kits, monkeypatch):
    seen = []
    monkeypatch.setattr(kits, "write_manifest",
                        lambda kit, data: seen.append((os.path.basename(kit), kits.installed())))
    kits.store_kit(str(ROOT), "9.9.9", {})
    assert seen[0][0].startswith(".9.9.9.new-") and seen[0][1] == []


# Only kits that know about sharing (pklib/kits.py) can be shared
def test_shareable(kits, tmp_path):
    assert kits.shareable(str(KIT))
    old = tmp_path / "old" / "cmake" / "projectkit"
    shutil.copytree(KIT, old, ignore=shutil.ignore_patterns("kits.py", "__pycache__"))
    assert not kits.shareable(str(old))


# The kit a project runs: its own (None), or the shared one with pulled files over it
def test_locate_and_compose(kits, tmp_path):
    project = tmp_path / "p"
    project.mkdir()
    assert kits.locate(str(project)) is None
    kits.write_conf(str(project), "9.9.9")
    with pytest.raises(kits.KitError) as error:
        kits.locate(str(project))
    assert error.value.code == "PK206" and "pk kit install 9.9.9" in error.value.fixes[0]
    path = kits.store_kit(str(ROOT), "9.9.9", {}, force=False)
    assert kits.locate(str(project)) == os.path.join(path, "cmake", "projectkit")

    pulled = project / "cmake" / "projectkit" / "Layout.cmake"
    pulled.parent.mkdir(parents=True)
    pulled.write_text("# mine\n")
    composed = kits.locate(str(project))
    assert composed == str(project / "build" / "pk-kit")
    assert (project / "build" / "pk-kit" / "Layout.cmake").read_text() == "# mine\n"
    assert (project / "build" / "pk-kit" / "ProjectKit.cmake").is_file()
    stamp = (project / "build" / "pk-kit" / kits.STAMP).stat().st_mtime_ns
    assert kits.locate(str(project)) == composed  # nothing changed: not composed again
    assert (project / "build" / "pk-kit" / kits.STAMP).stat().st_mtime_ns == stamp
    pulled.write_text("# mine, again\n")
    kits.locate(str(project))
    assert (project / "build" / "pk-kit" / "Layout.cmake").read_text() == "# mine, again\n"


# The five launchers are the same file but for the module they run
def test_launchers_are_one_file():
    texts = {}
    for name in ("pk", "verify", "package", "release", "bootstrap"):
        text = (ROOT / "scripts" / f"{name}.py").read_text()
        for used, same in ((f"pklib.{name} of", "pklib.MODULE of"),
                           (f"from pklib import {name} ", "from pklib import MODULE "),
                           (f"exit({name}.main", "exit(MODULE.main")):
            assert used in text, (name, used)
            text = text.replace(used, same)
        texts[name] = text
    assert len(set(texts.values())) == 1


# The launchers and kits.py agree on what a stock kit's name looks like
def test_launcher_version_pattern_matches_kits(kits):
    text = (ROOT / "scripts" / "pk.py").read_text()
    assert kits._VERSION.pattern.replace("(?:", "(") + "$" in text


# -- pk kit -----------------------------------------------------------------------

# 'pk kit install' installs this QCDX's kit once; list, path, check and remove see it
def test_install_list_remove(pk, tmp_path):
    code, out = pk("kit", "install")
    assert code == 0 and f"installed kit {__version__}" in out
    code, out = pk("kit", "install")
    assert code == 0 and "already installed" in out
    code, out = pk("kit", "list", "--check")
    assert code == 0 and __version__ in out and "OK" in out
    code, out = pk("kit", "path", __version__)
    assert code == 0 and out.strip() == str(store(tmp_path) / "stock" / __version__)
    code, out = pk("kit", "remove", __version__)
    assert code == 1 and "PK302" in out  # asks, and there is no terminal
    code, out = pk("kit", "remove", __version__, "--yes")
    assert code == 0 and not (store(tmp_path) / "stock" / __version__).exists()


# A kit that changed in the store is caught
def test_check_finds_a_changed_kit(pk, tmp_path):
    assert pk("kit", "install")[0] == 0
    (store(tmp_path) / "stock" / __version__ / "cmake" / "projectkit" / "Layout.cmake").write_text("# no\n")
    code, out = pk("kit", "check")
    assert code == 1 and "PK212" in out and "BAD" in out


# A kit too old to share (no pklib/kits.py) is refused, from a folder or an archive
def test_old_kits_are_refused(pk, tmp_path):
    old = tmp_path / "old"
    (old / "cmake").mkdir(parents=True)
    shutil.copytree(KIT, old / "cmake" / "projectkit", ignore=shutil.ignore_patterns("kits.py", "__pycache__"))
    code, out = pk("kit", "install", "--from=" + str(old))
    assert code == 1 and "PK208" in out and "cannot be shared" in out
    archive = tmp_path / "old.zip"
    with zipfile.ZipFile(archive, "w") as zipped:
        for path in old.rglob("*"):
            if path.is_file():
                zipped.write(path, "qcdx-old/" + path.relative_to(old).as_posix())
    code, out = pk("kit", "install", "--from=" + str(archive), "--as=oldone")
    assert code == 1 and "PK208" in out


# An archive cannot write outside of where it is extracted
def test_archive_paths_are_checked(pk, tmp_path):
    archive = tmp_path / "evil.zip"
    with zipfile.ZipFile(archive, "w") as zipped:
        zipped.writestr("../outside.txt", "x")
    code, out = pk("kit", "import", str(archive))
    assert code == 1 and "outside itself" in out and not (tmp_path / "outside.txt").exists()


# 'pk kit install VERSION' downloads the wheel PyPI lists and checks its sha256
def test_install_a_release_from_an_index(pk, tmp_path, monkeypatch):
    import hashlib
    import http.server
    import threading

    wheel_root = tmp_path / "wheel"
    data = wheel_root / "qcdx" / "data" / "kit"
    (data / "cmake").mkdir(parents=True)
    shutil.copytree(KIT, data / "cmake" / "projectkit", ignore=shutil.ignore_patterns("__pycache__"))
    (data / "cmake" / "projectkit" / "VERSION").write_text("7.7.7\n")
    served = tmp_path / "served"
    served.mkdir()
    wheel = served / "qcdx-7.7.7-py3-none-any.whl"
    with zipfile.ZipFile(wheel, "w") as zipped:
        for path in wheel_root.rglob("*"):
            if path.is_file():
                zipped.write(path, path.relative_to(wheel_root).as_posix())
    digest = hashlib.sha256(wheel.read_bytes()).hexdigest()

    class Handler(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(served), **kwargs)

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        for sha, expected in (("0" * 64, 1), (digest, 0)):
            (served / "qcdx" / "7.7.7").mkdir(parents=True, exist_ok=True)
            (served / "qcdx" / "7.7.7" / "json").write_text(json.dumps({"urls": [
                {"filename": wheel.name, "url": f"{base}/{wheel.name}", "digests": {"sha256": sha}}]}))
            monkeypatch.setenv("PK_KIT_INDEX", base)
            code, out = pk("kit", "install", "7.7.7")
            assert code == expected, out
            if expected:
                assert "PK507" in out and not (store(tmp_path) / "stock" / "7.7.7").exists()
    finally:
        server.shutdown()
    assert (store(tmp_path) / "stock" / "7.7.7" / "cmake" / "projectkit" / "ProjectKit.cmake").is_file()


# -- a project on a shared kit -----------------------------------------------------

def new_shared(pk, tmp_path, name="probe", *flags):
    code, out = pk("new", name, "--no-git", "--kit=shared", *flags)
    assert code == 0, out
    return tmp_path / name


# 'pk new --kit=shared': no kit in the project, .pk/kit.conf and .pk/kit.cmake instead
def test_new_shared_project(pk, tmp_path):
    project = new_shared(pk, tmp_path)
    assert not (project / "cmake" / "projectkit").exists()
    assert f"kit = {__version__}" in (project / ".pk" / "kit.conf").read_text()
    assert (project / ".pk" / "kit.cmake").read_text() == (KIT / "templates" / "kit.cmake").read_text()
    cmake = (project / "CMakeLists.txt").read_text()
    assert 'include("${CMAKE_CURRENT_LIST_DIR}/.pk/kit.cmake")\nlist(APPEND CMAKE_MODULE_PATH\n  "${PK_KIT_DIR}"' \
        in cmake and "cmake/projectkit" not in cmake
    recipe = (project / "conanfile.py").read_text()
    assert '".pk/kit.conf"' in recipe and '".pk/kit.cmake"' in recipe
    assert (store(tmp_path) / "stock" / __version__).is_dir()
    code, out = pk("help", cwd=project)
    assert code == 0 and "install and ship" in out
    code, out = pk("--version", cwd=project)
    assert f"kit {__version__} (shared)" in out


# The project's own scripts/pk.py runs the shared kit too, without the global pk
def test_launcher_runs_the_shared_kit(pk, tmp_path):
    project = new_shared(pk, tmp_path)
    env = dict(os.environ, PK_HOME=str(tmp_path / "pk-home"))
    result = subprocess.run([sys.executable, str(project / "scripts" / "pk.py"), "list"], cwd=str(project),
                            env=env, capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
    env["PK_KITS"] = str(tmp_path / "empty")
    result = subprocess.run([sys.executable, str(project / "scripts" / "pk.py"), "list"], cwd=str(project),
                            env=env, capture_output=True, text=True)
    assert result.returncode == 2 and "PK206" in result.stderr and f"pk kit install {__version__}" in result.stderr


# share and vendor undo each other: the kit, CMakeLists.txt and the recipe are as they were
def test_share_and_vendor_round_trip(pk, tmp_path):
    assert pk("new", "probe", "--no-git")[0] == 0
    project = tmp_path / "probe"
    before = {name: (project / name).read_text() for name in ("CMakeLists.txt", "conanfile.py")}
    code, out = pk("kit", "share", cwd=project)
    assert code == 0 and "uses the shared kit" in out, out
    assert not (project / "cmake" / "projectkit").exists()
    code, out = pk("kit", "vendor", cwd=project)
    assert code == 0, out
    assert {name: (project / name).read_text() for name in before} == before
    assert sorted(p.name for p in (project / ".pk").iterdir()) == ["sync-base.zip"]  # no git: pk sync's base
    kits = load_kits()
    assert kits.files(str(project / "cmake" / "projectkit")) == kits.files(str(KIT))


# A changed kit is not shared without saying what happens to the changes
def test_share_asks_about_changes(pk, tmp_path):
    assert pk("new", "probe", "--no-git")[0] == 0
    project = tmp_path / "probe"
    layout = project / "cmake" / "projectkit" / "Layout.cmake"
    layout.write_text(layout.read_text() + "# mine\n")
    code, out = pk("kit", "share", cwd=project)
    assert code == 1 and "PK207" in out and "--keep" in out
    assert layout.is_file()  # nothing changed
    code, out = pk("kit", "share", "--keep", cwd=project)
    assert code == 0, out
    assert layout.read_text().endswith("# mine\n")
    assert sorted(p.name for p in (project / "cmake" / "projectkit").rglob("*") if p.is_file()) == ["Layout.cmake"]
    code, out = pk("kit", "diff", cwd=project)
    assert "+# mine" in out


# --save keeps the changed kit as a saved kit, and the project moves onto it
def test_share_save(pk, tmp_path):
    assert pk("new", "probe", "--no-git")[0] == 0
    project = tmp_path / "probe"
    layout = project / "cmake" / "projectkit" / "Layout.cmake"
    layout.write_text(layout.read_text() + "# mine\n")
    code, out = pk("kit", "share", "--save=mine", cwd=project)
    assert code == 0, out
    assert "kit = mine" in (project / ".pk" / "kit.conf").read_text()
    saved = store(tmp_path) / "saved" / "mine"
    assert (saved / "cmake" / "projectkit" / "Layout.cmake").read_text().endswith("# mine\n")
    assert json.loads((saved / "kit.json").read_text())["base"] == __version__
    code, out = pk("kit", "list")
    assert "mine" in out and f"from {__version__}" in out


# pull, diff, drop; dropping changed files needs --save or --discard
def test_pull_diff_drop(pk, tmp_path):
    project = new_shared(pk, tmp_path)
    code, out = pk("kit", "pull", "Layout.cmake", "scripts/pklib/names.py", cwd=project)
    assert code == 0 and "pulled 2 files" in out, out
    assert (project / "cmake" / "projectkit" / "scripts" / "pklib" / "names.py").is_file()
    code, out = pk("kit", "pull", "cmake/projectkit/NoSuch.cmake", cwd=project)
    assert code == 1 and "PK208" in out
    pulled = project / "cmake" / "projectkit" / "Layout.cmake"
    pulled.write_text(pulled.read_text() + "# mine\n")
    code, out = pk("kit", "pull", "Layout.cmake", cwd=project)
    assert code == 1 and "PK207" in out  # would lose the change
    code, out = pk("kit", cwd=project)
    assert "2 files" in out and "Layout.cmake  (changed)" in out
    code, out = pk("kit", "drop", cwd=project)
    assert code == 1 and "PK207" in out
    code, out = pk("kit", "drop", "names.py", cwd=project)
    assert code == 0, out  # unchanged: dropped without asking
    code, out = pk("kit", "drop", "--discard", cwd=project)
    assert code == 0 and not (project / "cmake" / "projectkit").exists()


# pk kit drop --save: the changes become a saved kit the project uses;
# pull --changes brings them back as pulled files on the stock kit
def test_drop_save_and_pull_changes(pk, tmp_path):
    project = new_shared(pk, tmp_path)
    assert pk("kit", "pull", "Layout.cmake", cwd=project)[0] == 0
    pulled = project / "cmake" / "projectkit" / "Layout.cmake"
    pulled.write_text(pulled.read_text() + "# mine\n")
    code, out = pk("kit", "drop", "--save=mine", cwd=project)
    assert code == 0, out
    assert "kit = mine" in (project / ".pk" / "kit.conf").read_text() and not pulled.exists()
    code, out = pk("kit", "pull", "--changes", cwd=project)
    assert code == 0, out
    assert f"kit = {__version__}" in (project / ".pk" / "kit.conf").read_text()
    assert pulled.read_text().endswith("# mine\n")


# export and import move a saved kit to another machine
def test_export_import(pk, tmp_path):
    project = new_shared(pk, tmp_path)
    assert pk("kit", "save", "mine", cwd=project)[0] == 0
    archive = tmp_path / "mine.zip"
    assert pk("kit", "export", "mine", str(archive))[0] == 0
    assert pk("kit", "remove", "mine", "--yes")[0] == 0
    code, out = pk("kit", "import", str(archive), "--as=theirs")
    assert code == 0, out
    assert (store(tmp_path) / "saved" / "theirs" / "kit.json").is_file()
    code, out = pk("kit", "use", "theirs", cwd=project)
    assert code == 0, out
    assert "kit = theirs" in (project / ".pk" / "kit.conf").read_text()


# A kit a known project uses is not removed without --force
def test_remove_refuses_a_kit_in_use(pk, tmp_path):
    project = new_shared(pk, tmp_path)
    assert pk("kit", "save", "mine", "--use", cwd=project)[0] == 0
    code, out = pk("kit", "remove", "mine", "--yes")
    assert code == 1 and "used by 1 project" in out
    assert pk("kit", "remove", "mine", "--yes", "--force")[0] == 0


# pk sync has nothing to sync on a shared kit, and says what to do instead
def test_sync_on_a_shared_kit(pk, tmp_path):
    project = new_shared(pk, tmp_path)
    code, out = pk("sync", cwd=project)
    assert code == 2 and "PK209" in out and "kit use" in out


# A rename leaves the kit's own files alone (launchers, pk-setup, .pk/kit.*)
def test_rename_keeps_kit_files(pk, tmp_path):
    project = new_shared(pk, tmp_path, "demo")  # 'probe' is a word of the kit's
    launcher = (project / "scripts" / "pk.py").read_text()
    code, out = pk("rename", "rocket", "--yes", "--force", cwd=project)
    assert code == 0, out
    assert (project / "scripts" / "pk.py").read_text() == launcher
    assert (project / ".pk" / "kit.cmake").read_text() == (KIT / "templates" / "kit.cmake").read_text()
    assert "project(rocket" in (project / "CMakeLists.txt").read_text()


# A tree that moves the kit moves the pulled files with it
def test_tree_apply_moves_pulled_files(pk, tmp_path):
    project = new_shared(pk, tmp_path)
    assert pk("kit", "pull", "Layout.cmake", cwd=project)[0] == 0
    code, out = pk("tree", "apply", "minimal", "--yes", "--no-commit", cwd=project)
    assert code == 0, out
    assert (project / ".pk" / "projectkit" / "Layout.cmake").is_file()
    code, out = pk("kit", cwd=project)
    assert ".pk/projectkit/" in out


# pk doctor says where the kit comes from
def test_doctor_kit_line(pk, tmp_path):
    project = new_shared(pk, tmp_path)
    code, out = pk("doctor", cwd=project)
    assert re.search(rf"kit\s+shared {re.escape(__version__)} \(stock", out), out


# --kit=NAME needs an installed kit; the wizard asks about the kit
def test_new_kit_flag_checks(pk):
    code, out = pk("new", "probe", "--no-git", "--kit=nosuch")
    assert code == 1 and "not installed" in out
    code, out = pk("new", "probe", "--no-git", "--kit=bad/name")
    assert code == 1 and "--kit" in out


# -- CMake finds the shared kit itself ---------------------------------------------

@requires_cmake
@pytest.mark.slow
def test_shared_project_builds_with_pulled_files(pk, tmp_path):
    project = new_shared(pk, tmp_path, "probe", "--deps=none")
    assert pk("kit", "pull", "CompilerWarnings.cmake", cwd=project)[0] == 0
    pulled = project / "cmake" / "projectkit" / "CompilerWarnings.cmake"
    pulled.write_text(pulled.read_text() + 'message(STATUS "PULLED-INTO-THE-BUILD")\n')
    code, out = pk("test", "-v", cwd=project)
    assert code == 0, out
    assert "PULLED-INTO-THE-BUILD" in out
    assert (project / "build" / "native-debug" / "pk-kit" / "CompilerWarnings.cmake").is_file()
    # plain CMake, no pk: the presets and .pk/kit.cmake are enough
    env = dict(os.environ, PK_HOME=str(tmp_path / "pk-home"))
    result = subprocess.run(["cmake", "--preset", "native-release"], cwd=str(project), env=env,
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "PULLED-INTO-THE-BUILD" in result.stdout
    env["PK_KITS"] = str(tmp_path / "empty")
    result = subprocess.run(["cmake", "--preset", "native-minsizerel"], cwd=str(project),
                            env=dict(env, PK_KIT_DOWNLOAD="OFF"), capture_output=True, text=True)
    assert result.returncode != 0 and "PK206" in result.stderr and "PK_KIT_DOWNLOAD is OFF" in result.stderr

    # and no kit on the machine: CMake downloads the release's, once, and the pulled files are laid over it
    def configure(url):
        result = subprocess.run(["cmake", "--preset", "native-minsizerel"], cwd=str(project),
                                env=dict(env, PK_KIT_URL=url), capture_output=True, text=True)
        return result.returncode, result.stdout + result.stderr

    mirror = tmp_path / "mirror"
    mirror.mkdir()
    code, out = configure(mirror.as_uri())
    assert code != 0 and "PK206" in out and "could not be downloaded: file://" in out, out
    (mirror / f"v{__version__}.tar.gz").write_text("<html>sign in first</html>")
    code, out = configure(mirror.as_uri())
    assert code != 0 and "what came back is not an archive" in out, out
    with tarfile.open(mirror / f"v{__version__}.tar.gz", "w:gz") as archive:
        archive.add(ROOT / "cmake" / "projectkit", f"QCDX-{__version__}/cmake/projectkit",
                    filter=lambda item: None if "__pycache__" in item.name else item)
    code, out = configure(mirror.as_uri())
    assert code == 0 and "downloading file://" in out and "PULLED-INTO-THE-BUILD" in out, out
    code, out = configure((tmp_path / "gone").as_uri())
    assert code == 0 and "downloading" not in out, out


# pk doctor says when the QCDX that ran it is newer than the kit
def test_doctor_names_a_newer_qcdx(pk, tmp_path):
    assert pk("new", "probe", "--no-git")[0] == 0
    project = tmp_path / "probe"
    env = dict(os.environ, PK_HOME=str(tmp_path / "pk-home"), PK_QCDX_VERSION="99.0.0")
    result = subprocess.run([sys.executable, str(project / "scripts" / "pk.py"), "doctor"], cwd=str(project),
                            env=env, capture_output=True, text=True)
    assert re.search(r"WARN\s+update\s+QCDX 99\.0\.0 is installed", result.stdout), result.stdout
    assert "fix: ./scripts/pk.py sync" in result.stdout


# new.kit in pk config takes what --kit takes
def test_config_new_kit(pk):
    assert pk("config", "set", "new.kit", "shared")[0] == 0
    code, out = pk("config", "set", "new.kit", "not/a/kit")
    assert code != 0 and "a kit 'pk kit list' shows" in out
