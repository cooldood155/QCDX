"""Shared kits: one copy of each kit on a machine, used by every project that
names it, instead of a copy of the kit in every project.

    ~/.pk/kits/                  PK_KITS moves it (default $PK_HOME/kits)
      stock/0.5.0/               the kit of a QCDX release, as it ships
      saved/NAME/                a kit saved with 'pk kit save NAME'
        kit.json                 what it is: kind, version, base, hash
        cmake/projectkit/        the kit, laid out like QCDX itself
        cmake/QCDXConfig.cmake   ...
        scripts/pk.py            the launchers
        .github/actions/pk-setup/

A project on a shared kit has .pk/kit.conf ('kit = 0.5.0', or the name of a
saved kit) and no kit in its tree, except the files pulled in to change them
('pk kit pull'). Those sit where the kit would be (cmake/projectkit/ in the
classic tree) and are laid over the shared kit: into build/pk-kit/ for pk and
the launchers (compose()), into each build tree's pk-kit/ for CMake
(.pk/kit.cmake).

Standard library only, Python 3.9+, and no imports from pklib: the global pk
and the launchers load this file by its path.
"""

from __future__ import annotations

import datetime
import hashlib
import json
import os
import re
import shutil
import stat
import sys
import time
from typing import Dict, Iterable, List, Optional, Tuple

FORMAT = 1
KIT_CONF = ".pk/kit.conf"
LOCATOR = ".pk/kit.cmake"
TREE_CONF = ".pk/tree.conf"
COMPOSED = "build/pk-kit"
STAMP = ".pk-composed"
MANIFEST = "kit.json"
KINDS = ("stock", "saved")

# What a kit in the store holds, as paths inside QCDX (and inside a kit).
BODY = "cmake/projectkit"
PACKAGE = ("cmake/QCDXConfig.cmake", "cmake/QCDXConfigVersion.cmake")
SCRIPTS = ("pk.py", "verify.py", "package.py", "release.py", "bootstrap.py")
PK_SETUP = ".github/actions/pk-setup"
FRONT = tuple(f"scripts/{name}" for name in SCRIPTS) + (PK_SETUP,)

SKIP_DIRS = {"__pycache__", ".pytest_cache", ".ruff_cache", "build"}
SKIP_SUFFIXES = (".pyc", ".pyo")

_VERSION = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+(?:[-+][0-9A-Za-z.+-]+)?")
_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_.-]{0,63}")
_LINE = re.compile(r"\s*(?:PK_TREE_)?([A-Za-z][A-Za-z0-9_-]*)\s*=\s*(.*?)\s*(?:#.*)?$", re.IGNORECASE)


class KitError(Exception):
    """A kit that cannot be used; `fixes` are what to do, one line each."""

    def __init__(self, message: str, why: str = "", fixes: Iterable[str] = (), code: str = "PK210") -> None:
        super().__init__(message)
        self.message = message
        self.why = why
        self.fixes = list(fixes)
        self.code = code


# -- where things are -----------------------------------------------------------

def home() -> str:
    return os.environ.get("PK_HOME") or os.path.join(os.path.expanduser("~"), ".pk")


def store() -> str:
    return os.environ.get("PK_KITS") or os.path.join(home(), "kits")


def is_version(ref: str) -> bool:
    return bool(_VERSION.fullmatch(ref))


def kind_of(ref: str) -> str:
    return "stock" if is_version(ref) else "saved"


def ref_problem(ref: str) -> str:
    """Why `ref` cannot name a kit, or ''."""
    if is_version(ref):
        return ""
    if not _NAME.fullmatch(ref):
        return (f"'{ref}' is not a kit: a version (0.5.0) or a saved kit's name (a letter, then letters, "
                "digits and _ . -, at most 64)")
    if ref.lower() in ("stock", "saved", "vendored", "shared", "none", "all"):
        return f"'{ref}' is a word pk kit keeps for itself; pick another name"
    return ""


def kit_dir(ref: str) -> str:
    return os.path.join(store(), kind_of(ref), ref)


def body(kit: str) -> str:
    """The kit's cmake/projectkit/ folder."""
    return os.path.join(kit, *BODY.split("/"))


def shareable(projectkit: str) -> bool:
    """Only kits that know about shared kits can be one (QCDX after 0.4.0)."""
    return os.path.isfile(os.path.join(projectkit, "scripts", "pklib", "kits.py"))


def version_of(projectkit: str) -> str:
    try:
        with open(os.path.join(projectkit, "VERSION"), encoding="utf-8") as file:
            return file.read().strip()
    except OSError:
        return ""


# -- files and hashes -------------------------------------------------------------

def files(top: str) -> List[str]:
    """Every file below top, relative with '/', sorted; caches, compiled
    Python and build output left out."""
    found = []
    for directory, dirs, names in os.walk(top):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        relative = os.path.relpath(directory, top).replace(os.sep, "/")
        for name in sorted(names):
            if name.endswith(SKIP_SUFFIXES):
                continue
            found.append(name if relative == "." else f"{relative}/{name}")
    return found


def file_hash(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as file:
        for block in iter(lambda: file.read(1 << 16), b""):
            digest.update(block)
    return digest.hexdigest()


def same_file(first: str, second: str) -> bool:
    try:
        if os.path.getsize(first) != os.path.getsize(second):
            return False
        with open(first, "rb") as one, open(second, "rb") as two:
            return one.read() == two.read()
    except OSError:
        return False


def content(layout: str) -> List[str]:
    """What a kit is, in a folder laid out like QCDX: cmake/projectkit/, the
    CMake package files and the front files, relative with '/'. A QCDX
    checkout and the store kit made from it have the same content."""
    found = [f"{BODY}/{name}" for name in files(body(layout))]
    found += [path for path in PACKAGE if os.path.isfile(os.path.join(layout, *path.split("/")))]
    for path in FRONT:
        full = os.path.join(layout, *path.split("/"))
        if os.path.isdir(full):
            found += [f"{path}/{name}" for name in files(full)]
        elif os.path.isfile(full):
            found.append(path)
    return sorted(found)


def tree_hash(layout: str) -> str:
    """One hash of a kit's content (kit.json is not part of it)."""
    digest = hashlib.sha256()
    for relative in content(layout):
        digest.update(f"{relative}\0{file_hash(os.path.join(layout, *relative.split('/')))}\n".encode())
    return digest.hexdigest()


def disk_size(top: str) -> int:
    total = 0
    for directory, _dirs, names in os.walk(top):
        for name in names:
            try:
                total += os.lstat(os.path.join(directory, name)).st_size
            except OSError:
                pass
    return total


def _writable(function, path, _info) -> None:  # noqa: ANN001
    os.chmod(path, stat.S_IWRITE)
    function(path)


def remove_tree(path: str) -> None:
    if os.path.isdir(path) and not os.path.islink(path):
        if sys.version_info >= (3, 12):
            shutil.rmtree(path, onexc=_writable)
        else:
            shutil.rmtree(path, onerror=_writable)
    elif os.path.lexists(path):
        os.remove(path)


def copy_file(source: str, target: str) -> None:
    os.makedirs(os.path.dirname(target), exist_ok=True)
    shutil.copy2(source, target)
    os.chmod(target, os.stat(target).st_mode | stat.S_IWUSR)  # a read-only QCDX (Nix, a module folder) too


def copy_tree(source: str, target: str) -> None:
    for relative in files(source):
        copy_file(os.path.join(source, *relative.split("/")), os.path.join(target, *relative.split("/")))


def now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat()


# -- the store -------------------------------------------------------------------

def read_manifest(kit: str) -> Dict[str, object]:
    try:
        with open(os.path.join(kit, MANIFEST), encoding="utf-8") as file:
            data = json.load(file)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def write_manifest(kit: str, data: Dict[str, object]) -> None:
    with open(os.path.join(kit, MANIFEST), "w", encoding="utf-8", newline="\n") as file:
        json.dump(data, file, indent=2)
        file.write("\n")


def installed() -> List[Dict[str, object]]:
    """Every kit in the store: its kit.json, plus 'ref', 'kind' and 'path'."""
    found = []
    for kind in KINDS:
        folder = os.path.join(store(), kind)
        if not os.path.isdir(folder):
            continue
        for ref in sorted(os.listdir(folder)):
            path = os.path.join(folder, ref)
            if ref.startswith(".") or not os.path.isdir(path):
                continue
            data = read_manifest(path)
            data.update(ref=ref, kind=kind, path=path)
            found.append(data)
    return found


def find(ref: str) -> Optional[str]:
    """The store folder of an installed kit, or None."""
    path = kit_dir(ref)
    return path if os.path.isfile(os.path.join(body(path), "ProjectKit.cmake")) else None


def layout_of(source: str) -> Optional[str]:
    """The folder holding cmake/projectkit/ in a QCDX checkout, an extracted
    wheel (qcdx/data/kit) or a store kit; None when it has none."""
    for candidate in (source, os.path.join(source, "qcdx", "data", "kit"), os.path.join(source, "data", "kit"),
                      os.path.join(source, "src", "qcdx", "data", "kit")):
        if os.path.isfile(os.path.join(body(candidate), "ProjectKit.cmake")):
            return candidate
    return None


def store_kit(source: str, ref: str, extra: Dict[str, object], force: bool = False,
              front: Optional[Dict[str, str]] = None) -> str:
    """Copies the kit at `source` (laid out like QCDX: cmake/projectkit/ and
    maybe scripts/, .github/actions/pk-setup/) into the store as `ref`.
    `front` maps front paths (scripts/pk.py, ...) to other files to take
    them from. The copy is made next to its place and moved there, so a kit
    in the store is never half written."""
    target = kit_dir(ref)
    if os.path.exists(target) and not force:
        raise KitError(f"kit '{ref}' is already installed", fixes=[f"pk kit remove {ref}", "--force replaces it"],
                       code="PK211")
    os.makedirs(os.path.dirname(target), exist_ok=True)
    temporary = os.path.join(os.path.dirname(target), f".{ref}.new-{os.getpid()}")
    remove_tree(temporary)
    try:
        copy_tree(body(source), body(temporary))
        for relative in PACKAGE:
            path = os.path.join(source, *relative.split("/"))
            if os.path.isfile(path):
                copy_file(path, os.path.join(temporary, *relative.split("/")))
        for relative in FRONT:
            path = (front or {}).get(relative) or os.path.join(source, *relative.split("/"))
            if os.path.isdir(path):
                copy_tree(path, os.path.join(temporary, *relative.split("/")))
            elif os.path.isfile(path):
                copy_file(path, os.path.join(temporary, *relative.split("/")))
        data: Dict[str, object] = {"format": FORMAT, "kind": kind_of(ref), "name": ref,
                                   "version": version_of(body(temporary)), "created": now()}
        data.update(extra)
        data["hash"] = tree_hash(temporary)
        write_manifest(temporary, data)
        if force and os.path.exists(target):
            old = os.path.join(os.path.dirname(target), f".{ref}.old-{os.getpid()}")
            os.replace(target, old)
            remove_tree(old)
        try:
            os.replace(temporary, target)
        except OSError:  # another pk stored it meanwhile, and a project may be building with it already
            if find(ref) is None:
                raise
            remove_tree(temporary)
    except BaseException:
        remove_tree(temporary)
        raise
    return target


def check(kit: str) -> List[str]:
    """What is wrong with a kit in the store; [] when it is as installed."""
    data = read_manifest(kit)
    if not data:
        return [f"no {MANIFEST}"]
    if not os.path.isfile(os.path.join(body(kit), "ProjectKit.cmake")):
        return [f"no {BODY}/ProjectKit.cmake"]
    if data.get("hash") and data.get("hash") != tree_hash(kit):
        return ["its files changed since it was installed (edit kits in a project: 'pk kit pull')"]
    return []


# -- a project -------------------------------------------------------------------

def read_conf(path: str) -> Dict[str, str]:
    values: Dict[str, str] = {}
    try:
        with open(path, "rb") as file:
            data = file.read()
    except OSError:
        return values
    text = data.decode("utf-16" if data[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig", "replace")
    for line in text.splitlines():
        if not line.strip() or line.strip().startswith("#"):
            continue
        match = _LINE.match(line)
        if match:
            values[match.group(1).lower().replace("_", "-")] = match.group(2).strip("\"'")
    return values


def shared_ref(root: str) -> str:
    """The shared kit the project uses, or '' when the kit is in its tree."""
    return read_conf(os.path.join(root, *KIT_CONF.split("/"))).get("kit", "")


CONF_TEXT = """\
# Written by 'pk kit': this project uses a shared kit, the one QCDX keeps in
# ~/.pk/kits (PK_KITS moves it), instead of a copy in its tree. Files of the
# kit pulled in to change them ('pk kit pull') sit where the kit would be and
# are laid over it. 'pk kit' shows it all; 'pk kit vendor' puts the kit back.
kit = {ref}
"""


def write_conf(root: str, ref: str) -> None:
    path = os.path.join(root, *KIT_CONF.split("/"))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as file:
        file.write(CONF_TEXT.format(ref=ref))


def kit_part(root: str) -> str:
    """Where the project's kit is (or would be), relative with '/'."""
    return read_conf(os.path.join(root, *TREE_CONF.split("/"))).get("kit", "") or BODY


def pulled(root: str) -> List[str]:
    """The kit files a shared project has in its tree, relative to the kit."""
    folder = os.path.join(root, *kit_part(root).split("/"))
    return files(folder) if os.path.isdir(folder) else []


def stamp_text(base: str, root: str, names: List[str]) -> str:
    folder = os.path.join(root, *kit_part(root).split("/"))
    lines = [f"format={FORMAT}", f"base={os.path.abspath(base)}",
             f"base-hash={read_manifest(os.path.dirname(os.path.dirname(base))).get('hash', '')}"]
    lines += [f"file={name} {file_hash(os.path.join(folder, *name.split('/')))}" for name in names]
    return "\n".join(lines) + "\n"


def compose(root: str, base: str, names: Optional[List[str]] = None) -> str:
    """The kit a project with pulled files runs: `base` (a cmake/projectkit
    folder) with the files in the project's kit folder laid over it, in
    build/pk-kit/. Made again only when the base or a pulled file changed."""
    names = pulled(root) if names is None else names
    target = os.path.join(root, *COMPOSED.split("/"))
    stamp = stamp_text(base, root, names)
    try:
        with open(os.path.join(target, STAMP), encoding="utf-8") as file:
            if file.read() == stamp:
                return target
    except OSError:
        pass
    folder = os.path.join(root, *kit_part(root).split("/"))
    temporary = f"{target}.tmp-{os.getpid()}"
    remove_tree(temporary)
    copy_tree(base, temporary)
    for name in names:
        copy_file(os.path.join(folder, *name.split("/")), os.path.join(temporary, *name.split("/")))
    with open(os.path.join(temporary, STAMP), "w", encoding="utf-8", newline="\n") as file:
        file.write(stamp)
    remove_tree(target)
    for wait in (0.01, 0.05, 0.1, 0.2, 0.4, 0):
        try:
            os.replace(temporary, target)
            return target
        except OSError:
            if os.path.isdir(target):  # another pk made it at the same moment
                break
            if os.name != "nt" or not wait:
                raise
            time.sleep(wait)  # Windows, while an antivirus has a file of it open
    remove_tree(temporary)
    return target


def missing_kit(ref: str) -> KitError:
    where = kit_dir(ref).replace(os.sep, "/")
    if is_version(ref):
        return KitError(f"this project uses the shared kit {ref}, which is not installed here",
                        why=f".pk/kit.conf names it, and {where} is not there",
                        fixes=[f"pk kit install {ref}",
                               f"pip install qcdx=={ref} && python -m qcdx kit install {ref}    (no pk here: CI)"],
                        code="PK206")
    return KitError(f"this project uses the saved kit '{ref}', which is not on this machine",
                    why=f".pk/kit.conf names it, and {where} is not there; saved kits live on the machine that "
                        "saved them",
                    fixes=[f"pk kit import FILE    (FILE from 'pk kit export {ref} FILE' where it is saved)",
                           "pk kit pull --changes    (where it is saved: its changes into the project, so the stock "
                           "kit and the project are all CI needs)"],
                    code="PK206")


def locate(root: str) -> Optional[str]:
    """The cmake/projectkit folder the project at root runs: its own (in its
    tree), or its shared kit with any pulled files laid over it. None when
    the project's kit is in its tree."""
    ref = shared_ref(root)
    if not ref:
        return None
    problem = ref_problem(ref)
    if problem:
        raise KitError(f"{KIT_CONF}: {problem}", fixes=["pk kit use VERSION|NAME"], code="PK208")
    kit = find(ref)
    if kit is None:
        raise missing_kit(ref)
    base = body(kit)
    names = pulled(root)
    return compose(root, base, names) if names else base


def render(error: KitError) -> str:
    """The error in pk's shape, for the launchers (they cannot load the kit's
    problems.py before they found the kit)."""
    lines = [f"error[{error.code}]: {error.message}"]
    if error.why:
        lines.append(f"   why  {error.why}")
    for index, fix in enumerate(error.fixes):
        lines.append(f"   {'fix' if index == 0 else ' or'}  {fix}")
    lines.append(f"  docs  pk explain {error.code}")
    return "\n".join(lines) + "\n"


# -- front files: the launchers and pk-setup a shared project keeps --------------

def front_pairs(root: str) -> List[Tuple[str, str]]:
    """(path in a kit, path in the project) of the front files the project
    has: the launchers wherever its scripts are, pk-setup when it has CI."""
    tree = read_conf(os.path.join(root, *TREE_CONF.split("/")))
    scripts = tree.get("scripts", "") or "scripts"
    omit = set(re.split(r"[,\s]+", tree.get("omit", ""))) - {""}
    pairs = [(f"scripts/{name}", f"{scripts}/{name}") for name in SCRIPTS]
    has_ci = not {"verify-ci", "release-ci"} <= omit
    if has_ci or os.path.isdir(os.path.join(root, *PK_SETUP.split("/"))):
        pairs.append((PK_SETUP, PK_SETUP))
    return pairs


def front_files(kit: str, root: str) -> List[Tuple[str, str]]:
    """(file in the kit, file in the project) for every front file."""
    found = []
    for up, here in front_pairs(root):
        source = os.path.join(kit, *up.split("/"))
        if os.path.isdir(source):
            for name in files(source):
                found.append((f"{up}/{name}", f"{here}/{name}"))
        elif os.path.isfile(source):
            found.append((up, here))
    return found
