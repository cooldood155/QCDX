"""The package managers a project's dependencies come from.

    deps.json   "manager": the default for every package ("conan" when it's
                missing); a package's own "manager" overrides it, so one
                project can take each package from where it's best kept

conan   Conan installs them before CMake configures: profiles/, the
        presets' conan_toolchain.cmake, conan.lock, conanfile.py.
vcpkg   the vcpkg toolchain installs them while CMake configures, from the
        vcpkg.json pk writes from deps.json (manifest mode).
fetch   CMake downloads each package's source while it configures
        (FetchContent), from the package's "fetch" entry. The git tag or the
        archive's sha256 is the pin.
cpm     CPM.cmake downloads each package's source while CMake configures,
        from the package's "cpm" entry ("gh:owner/repo@version").
xrepo   xmake's xrepo installs each package while CMake configures
        (xrepo.cmake), then find_package() finds it.
system  CMake finds what the system already has (find_package). Nothing is
        downloaded; the system's package manager installs it.
conda   pk installs them into a conda environment, build/conda, with
        micromamba, mamba or conda before CMake configures.
spack   pk installs them with Spack into an environment, build/spack, before
        CMake configures.

deps.json stays the one place packages are declared: its "cmake" section
(package, targets) is what every manager finds and links. Conan and vcpkg
each need their own CMake toolchain, so one project uses one of them at most.

'pk dep switch MANAGER' moves a project's default from one to another: it
writes "manager", fills in the entries QCDX knows, and gives the native
presets the toolchain the managers need. apply() does the last part alone,
and writes or removes vcpkg.json.
"""

from __future__ import annotations

import json
import os
import re
import sys
from typing import Dict, List, Optional, Sequence, Tuple

from . import tree as pktree

MANAGERS = ("conan", "vcpkg", "fetch", "cpm", "xrepo", "system", "conda", "spack")
DEFAULT = "conan"

MEANING = {
    "conan": "Conan installs them first",
    "vcpkg": "vcpkg installs them while CMake configures (vcpkg.json)",
    "fetch": "CMake fetches their sources while configuring",
    "cpm": "CPM.cmake fetches their sources while configuring",
    "xrepo": "xmake's xrepo installs them while CMake configures",
    "system": "CMake finds what the system has",
    "conda": "pk installs them into a conda environment first (build/conda)",
    "spack": "pk installs them with Spack first (build/spack)",
}

# The managers with a CMake toolchain of their own; a project uses one at most.
TOOLCHAINS = ("conan", "vcpkg")
# What each manager needs on this machine (the tool pk or CMake runs).
NEEDS = {
    "conan": "conan",
    "vcpkg": "vcpkg",
    "fetch": "git",
    "cpm": "git",
    "xrepo": "xmake",
    "system": "",
    "conda": "micromamba, mamba or conda",
    "spack": "spack",
}

# A package's own entry for a manager (the same name as the manager), and the
# keys it takes.
SECTION_KEYS: Dict[str, Tuple[str, ...]] = {
    "fetch": ("git", "tag", "url", "sha256", "module_path"),
    "cpm": ("source", "git", "tag", "url", "sha256", "version", "options", "source_subdir", "module_path"),
    "vcpkg": ("port", "features", "default_features", "platform", "version"),
    "conda": ("package", "spec"),
    "spack": ("spec",),
    "xrepo": ("package", "version", "configs"),
}
# deps.json's top-level settings for a manager, and the keys they take.
SETTING_KEYS: Dict[str, Tuple[str, ...]] = {
    "vcpkg": ("baseline",),
    "conda": ("channels",),
}
CONDA_CHANNELS = ["conda-forge"]

# Where QCDX knows a test framework and Google Benchmark from, per manager; the
# versions match the ones the template's conan.lock pins. module_path goes on CMAKE_MODULE_PATH
# (Catch2's 'include(Catch)'). vcpkg, conda and xrepo know them by their own
# names; Spack calls GoogleTest 'googletest'.
KNOWN: Dict[str, Dict[str, Dict[str, object]]] = {
    "fetch": {
        "catch2": {"git": "https://github.com/catchorg/Catch2.git", "tag": "v3.8.1", "module_path": "extras"},
        "gtest": {"git": "https://github.com/google/googletest.git", "tag": "v1.17.0"},
        "doctest": {"git": "https://github.com/doctest/doctest.git", "tag": "v2.5.3", "module_path": "scripts/cmake"},
        "benchmark": {"git": "https://github.com/google/benchmark.git", "tag": "v1.9.4"},
    },
    "cpm": {
        "catch2": {"source": "gh:catchorg/Catch2@3.8.1", "module_path": "extras"},
        "gtest": {"source": "gh:google/googletest@1.17.0"},
        "doctest": {"source": "gh:doctest/doctest@2.5.3", "module_path": "scripts/cmake"},
        "benchmark": {"source": "gh:google/benchmark@1.9.4"},
    },
    "spack": {
        "gtest": {"spec": "googletest@1.17"},
    },
}
KNOWN_FETCH = KNOWN["fetch"]
# Managers whose packages need their own entry, without which there is no source.
NEEDS_ENTRY = ("fetch", "cpm")

TYPES = ("Debug", "Release", "RelWithDebInfo", "MinSizeRel")
TOOLCHAIN_LINES = {
    "conan": '"toolchainFile": "${{sourceDir}}/build/{type}/generators/conan_toolchain.cmake",',
    "vcpkg": '"toolchainFile": "$env{{VCPKG_ROOT}}/scripts/buildsystems/vcpkg.cmake",',
}
TOOLCHAIN = TOOLCHAIN_LINES["conan"]

VCPKG_JSON = "vcpkg.json"
VCPKG_LAST = ".pk-vcpkg.json"  # in build/: what pk wrote last
VCPKG_COMMENT = "Written by pk from deps.json (its packages on vcpkg): change deps.json, not this file."
TESTS_FEATURE = "tests"


class ManagerError(Exception):
    pass


class EditedError(ManagerError):
    """Somebody edited a file pk writes: `ports` they added, `gone` they took out."""

    def __init__(self, message: str, ports: Sequence[str] = (), gone: Sequence[str] = ()):
        super().__init__(message)
        self.ports, self.gone = list(ports), list(gone)


def manifest_path(root: str) -> str:
    return pktree.load_or_exit(root).path(root, "deps")


def load(root: str) -> Dict[str, object]:
    """deps.json as an object; {} when it's missing or not valid JSON."""
    try:
        with open(manifest_path(root), encoding="utf-8", errors="surrogateescape") as file:
            data = json.load(file)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def broken(root: str) -> str:
    """What is wrong with deps.json when it can't be read at all, or ''."""
    path = manifest_path(root)
    if not os.path.lexists(path):
        return ""
    try:
        with open(path, encoding="utf-8", errors="surrogateescape") as file:
            data = json.load(file)
    except OSError as error:
        return f"deps.json can't be read: {error.strerror or error}"
    except ValueError as error:
        return f"deps.json is not valid JSON: {error}"
    return "" if isinstance(data, dict) else "deps.json is not a JSON object ({ ... })"


def read(root: str) -> str:
    """The project's default manager."""
    return default_of(load(root))


def default_of(data: Dict[str, object]) -> str:
    manager = data.get("manager", DEFAULT)
    return manager if manager in MANAGERS else DEFAULT


def packages_of(data: Dict[str, object]) -> Dict[str, Dict[str, object]]:
    packages = data.get("packages")
    if not isinstance(packages, dict):
        return {}
    return {name: entry for name, entry in packages.items() if isinstance(entry, dict)}


def manager_of(entry: Dict[str, object], default: str) -> str:
    manager = entry.get("manager", default)
    return manager if manager in MANAGERS else default


class Plan:
    """Which manager every package of a deps.json comes from."""

    def __init__(self, data: Dict[str, object]) -> None:
        self.data = data
        self.default = default_of(data)
        self.packages = packages_of(data)
        self.of: Dict[str, str] = {}
        self.used: Dict[str, List[str]] = {}
        for name, entry in self.packages.items():
            manager = manager_of(entry, self.default)
            if entry.get("kind") == "tool" and manager != "conan":
                continue  # tools run from Conan's environment; elsewhere nothing installs them
            self.of[name] = manager
            self.used.setdefault(manager, []).append(name)

    def uses(self, manager: str) -> bool:
        return manager in self.used

    def names(self, manager: str) -> List[str]:
        return list(self.used.get(manager, []))

    @property
    def managers(self) -> List[str]:
        """Every manager a package comes from, in MANAGERS order; the default
        alone when there are no packages."""
        found = [name for name in MANAGERS if name in self.used]
        return found or [self.default]

    @property
    def toolchain(self) -> str:
        """'conan', 'vcpkg' or '' (none): the toolchain the presets need. Raises
        ManagerError when both are used."""
        both = [name for name in TOOLCHAINS if name in self.used]
        if len(both) > 1:
            raise ManagerError(
                "Conan and vcpkg each need their own CMake toolchain, and deps.json takes packages from both "
                f"(conan: {', '.join(self.used['conan'])}; vcpkg: {', '.join(self.used['vcpkg'])}); "
                "move one side's packages to the other, or to fetch, cpm, conda, spack, xrepo or system")
        if both:
            return both[0]
        if not self.used and self.default in TOOLCHAINS:
            return self.default
        return ""

    def label(self) -> str:
        """'conan', or 'conan + fetch (catch2)' for a project that mixes them."""
        if len(self.managers) == 1:
            return self.managers[0]
        parts = []
        for manager in self.managers:
            names = self.used.get(manager, [])
            parts.append(manager if manager == self.default else f"{manager} ({', '.join(names)})")
        return " + ".join(parts)


def plan(root: str) -> Plan:
    return Plan(load(root))


# ---------------------------------------------------------------------------
# Versions: deps.json's refs are Conan's ('name/1.2.3', 'name/[>=1.2 <2]');
# each manager gets them in its own words.
# ---------------------------------------------------------------------------

_CONDITION = re.compile(r"^(>=|<=|>|<|==|=|~|\^)?\s*([0-9A-Za-z][0-9A-Za-z._+-]*)$")


def version_of(entry: Dict[str, object]) -> str:
    ref = str(entry.get("ref", ""))
    return ref.split("/", 1)[1] if "/" in ref else ""


def conditions(version: str) -> Optional[List[Tuple[str, str]]]:
    """[(op, version)] for a Conan version or range: '1.2.3' is [('==', '1.2.3')],
    '[>=1.2 <2]' is [('>=', '1.2'), ('<', '2')], '[~1.2]' and '[^1.2]' become
    their bounds, '[*]' is []. None when the range is more than one set of
    conditions ('||') or has options (', include_prerelease')."""
    version = version.strip()
    if not version.startswith("["):
        return [("==", version)] if version else []
    if not version.endswith("]"):
        return None
    body = version[1:-1].strip()
    if "||" in body or "," in body:
        return None
    found: List[Tuple[str, str]] = []
    for word in body.split():
        if word == "*":
            continue
        match = _CONDITION.match(word)
        if not match:
            return None
        op, number = match.group(1) or "==", match.group(2)
        if op == "=":
            op = "=="
        if op in ("~", "^"):
            parts = number.split(".")
            if not all(part.isdigit() for part in parts):
                return None
            if op == "^":
                place = next((i for i, part in enumerate(parts) if part != "0"), len(parts) - 1)
            else:
                place = min(1, len(parts) - 1) if len(parts) > 1 else 0
            upper = [*parts[:place], str(int(parts[place]) + 1)]
            found += [(">=", number), ("<", ".".join(upper))]
        else:
            found.append((op, number))
    return found


def _major_below(number: str) -> Optional[str]:
    """'3' for '4', '4.0' or '4.0.0': the last version line below a bound that
    is a whole major version; None otherwise."""
    parts = number.split(".")
    if not parts[0].isdigit() or int(parts[0]) < 1 or any(part not in ("0",) for part in parts[1:]):
        return None
    return str(int(parts[0]) - 1)


def conda_spec(name: str, entry: Dict[str, object]) -> str:
    """The conda MatchSpec of a package: its "conda" entry's spec, else its
    ref's version ('fmt=11.0.2', 'catch2>=3,<4')."""
    section = entry.get("conda") if isinstance(entry.get("conda"), dict) else {}
    package = str(section.get("package") or name)
    if section.get("spec"):
        return f"{package} {section['spec']}"
    found = conditions(version_of(entry))
    if found is None:
        raise ManagerError(f"'{name}': conda can't use the range in {entry.get('ref')!r}; "
                           f"give it as conda wants it: \"conda\": {{\"spec\": \">=1.2,<2\"}}")
    if not found:
        return package
    if len(found) == 1 and found[0][0] == "==":
        return f"{package}={found[0][1]}"
    return package + ",".join(f"{op}{number}" for op, number in found)


def spack_spec(name: str, entry: Dict[str, object]) -> str:
    """The Spack spec of a package: its "spack" entry's spec, else its name
    and its ref's version ('fmt@11.0.2', 'catch2@3:3')."""
    section = entry.get("spack") if isinstance(entry.get("spack"), dict) else {}
    if section.get("spec"):
        return str(section["spec"])
    found = conditions(version_of(entry))
    hard = f"'{name}': Spack can't use the range in {entry.get('ref')!r}; give the spec: " \
           "\"spack\": {\"spec\": \"" + name + "@1.2:1\"}"
    if found is None:
        raise ManagerError(hard)
    low, high = "", ""
    for op, number in found:
        if op == "==":
            return f"{name}@{number}"
        if op == ">=":
            low = number
        elif op == "<=":
            high = number
        elif op == "<":
            below = _major_below(number)
            if below is None:
                raise ManagerError(hard)
            high = below
        else:
            raise ManagerError(hard)
    if not low and not high:
        return name
    return f"{name}@{low}:{high}"


def xrepo_spec(name: str, entry: Dict[str, object]) -> str:
    """xrepo's package spec: 'fmt 11.0.2', 'catch2 >=3 <4', or its "xrepo"
    entry's package and version."""
    section = entry.get("xrepo") if isinstance(entry.get("xrepo"), dict) else {}
    package = str(section.get("package") or name)
    if section.get("version"):
        return f"{package} {section['version']}"
    found = conditions(version_of(entry))
    if found is None:
        raise ManagerError(f"'{name}': xrepo can't use the range in {entry.get('ref')!r}; "
                           f"give the version: \"xrepo\": {{\"version\": \">=1.2 <2\"}}")
    if not found:
        return package
    if len(found) == 1 and found[0][0] == "==":
        return f"{package} {found[0][1]}"
    return package + " " + " ".join(f"{op}{number}" for op, number in found)


def vcpkg_minimum(entry: Dict[str, object]) -> str:
    """The lowest version a ref allows ('version>=' in vcpkg.json), '' when it
    has no lower bound. vcpkg only knows minimums; the baseline picks the rest."""
    section = entry.get("vcpkg") if isinstance(entry.get("vcpkg"), dict) else {}
    if section.get("version"):
        return str(section["version"])
    for op, number in conditions(version_of(entry)) or []:
        if op in ("==", ">="):
            return number
    return ""


# ---------------------------------------------------------------------------
# vcpkg.json
# ---------------------------------------------------------------------------

def vcpkg_manifest(data: Dict[str, object]) -> Optional[Dict[str, object]]:
    """vcpkg.json for deps.json's packages on vcpkg (test packages in the
    'tests' feature); None when none are."""
    found = Plan(data)
    if not found.uses("vcpkg"):
        return None
    settings = data.get("vcpkg") if isinstance(data.get("vcpkg"), dict) else {}
    baseline = str(settings.get("baseline", "") or "")
    plain: List[object] = []
    tests: List[object] = []
    for name in found.names("vcpkg"):
        entry = found.packages[name]
        section = entry.get("vcpkg") if isinstance(entry.get("vcpkg"), dict) else {}
        dependency: Dict[str, object] = {"name": str(section.get("port") or name)}
        if section.get("features"):
            dependency["features"] = list(section["features"])
        if section.get("default_features") is False:
            dependency["default-features"] = False
        if section.get("platform"):
            dependency["platform"] = str(section["platform"])
        minimum = vcpkg_minimum(entry) if baseline else ""
        if minimum:
            dependency["version>="] = minimum
        item: object = dependency if len(dependency) > 1 else dependency["name"]
        (tests if entry.get("kind") == "test" else plain).append(item)
    manifest: Dict[str, object] = {"$comment": VCPKG_COMMENT}
    if baseline:
        manifest["builtin-baseline"] = baseline
    manifest["dependencies"] = plain
    if tests:
        manifest["features"] = {TESTS_FEATURE: {"description": "the packages the tests use",
                                                "dependencies": tests}}
    return manifest


def vcpkg_text(data: Dict[str, object]) -> Optional[str]:
    manifest = vcpkg_manifest(data)
    return None if manifest is None else json.dumps(manifest, indent=2) + "\n"


def edited_fixes(error: EditedError) -> List[str]:
    """The ways out of an EditedError, as commands."""
    return ([f"pk dep add {name}/VERSION --manager vcpkg --cmake-package NAME --target NAME::NAME    (its CMake names)"
             for name in error.ports[:3]]
            + [f"pk dep remove {name}" for name in error.gone[:3]]
            + ["pk dep switch    (writes vcpkg.json from deps.json again, whatever is in it now)"])


def read_file(path: str) -> Optional[str]:
    try:
        with open(path, encoding="utf-8", errors="surrogateescape") as file:
            return file.read()
    except OSError:
        return None


def vcpkg_ports(manifest: Dict[str, object]) -> Dict[str, object]:
    """A vcpkg.json's dependencies: {"fmt": ..., "catch2 (tests)": ...}."""
    features = manifest.get("features")
    sections = [("", manifest)] + [(f" ({name})", section) for name, section in
                                   (features.items() if isinstance(features, dict) else [])]
    return {(str(item.get("name", "?")) if isinstance(item, dict) else str(item)) + label: item
            for label, section in sections if isinstance(section, dict)
            for item in section.get("dependencies") or []}


def vcpkg_edits(old: str, known: str) -> Tuple[List[str], List[str]]:
    """What vcpkg.json has that a text pk wrote (or would write) doesn't, and the ports it lacks."""
    try:
        here = json.loads(old)
        ports, written = vcpkg_ports(here), json.loads(known)
    except (AttributeError, TypeError, ValueError):
        return ["something in it that isn't a vcpkg manifest"], []
    mine = vcpkg_ports(written)
    more = [name for name in ports if name not in mine]
    more += [f'"{key}" for {name}' for name, item in ports.items() if name in mine and isinstance(item, dict)
             for key in item if key != "name" and key not in (mine[name] if isinstance(mine[name], dict) else {})]
    more += [f'"{key}"' for key in here if key not in written and key != "features"]
    return more, [name for name in mine if name not in ports]


def check_vcpkg_json(root: str, text: Optional[str], before: Optional[Dict[str, object]] = None,
                     force: bool = False) -> None:
    """Raises when writing `text` would lose a vcpkg.json that isn't pk's, or
    (without `force`) what somebody changed in pk's ('vcpkg add port zlib').
    An edit is what differs from every text pk is known to have written: the
    last one (build/ keeps it), the one for `before` (deps.json as it was
    before this command) and `text`."""
    old = read_file(os.path.join(root, VCPKG_JSON))
    if old is None or old == text:
        return
    if VCPKG_COMMENT not in old:
        if text is not None:
            raise ManagerError(f"{VCPKG_JSON} was not written by pk; pk writes it from deps.json, so move its "
                               "dependencies into deps.json (\"manager\": \"vcpkg\") and delete it")
        return
    if force:
        return
    last = read_file(os.path.join(root, "build", VCPKG_LAST))
    was = vcpkg_text(before) if before else None
    known = [vcpkg_edits(old, each) for each in (last, was, text) if each]
    if old in (last, was) or not known:
        return
    more = [name for name in known[0][0] if all(name in each[0] for each in known)]
    gone = [name for name in known[0][1] if all(name in each[1] for each in known)] if last or was else []
    if more:
        raise EditedError(f"{VCPKG_JSON} has {', '.join(more)}, and deps.json, which pk writes it from, doesn't",
                          [name for name in more if re.match(r"[\w-]+$", name)])
    if gone:
        raise EditedError(f"{VCPKG_JSON} doesn't have {', '.join(gone)} any more, and deps.json, which pk writes it "
                          "from, does", gone=[name.split(" ")[0] for name in gone])
    if last is not None and last == text:
        raise EditedError(f"{VCPKG_JSON} was edited, and pk writes it from deps.json")


def write_vcpkg_json(root: str, data: Optional[Dict[str, object]] = None,
                     before: Optional[Dict[str, object]] = None, force: bool = False) -> Optional[str]:
    """Writes vcpkg.json when deps.json has packages on vcpkg, removes the one
    pk wrote when it has none; returns the path when it changed. `force`
    writes over what somebody put in pk's."""
    path = os.path.join(root, VCPKG_JSON)
    text = vcpkg_text(load(root) if data is None else data)
    check_vcpkg_json(root, text, before, force)
    old = read_file(path)
    last_path = os.path.join(root, "build", VCPKG_LAST)
    if text is None:
        if old is not None and VCPKG_COMMENT in old:
            os.remove(path)
            return path
        return None
    if read_file(last_path) != text:
        os.makedirs(os.path.dirname(last_path), exist_ok=True)
        write_text(last_path, text)
    if old == text:
        return None
    write_text(path, text)
    return path


# ---------------------------------------------------------------------------
# conda and Spack environments, under build/
# ---------------------------------------------------------------------------

CONDA_PREFIX = os.path.join("build", "conda")
SPACK_ENV = os.path.join("build", "spack")
SPACK_VIEW = "view"


def conda_request(data: Dict[str, object]) -> Tuple[List[str], List[str]]:
    """(channels, specs) of the conda environment; no specs when no package is
    on conda."""
    found = Plan(data)
    settings = data.get("conda") if isinstance(data.get("conda"), dict) else {}
    channels = [str(channel) for channel in settings.get("channels") or CONDA_CHANNELS]
    return channels, [conda_spec(name, found.packages[name]) for name in found.names("conda")]


# Build tools Spack would build from source (CMake with its own dependencies
# takes most of the time) unless it's told they're here: pk gives it the ones
# it uses itself. (Spack's package, pk's tool, its version in --version)
SPACK_TOOLS = (("cmake", "cmake", r"cmake version (\d+(?:\.\d+)+)"),
               ("ninja", "ninja", r"^(\d+(?:\.\d+)+)"),
               ("gmake", "make", r"GNU Make (\d+(?:\.\d+)+)"))


def spack_externals() -> List[Tuple[str, str, str]]:
    """(Spack package, version, prefix) of each build tool pk uses, for
    spack.yaml: a tool in a <prefix>/bin that says its version."""
    from . import tools
    from .common import capture

    found = []
    for package, tool, pattern in SPACK_TOOLS:
        path = tools.find(tool)
        if not path:
            continue
        folder = os.path.dirname(os.path.abspath(path))
        if os.path.basename(folder).lower() != "bin":
            continue
        match = re.search(pattern, capture([path, "--version"])[1], re.MULTILINE)
        if match:
            found.append((package, match.group(1), os.path.dirname(folder).replace(os.sep, "/")))
    return found


def spack_yaml(data: Dict[str, object], view: str, externals: Sequence[Tuple[str, str, str]] = ()) -> str:
    """spack.yaml of the Spack environment: every package on spack, viewed in
    `view` (an absolute path), with `externals` (spack_externals()) as
    packages Spack takes as they are instead of building them."""
    found = Plan(data)
    specs = [spack_spec(name, found.packages[name]) for name in found.names("spack")]
    lines = ["# Written by pk from deps.json (its packages on spack); change deps.json, not this file.",
             "spack:", "  specs:"]
    lines += [f"  - {json.dumps(spec)}" for spec in specs]
    lines.append(f"  view: {json.dumps(view.replace(os.sep, '/'))}")
    if externals:
        lines.append("  packages:")
        for package, version, prefix in externals:
            lines += [f"    {package}:", "      externals:", f"      - spec: {json.dumps(f'{package}@{version}')}",
                      f"        prefix: {json.dumps(prefix)}"]
    return "\n".join(lines) + "\n"


def _ok_vcpkg(folder: str) -> bool:
    return bool(folder) and os.path.isfile(os.path.join(folder, "scripts", "buildsystems", "vcpkg.cmake"))


def vcpkg_places() -> List[str]:
    """Where vcpkg is cloned when nothing says where, for this system only."""
    home = os.path.expanduser("~")
    places = [os.path.join(home, "vcpkg"), os.path.join(home, ".vcpkg")]
    if os.name == "nt":
        import glob

        places += ["C:/vcpkg", "C:/src/vcpkg", "C:/dev/vcpkg", "C:/tools/vcpkg"]
        for base in (os.environ.get("ProgramFiles", ""), os.environ.get("ProgramFiles(x86)", "")):
            if base:
                places += sorted(glob.glob(os.path.join(base, "Microsoft Visual Studio", "*", "*", "VC", "vcpkg")),
                                 reverse=True)
    elif sys.platform == "darwin":
        places += ["/opt/vcpkg", "/usr/local/share/vcpkg", "/opt/homebrew/share/vcpkg"]
    else:
        places += ["/opt/vcpkg", "/usr/local/share/vcpkg"]
    return places


def find_vcpkg_root() -> Tuple[str, str]:
    """(vcpkg's root, where it came from), or ('', why) when there's none: a
    root has scripts/buildsystems/vcpkg.cmake."""
    for variable in ("PK_VCPKG_ROOT", "VCPKG_ROOT"):
        value = os.environ.get(variable, "").strip()
        if value:
            if _ok_vcpkg(value):
                return os.path.normpath(value), variable
            return "", f"{variable}={value} has no scripts/buildsystems/vcpkg.cmake"
    from . import tools

    program = tools.find("vcpkg")
    if program:
        folder = os.path.dirname(os.path.realpath(program))
        if _ok_vcpkg(folder):
            return folder, "next to the vcpkg program"
    value = os.environ.get("VCPKG_INSTALLATION_ROOT", "").strip()
    if _ok_vcpkg(value):
        return os.path.normpath(value), "VCPKG_INSTALLATION_ROOT"
    for place in vcpkg_places():
        if _ok_vcpkg(place):
            return os.path.normpath(place), place
    return "", "not found"


VCPKG_REGISTRY = "https://github.com/microsoft/vcpkg"


def vcpkg_has_ports(root: str) -> bool:
    """A vcpkg clone has the registry's ports; Visual Studio's (and the
    one-line installer's) has none, and needs vcpkg.json's baseline."""
    return bool(root) and os.path.isdir(os.path.join(root, "ports"))


def vcpkg_baseline(root: str) -> Tuple[str, str]:
    """(a registry commit for vcpkg.json's builtin-baseline, where it came
    from): the clone's own commit when vcpkg is a clone with its ports, else
    the registry's newest one (git ls-remote); ('', why) without either."""
    import subprocess

    from . import tools

    forced = os.environ.get("PK_VCPKG_BASELINE", "").strip()
    if forced.lower() in ("none", "off"):
        return "", "PK_VCPKG_BASELINE=none"
    if forced:
        if not re.match(r"^[0-9a-f]{40}$", forced):
            return "", f"PK_VCPKG_BASELINE={forced} is not a 40-hex commit"
        return forced, "PK_VCPKG_BASELINE"
    git = tools.find("git")
    if not git:
        return "", "git is not here"
    if vcpkg_has_ports(root) and os.path.exists(os.path.join(root, ".git")):
        try:
            result = subprocess.run([git, "-C", root, "rev-parse", "HEAD"], capture_output=True, text=True,
                                    timeout=30)
            if result.returncode == 0 and re.match(r"^[0-9a-f]{40}$", result.stdout.strip()):
                return result.stdout.strip(), f"the commit of {root}"
        except (OSError, subprocess.SubprocessError):
            pass
    try:
        result = subprocess.run([git, "ls-remote", VCPKG_REGISTRY, "HEAD"], capture_output=True, text=True,
                                timeout=60)
    except (OSError, subprocess.SubprocessError) as error:
        return "", f"git ls-remote {VCPKG_REGISTRY}: {error}"
    found = result.stdout.split()[:1]
    if result.returncode != 0 or not found or not re.match(r"^[0-9a-f]{40}$", found[0]):
        return "", f"git ls-remote {VCPKG_REGISTRY} failed: {(result.stderr or '').strip()[-200:]}"
    return found[0], f"{VCPKG_REGISTRY}'s newest commit"


def ensure_vcpkg_baseline(data: Dict[str, object], root: Optional[str] = None) -> Tuple[str, str]:
    """Gives deps.json a vcpkg baseline when packages are on vcpkg and it has
    none: (the commit, where it came from), ('', '') when nothing was needed,
    ('', why) when none could be found."""
    if not Plan(data).uses("vcpkg"):
        return "", ""
    settings = data.get("vcpkg") if isinstance(data.get("vcpkg"), dict) else {}
    if settings.get("baseline"):
        return "", ""
    commit, where = vcpkg_baseline(find_vcpkg_root()[0] if root is None else root)
    if commit:
        data["vcpkg"] = dict(settings, baseline=commit)
    return commit, where


def conda_places() -> List[str]:
    """Folders conda, mamba and micromamba installers put them in, for this
    system only."""
    home = os.path.expanduser("~")
    places: List[str] = []
    for variable in ("MAMBA_EXE", "CONDA_EXE"):
        value = os.environ.get(variable, "")
        if value:
            places.append(os.path.dirname(value))
    base = os.environ.get("CONDA", "")
    roots = [base] if base else []
    roots += [os.path.join(home, name) for name in ("miniforge3", "mambaforge", "miniconda3", "anaconda3")]
    if os.name == "nt":
        for root in roots:
            places += [os.path.join(root, "condabin"), os.path.join(root, "Scripts"),
                       os.path.join(root, "Library", "bin")]
        program_data = os.environ.get("ProgramData", "")
        if program_data:
            for name in ("miniforge3", "miniconda3", "anaconda3"):
                places += [os.path.join(program_data, name, "condabin")]
        local = os.environ.get("LOCALAPPDATA", "")
        if local:
            places.append(os.path.join(local, "micromamba"))
    else:
        for root in roots:
            places += [os.path.join(root, "condabin"), os.path.join(root, "bin")]
        places += [os.path.join(home, "micromamba", "bin"), os.path.join(home, ".local", "bin")]
    return [place for place in places if place and os.path.isdir(place)]


def find_conda() -> Tuple[str, str]:
    """(the conda tool, its kind: micromamba, mamba or conda), or ('', why)."""
    import shutil

    from . import tools

    value = os.environ.get("PK_CONDA", "").strip()
    if value:
        found = tools.find(value)
        if not found:
            return "", f"PK_CONDA={value} is not a program"
        return found, conda_kind(found)
    for name in ("micromamba", "mamba", "conda"):
        found = tools.find(name)
        if found:
            return found, name
    for name in ("micromamba", "mamba", "conda"):
        for place in conda_places():
            found = shutil.which(name, path=place)
            if found:
                return os.path.normpath(found), name
    return "", "not found"


def conda_kind(program: str) -> str:
    base = os.path.basename(program).lower()
    for name in ("micromamba", "mamba", "conda"):
        if base.startswith(name):
            return name
    return "conda"


def find_spack() -> Tuple[str, str]:
    """(the spack program, where it came from), or ('', why)."""
    import shutil

    from . import tools

    value = os.environ.get("PK_SPACK", "").strip()
    if value:
        found = tools.find(value)
        return (found, "PK_SPACK") if found else ("", f"PK_SPACK={value} is not a program")
    found = tools.find("spack")
    if found:
        return found, tools.where("spack")
    roots = [os.environ.get("SPACK_ROOT", ""), os.path.join(os.path.expanduser("~"), "spack")]
    for root in roots:
        if root:
            found = shutil.which("spack", path=os.path.join(root, "bin"))
            if found:
                return os.path.normpath(found), root
    return "", "not found"


def conda_lib_dir(prefix: str) -> str:
    """Where a conda environment keeps its shared libraries on this system."""
    return os.path.join(prefix, "Library", "bin") if os.name == "nt" else os.path.join(prefix, "lib")


# ---------------------------------------------------------------------------
# Presets and switching
# ---------------------------------------------------------------------------

def write_text(path: str, text: str) -> None:
    with open(path, "w", encoding="utf-8", errors="surrogateescape", newline="\n") as file:
        file.write(text)


def _base_block(build_type: str) -> "re.Pattern[str]":
    known = "|".join(re.escape(TOOLCHAIN_LINES[name].format(type=build_type)) for name in TOOLCHAINS)
    return re.compile(rf'("name": "{build_type.lower()}-base",(\r?\n)([ \t]*)"hidden": true,\r?\n)'
                      rf'([ \t]*(?:{known})\r?\n)?')


def presets_toolchain(path: str) -> str:
    """'conan', 'vcpkg', '' (none) or 'mixed': the toolchain the native build
    type presets have now."""
    try:
        with open(path, encoding="utf-8", errors="surrogateescape", newline="") as file:
            text = file.read()
    except OSError:
        return ""
    found = set()
    for build_type in TYPES:
        match = _base_block(build_type).search(text)
        if not match:
            continue
        line = (match.group(4) or "").strip()
        found.add(next((name for name in TOOLCHAINS if line == TOOLCHAIN_LINES[name].format(type=build_type)), ""))
    if len(found) > 1:
        return "mixed"
    return found.pop() if found else ""


def set_presets(path: str, conan: Optional[bool] = None, toolchain: Optional[str] = None) -> bool:
    """Gives the native build type presets (debug-base ... minsizerel-base)
    the toolchain of `toolchain` ('conan', 'vcpkg' or '' for none); conan=True
    or False is the older spelling. Cross presets keep theirs: cross builds
    need Conan. False when nothing changed."""
    if toolchain is None:
        toolchain = "conan" if conan else ""
    try:
        with open(path, encoding="utf-8", errors="surrogateescape", newline="") as file:
            text = file.read()
    except OSError:
        return False
    before = text
    for build_type in TYPES:
        wanted = TOOLCHAIN_LINES[toolchain].format(type=build_type) if toolchain else ""

        def replace(match: "re.Match[str]", wanted: str = wanted) -> str:
            return match.group(1) + (f"{match.group(3)}{wanted}{match.group(2)}" if wanted else "")

        text = _base_block(build_type).sub(replace, text)
    if text == before:
        return False
    write_text(path, text)
    return True


def apply(root: str, presets: str, data: Optional[Dict[str, object]] = None,
          before: Optional[Dict[str, object]] = None, force: bool = False) -> List[str]:
    """Gives the presets the toolchain deps.json's managers need and writes (or
    removes) vcpkg.json; returns what changed."""
    data = load(root) if data is None else data
    toolchain = Plan(data).toolchain
    changed = []
    if set_presets(presets, toolchain=toolchain):
        changed.append(presets)
    written = write_vcpkg_json(root, data, before, force)
    if written:
        changed.append(written)
    return changed


def missing_entries(data: Dict[str, object]) -> List[str]:
    """Packages on fetch or cpm with no entry of their own: they have no source."""
    found = Plan(data)
    missing = []
    for manager in NEEDS_ENTRY:
        for name in found.names(manager):
            entry = found.packages[name]
            if entry.get("cmake") and manager not in entry:
                missing.append(name)
    return missing


def fill_known(data: Dict[str, object]) -> None:
    """Gives every package on a manager QCDX knows it on the entry it needs."""
    found = Plan(data)
    for manager, known in KNOWN.items():
        for name in found.names(manager):
            entry = found.packages[name]
            if name in known and manager not in entry and entry.get("cmake") is not False:
                entry[manager] = json.loads(json.dumps(known[name]))


def ordered(data: Dict[str, object]) -> Dict[str, object]:
    """schema, manager, the managers' settings, packages, then anything else."""
    out: Dict[str, object] = {"schema": data.get("schema", 1)}
    if default_of(data) != DEFAULT:
        out["manager"] = default_of(data)
    for key in SETTING_KEYS:
        if key in data:
            out[key] = data[key]
    for key, value in data.items():
        if key not in out and key not in ("schema", "manager"):
            out[key] = value
    return out


def switch(root: str, presets: str, manager: str) -> Tuple[List[str], List[str]]:
    """Moves the project's default to `manager`; returns what changed and the
    packages that still need an entry by hand (fetch, cpm)."""
    if manager not in MANAGERS:
        raise ManagerError(f"'{manager}' is not a package manager QCDX knows: {', '.join(MANAGERS)}")
    path = manifest_path(root)
    try:
        with open(path, encoding="utf-8", errors="surrogateescape") as file:
            data = json.load(file)
    except OSError:
        data = {"schema": 1, "packages": {}}
    except ValueError as error:
        raise ManagerError(f"deps.json is not valid JSON: {error}") from error
    if not isinstance(data, dict):
        raise ManagerError("deps.json's top level is not an object")

    before = json.loads(json.dumps(data))
    data["manager"] = manager
    for entry in packages_of(data).values():
        if entry.get("manager") == manager:
            del entry["manager"]  # the default now
    fill_known(data)
    ensure_vcpkg_baseline(data)
    data = ordered(data)
    Plan(data).toolchain  # raises when Conan and vcpkg would both be needed
    check_vcpkg_json(root, vcpkg_text(data), before)

    changed = []
    text = json.dumps(data, indent=2) + "\n"
    try:
        with open(path, encoding="utf-8", errors="surrogateescape") as file:
            old = file.read()
    except OSError:
        old = ""
    if text != old:
        write_text(path, text)
        changed.append(path)
    changed += apply(root, presets, data, force=True)
    return changed, missing_entries(data)


def conanfile_filters(root: str) -> bool:
    """Whether conanfile.py keeps to the packages on Conan (reads their
    "manager"); older ones install every package in deps.json."""
    try:
        with open(pktree.load_or_exit(root).path(root, "recipe"), encoding="utf-8", errors="surrogateescape") as file:
            text = file.read()
    except OSError:
        return True
    return re.search(r"""get\(\s*["']manager["']""", text) is not None
