"""ProjectKit package lifecycle: one entry point for the Conan 2 operations
needed, with the recipe as the source for name and version. Anything after
'--' is handed to conan unchanged."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from . import sbom, systems, tools
from . import tree as pktree
from .problems import Problem, fix_edit
from .problems import report as report_problem
from .common import (BUILD_TYPES, SCRIPTS_DIR, C, capture, child_env, conan_default_profile, confirm, detect_project,
                     entry, err, flush, graph_tests, load_conf, mend_times, native_path, out, remove, repo_root, run,
                     setup_output, shown)

USAGE = """\
usage: {self} <command> [flag...] [-- conan args...]

commands:
  reference       print the name/version the recipe reports
  install         conan install, what the CMake presets consume
  create          conan create: build, package and run the test package
  build           conan build in the local folder
  export          export the recipe only, no build
  export-pkg      package an already built local tree
  list            list this package in the cache, or in --remote
  info            dependency graph for this recipe
  path            cache folder of the packaged binary
  editable        add | remove | list
  remove          delete this package from the cache, or from --remote
  upload          upload this package to --remote
  cache-clean     drop build and source folders of this package
  help            show this message

flags:
  --build_type=T[,T]  build type(s), default {types}
  --profile=NAME      build profile, a file under profiles/ or a named profile
  --host-profile=NAME host profile for cross packaging
  --remote=NAME       remote for list, remove and upload
  --version=X         override the version the recipe reports
  --test-folder=DIR   test package folder, "" disables the test stage
  --yes               do not ask before deleting
  --dry-run           print the conan commands without running them"""


# What only 'conan create' takes, not the 'conan install' that comes before it for the licenses
CREATE_ONLY = re.compile(r"-(?:tf|bt|tm|-test-folder|-build-test|-test-missing|-build-require|-lockfile-out)(?:=.*)?$")


class GraphError(Exception):
    """Conan did not say what a package depends on."""


class Package:
    def __init__(self, root: str) -> None:
        conf = load_conf(root, pktree.helper(root, "package/package.conf"))
        self.runner: Optional[Callable[[List[str]], int]] = None
        self.root = root
        tree = pktree.load_or_exit(root)
        self.recipe_file = tree.path(root, "recipe")
        self.recipe_dir = os.path.dirname(self.recipe_file)  # what Conan's commands take
        self.lock = tree.path(root, "lock")
        self.profile = conf.get("PK_PROFILE")
        self.host_profile = conf.get("PK_HOST_PROFILE")
        self.remote = conf.get("PK_REMOTE")
        self.build_types = conf.get("PK_BUILD_TYPES", "Release").split()
        self.test_folder_conf = conf.get("PK_TEST_FOLDER")
        self.test_source = conf.get("PK_TEST_SOURCE")
        self.conan = conf.get("PK_CONAN", "conan")
        self.test_build_dir = conf.get("PK_TEST_BUILD_DIR", os.path.join(root, "build", "test_package"))
        self.third_party = conf.get("PK_THIRD_PARTY", "ON").strip().upper() in ("ON", "1", "TRUE", "YES")
        self.version_override = ""
        self.test_folder: Optional[str] = None
        self.assume_yes = False
        self.dry_run = False
        self._recipe: Optional[Dict[str, object]] = None

    def die(self, message: str) -> None:
        err(f"{C.red}error{C.reset}  {message}")
        raise SystemExit(1)

    def note(self, message: str) -> None:
        out(f"{C.bold}--{C.reset} {message}")

    def run(self, argv: List[str]) -> int:
        if self.runner is not None:
            return self.runner(argv)
        out(f"{C.yellow}+{C.reset} {shown(argv)}")
        return 0 if self.dry_run else run(argv)

    def profile_path(self, name: str) -> str:
        native = pktree.profile(self.root, "native")
        if not name:
            return native if os.path.isfile(native) else "default"
        if os.path.isfile(name):
            return name
        candidate = pktree.profile(self.root, name)
        return candidate if os.path.isfile(candidate) else name

    def recipe_field(self, field: str) -> str:
        if self._recipe is None:
            code, text = capture([self.conan, "inspect", self.recipe_dir, "--format=json"])
            try:
                data = json.loads(text) if code == 0 else {}
            except ValueError:
                data = {}
            self._recipe = data if isinstance(data, dict) else {}
        value = self._recipe.get(field)
        return value if isinstance(value, str) else ""

    def reference(self) -> str:
        name = self.recipe_field("name")
        if not name:
            self.die(f"the recipe in {self.recipe_dir} reports no name")
        version = self.version_override or self.recipe_field("version")
        if not version:
            self.die(f"the recipe in {self.recipe_dir} reports no version")
        return f"{name}/{version}"

    def lock_args(self, given: List[str]) -> List[str]:
        """conan.lock, when it isn't next to the recipe, the only place Conan
        looks for it by itself."""
        if os.path.dirname(self.lock) == self.recipe_dir or not os.path.isfile(self.lock) or \
                any(arg.startswith("--lockfile=") or arg in ("-l", "--lockfile") for arg in given):
            return []
        return [f"--lockfile={native_path(self.lock)}"]

    def profile_args(self, profile: str = "", host: str = "") -> List[str]:
        build, host = self.profile_path(profile or self.profile), host or self.host_profile
        return ["-pr:b", build, "-pr:h", self.profile_path(host)] if host else ["-pr:a", build]

    def conan_args(self, command: str, build_type: str, profiles: List[str], extra: List[str],
                   missing: bool = True) -> List[str]:
        """The command that does something with the recipe for one build type."""
        argv = [self.conan, command, self.recipe_dir, *profiles, "-s", f"build_type={build_type}",
                *self.lock_args(extra)]
        if missing:
            argv.append("--build=missing")
        if os.environ.get("PK_CMAKE_VERSION"):
            # the profile's platform cmake (FreeBSD), which conan.lock can't name: the rest stays locked
            argv.append("--lockfile-partial")
        return argv

    def ask(self, argv: List[str], cwd: str, live: bool = False) -> Tuple[Dict[str, object], str]:
        """(what a Conan command answers in JSON, {} when it fails, what it said). live: it can take long, so what it
        says goes to the terminal."""
        flush()
        found = subprocess.run([tools.find(argv[0]) or argv[0], *argv[1:], "--format=json"], cwd=cwd, env=child_env(),
                               stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                               stderr=None if live else subprocess.PIPE)
        said = (found.stderr or b"").decode("utf-8", "replace").strip()
        try:
            answer = json.loads(found.stdout.decode("utf-8", "replace")) if found.returncode == 0 else {}
        except ValueError:
            answer = {}
        return answer if isinstance(answer, dict) else {}, said

    def graph(self, argv: List[str], idle: Sequence[str] = (), live: bool = False) -> Dict[str, object]:
        """What this 'conan install' installs, as Conan has it in JSON, with a folder for each package that a program
        gets something from. Nothing in the project changes: it generates into a folder of its own."""
        work = os.path.join(self.root, "build", "pk-graph")
        users = {path: b"" for path in (os.path.join(folder, "CMakeUserPresets.json") for folder in
                                        (self.root, self.recipe_dir))}
        for path in users:  # recipes have Conan add its presets to it
            if os.path.isfile(path):
                with open(path, "rb") as file:
                    users[path] = file.read()
        remove(work)
        os.makedirs(work, exist_ok=True)
        try:
            graph, said = self.ask([*argv, "-of", work], self.root, live)
            nodes = graph.get("graph", {}).get("nodes")
            if not nodes:
                raise GraphError(said)
            for key in sbom.reached(graph, idle):
                if not nodes[key].get("package_folder"):
                    nodes[key]["package_folder"] = self.package_folder(nodes[key], argv, work)
            return graph
        finally:
            remove(work)
            for path, data in users.items():
                if data:
                    with open(path, "wb") as file:
                        file.write(data)
                elif os.path.isfile(path):
                    os.remove(path)

    def package_folder(self, node: Dict[str, object], argv: List[str], work: str) -> str:
        """A package that Conan leaves out, since only another package has it inside (a static library in a shared
        one). It is in the cache when it was built here, else it comes from the remote, for its license."""
        reference = str(node.get("ref"))
        code, path = capture([self.conan, "cache", "path", f"{reference}:{node.get('package_id')}"])
        if code == 0 and os.path.isdir(path.strip()):
            return path.strip()
        kept = [word for index, arg in enumerate(argv) if arg.startswith("-pr") or arg == "-r" or arg == "-s"
                and argv[index + 1].startswith("build_type=") for word in argv[index:index + (1 if "=" in arg else 2)]]
        kept += [arg for arg in argv if arg in ("-nr", "--no-remote")]
        graph, _said = self.ask([self.conan, "install", f"--requires={reference.split('#')[0]}", *kept, "--build=never",
                                 "-of", work], work)
        return next((str(each.get("package_folder") or "") for each in graph.get("graph", {}).get("nodes", {}).values()
                     if each.get("name") == node.get("name")), "")

    def licenses(self, build_type: str, profiles: List[str], extra: List[str]) -> None:
        """Has the package that is made next get a licenses/ folder: the project's own license, and those of the
        libraries that are linked into it. Packaging.cmake runs what PK_INSTALL_LICENSES says when it is installed."""
        os.environ.pop("PK_INSTALL_LICENSES", None)
        if not self.third_party:
            return
        words, skip = [], False
        for arg in extra:
            if skip or CREATE_ONLY.match(arg):
                skip = not skip and "=" not in arg and arg not in ("-tm", "--test-missing", "--build-require")
                continue
            words.append(arg)
        argv = [*self.conan_args("install", build_type, profiles, extra), "-c", "tools.build:skip_test=True",
                *graph_tests(False, self.conan), *words]
        out(f"{C.yellow}+{C.reset} {shown(argv)}")
        if self.dry_run:
            return
        release = load_conf(self.root, pktree.helper(self.root, "release/release.conf"))
        try:
            extras = sbom.given(self.root, release.get("PK_RELEASE_LICENSE_FILES"))
            graph = self.graph(argv, live=True)
        except (GraphError, ValueError) as error:
            err(f"{C.yellow}warning:{C.reset} the package gets no licenses/ folder"
                + (f": {error}" if str(error) else ", Conan couldn't install what it needs"))
            return
        path = os.path.join(self.root, "build", "pk-licenses.json")
        with open(path, "w", encoding="utf-8", errors="surrogateescape") as file:
            json.dump({"root": self.root, "project": detect_project(self.root), "extra": extras, "graph": graph,
                       "version": self.reference().split("/")[1],
                       "deps": read_json(pktree.load_or_exit(self.root).path(self.root, "deps"))}, file)
        os.environ["PK_INSTALL_LICENSES"] = ";".join(
            native_path(each) for each in (sys.executable, os.path.abspath(sbom.__file__), path))

    def test_folder_args(self) -> List[str]:
        if self.test_folder is not None:
            return [f"-tf={self.test_folder}"]
        if self.test_folder_conf:
            return [f"-tf={self.test_folder_conf}"]
        if os.path.isdir(os.path.join(self.root, "test_package")):
            return []
        if self.recipe_field("package_type") == "application":  # no library to build a program with
            return ["-tf="]
        kit_test = os.path.normpath(os.path.join(SCRIPTS_DIR, "..", "test_package"))
        return [f"-tf={kit_test}"] if os.path.isdir(kit_test) else []


def read_json(path: str) -> Dict[str, object]:
    try:
        with open(path, encoding="utf-8", errors="surrogateescape") as file:
            data = json.load(file)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


# What the template's recipe said until 0.6: a shared library is only called
# NAME-shared next to a static one
_SHARED_NAME = re.compile(r'self\.cpp_info\.libs = \["(.+)-shared"\] if self\.options\.shared else \["\1"\]')


def shared_name_problem(root: str) -> Optional[Problem]:
    """The recipe of a project from before 0.7 calls its shared library
    something it isn't, so nothing finds the library of such a package."""
    from .treecmd import project_calls

    tree = pktree.load_or_exit(root)
    try:
        with open(tree.path(root, "recipe"), encoding="utf-8", errors="replace") as file:
            found = _SHARED_NAME.search(file.read())
    except OSError:
        return None
    if not found or any("LOCKED_STATIC_SHARED" in call.words for call in project_calls(root, tree)):
        return None
    name = found.group(1)
    return Problem("PK408", f"conanfile.py calls the shared library {name}-shared, and it is {name}",
                   "no program would find the library of a package made with shared=True",
                   [fix_edit(tree.rel("recipe"), _SHARED_NAME.pattern, f'self.cpp_info.libs = ["{name}"]',
                             "the library's name, in package_info()")])


def main(
    argv: List[str],
    root: Optional[str] = None,
    runner: Optional[Callable[[List[str]], int]] = None
) -> int:
    return entry(lambda a, r: _main(a, r, runner=runner), argv, root)



def _main(
    argv: List[str],
    given_root: Optional[str],
    runner: Optional[Callable[[List[str]], int]] = None
) -> int:
    root = repo_root(given_root, lambda d: any(os.path.isfile(os.path.join(d, name)) for name in (
        "conanfile.py", "conanfile.txt", "CMakePresets.json")), "no conanfile.py found above {cwd}: set PK_REPO_ROOT")
    setup_output()
    mend_times(root)
    pk = Package(root)
    pk.runner = runner
    self_name = "./scripts/package.py"

    def usage(write=out) -> None:
        write(USAGE.format(self=self_name, types=",".join(pk.build_types)))

    command = argv[0] if argv else "help"
    args = argv[1:]

    build_types_arg = ""
    profile_arg = ""
    host_profile_arg = ""
    subcommand = ""
    extra: List[str] = []

    index = 0
    while index < len(args):
        arg = args[index]
        index += 1
        key, sep, value = arg.partition("=")
        if sep and key == "--build_type":
            build_types_arg = value
        elif sep and key == "--profile":
            profile_arg = value
        elif sep and key == "--host-profile":
            host_profile_arg = value
        elif sep and key == "--remote":
            pk.remote = value
        elif sep and key == "--version":
            pk.version_override = value
        elif sep and key == "--test-folder":
            pk.test_folder = value
        elif arg in ("--yes", "-y"):
            pk.assume_yes = True
        elif arg == "--dry-run":
            pk.dry_run = True
        elif arg in ("--help", "-h"):
            usage()
            return 0
        elif arg == "--":
            extra = args[index:]
            break
        elif arg.startswith("-"):
            err(f"unknown option: {arg}\n")
            usage(err)
            return 2
        elif not subcommand:
            subcommand = arg
        else:
            err(f"unexpected argument: {arg}\n")
            usage(err)
            return 2

    if command in ("help", "--help", "-h"):
        usage()
        return 0

    if build_types_arg:
        pk.build_types = build_types_arg.replace(";", " ").replace(",", " ").split()
    for build_type in pk.build_types:
        if build_type not in BUILD_TYPES:
            pk.die(f"invalid build type: '{build_type}'")

    if not shutil.which(pk.conan):
        pk.die(f"conan is not on PATH. Get it: {systems.get('conan')}")

    profiles = pk.profile_args(profile_arg, host_profile_arg)
    if command in ("install", "create", "build", "export-pkg", "info") and not pk.dry_run and \
            conan_default_profile(pk.conan):
        pk.note("made Conan's default profile, as 'conan profile detect' does")
    remote_args = ["-r", pk.remote] if pk.remote else []
    version_args = ["--version", pk.version_override] if pk.version_override else []
    if pk.test_source:
        os.environ["PK_TEST_SOURCE"] = pk.test_source

    if command in ("create", "export-pkg") and any(re.search(r"\bshared=True\b", arg) for arg in extra):
        wrong = shared_name_problem(pk.root)
        if wrong:
            report_problem(wrong)
            return 1

    conan = pk.conan
    status = 0

    def each_type(command: str, extra_args: List[str], with_build: bool = True) -> None:
        nonlocal status
        for build_type in pk.build_types:
            pk.note(f"{command} {build_type}")
            if command == "export-pkg":
                pk.licenses(build_type, profiles, extra)
            if pk.run(pk.conan_args(command, build_type, profiles, extra, with_build) + extra_args + extra):
                status = 1

    if command == "reference":
        out(pk.reference())
    elif command == "install":
        each_type("install", [])
    elif command == "create":
        test_args = pk.test_folder_args()
        test_conf = f"tools.cmake.cmake_layout:test_folder={native_path(pk.test_build_dir)}"
        for build_type in pk.build_types:
            pk.note(f"create {pk.reference()} {build_type}")
            pk.licenses(build_type, profiles, extra)
            if pk.run([conan, "create", pk.recipe_dir, *profiles, "-s", f"build_type={build_type}",
                       "--build=missing", "-c", test_conf, *version_args, *test_args, *pk.lock_args(extra), *extra]):
                status = 1
    elif command == "build":
        each_type("build", [])
    elif command == "export":
        status = 1 if pk.run([conan, "export", pk.recipe_dir, *version_args, *extra]) else 0
    elif command == "export-pkg":
        each_type("export-pkg", version_args, with_build=False)
    elif command == "list":
        status = 1 if pk.run([conan, "list", f"{pk.reference()}:*", *remote_args, *extra]) else 0
    elif command == "info":
        status = 1 if pk.run([conan, "graph", "info", pk.recipe_dir, *profiles, "-s",
                              f"build_type={pk.build_types[0]}", *pk.lock_args(extra), *extra]) else 0
    elif command == "path":
        status = 1 if pk.run([conan, "cache", "path", pk.reference(), *extra]) else 0
    elif command == "editable":
        action = subcommand or "list"
        if action == "add":
            argv = [conan, "editable", "add", pk.recipe_dir, *version_args, *extra]
        elif action == "remove":
            argv = [conan, "editable", "remove", pk.recipe_dir, *extra]
        elif action == "list":
            argv = [conan, "editable", "list", *extra]
        else:
            pk.die(f"editable takes add, remove or list, not '{subcommand}'")
            return 1
        status = 1 if pk.run(argv) else 0
    elif command == "remove":
        reference = pk.reference()
        target = f"{reference} (remote {pk.remote})" if pk.remote else reference
        if pk.assume_yes or confirm(f"remove {target} from the cache?"):
            status = 1 if pk.run([conan, "remove", reference, "-c", *remote_args, *extra]) else 0
        else:
            pk.note("nothing removed")
    elif command == "upload":
        if not pk.remote:
            pk.die("upload needs --remote=NAME or PK_REMOTE")
        status = 1 if pk.run([conan, "upload", pk.reference(), "-r", pk.remote, "--confirm", *extra]) else 0
    elif command == "cache-clean":
        status = 1 if pk.run([conan, "cache", "clean", pk.reference(), *extra]) else 0
    else:
        err(f"unknown command: {command}\n")
        usage(err)
        return 2

    if os.environ.pop("PK_INSTALL_LICENSES", None):
        remove(os.path.join(root, "build", "pk-licenses.json"))
    out(f"{C.green}ok{C.reset}" if status == 0 else f"{C.red}failed{C.reset}")
    return status
