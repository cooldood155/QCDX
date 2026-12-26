"""Projects side by side, worked on as one ('pk workspace').

    .pk/workspace.conf    in the folder above them: which projects they are

    name = acme
    member = core
    member = libs/*
    exclude = libs/old

A project that needs a package another one of them makes takes it from that
project's folder instead of a released one. No file of either changes, only
what a build is given:

  conan   an editable package, in a Conan home of this build's own that shares
          everything else with yours
  system  <package>_DIR
  fetch   FETCHCONTENT_SOURCE_DIR_<PACKAGE>
  cpm     CPM_<package>_SOURCE

For the first two the other project is built and installed by its own pk, into
its build/pk-workspace/. fetch and cpm compile its sources along, as they do
with a release. vcpkg, xrepo, conda and spack only have released packages.

The commands are the installed pk's (src/qcdx/workspace.py); this module is
what a project's own pk needs as well.
"""

from __future__ import annotations

import atexit
import contextlib
import fnmatch
import json
import os
import re
import shutil
import sys
import tempfile
import zlib
from typing import Dict, List, NamedTuple, Optional, Sequence, Tuple

from . import kits, managers, names
from . import tree as pktree
from .common import capture, child_env, native_path, output

CONF = ".pk/workspace.conf"
FOLDER = "build/pk-workspace"  # in a member: what it installed for the others, and the Conan homes of its own builds
GIVEN = "pk-workspace.json"  # in a build tree: the cache variables it got from the workspace
SKIP = {"build", "stage", "_install", "node_modules", "__pycache__"}
_LINE = re.compile(r"\s*([A-Za-z][\w-]*)\s*=\s*(.*?)\s*(?:\s#.*)?$")
_VERSION = re.compile(r"\bproject\s*\([^)]*?\bVERSION\s+([0-9]+(?:\.[0-9]+){0,3})", re.IGNORECASE)
_RECIPE_NAME = re.compile(r"""^[ \t]+name[ \t]*=[ \t]*["']([^"']+)["']""", re.MULTILINE)


class WorkspaceError(Exception):
    def __init__(self, message: str, why: str = "", fixes: Sequence[str] = (), code: str = "PK218") -> None:
        super().__init__(message)
        self.message, self.why, self.fixes, self.code = message, why, list(fixes), code


# -- versions -------------------------------------------------------------------

def _key(version: str) -> Tuple[object, ...]:
    main, _, early = version.partition("+")[0].partition("-")  # 1.2.0-rc1 is before 1.2.0
    parts = [(1, int(part), "") if part.isdigit() else (0, 0, part) for part in main.split(".")]
    while len(parts) > 1 and parts[-1] == (1, 0, ""):
        parts.pop()
    return (parts, not early, early)


def fits(version: str, ref: str) -> bool:
    """Whether a package of this version is what 'core/1.2.3' or 'core/[>=1 <2]' asks for."""
    wanted = ref.partition("/")[2].partition("@")[0].strip()
    if not version or not wanted:
        return True
    if not wanted.startswith("["):
        return _key(version) == _key(wanted)
    here = _key(version)
    for part in wanted.strip("[]").partition(",")[0].split("||"):
        found = managers.conditions(f"[{part.strip()}]")
        if found is not None and all({">=": here >= _key(other), "<=": here <= _key(other), ">": here > _key(other),
                                      "<": here < _key(other)}.get(op, here == _key(other)) for op, other in found):
            return True
    return False


# -- the projects ----------------------------------------------------------------

def script(folder: str) -> str:
    """The pk.py of the project in a folder, or ''."""
    try:
        places = [pktree.load(folder).rel("scripts", "pk.py")]
    except pktree.TreeError:
        places = []
    for place in [*places, "scripts/pk.py", ".pk/scripts/pk.py"]:
        path = os.path.join(folder, *place.split("/"))
        if os.path.isfile(path):
            return path
    return ""


def is_project(folder: str) -> bool:
    return os.path.isfile(os.path.join(folder, "CMakePresets.json")) and bool(script(folder))


def _read(path: str) -> str:
    try:
        with open(path, encoding="utf-8", errors="replace") as file:
            return file.read()
    except OSError:
        return ""


class Member:
    """A project of the workspace."""

    def __init__(self, root: str, place: str) -> None:
        self.place = place  # from the workspace's folder, with '/'
        self.path = os.path.join(root, *place.split("/"))
        text = _read(os.path.join(self.path, "CMakeLists.txt"))
        self.name = names.project_name(text) or os.path.basename(self.path)
        found = _VERSION.search(text)
        self.version = found.group(1) if found else ""
        self._plan: Optional[managers.Plan] = None
        self._recipe: Optional[str] = None

    @property
    def said(self) -> str:
        return f"{self.name} {self.version}".rstrip()

    @property
    def plan(self) -> managers.Plan:
        if self._plan is None:
            self._plan = managers.plan(self.path)
        return self._plan

    @property
    def recipe(self) -> str:
        if self._recipe is None:
            self._recipe = _read(pktree.load_or_exit(self.path).path(self.path, "recipe"))
        return self._recipe

    @property
    def packages(self) -> List[str]:
        """What other projects call it in deps.json."""
        found = _RECIPE_NAME.search(self.recipe)
        return list(dict.fromkeys([self.name.lower(), *([found.group(1).lower()] if found else [])]))

    @property
    def kit(self) -> str:
        """The folder of its kit, or '' when it is a shared one that isn't here."""
        ref = kits.shared_ref(self.path)
        if ref:
            found = kits.find(ref)
            return kits.body(found) if found else ""
        return pktree.load_or_exit(self.path).path(self.path, "kit")

    @property
    def kit_version(self) -> str:
        return (kits.version_of(self.kit) if self.kit else "") or kits.shared_ref(self.path) or "?"

    @property
    def joins(self) -> bool:
        """Whether its kit knows workspaces: an older one takes released packages only."""
        return bool(self.kit) and os.path.isfile(os.path.join(self.kit, "scripts", "pklib", "workspace.py"))


class Workspace:
    def __init__(self, root: str, twins: bool = False) -> None:
        self.root = root
        self.name = os.path.basename(root)
        self.listed: List[str] = []
        self.excluded: List[str] = []
        self.missing: List[str] = []
        self.read()
        self.members = self.find_members()
        self.named: Dict[str, Member] = {}
        for member in self.members:
            for package in member.packages:
                other = self.named.setdefault(package, member)
                if other is not member and not twins:
                    raise WorkspaceError(f"two projects are called {package}: {other.place} and {member.place}",
                                         "a package has to be one of them",
                                         [f"cd {member.place} && pk rename NEW_NAME",
                                          f"pk workspace remove {member.place}"])

    @property
    def file(self) -> str:
        return os.path.join(self.root, *CONF.split("/"))

    def read(self) -> None:
        try:
            text = pktree.read_text(self.file)
        except OSError as error:
            raise WorkspaceError(f"{CONF} can't be read: {error.strerror or error}") from error
        for number, line in enumerate(text.splitlines(), 1):
            if not line.strip() or line.strip().startswith("#"):
                continue
            found = _LINE.match(line)
            key, value = (found.group(1).lower(), found.group(2).strip("\"'")) if found else ("", "")
            if key == "name" and value:
                self.name = value
            elif key in ("member", "exclude") and value:
                (self.listed if key == "member" else self.excluded).append(clean(value, f"{CONF}:{number}"))
            else:
                raise WorkspaceError(f"{CONF}:{number}: '{line.strip()}' is no line pk knows",
                                     fixes=["name = NAME, member = FOLDER (libs/* too), or exclude = FOLDER"])

    def find_members(self) -> List[Member]:
        found: Dict[str, None] = {}
        for listed in self.listed:
            if os.path.isdir(os.path.join(self.root, *listed.split("/"))) or not re.search(r"[*?[]", listed):
                if not is_project(os.path.join(self.root, *listed.split("/"))):
                    self.missing.append(listed)
                    continue
                found[listed] = None
                continue
            found.update(dict.fromkeys(self.matching(listed)))
        out = {os.path.normcase(os.path.join(self.root, *each.split("/"))) for each in found
               if any(each == exclude or fnmatch.fnmatchcase(each, exclude) for exclude in self.excluded)}
        members = {}
        for each in found:
            key = os.path.normcase(os.path.join(self.root, *each.split("/")))
            if key not in out:
                members.setdefault(key, each)
        return [Member(self.root, place) for place in members.values()]

    def matching(self, pattern: str) -> List[str]:
        """The projects a pattern like libs/* or ** names."""
        def walk(place: str, parts: List[str]) -> List[str]:
            folder = os.path.join(self.root, *place.split("/")) if place else self.root
            if place and is_project(folder):  # no project has another one in it
                return [place] if not parts or parts == ["**"] else []
            if not parts:
                return []
            try:
                there = sorted(entry.name for entry in os.scandir(folder) if entry.is_dir())
            except OSError:
                return []
            result: List[str] = walk(place, parts[1:]) if parts[0] == "**" else []
            for name in there:
                if parts[0] == "**" and (name.startswith(".") or name in SKIP):
                    continue
                if parts[0] == "**" or fnmatch.fnmatchcase(os.path.normcase(name), os.path.normcase(parts[0])):
                    result += walk(f"{place}/{name}" if place else name, parts if parts[0] == "**" else parts[1:])
            return list(dict.fromkeys(result))
        return walk("", pattern.split("/"))

    def check(self) -> "Workspace":
        """Raises for a member that isn't there and for projects that use each other."""
        if self.missing:
            place = self.missing[0]
            there = os.path.isdir(os.path.join(self.root, *place.split("/")))
            raise WorkspaceError(f"{place} is a member of {self.name}, and "
                                 + ("no project is in that folder" if there else "there is no such folder"),
                                 f"{CONF} in {self.root} has it",
                                 [f"put the project there    (git clone URL {place})", f"pk workspace remove {place}"])
        self.order()
        return self

    def at(self, folder: str) -> Optional[Member]:
        """The member in a folder."""
        for member in self.members:
            if os.path.normcase(member.path) == os.path.normcase(folder) or _same(member.path, folder):
                return member
        return None

    def member(self, word: str) -> Optional[Member]:
        """The member somebody calls NAME, or by its folder."""
        place = word.replace("\\", "/").rstrip("/")
        return next((member for member in self.members if place in (member.place, member.name)), None) \
            or self.named.get(word.lower())

    def uses(self, member: Member) -> List[Member]:
        """The members whose packages this one asks for, in a version they have."""
        found = []
        for package, entry in member.plan.packages.items():
            other = self.named.get(package)
            if other is not None and other is not member and other not in found \
                    and fits(other.version, str(entry.get("ref", ""))):
                found.append(other)
        return found

    def order(self) -> List[Member]:
        """Every member after those it uses."""
        result: List[Member] = []

        def visit(member: Member, path: List[Member]) -> None:
            if member in path:
                ring = [each.name for each in [*path[path.index(member):], member]]
                raise WorkspaceError(f"{' -> '.join(ring)}: these projects use each other",
                                     "none of them can be built first",
                                     [f"pk dep rm {ring[1]}    (in {ring[0]}; or move what both need into a project "
                                      "of its own)"])
            if member not in result:
                for other in self.uses(member):
                    visit(other, [*path, member])
                result.append(member)

        for member in self.members:
            visit(member, [])
        return result


def _same(first: str, second: str) -> bool:
    try:
        return os.path.samefile(first, second)
    except OSError:
        return False


def clean(place: str, where: str = "") -> str:
    """A member's folder as workspace.conf has it: from the workspace's folder down, with '/'."""
    parts = [part for part in place.replace("\\", "/").split("/") if part not in ("", ".")]
    if re.match(r"[/\\]|[A-Za-z]:", place) or ".." in parts or not parts:
        raise WorkspaceError(f"{where + ': ' if where else ''}'{place or '.'}' is no folder below the workspace's",
                             "every member is in a folder of its own under it")
    return "/".join(parts)


def above(folder: str) -> str:
    """The nearest folder with a workspace.conf, this one or one above it; '' without one."""
    folder = os.path.abspath(folder)
    while True:
        if os.path.isfile(os.path.join(folder, *CONF.split("/"))):
            return folder
        parent = os.path.dirname(folder)
        if parent == folder:
            return ""
        folder = parent


# -- what one project takes from the others ----------------------------------------

class Taken(NamedTuple):
    member: Member
    manager: str
    package: str  # as CMake calls it
    entry: Dict[str, object]


class Place(NamedTuple):
    """Where a member is built and installed for the others."""
    folder: str
    tree: str
    flags: List[str]  # of its 'pk install'


class Native:
    """A build for this machine with the defaults, for what isn't about one: 'pk dep'."""
    cross, type, compiler_name = "", "Debug", ""

    @staticmethod
    def machine():
        from . import targets

        return targets.machine(compiler="-")


def of(root: str) -> Optional["Local"]:
    """What the project at root takes from its workspace; None when it is in none."""
    found = above(os.path.dirname(os.path.abspath(root)))
    if not found:
        return None
    workspace = Workspace(found)
    member = workspace.at(root)
    return Local(workspace, member) if member else None


class Local:
    """The packages a project takes from its workspace, and how each manager gets them."""

    def __init__(self, workspace: Workspace, member: Member) -> None:
        self.workspace, self.member = workspace, member
        self.taken: Dict[str, Taken] = {}
        self.conan: Dict[str, Taken] = {}     # by the package's name in deps.json
        self.installed: Dict[str, Taken] = {}  # found by find_package() in what they installed
        self.sources: Dict[str, Taken] = {}   # compiled along
        self.notes: List[str] = []
        workspace.order()  # raises for a ring
        for name, entry in member.plan.packages.items():
            other = workspace.named.get(name)
            manager = member.plan.of.get(name, "")
            if other is None or other is member or not manager:
                continue
            ref = str(entry.get("ref", ""))
            if not fits(other.version, ref):
                self.notes.append(f"{other.said} in {self.relative(other)} is not the {ref} this project asks for: it "
                                  f"takes a released one    ('pk dep set {name} --range ...' changes that)")
            elif manager not in ("conan", "fetch", "cpm", "system"):
                self.notes.append(f"{name} comes from {manager}, which only has released packages: "
                                  f"{self.relative(other)} is not used")
            else:
                self.taken[name] = self.take(name, other, manager, entry)

    def take(self, name: str, other: Member, manager: str, entry: Dict[str, object]) -> Taken:
        """This package, and those of the workspace it needs itself."""
        cmake = entry.get("cmake")
        taken = Taken(other, manager, str(cmake.get("package") or name) if isinstance(cmake, dict) else name, entry)
        into = {"conan": self.conan, "system": self.installed}.get(manager, self.sources)
        into[name] = taken
        for below, more in other.plan.packages.items():
            third, theirs = self.workspace.named.get(below), other.plan.of.get(below, "")
            if third is None or third is other or below in into or more.get("kind", "requires") != "requires" \
                    or not fits(third.version, str(more.get("ref", ""))):
                continue
            if manager == "system":
                self.take(below, third, "system", more)
            elif theirs == manager or manager != "conan" and theirs in ("fetch", "cpm", "system"):
                self.take(below, third, theirs, more)
        return taken

    def relative(self, member: Member) -> str:
        return os.path.relpath(member.path, self.member.path).replace(os.sep, "/")

    def said(self) -> str:
        """'core 1.2.3 is ../core, util 0.1.0 is ../libs/util'"""
        return ", ".join(f"{each.member.said} is {self.relative(each.member)}" for each in self.taken.values())

    # -- what the others install for it

    def place(self, pk, taken: Taken, cross: Optional[str] = None) -> Place:
        """The build tree you work with there yourself, unless it is something else than what is asked for: another
        kind of library, another compiler, or instrumented. Then there is one more for the workspace."""
        from . import crosses, presets
        from .pk import cache_get, normalize_value

        other, build_type = taken.member, pk.type.lower()
        cross = pk.cross if cross is None else cross
        naming = presets.names(other.path, other.name, crosses.find)
        preset = naming.cross(cross, pk.type) if cross else \
            naming.native(pk.type, pk.machine() if naming.machines else None)
        tree = os.path.join(other.path, *presets.tree(other.path, preset).split("/"))
        prefix = names.identifier(other.name).upper()

        def has(key: str) -> str:
            value = cache_get(tree, key) or ""
            return "" if normalize_value(value) == "OFF" else value

        options = taken.entry.get("options") if isinstance(taken.entry.get("options"), dict) else {}
        kind = "shared" if str(options.get("shared", "")).lower() in ("true", "1", "on") else "static"
        compiler = pk.compiler_name or "auto"
        theirs = has("PK_TOOLCHAIN") or (cache_get(tree, "PK_TOOLCHAIN") is None and default_toolchain(other.path)) \
            or "auto"
        words = [kind] if kind == "shared" else []
        if compiler != theirs:
            words.append(re.sub(r"[^A-Za-z0-9.+]+", "-", os.path.basename(compiler)).strip("-") or "cc")
        unlike = (has(f"{prefix}_LIBRARY_TYPE") or "STATIC") != "STATIC" or has("BUILD_SHARED_LIBS") \
            or has(f"{prefix}_SANITIZE") or has(f"{prefix}_COVERAGE")
        flags = [f"--cross={cross}"] if cross else []
        if words or unlike:
            variant = "-".join(["workspace", *words])
            tree = f"{tree}-{variant}"
            words = words or ["static"]
            flags += [f"--variant={variant}", "--no-tests", "--no-apps", f"--lib={kind}", f"--toolchain={compiler}"]
        name = "-".join([*([cross] if cross else []), build_type, *words])
        return Place(os.path.join(other.path, *FOLDER.split("/"), name), tree, flags)

    def install(self, pk) -> None:
        """Builds what this project links, in the order they need each other, and installs it for this one: once in
        everything that a command starts."""
        wanted = [*self.conan.values(), *self.installed.values()]
        for member in self.workspace.order() if wanted else []:
            for taken in [each for each in wanted if each.member is member]:
                place = self.place(pk, taken)
                if place.folder in done():
                    continue
                argv = [os.environ.get("PK_PYTHON") or sys.executable, script(member.path), "install",
                        pk.type.lower(), *place.flags, f"--prefix={place.folder}",
                        *([f"--jobs={pk.jobs}"] if pk.jobs else []), *(["--verbose"] if pk.verbose else [])]
                result = pk.runner.run(argv, f"{member.said} ({self.relative(member)})", "pk",
                                       f"{os.path.basename(pk.tree)}.{member.name}", cwd=member.path, env=member_env())
                if result.status:
                    self.failed(pk, member, result)
                if not pk.dry_run:
                    tidy(place)
                    done(place.folder)

    def failed(self, pk, member: Member, result) -> None:
        from .problems import fix_hint
        from .readers import plain

        lines = plain(result.text).rstrip().splitlines()
        start = max([index + 1 for index, line in enumerate(lines) if line.startswith("==> ")] or [0])
        code = re.search(r"error\[(PK\d+)\]", result.text)
        pk.die(f"{member.name}, which {pk.project} uses, could not be built", "PK407",
               f"its own error is above{f' ({code.group(1)})' if code else ''}",
               [fix_hint(f"cd {self.relative(member)} && {pk.self_name} build {pk.type.lower()}"),
                fix_hint(f"{pk.self_name} {pk.cmd} --no-workspace    (with the released one)")],
               [line for line in lines[start:] if not re.match(r"\s*(?:failed|\[pk\])\b.*\d+\.\d+s", line)], result.log)

    # -- CMake

    def variables(self, pk) -> Dict[str, str]:
        """The cache variables with which CMake finds the packages here."""
        given = {}
        for taken in self.sources.values():
            path = native_path(taken.member.path)
            if taken.manager == "cpm":
                given[f"CPM_{taken.package}_SOURCE"] = path
            else:
                given[f"FETCHCONTENT_SOURCE_DIR_{taken.package.upper()}"] = path
        for taken in self.installed.values():
            given[f"{taken.package}_DIR"] = native_path(config_folder(self.place(pk, taken).folder, taken.package))
        return given

    # -- Conan

    def key(self, pk, cross: str) -> str:
        """What a 'conan install' depends on here, for pk's stamp."""
        return "".join(f"{name}|{taken.member.said}|{self.place(pk, taken, cross).folder}|{taken.member.recipe}"
                       f"|{json.dumps(taken.member.plan.data, sort_keys=True)}" for name, taken in self.conan.items())

    def conan_home(self, pk, folder: str, cross: str) -> str:
        """The Conan home this build's 'conan install' runs with: yours, with the packages of the workspace as editable
        ones. Yours itself stays as it is."""
        home = os.path.join(self.member.path, *folder.split("/"), "conan")
        copy_home(user_home(self.member.path), home)
        places = {name: self.place(pk, taken, cross).folder for name, taken in self.conan.items()}
        text = json.dumps({place: write_recipe(self.conan[name].member, place) for name, place in places.items()},
                          indent=1, sort_keys=True)
        stamp, editables = (os.path.join(home, name) for name in ("pk-workspace.json", "editable_packages.json"))
        if _read(stamp) == text and os.path.isfile(editables):
            return home
        for old in (stamp, editables):
            with contextlib.suppress(FileNotFoundError):
                os.remove(old)
        for name, place in places.items():
            user, _, channel = str(self.conan[name].entry.get("ref", "")).partition("@")[2].partition("/")
            more = [f"--{word}={value}" for word, value in (("user", user), ("channel", channel)) if value]
            code, said = capture(["conan", "editable", "add", place, *more], merge=True,
                                 env=dict(child_env(), CONAN_HOME=home))
            if code:
                member = self.conan[name].member
                raise WorkspaceError(f"Conan can't use the recipe of {member.name}", said.strip()[-600:],
                                     [f"cd {self.relative(member)} && pk package info    (what it says there)"],
                                     "PK400")
        with open(stamp, "w", encoding="utf-8", newline="\n") as file:
            file.write(text)
        return home

    def lockfile(self, folder: str) -> str:
        """conan.lock without what comes from the workspace, and with what that needs itself: its own locks have it."""
        locks = [pktree.load_or_exit(each.path).path(each.path, "lock")
                 for each in [self.member, *(taken.member for taken in self.conan.values())]]
        merged: Dict[str, object] = {"version": "0.5"}
        for path in locks:
            try:
                lock = json.loads(_read(path) or "{}")
            except ValueError:
                continue
            for section, refs in lock.items():
                if isinstance(refs, list):
                    there = merged.setdefault(section, [])
                    there += [ref for ref in refs if ref not in there and str(ref).split("/")[0] not in self.conan]
                elif isinstance(refs, dict):
                    merged.setdefault(section, {}).update(refs)
        target = os.path.join(self.member.path, *folder.split("/"), "conan.lock")
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, "w", encoding="utf-8", newline="\n") as file:
            json.dump(merged, file, indent=4)
        return target


def tidy(place: Place) -> None:
    """Takes out what the project installed once and doesn't any more: a header that is gone."""
    listed = _read(os.path.join(place.tree, "install_manifest.txt")).splitlines()
    kept = {os.path.normcase(os.path.normpath(line)) for line in listed if line.strip()}
    for folder, _folders, files in os.walk(place.folder) if kept else []:
        for name in files:
            path = os.path.join(folder, name)
            if os.path.normcase(os.path.normpath(path)) not in kept and name not in ("conanfile.py", "conandata.yml"):
                os.remove(path)


def config_folder(folder: str, package: str) -> str:
    """Where <package>Config.cmake is: in lib or lib64, and there where the project wants it."""
    wanted = {f"{package}config.cmake".lower(), f"{package}-config.cmake".lower()}
    for place, _folders, files in os.walk(folder):
        if any(name.lower() in wanted for name in files):
            return place
    return os.path.join(folder, "lib", "cmake", package)


def done(folder: str = "") -> List[str]:
    """What was installed since the command that started everything; adds a folder to it. The first pk makes the file
    PK_WORKSPACE_DONE names, those it starts find it."""
    if not os.environ.get("PK_WORKSPACE_DONE"):
        handle, path = tempfile.mkstemp(prefix="pk-workspace.")
        os.close(handle)
        atexit.register(lambda: os.path.exists(path) and os.remove(path))
        os.environ["PK_WORKSPACE_DONE"] = path
    path = os.environ["PK_WORKSPACE_DONE"]
    if folder:
        with open(path, "a", encoding="utf-8", errors="surrogateescape", newline="\n") as file:
            file.write(f"{folder}\n")
    return _read(path).splitlines()


def member_env() -> Dict[str, str]:
    """The environment of another project's pk: what this one set for itself is not for it."""
    env = child_env()
    for name in ("PK_REPO_ROOT", "PK_CC", "PK_CXX", "PK_CC_KIND", "PK_MSVC_TOOLSET", "PK_REPORT_IN",
                 "GITHUB_ACTIONS", "GITLAB_CI", "TF_BUILD"):
        env.pop(name, None)
    return env


def default_toolchain(root: str) -> str:
    """The compiler a project's new build trees get: PK_TOOLCHAIN in its pk.conf, or yours."""
    from . import toolchains
    from .common import load_conf

    return load_conf(root, pktree.helper(root, "pk/pk.conf")).get("PK_TOOLCHAIN") or toolchains.user_default()


# -- a Conan home that shares yours -------------------------------------------------

CONFS = ("global.conf", "global_user.conf")
STORAGE = re.compile(r"^\s*core\.cache:storage_path\s*=", re.MULTILINE)


def user_home(root: str) -> str:
    """The Conan home a 'conan' in this folder uses."""
    env = child_env()
    if env.get("CONAN_HOME"):
        return env["CONAN_HOME"]
    folder = os.path.abspath(root)
    while folder != os.path.dirname(folder):
        if os.path.isfile(os.path.join(folder, ".conanrc")):
            return output(["conan", "config", "home"], cwd=root) or os.path.join(folder, ".conan2")
        folder = os.path.dirname(folder)
    return os.path.join(env.get("USERPROFILE" if os.name == "nt" else "HOME") or os.path.expanduser("~"), ".conan2")


def copy_home(source: str, target: str) -> None:
    """Everything of a Conan home but its packages, which the copy uses where they are: settings, remotes, profiles."""
    def copy(here: str, there: str, top: bool = False) -> None:
        os.makedirs(there, exist_ok=True)
        kept = {"p", "sources", ".local_recipes_index", ".git", "editable_packages.json", "pk-workspace.json",
                *CONFS} if top else set()
        try:
            wanted = {entry.name: entry for entry in os.scandir(here) if entry.name not in kept}
        except OSError:
            wanted = {}
        for name in os.listdir(there):
            if name not in wanted and name not in kept:
                path = os.path.join(there, name)
                shutil.rmtree(path) if os.path.isdir(path) and not os.path.islink(path) else os.remove(path)
        for name, entry in wanted.items():
            path = os.path.join(there, name)
            if entry.is_dir():
                copy(entry.path, path)
                continue
            info = entry.stat()
            try:
                now = os.stat(path)
                same = (now.st_mtime_ns, now.st_size) == (info.st_mtime_ns, info.st_size)
            except OSError:
                same = False
            if not same:
                shutil.copy2(entry.path, path)

    copy(source, target, True)
    texts = {name: re.sub(r"\bconan_home_folder\b", lambda _found: json.dumps(native_path(source)),
                          _read(os.path.join(source, name))) for name in CONFS}
    if not any(STORAGE.search(text) for text in texts.values()):
        texts[CONFS[0]] = f"{texts[CONFS[0]]}\ncore.cache:storage_path={native_path(os.path.join(source, 'p'))}\n"
    for name, text in texts.items():
        path = os.path.join(target, name)
        if text and _read(path) != text:
            with open(path, "w", encoding="utf-8", newline="\n") as file:
                file.write(text)
        elif not text and os.path.exists(path):
            os.remove(path)


RECIPE = '''\
# Written by pk: the package of {folder}
# as this folder has it, for the projects of its workspace that use it.
import sys
from importlib.util import module_from_spec, spec_from_file_location
from os import path

from conan import ConanFile

_FILE = {file}
sys.path.insert(0, path.dirname(_FILE))
_spec = spec_from_file_location("pk_workspace_{word}", _FILE)
_module = module_from_spec(_spec)
_spec.loader.exec_module(_module)
_recipe = next(each for each in vars(_module).values() if isinstance(each, type) and issubclass(each, ConanFile)
               and each.__module__ == _module.__name__)


def _there(method):
  """The recipe's own methods look for their files next to it."""
  def run(self, *args):
    here, self.recipe_folder = self.recipe_folder, path.dirname(_FILE)
    try:
      return method(self, *args)
    finally:
      self.recipe_folder = here
  return run


class Workspace(_recipe):
  def layout(self):
    self.folders.source = self.folders.build = self.folders.generators = "."


for _name in ("set_name", "set_version", "config_options", "configure", "requirements", "build_requirements",
              "validate", "package_id", "package_info"):
  if hasattr(_recipe, _name):
    setattr(Workspace, _name, _there(getattr(_recipe, _name)))
'''


def write_recipe(member: Member, folder: str) -> int:
    """conanfile.py in the folder a member is installed in: its own recipe, for the package that lies there. The
    number changes with what Conan reads from it."""
    file = pktree.load_or_exit(member.path).path(member.path, "recipe")
    text = RECIPE.format(folder=native_path(member.path), file=json.dumps(native_path(file)),
                         word=names.identifier(member.name))
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, "conanfile.py")
    if _read(path) != text:
        with open(path, "w", encoding="utf-8", newline="\n") as recipe:
            recipe.write(text)
    data = os.path.join(os.path.dirname(file), "conandata.yml")
    if os.path.isfile(data):
        shutil.copy2(data, os.path.join(folder, "conandata.yml"))
    return zlib.crc32(f"{text}{member.said}{member.recipe}{_read(data)}".encode("utf-8", "replace"))
