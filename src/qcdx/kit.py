"""pk kit: kits installed once per machine and shared by projects.

A project made by 'pk new' has its own copy of the kit (vendored, ~1 MB). On
a shared kit it has none: .pk/kit.conf names a kit in ~/.pk/kits, and only
the kit files pulled in to change them are in its tree ('pk kit pull').
pklib/kits.py (in the kit) has the store and the project's side of it; this
module is the commands.

The global pk runs 'pk kit' itself, inside a project too: a project's own kit
may be older than the commands.
"""

from __future__ import annotations

import difflib
import os
import re
import sys
import tempfile
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from . import errors, registry, resources, system
from .readme import share_docs

USAGE = """\
usage: pk kit [COMMAND] [ARG...]

Kits are installed once per machine (in {store}) and shared by every
project that names one. KIT is a version (0.5.0) or a saved kit's name.

the kits here
  pk kit list [--check]              every installed kit, its size, and the projects using it
  pk kit install [VERSION] [--from=PATH] [--as=NAME] [--force]
                                     the kit this project uses, or this QCDX's; another
                                     release's (from PyPI); or one from a QCDX checkout, a
                                     wheel, or a 'pk kit export' .zip
  pk kit remove KIT... [--force] [--yes]
                                     delete installed or saved kits (--force: even if in use)
  pk kit prune [--yes] [--dry-run]   delete the stock kits no known project uses
  pk kit check [KIT...]              are the kits still what was installed
  pk kit path KIT                    where a kit is
  pk kit export KIT [FILE]           a kit as a .zip, for another machine ('pk kit import')
  pk kit import FILE [--as=NAME] [--force]

a project's kit (run inside the project)
  pk kit [status]                    where the kit comes from, and what is pulled in
  pk kit share [KIT] [--save=NAME | --keep | --discard] [--yes]
                                     use a shared kit instead of the copy in the tree; the
                                     flag says what happens to changes made to that copy
  pk kit use KIT [--force]           switch to another shared kit (version or saved kit)
  pk kit pull PATH... | --all | --changes [--force]
                                     copy kit files into the project to change them (PATH is
                                     inside the kit: Dependencies.cmake, scripts/pklib, docs)
  pk kit drop [PATH...] [--save=NAME | --discard] [--yes]
                                     remove pulled files (all of them without PATH)
  pk kit save NAME [--use] [--force] [--description=TEXT]
                                     save this project's kit, its changes included, for
                                     other projects ('pk new --kit=NAME', 'pk kit use NAME')
  pk kit diff [PATH...]              what this project changed in its kit
  pk kit vendor                      put the whole kit back into the project's tree"""

LOCATOR_LINE = 'include("${CMAKE_CURRENT_LIST_DIR}/.pk/kit.cmake")'
SHARED_PATH = '"${PK_KIT_DIR}"'
EXPORTS = (".pk/kit.conf", ".pk/kit.cmake")
INDEX = "https://pypi.org/pypi"


class Fail(Exception):
    def __init__(self, code: str, message: str, why: str = "", fixes: Sequence[str] = ()) -> None:
        super().__init__(message)
        self.code, self.message, self.why, self.fixes = code, message, why, list(fixes)


def K():  # -> pklib.kits of this QCDX
    return resources.kits()


def say(text: str) -> None:
    print(text)


def short(path) -> str:
    """A path with the home folder as ~."""
    text = str(path)
    home = os.path.expanduser("~")
    if text == home or text.startswith(home + os.sep):
        text = "~" + text[len(home):]
    return text.replace(os.sep, "/")


def plural(count: int, word: str) -> str:
    return f"{count} {word}{'' if count == 1 else 's'}"


def size_text(size: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return ""


def interactive() -> bool:
    return os.environ.get("PK_INTERACTIVE") == "1" or (sys.stdin.isatty() and sys.stdout.isatty())


def confirm(prompt: str) -> bool:
    try:
        return system.typed(f"{prompt} [y/N] ").lower() in ("y", "yes")
    except EOFError:
        return False


def choose(question: str, choices: Sequence[Tuple[str, str]]) -> str:
    """Asks for one of `choices` (key, meaning); '' when there is no answer."""
    say(question)
    for index, (_key, meaning) in enumerate(choices, 1):
        say(f"  {index}. {meaning}")
    while True:
        try:
            answer = system.typed(f"choose 1-{len(choices)}: ")
        except EOFError:
            return ""
        if not answer:
            return ""
        if answer.isdigit() and 1 <= int(answer) <= len(choices):
            return choices[int(answer) - 1][0]
        say(f"  '{answer}' is not 1-{len(choices)}")


def ask_name(prompt: str) -> str:
    try:
        return system.typed(prompt)
    except EOFError:
        return ""


def write_lf(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", errors="surrogateescape", newline="\n") as file:
        file.write(text)


# -- the store --------------------------------------------------------------------

def own() -> str:
    return resources.version()


def install_own(force: bool = False) -> str:
    source = resources.real_kit_root()
    try:
        return K().store_kit(str(source), own(), {"origin": f"QCDX {own()}", "commit": resources.commit()}, force)
    except (OSError, K().KitError):
        found = K().find(own())
        if found and not force:  # another pk installed it at the same moment
            return found
        raise


def ensure(ref: str) -> str:
    """The store folder of `ref`, installing this QCDX's own kit when it is
    the one asked for and not there yet."""
    kits = K()
    problem = kits.ref_problem(ref)
    if problem:
        raise Fail("PK208", problem)
    found = kits.find(ref)
    if found:
        if ref == own() and resources.source_root() is not None and own_differs():
            sys.stderr.write(f"  note: the installed kit {ref} is not this QCDX checkout's kit any more (it changed "
                             f"since): 'pk kit install --force' copies it again\n")
        return found
    if ref == own():
        path = install_own()
        sys.stderr.write(f"  installed kit {ref} in {short(path)}\n")
        return path
    error = kits.missing_kit(ref)
    raise Fail(error.code, f"kit '{ref}' is not installed", f"{short(kits.kit_dir(ref))} is not there",
               [f"pk kit install {ref}" if kits.is_version(ref) else
                f"pk kit import FILE    (FILE from 'pk kit export {ref} FILE' where it is saved)",
                "pk kit list    (the kits installed here)"])


def stock_layout(version: str) -> Optional[str]:
    """The stock kit `version` to compare a project's kit with: the installed
    one, or this QCDX's own kit when it is that version. Installs nothing."""
    found = K().find(version)
    if found:
        return found
    if version == own():
        return str(resources.real_kit_root())
    return None


def users(ref: str) -> List[str]:
    """Known projects (pk list) on the shared kit `ref`."""
    found = []
    try:
        projects = registry.load()
    except registry.RegistryError:
        return found
    for entry in projects:
        path = entry["path"]
        if os.path.isdir(path) and K().shared_ref(path) == ref:
            found.append(path)
    return found


def own_differs() -> bool:
    """The installed stock kit of this QCDX's version is not this QCDX's kit
    (an editable install that changed since)."""
    path = K().find(own())
    if not path:
        return False
    return K().read_manifest(path).get("hash") != K().tree_hash(str(resources.real_kit_root()))


def cmd_list(args: List[str]) -> int:
    check = False
    for arg in args:
        if arg == "--check":
            check = True
        else:
            raise Fail("PK102", f"pk kit list: unknown argument {arg}", fixes=["pk kit list [--check]"])
    kits = K()
    found = kits.installed()
    say(f"kits in {short(kits.store())}")
    if not found:
        say("  none yet: 'pk kit install' installs this QCDX's, 'pk kit share' moves a project onto one")
        return 0
    here = current_ref()
    rows = []
    bad = 0
    for kit in found:
        ref = str(kit["ref"])
        used = users(ref)
        what = str(kit.get("version", "?"))
        if kit["kind"] == "saved":
            what += f", from {kit.get('base') or '?'}"
        state = ""
        if check:
            problems = kits.check(str(kit["path"]))
            bad += bool(problems)
            state = "OK" if not problems else "BAD: " + "; ".join(problems)
        elif ref == own() and own_differs():
            state = "differs from this QCDX's kit ('pk kit install --force' refreshes it)"
        rows.append(("*" if ref == here else " ", ref, str(kit["kind"]), what,
                     size_text(kits.disk_size(str(kit["path"]))),
                     f"{len(used)} project{'s' if len(used) != 1 else ''}", state))
    head = (" ", "KIT", "KIND", "VERSION", "SIZE", "USED BY", "")
    widths = [max(len(row[column]) for row in rows + [head]) for column in range(6)]
    for row in [head] + rows:
        say(("  ".join(cell.ljust(width) for cell, width in zip(row[:6], widths)) + "  " + row[6]).rstrip())
    if here:
        say("\n* this project's kit")
    if bad:
        raise Fail("PK212", f"{bad} kit{'s' if bad != 1 else ''} no longer what was installed",
                   fixes=["pk kit check    (which, and why)"])
    return 0


def safe_members(names: Sequence[str]) -> None:
    for name in names:
        parts = name.replace("\\", "/").split("/")
        if name.startswith(("/", "\\")) or re.match(r"[A-Za-z]:", name) or ".." in parts:
            raise Fail("PK210", f"the archive has a path outside itself: {name}", "nothing was extracted")


def extract(archive: Path, into: Path) -> Path:
    """A .zip/.whl or .tar.gz/.tgz archive, extracted; its one top folder
    when it has exactly one."""
    import tarfile
    import zipfile

    name = archive.name.lower()
    if name.endswith((".zip", ".whl")):
        with zipfile.ZipFile(archive) as zipped:
            safe_members(zipped.namelist())
            zipped.extractall(into)
    elif name.endswith((".tar.gz", ".tgz", ".tar")):
        with tarfile.open(archive) as tarred:
            members = [member for member in tarred.getmembers() if member.isfile() or member.isdir()]
            safe_members([member.name for member in members])
            tarred.extractall(into, members=members)
    else:
        raise Fail("PK210", f"{archive}: not an archive pk kit reads", fixes=[".zip, .whl, .tar.gz or .tgz"])
    entries = [entry for entry in into.iterdir() if not entry.name.startswith(".")]
    return entries[0] if len(entries) == 1 and entries[0].is_dir() else into


def download(version: str, into: Path) -> Path:
    """The wheel of QCDX `version` from PyPI (PK_KIT_INDEX moves it), checked
    against the sha256 PyPI lists for it."""
    import hashlib
    import json
    import urllib.request

    index = (os.environ.get("PK_KIT_INDEX") or INDEX).rstrip("/")
    url = f"{index}/qcdx/{version}/json"
    try:
        with urllib.request.urlopen(url, timeout=30) as response:
            data = json.load(response)
    except Exception as error:  # noqa: BLE001
        raise Fail("PK402", f"cannot read {url}: {error}", "pk kit install VERSION downloads that release from PyPI",
                   [f"pip download --no-deps qcdx=={version}, then pk kit install --from=FILE",
                    "PK_KIT_INDEX=URL    (a PyPI mirror's JSON API)"])
    wheels = [entry for entry in data.get("urls", []) if str(entry.get("filename", "")).endswith("-py3-none-any.whl")]
    if not wheels:
        raise Fail("PK403", f"QCDX {version} has no wheel on {index}", fixes=["pk kit list    (what is installed)"])
    wheel = wheels[0]
    target = into / str(wheel["filename"])
    digest = hashlib.sha256()
    try:
        with urllib.request.urlopen(str(wheel["url"]), timeout=120) as response, open(target, "wb") as file:
            for block in iter(lambda: response.read(1 << 16), b""):
                digest.update(block)
                file.write(block)
    except Exception as error:  # noqa: BLE001
        raise Fail("PK402", f"cannot download {wheel['url']}: {error}")
    expected = str(wheel.get("digests", {}).get("sha256", ""))
    if not expected or digest.hexdigest() != expected:
        raise Fail("PK507", f"{target.name} does not match the sha256 {index} lists for it",
                   f"downloaded {digest.hexdigest()}, expected {expected or 'none listed'}; nothing was installed")
    return target


def install_from(source: Path, ref: str, force: bool, extra: Dict[str, object]) -> str:
    kits = K()
    layout = kits.layout_of(str(source))
    if layout is None:
        raise Fail("PK208", f"{source} has no kit (no cmake/projectkit/ProjectKit.cmake in it)",
                   fixes=["a QCDX checkout, a QCDX wheel or sdist, or a 'pk kit export' .zip",
                          "in a project: pk kit save NAME    (its kit)"])
    projectkit = kits.body(layout)
    if not kits.shareable(projectkit):
        raise Fail("PK208", f"the kit in {source} ({kits.version_of(projectkit) or 'no VERSION'}) cannot be shared",
                   "kits from QCDX 0.4.0 and older only work as a copy in each project",
                   ["a newer QCDX's kit", "pk sync    (in a project: updates its kit, then pk kit share)"])
    manifest = kits.read_manifest(layout)
    if not ref:
        ref = str(manifest.get("name") or "") if manifest.get("kind") == "saved" else ""
        ref = ref or kits.version_of(projectkit)
    problem = kits.ref_problem(ref)
    if problem:
        raise Fail("PK208", problem, fixes=["--as=NAME"])
    if kits.is_version(ref) and kits.version_of(projectkit) != ref:
        raise Fail("PK208", f"the kit is version {kits.version_of(projectkit)}, not {ref}",
                   "a stock kit is named by its version", ["--as=NAME    (install it as a saved kit)"])
    data: Dict[str, object] = dict(extra)
    for key in ("base", "description", "origin", "commit"):
        if key in manifest and key not in data:
            data[key] = manifest[key]
    return kits.store_kit(layout, ref, data, force)


def cmd_install(args: List[str]) -> int:
    version, source, name, force = "", "", "", False
    for arg in args:
        key, sep, value = arg.partition("=")
        if sep and key == "--from":
            source = value
        elif sep and key == "--as":
            name = value
        elif arg == "--force":
            force = True
        elif arg.startswith("-"):
            raise Fail("PK102", f"pk kit install: unknown option {arg}",
                       fixes=["pk kit install [VERSION] [--from=PATH] [--as=NAME] [--force]"])
        elif not version:
            version = arg
        else:
            raise Fail("PK106", f"pk kit install: unexpected argument {arg}")
    kits = K()
    if not version and not source and not name:  # in a project on a shared kit it is that one
        named = kits.shared_ref(str(_project)) if _project else ""
        if named and kits.is_version(named) and named != own():
            if kits.find(named) and not force:
                say(f"kit {named}, which this project uses, is already installed: {short(kits.kit_dir(named))}")
                return 0
            version = named
    if version and not kits.is_version(version):
        raise Fail("PK105", f"'{version}' is not a version", fixes=["pk kit install 0.5.0",
                                                                    "pk kit import FILE    (a saved kit)"])
    if not source and (not version or version == own()):
        if name:
            raise Fail("PK106", "--as needs --from: this QCDX's kit is installed as its version")
        if kits.find(own()) and not force:
            if own_differs():
                say(f"kit {own()} is installed, but this QCDX's kit differs from it (an editable install?): "
                    f"'pk kit install --force' replaces it")
                return 1
            say(f"kit {own()} is already installed: {short(kits.kit_dir(own()))}")
            return 0
        path = install_own(force)
        say(f"installed kit {own()} in {short(path)} ({size_text(kits.disk_size(path))})")
        return 0
    with tempfile.TemporaryDirectory(prefix="pk-kit.") as temporary:
        work = Path(temporary)
        if source:
            path = Path(source).expanduser()
            if not path.exists():
                raise Fail("PK210", f"{source} does not exist")
            if path.is_file():
                path = extract(path, work / "x")
            elif (path / "CMakePresets.json").is_file() and kits.layout_of(str(path)) is None:
                raise Fail("PK208", f"{source} is a project", fixes=[f"cd {source} && pk kit save NAME"])
            extra: Dict[str, object] = {"origin": str(system.full_path(Path(source)))}
        else:
            say(f"downloading QCDX {version} from {os.environ.get('PK_KIT_INDEX') or INDEX}")
            path = extract(download(version, work), work / "x")
            extra = {"origin": f"QCDX {version} (PyPI)"}
        ref = name or version
        if kits.find(ref or "") and not force:
            raise Fail("PK211", f"kit '{ref}' is already installed", fixes=[f"pk kit remove {ref}",
                                                                         "--force replaces it"])
        target = install_from(path, ref, force, extra)
    say(f"installed kit {os.path.basename(target)} in {short(target)} ({size_text(kits.disk_size(target))})")
    return 0


def parse_yes(args: List[str], flags: Sequence[str]) -> Tuple[List[str], Dict[str, str]]:
    """Positionals and the given flags (flag -> value, '' for switches)."""
    words, given = [], {}
    for arg in args:
        key, sep, value = arg.partition("=")
        if arg in ("-y",):
            key = "--yes"
        if key in flags:
            given[key] = value if sep else ""
        elif arg.startswith("-"):
            right = errors.closest(key, list(flags))
            raise Fail("PK102", f"unknown option {arg}", fixes=[f"{right}, not {key}"] if right else [])
        else:
            words.append(arg)
    return words, given


def sure(prompt: str, yes: bool) -> bool:
    if yes:
        return True
    if not interactive():
        raise Fail("PK302", "not asking on a non-interactive input", fixes=["--yes answers yes"])
    return confirm(prompt)


def cmd_remove(args: List[str]) -> int:
    refs, given = parse_yes(args, ("--force", "--yes"))
    if not refs:
        raise Fail("PK106", "pk kit remove: which kit?", fixes=["pk kit remove KIT...", "pk kit list"])
    kits = K()
    for ref in refs:
        if kits.ref_problem(ref) or not os.path.isdir(kits.kit_dir(ref)):  # '..' is a folder too
            raise Fail("PK208", f"no kit '{ref}' is installed", fixes=["pk kit list"])
        used = users(ref)
        if used and "--force" not in given:
            raise Fail("PK210", f"kit '{ref}' is used by {len(used)} project{'s' if len(used) != 1 else ''}",
                       "they would stop building until it is installed again",
                       [*[f"{path}: pk kit use OTHER, or pk kit vendor" for path in used[:3]],
                        "--force removes it anyway"])
    total = sum(kits.disk_size(kits.kit_dir(ref)) for ref in refs)
    if not sure(f"delete {', '.join(refs)} ({size_text(total)})?", "--yes" in given):
        say("nothing deleted")
        return 1
    for ref in refs:
        kits.remove_tree(kits.kit_dir(ref))
        say(f"removed kit {ref}")
    return 0


def cmd_prune(args: List[str]) -> int:
    _words, given = parse_yes(args, ("--yes", "--dry-run", "-n"))
    kits = K()
    unused = [kit for kit in kits.installed()
              if kit["kind"] == "stock" and kit["ref"] != own() and not users(str(kit["ref"]))]
    if not unused:
        say("nothing to prune: every stock kit is used by a known project (or is this QCDX's)")
        return 0
    total = sum(kits.disk_size(str(kit["path"])) for kit in unused)
    for kit in unused:
        say(f"  {kit['ref']}  {size_text(kits.disk_size(str(kit['path'])))}")
    if "--dry-run" in given or "-n" in given:
        say(f"would free {size_text(total)}; saved kits are kept ('pk kit remove NAME')")
        return 0
    if not sure(f"delete these {len(unused)} kits ({size_text(total)})?", "--yes" in given):
        say("nothing deleted")
        return 1
    for kit in unused:
        kits.remove_tree(str(kit["path"]))
    say(f"freed {size_text(total)}")
    return 0


def cmd_check(args: List[str]) -> int:
    kits = K()
    refs = args or [str(kit["ref"]) for kit in kits.installed()]
    bad = 0
    for ref in refs:
        path = kits.kit_dir(ref)
        problems = kits.check(path) if os.path.isdir(path) else ["not installed"]
        bad += bool(problems)
        say(f"  {'OK ' if not problems else 'BAD'}  {ref}" + (f": {'; '.join(problems)}" if problems else ""))
    if bad:
        raise Fail("PK212", f"{bad} kit{'s' if bad != 1 else ''} no longer what was installed",
                   fixes=["pk kit install --force VERSION    (a stock kit)",
                          "pk kit save NAME --force    (a saved kit, in a project that has it as it should be)"])
    return 0


def cmd_path(args: List[str]) -> int:
    if len(args) != 1:
        raise Fail("PK106", "pk kit path: one kit", fixes=["pk kit path KIT"])
    path = ensure(args[0]) if args[0] == own() else K().find(args[0])
    if not path:
        raise Fail("PK208", f"no kit '{args[0]}' is installed", fixes=["pk kit list"])
    print(path)
    return 0


def cmd_export(args: List[str]) -> int:
    import zipfile

    if not 1 <= len(args) <= 2:
        raise Fail("PK106", "pk kit export: a kit, and maybe a file", fixes=["pk kit export KIT [FILE.zip]"])
    ref = args[0]
    path = K().find(ref) or (ensure(ref) if ref == own() else None)
    if not path:
        raise Fail("PK208", f"no kit '{ref}' is installed", fixes=["pk kit list"])
    target = Path(args[1] if len(args) == 2 else f"{ref}.pk-kit.zip")
    if not target.name.endswith(".zip"):
        raise Fail("PK105", f"{target}: the file must end in .zip")
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as zipped:
        for name in [K().MANIFEST] + K().content(path):
            zipped.write(os.path.join(path, *name.split("/")), f"{ref}/{name}")
    say(f"wrote {target} ({size_text(target.stat().st_size)}): 'pk kit import {target.name}' installs it")
    return 0


def cmd_import(args: List[str]) -> int:
    words, given = parse_yes(args, ("--as", "--force"))
    if len(words) != 1:
        raise Fail("PK106", "pk kit import: one file", fixes=["pk kit import FILE [--as=NAME] [--force]"])
    path = Path(words[0]).expanduser()
    if not path.is_file():
        raise Fail("PK210", f"{words[0]} is not a file")
    with tempfile.TemporaryDirectory(prefix="pk-kit.") as temporary:
        source = extract(path, Path(temporary))
        target = install_from(source, given.get("--as", ""), "--force" in given, {})
    say(f"imported kit {os.path.basename(target)} into {short(target)}")
    return 0


# -- a project ----------------------------------------------------------------------

_project: Optional[Path] = None


def current_ref() -> str:
    return K().shared_ref(str(_project)) if _project else ""


def need_project(command: str) -> Path:
    if _project is None:
        raise Fail("PK200", f"'pk kit {command}' works on a project, and there is none here",
                   fixes=["cd into a project", "pk kit list    (the kits on this machine)"])
    return _project


def kit_folder(root: Path) -> Path:
    return root.joinpath(*K().kit_part(str(root)).split("/"))


def compare(here: Path, base: str) -> Tuple[List[str], List[str], List[str]]:
    """(changed, added, removed) files of the kit folder `here` against the
    kit folder `base`."""
    kits = K()
    mine = set(kits.files(str(here))) if here.is_dir() else set()
    theirs = set(kits.files(base))
    changed = sorted(name for name in mine & theirs
                     if not kits.same_file(str(here.joinpath(*name.split("/"))), os.path.join(base, *name.split("/"))))
    return changed, sorted(mine - theirs), sorted(theirs - mine)


def front_changes(root: Path, kit: str) -> List[str]:
    """Front files (launchers, pk-setup) of the project that differ from `kit`'s."""
    kits = K()
    found = []
    for up, here in kits.front_files(kit, str(root)):
        mine = root.joinpath(*here.split("/"))
        if mine.is_file() and not kits.same_file(str(mine), os.path.join(kit, *up.split("/"))):
            found.append(here)
    return found


def rewrite_cmakelists(root: Path, shared: bool) -> Optional[str]:
    """Moves the kit's place on CMAKE_MODULE_PATH between the tree and the
    shared kit ('${PK_KIT_DIR}', set by .pk/kit.cmake). Returns the new text,
    or None when it already is that way; raises when it can't tell where."""
    path = root / "CMakeLists.txt"
    text = path.read_text(encoding="utf-8", errors="surrogateescape")
    rel = K().kit_part(str(root))
    in_tree = f'"${{CMAKE_CURRENT_LIST_DIR}}/{rel}"'
    if shared:
        if LOCATOR_LINE in text and SHARED_PATH in text:
            return None
        match = re.search(r'"\$\{CMAKE_CURRENT_LIST_DIR\}/' + re.escape(rel) + r'/?"', text)
        if not match:
            raise Fail("PK210", f"CMakeLists.txt does not add {in_tree} to CMAKE_MODULE_PATH",
                       "pk kit finds the kit's line in the root CMakeLists.txt to point it at the shared kit",
                       [f"put {LOCATOR_LINE} before the line that adds the kit to CMAKE_MODULE_PATH, use "
                        f"{SHARED_PATH} as the kit's path there, then run this again"])
        text = text[:match.start()] + SHARED_PATH + text[match.end():]
        starts = [found.start() for found in re.finditer(r"^[ \t]*list[ \t]*\(", text[:match.start()], re.MULTILINE)]
        at = starts[-1] if starts else text.rfind("\n", 0, match.start()) + 1
        return text[:at] + LOCATOR_LINE + "\n" + text[at:]
    if LOCATOR_LINE not in text and SHARED_PATH not in text:
        return None
    text = re.sub(r"^[ \t]*" + re.escape(LOCATOR_LINE) + r"[ \t]*\r?\n", "", text, count=1, flags=re.MULTILINE)
    return text.replace(SHARED_PATH, in_tree, 1)


def rewrite_exports(root: Path, shared: bool) -> Optional[str]:
    """The recipe's exports_sources lists .pk/kit.conf and .pk/kit.cmake on a
    shared kit ('conan create' builds from them), not otherwise."""
    def change(entries: List[str]) -> List[str]:
        return [entry for entry in entries if entry not in EXPORTS] + (list(EXPORTS) if shared else [])

    return changed_exports(root, change)


def recipe_file(root: Path) -> Path:
    """The project's conanfile.py, wherever its tree has it."""
    return Path(resources.kit_tree().load(str(root)).path(str(root), "recipe"))


def changed_exports(root: Path, change: Callable[[List[str]], List[str]]) -> Optional[str]:
    """The recipe with other exports_sources; None when they stay as they are,
    or when they aren't written the way the template does it."""
    from .new import kit_module

    recipe = kit_module("recipe")
    tree = resources.kit_tree().load(str(root))
    where = tree.rel("recipe"), tree.rel("deps")
    try:
        text = recipe.to_root(recipe_file(root).read_text(encoding="utf-8", errors="surrogateescape"), *where)
    except (OSError, recipe.RecipeError):
        return None
    match = recipe.EXPORTS.search(text)
    if not match:
        return None
    entries = re.findall(r'"([^"]*)"', match.group(2))
    kept = change(entries)
    if kept == entries:
        return None
    indent = match.group(1)
    body = ",\n".join(f'{indent}  "{entry}"' for entry in kept)
    text = text[:match.start()] + f"{indent}exports_sources = (\n{body})" + text[match.end():]
    return recipe.from_root(text, *where)


def write_front(root: Path, kit: str, old: Optional[str], force: bool) -> List[str]:
    """Writes the kit's front files (launchers, pk-setup) into the project.
    One changed here (it differs from the `old` kit's) is kept unless force."""
    kits = K()
    kept, written = [], []
    for up, here in kits.front_files(kit, str(root)):
        source = os.path.join(kit, *up.split("/"))
        target = root.joinpath(*here.split("/"))
        if target.is_file() and kits.same_file(source, str(target)):
            continue
        if target.is_file() and old and not force:
            before = os.path.join(old, *up.split("/"))
            if not (os.path.isfile(before) and kits.same_file(before, str(target))):
                kept.append(here)
                continue
        kits.copy_file(source, str(target))
        written.append(here)
    for here in kept:
        say(f"  kept {here}: changed here ('--force' takes the kit's)")
    return written


def write_locator(root: Path, kit: str) -> None:
    source = Path(K().body(kit)) / "templates" / "kit.cmake"
    write_lf(root / ".pk" / "kit.cmake", source.read_text(encoding="utf-8"))


def touch_conf(root: Path) -> None:
    """Pulled files changed: CMake reconfigures (.pk/kit.cmake depends on
    .pk/kit.conf) and composes the kit again."""
    path = root / ".pk" / "kit.conf"
    if path.is_file():
        os.utime(path)


def remove_files(folder: Path, names: Sequence[str]) -> None:
    for name in names:
        path = folder.joinpath(*name.split("/"))
        if path.is_file() or path.is_symlink():
            path.unlink()
    remove_empty(folder)


def remove_empty(folder: Path) -> None:
    if not folder.is_dir():
        return
    for directory, _dirs, _files in sorted(os.walk(folder), key=lambda item: -len(item[0])):
        names = os.listdir(directory)
        if names == ["__pycache__"]:
            K().remove_tree(os.path.join(directory, "__pycache__"))
            names = []
        if not names:
            os.rmdir(directory)


def ci_warnings(root: Path) -> None:
    """Workflows that run the kit's scripts without pk-setup cannot find a
    shared kit on CI unless they install it."""
    for path in (root / ".gitlab-ci.yml", root / "azure-pipelines.yml"):
        if path.is_file():
            text = path.read_text(encoding="utf-8", errors="replace")
            if re.search(r"scripts/(pk|verify|package|release|bootstrap)\.py", text) and "kit install" not in text:
                say(f"  note: {path.name} runs the kit's scripts and doesn't install the shared kit first: "
                    "'python -m qcdx kit install' in a job does ('pk ci add' writes a file that has it)")
    folder = root / ".github" / "workflows"
    if not folder.is_dir():
        return
    for path in sorted(folder.glob("*.y*ml")):
        text = path.read_text(encoding="utf-8", errors="replace")
        jobs = re.split(r"^  [A-Za-z0-9_-]+:\s*$", text, flags=re.MULTILINE)[1:]
        for job in jobs:
            if re.search(r"scripts/(pk|verify|package|release|bootstrap)\.py", job) and "pk-setup" not in job \
                    and "kit install" not in job:
                say(f"  note: a job in {path.relative_to(root).as_posix()} runs the kit's scripts without "
                    "pk-setup; on CI it needs the kit too (pk-setup with 'kit-only: true')")
                break


def git_hint(root: Path) -> None:
    if (root / ".git").exists():
        say("review with 'git status', then commit")


def rewrite_readme(root: Path, version: str, shared: bool) -> None:
    """README.md's links to the kit's docs, which a shared kit keeps out of the project."""
    readme = root / "README.md"
    text = system.read_text(readme) if readme.is_file() else ""
    changed = share_docs(text, kit_folder(root).relative_to(root).as_posix(), version, shared)
    if changed != text:
        write_lf(readme, changed)


def share(root: Path, ref: str = "", decision: str = "", save_as: str = "", assume_yes: bool = False,
          quiet: bool = False) -> int:
    """The project's kit in its tree becomes the shared kit `ref` (default:
    the kit's own version). `decision` is what happens to changes made to
    the kit here: save (as `save_as`), keep (as pulled files) or discard."""
    kits = K()
    if kits.shared_ref(str(root)):
        raise Fail("PK209", f"this project is already on the shared kit {kits.shared_ref(str(root))}",
                   fixes=["pk kit use KIT    (another one)", "pk kit    (what it has)"])
    folder = kit_folder(root)
    if not (folder / "ProjectKit.cmake").is_file():
        raise Fail("PK210", f"no kit in {folder.relative_to(root).as_posix()}/", "pk kit share moves that kit out",
                   ["pk tree check"])
    version = kits.version_of(str(folder))
    ref = ref or version
    problem = kits.ref_problem(ref)
    if problem:
        raise Fail("PK208", problem)
    rewrite_cmakelists(root, True)  # fails before anything changed when it can't
    stock = stock_layout(version)

    changed = added = removed = fronts = []  # type: List[str]
    if stock is None:
        if decision != "discard":
            raise Fail("PK207", f"the kit here is {version}, and pk has no stock {version} kit to tell what you "
                                "changed in it",
                       f"QCDX {own()} can install its own kit; {version} " +
                       ("is older, and kits of QCDX 0.4.0 and older cannot be shared" if not kits.shareable(str(folder))
                        else f"is another release: 'pk kit install {version}' gets it"),
                       ["pk sync    (update the kit to this QCDX's first)",
                        f"pk kit install {version}    (then share)" if kits.shareable(str(folder)) else
                        "pk kit share --discard    (drop the kit here and use the shared one)"])
    else:
        changed, added, removed = compare(folder, kits.body(stock))
        fronts = front_changes(root, stock)
    if changed or added or fronts:
        if not decision:
            if quiet or not interactive():
                count = plural(len(changed) + len(added) + len(fronts), "changed file")
                raise Fail("PK207", f"the kit here has {count} the stock {version} kit does not",
                           "pk kit share must know what to do with them",
                           ["--save=NAME    save the kit as it is here, as a kit of its own, and use that",
                            "--keep    keep the changed files in the project, over the shared kit",
                            "--discard    drop them", "pk kit diff    (what they are)"])
            list_changes(changed, added, removed, fronts)
            decision = choose("what to do with them?", [
                ("save", "save them as a kit of your own and use it (other projects can too)"),
                ("keep", "keep them in this project, laid over the shared kit (pulled files)"),
                ("discard", "discard them")])
            if not decision:
                say("nothing changed")
                return 1
    elif decision != "save":
        decision = "discard"  # nothing changed here: nothing to keep
    if decision == "save" and not save_as:
        save_as = ask_name("name of the saved kit: ") if interactive() else ""
        if not save_as:
            raise Fail("PK106", "--save needs a name", fixes=["--save=NAME"])
    if decision == "save":
        problem = kits.ref_problem(save_as) or ("a saved kit's name cannot look like a version"
                                                if kits.is_version(save_as) else "")
        if problem:
            raise Fail("PK208", problem)
        if not kits.shareable(str(folder)):
            raise Fail("PK208", f"the kit here ({version}) cannot be a shared kit",
                       "kits of QCDX 0.4.0 and older cannot be shared")
        save_kit(root, save_as, force=False, description="", quiet=True)
        ref = save_as
    if decision == "keep" and removed:
        say(f"  note: {len(removed)} files deleted from the kit here come back with the shared kit "
            "(pulled files can only add or replace)")

    kit = ensure(ref)
    if not kits.shareable(kits.body(kit)):
        raise Fail("PK208", f"kit {ref} cannot be shared", "kits of QCDX 0.4.0 and older cannot be shared")
    size = kits.disk_size(str(folder))
    keep = sorted(set(changed + added)) if decision == "keep" else []
    text = rewrite_cmakelists(root, True)
    if text is not None:
        write_lf(root / "CMakeLists.txt", text)
    rewrite_readme(root, kits.version_of(kits.body(kit)), True)
    exports = rewrite_exports(root, True)
    if exports is not None:
        write_lf(recipe_file(root), exports)
    kits.write_conf(str(root), ref)
    write_locator(root, kit)
    with tempfile.TemporaryDirectory(prefix="pk-kit.") as temporary:
        for name in keep:  # the whole folder goes (caches and build output too), the kept files come back
            kits.copy_file(str(folder.joinpath(*name.split("/"))), os.path.join(temporary, *name.split("/")))
        kits.remove_tree(str(folder))
        for name in keep:
            kits.copy_file(os.path.join(temporary, *name.split("/")), str(folder.joinpath(*name.split("/"))))
    write_front(root, kit, stock, force=decision != "keep")
    if not quiet:
        what = f"saved kit {ref}" if decision == "save" else f"kit {ref}"
        say(f"pk kit: the project uses the shared {what} now ({short(kit)})")
        say(f"  removed {folder.relative_to(root).as_posix()}/ from the tree ({size_text(size)})" +
            (f", kept {plural(len(keep), 'changed file')} there (pk kit drop, pk kit diff)" if keep else ""))
        ci_warnings(root)
        git_hint(root)
    return 0


def list_changes(changed: Sequence[str], added: Sequence[str], removed: Sequence[str],
                 fronts: Sequence[str] = ()) -> None:
    for label, names in (("changed", changed), ("added", added), ("deleted", removed), ("changed", fronts)):
        for name in names[:20]:
            say(f"  {label:<8} {name}")
        if len(names) > 20:
            say(f"  ... and {len(names) - 20} more")


def cmd_share(args: List[str]) -> int:
    root = need_project("share")
    words, given = parse_yes(args, ("--save", "--keep", "--discard", "--yes"))
    if len(words) > 1:
        raise Fail("PK106", "pk kit share: at most one kit", fixes=["pk kit share [KIT]"])
    chosen = [flag for flag in ("--save", "--keep", "--discard") if flag in given]
    if len(chosen) > 1:
        raise Fail("PK107", f"{' and '.join(chosen)}: pick one")
    decision = chosen[0][2:] if chosen else ""
    return share(root, words[0] if words else "", decision, given.get("--save", ""), "--yes" in given)


def base_of(root: Path) -> Tuple[str, str]:
    """(ref, store folder) of the shared kit the project is on."""
    ref = K().shared_ref(str(root))
    if not ref:
        raise Fail("PK209", "this project's kit is in its tree, not shared",
                   fixes=["pk kit share    (move it to a shared kit)"])
    return ref, ensure(ref)


def cmd_use(args: List[str]) -> int:
    root = need_project("use")
    words, given = parse_yes(args, ("--force",))
    if len(words) != 1:
        raise Fail("PK106", "pk kit use: one kit", fixes=["pk kit use KIT", "pk kit list"])
    kits = K()
    if not kits.shared_ref(str(root)):
        return share(root, words[0])
    old_ref = kits.shared_ref(str(root))
    old = kits.find(old_ref)
    ref = words[0]
    kit = ensure(ref)
    if not kits.shareable(kits.body(kit)):
        raise Fail("PK208", f"kit {ref} cannot be shared")
    if ref == old_ref:
        say(f"already on kit {ref}")
        return 0
    write_front(root, kit, old, "--force" in given)
    kits.write_conf(str(root), ref)
    write_locator(root, kit)
    say(f"pk kit: the project uses kit {ref} now (was {old_ref})")
    names = kits.pulled(str(root))
    if names and old:
        moved = [name for name in names
                 if not kits.same_file(os.path.join(kits.body(old), *name.split("/")),
                                       os.path.join(kits.body(kit), *name.split("/")))]
        if moved:
            say(f"  note: {len(moved)} pulled files are different in {ref} than in {old_ref}, and yours win:")
            for name in moved[:10]:
                say(f"    {name}")
            say("  'pk kit diff' compares them with the new kit; 'pk kit drop PATH' takes the kit's")
    git_hint(root)
    return 0


def normalize(root: Path, path: str) -> str:
    """A path inside the kit, from one inside the kit or one given from the
    project root (cmake/projectkit/X, or the tree's kit path)."""
    path = path.replace("\\", "/").strip("/")
    for prefix in (K().kit_part(str(root)), K().BODY):
        if path == prefix:
            return ""
        if path.startswith(prefix + "/"):
            return path[len(prefix) + 1:]
    return path


def matching(word: str, names: Sequence[str]) -> List[str]:
    """The kit files `word` names: itself, the files below a folder, or (a
    word without '/') the files of that name anywhere in the kit."""
    if not word:
        return list(names)
    found = [name for name in names if name == word or name.startswith(word + "/")]
    if not found and "/" not in word:
        found = [name for name in names if name.rsplit("/", 1)[-1] == word]
    return found


def cmd_pull(args: List[str]) -> int:
    root = need_project("pull")
    words, given = parse_yes(args, ("--all", "--changes", "--force"))
    kits = K()
    ref, kit = base_of(root)
    base = kits.body(kit)
    folder = kit_folder(root)
    if "--changes" in given:
        return pull_changes(root, ref, kit, "--force" in given)
    if not words and "--all" not in given:
        raise Fail("PK106", "pk kit pull: which files?",
                   fixes=["pk kit pull PATH...    (a file or folder inside the kit: Dependencies.cmake, docs)",
                          "pk kit pull --all", "pk kit pull --changes    (a saved kit's changes)"])
    everything = kits.files(base)
    wanted: List[str] = []
    for word in (words if "--all" not in given else [""]):
        inside = normalize(root, word)
        found = matching(inside, everything)
        if not found:
            close = errors.closest(inside, everything) or errors.closest(inside.split("/")[-1],
                                                                        [n.split("/")[-1] for n in everything])
            raise Fail("PK208", f"the kit has no '{inside}'",
                       fixes=[f"pk kit pull {close}"] if close else ["pk kit pull --all    (everything)"])
        wanted += [name for name in found if name not in wanted]
    conflicts = [name for name in wanted if folder.joinpath(*name.split("/")).is_file()
                 and not kits.same_file(str(folder.joinpath(*name.split("/"))), os.path.join(base, *name.split("/")))]
    if conflicts and "--force" not in given:
        raise Fail("PK207", f"{len(conflicts)} of them are pulled already and changed here",
                   f"{', '.join(conflicts[:3])}{' ...' if len(conflicts) > 3 else ''}",
                   ["--force takes the kit's again (your changes go)", "pk kit diff    (what changed)"])
    copied, there = 0, 0
    for name in wanted:
        target = folder.joinpath(*name.split("/"))
        if target.is_file() and kits.same_file(str(target), os.path.join(base, *name.split("/"))):
            there += 1
            continue
        kits.copy_file(os.path.join(base, *name.split("/")), str(target))
        copied += 1
    rel = folder.relative_to(root).as_posix()
    if copied:
        touch_conf(root)
    if not copied:
        say(f"pk kit: {plural(there, 'file')} pulled already, in {rel}/ (unchanged from kit {ref})")
        return 0
    say(f"pk kit: pulled {plural(copied, 'file')} into {rel}/ (kit {ref})" +
        (f", {there} there already" if there else "") + "; edit them there, pk and CMake use them over the shared kit")
    return 0


def pull_changes(root: Path, ref: str, kit: str, force: bool) -> int:
    """A saved kit's changes, pulled into the project, and the project moved
    to the stock kit they were made on: then CI (or anyone) only needs the
    stock kit, which 'pk kit install' gets anywhere."""
    kits = K()
    if kits.is_version(ref):
        raise Fail("PK210", f"kit {ref} is a stock kit, it has no changes",
                   fixes=["pk kit pull PATH...    (files to change)"])
    base_ref = str(kits.read_manifest(kit).get("base") or "")
    if not kits.is_version(base_ref):
        raise Fail("PK210", f"saved kit {ref} does not say which stock kit it was made from")
    stock = ensure(base_ref)
    changed, added, removed = compare(Path(kits.body(kit)), kits.body(stock))
    folder = kit_folder(root)
    mine = kits.pulled(str(root))
    if mine and not force:
        raise Fail("PK207", f"the project has {len(mine)} pulled files already",
                   fixes=["pk kit drop    (first)", "--force: the saved kit's files win over them"])
    for name in changed + added:
        kits.copy_file(os.path.join(kits.body(kit), *name.split("/")), str(folder.joinpath(*name.split("/"))))
    write_front(root, stock, kit, force=True)
    kits.write_conf(str(root), base_ref)
    write_locator(root, stock)
    say(f"pk kit: pulled the {len(changed) + len(added)} files saved kit {ref} changes, and moved to the stock kit "
        f"{base_ref}")
    if removed:
        say(f"  note: {len(removed)} files {ref} deleted come back with {base_ref}")
    git_hint(root)
    return 0


def cmd_drop(args: List[str]) -> int:
    root = need_project("drop")
    words, given = parse_yes(args, ("--save", "--discard", "--yes"))
    kits = K()
    ref, kit = base_of(root)
    base = kits.body(kit)
    folder = kit_folder(root)
    names = kits.pulled(str(root))
    if words:
        chosen = sorted({name for word in words for name in matching(normalize(root, word), names)})
        if not chosen:
            raise Fail("PK208", f"nothing pulled matches {' '.join(words)}", fixes=["pk kit    (what is pulled)"])
        names = chosen
    if not names:
        say("nothing is pulled: the project runs the shared kit as it is")
        return 0
    modified = [name for name in names if not kits.same_file(str(folder.joinpath(*name.split("/"))),
                                                             os.path.join(base, *name.split("/")))]
    decision = "save" if "--save" in given else ("discard" if "--discard" in given else "")
    if modified and not decision:
        if not interactive():
            raise Fail("PK207", f"{len(modified)} of the pulled files are changed and not saved",
                       "dropping them loses the changes",
                       ["--save=NAME    save the kit with them first, and use it",
                        "--discard    drop the changes", "pk kit diff    (what they are)"])
        list_changes(modified, [], [])
        decision = choose("these are changed; what to do with the changes?", [
            ("save", "save them as a kit of your own first, and use it"),
            ("discard", "discard them, and go back to the shared kit as it is")])
        if not decision:
            say("nothing changed")
            return 1
    if decision == "save":
        name = given.get("--save") or (ask_name("name of the saved kit: ") if interactive() else "")
        if not name:
            raise Fail("PK106", "--save needs a name", fixes=["--save=NAME"])
        save_kit(root, name, force=False, description="", quiet=True)
        kit = ensure(name)
        write_front(root, kit, None, force=True)
        kits.write_conf(str(root), name)
        write_locator(root, kit)
        say(f"pk kit: saved kit {name} (kit {ref} with your changes); the project uses it now")
        ref = name
    remove_files(folder, names)
    touch_conf(root)
    say(f"pk kit: dropped {len(names)} pulled file{'s' if len(names) != 1 else ''}; the project runs kit {ref}"
        + (" as it is" if not kits.pulled(str(root)) else ""))
    return 0


def save_kit(root: Path, name: str, force: bool, description: str, quiet: bool = False) -> str:
    """Saves the kit the project runs now (its tree's, or its shared kit with
    the pulled files over it) as the saved kit `name`."""
    kits = K()
    problem = kits.ref_problem(name) or ("a saved kit's name cannot look like a version" if kits.is_version(name)
                                         else "")
    if problem:
        raise Fail("PK208", problem)
    if kits.find(name) and not force:
        raise Fail("PK211", f"there is a saved kit '{name}' already", fixes=["--force replaces it",
                                                                           f"pk kit remove {name}"])
    ref = kits.shared_ref(str(root))
    with tempfile.TemporaryDirectory(prefix="pk-kit.") as temporary:
        layout = Path(temporary) / "kit"
        if ref:
            shared = ensure(ref)
            base = str(kits.read_manifest(shared).get("base") or ref) if not kits.is_version(ref) else ref
            kits.copy_tree(kits.body(shared), kits.body(str(layout)))
            for name_ in kits.pulled(str(root)):
                kits.copy_file(str(kit_folder(root).joinpath(*name_.split("/"))),
                               os.path.join(kits.body(str(layout)), *name_.split("/")))
            source_front = shared
        else:
            folder = kit_folder(root)
            if not (folder / "ProjectKit.cmake").is_file():
                raise Fail("PK210", "no kit in the project's tree to save")
            kits.copy_tree(str(folder), kits.body(str(layout)))
            base = kits.version_of(str(folder))
            source_front = kits.find(base) or str(resources.real_kit_root())
        if not kits.shareable(kits.body(str(layout))):
            raise Fail("PK208", f"the kit here ({kits.version_of(kits.body(str(layout)))}) cannot be saved",
                       "kits of QCDX 0.4.0 and older cannot be shared", ["pk sync    (update it first)"])
        for name_ in kits.PACKAGE:
            path = os.path.join(source_front, *name_.split("/"))
            if os.path.isfile(path):
                kits.copy_file(path, str(layout.joinpath(*name_.split("/"))))
        front: Dict[str, str] = {}
        for up, here in kits.front_pairs(str(root)):
            mine = root.joinpath(*here.split("/"))
            front[up] = str(mine) if mine.exists() else os.path.join(source_front, *up.split("/"))
        target = kits.store_kit(str(layout), name, {"base": base, "origin": str(root), "description": description},
                                force, front)
    if not quiet:
        say(f"saved kit {name} in {short(target)} (made from {base}): 'pk new --kit={name}' or "
            f"'pk kit use {name}' in other projects")
    return target


def cmd_save(args: List[str]) -> int:
    root = need_project("save")
    words, given = parse_yes(args, ("--use", "--force", "--description"))
    if len(words) != 1:
        raise Fail("PK106", "pk kit save: one name", fixes=["pk kit save NAME"])
    name = words[0]
    save_kit(root, name, "--force" in given, given.get("--description", ""))
    if "--use" in given:
        kits = K()
        if kits.shared_ref(str(root)):
            kit = ensure(name)
            write_front(root, kit, None, force=True)
            kits.write_conf(str(root), name)
            write_locator(root, kit)
            remove_files(kit_folder(root), kits.pulled(str(root)))
            say(f"pk kit: the project uses saved kit {name} now; its pulled files are in it, so they are gone here")
        else:
            share(root, name, "discard")
    return 0


def cmd_diff(args: List[str]) -> int:
    root = need_project("diff")
    kits = K()
    ref = kits.shared_ref(str(root))
    folder = kit_folder(root)
    if ref:
        kit = ensure(ref)
        base = kits.body(kit)
        names = kits.pulled(str(root))
        removed: List[str] = []
        label = f"kit {ref}"
    else:
        version = kits.version_of(str(folder))
        stock = stock_layout(version)
        if stock is None:
            raise Fail("PK207", f"no stock {version} kit to compare with", fixes=[f"pk kit install {version}"])
        base = kits.body(stock)
        changed, added, removed = compare(folder, base)
        names = changed + added
        label = f"stock kit {version}"
    if args:
        names = sorted({name for word in args for name in matching(normalize(root, word), names)})
    rel = folder.relative_to(root).as_posix()
    shown = 0
    for name in names:
        mine = folder.joinpath(*name.split("/"))
        theirs = os.path.join(base, *name.split("/"))
        if os.path.isfile(theirs) and kits.same_file(str(mine), theirs):
            continue
        shown += 1
        try:
            new_lines = mine.read_text(encoding="utf-8").splitlines(keepends=True)
            old_lines = Path(theirs).read_text(encoding="utf-8").splitlines(keepends=True) \
                if os.path.isfile(theirs) else []
        except UnicodeDecodeError:
            say(f"binary {rel}/{name} differs")
            continue
        sys.stdout.writelines(difflib.unified_diff(old_lines, new_lines, f"{label}/{name}", f"{rel}/{name}"))
    for name in removed:
        say(f"deleted here: {name}")
        shown += 1
    if not shown:
        say(f"no changes from {label}")
    return 0


def vendor(root: Path, quiet: bool = False) -> int:
    """The shared kit (with the pulled files over it) back into the tree."""
    kits = K()
    ref, kit = base_of(root)
    folder = kit_folder(root)
    for name in kits.files(kits.body(kit)):
        target = folder.joinpath(*name.split("/"))
        if not target.exists():
            kits.copy_file(os.path.join(kits.body(kit), *name.split("/")), str(target))
    text = rewrite_cmakelists(root, False)
    if text is not None:
        write_lf(root / "CMakeLists.txt", text)
    rewrite_readme(root, "", False)
    exports = rewrite_exports(root, False)
    if exports is not None:
        write_lf(recipe_file(root), exports)
    for name in (kits.KIT_CONF, kits.LOCATOR):
        path = root.joinpath(*name.split("/"))
        if path.is_file():
            path.unlink()
    pk_dir = root / ".pk"
    if pk_dir.is_dir() and not any(pk_dir.iterdir()):
        pk_dir.rmdir()
    manifest = kits.read_manifest(kit)
    if kits.is_version(ref) and manifest.get("commit"):
        record_upstream(root, str(manifest["commit"]))
    if not quiet:
        say(f"pk kit: the kit is in the tree again ({folder.relative_to(root).as_posix()}/, "
            f"{size_text(kits.disk_size(str(folder)))})" + ("" if kits.is_version(ref) else
                                                           f", from saved kit {ref}"))
        git_hint(root)
    return 0


def record_upstream(root: Path, commit: str) -> None:
    """The QCDX commit the kit is, for 'pk sync' (scripts/helpers/pk/upstream.conf)."""
    tree = K().read_conf(str(root / ".pk" / "tree.conf"))
    helpers = tree.get("helpers", "") or "scripts/helpers"
    path = root.joinpath(*helpers.split("/"), "pk", "upstream.conf")
    write_lf(path, '# Written by "pk sync": the template cmake/projectkit comes from and\n'
                   "# the template commit it was last synced to. Keep it committed.\n"
                   f"url={resources.UPSTREAM_URL}\nbranch={resources.UPSTREAM_BRANCH}\ncommit={commit}\n")


def cmd_vendor(args: List[str]) -> int:
    root = need_project("vendor")
    parse_yes(args, ("--yes",))
    return vendor(root)


def cmd_status(args: List[str]) -> int:
    if args:
        raise Fail("PK106", f"pk kit status: unexpected argument {args[0]}")
    if _project is None:
        print(USAGE.format(store=short(K().store())))
        return 0
    root = _project
    kits = K()
    ref = kits.shared_ref(str(root))
    folder = kit_folder(root)
    rel = folder.relative_to(root).as_posix()
    if not ref:
        version = kits.version_of(str(folder)) or "?"
        say(f"kit      {version}, in the tree: {rel}/ ({size_text(kits.disk_size(str(folder)))})")
        stock = stock_layout(version)
        if stock:
            changed, added, removed = compare(folder, kits.body(stock))
            count = len(changed) + len(added) + len(removed)
            say(f"changes  {count} files differ from the stock {version} kit" + (" (pk kit diff)" if count else ""))
        if kits.shareable(str(folder)):
            say("share    'pk kit share' moves it out to the shared kit in ~/.pk/kits, used by every project on it")
        else:
            say("share    this kit is too old to share: 'pk sync' updates it first")
        return 0
    kit = kits.find(ref)
    manifest = kits.read_manifest(kit) if kit else {}
    kind = "saved" if not kits.is_version(ref) else "stock"
    say(f"kit      {ref} ({kind}" + (f", made from {manifest.get('base')}" if kind == "saved" else "") + "), shared: "
        + (short(kit) if kit else "NOT INSTALLED (pk kit install " + ref + ")"))
    names = kits.pulled(str(root))
    if not names:
        say(f"pulled   nothing: the kit runs as it is ('pk kit pull PATH' brings files into {rel}/ to change)")
    else:
        base = kits.body(kit) if kit else ""
        modified = [name for name in names if not base or not kits.same_file(
            str(folder.joinpath(*name.split("/"))), os.path.join(base, *name.split("/")))]
        say(f"pulled   {plural(len(names), 'file')} in {rel}/, {len(modified)} changed (pk kit diff):")
        for name in names[:15]:
            say(f"           {name}{'  (changed)' if name in modified else ''}")
        if len(names) > 15:
            say(f"           ... and {len(names) - 15} more")
    if kind == "saved":
        say("CI       a saved kit is only on this machine: 'pk kit pull --changes' puts its changes in the project")
    return 0


COMMANDS = {
    "list": cmd_list, "ls": cmd_list, "install": cmd_install, "remove": cmd_remove, "rm": cmd_remove,
    "prune": cmd_prune, "check": cmd_check, "path": cmd_path, "export": cmd_export, "import": cmd_import,
    "status": cmd_status, "share": cmd_share, "use": cmd_use, "pull": cmd_pull, "drop": cmd_drop,
    "save": cmd_save, "diff": cmd_diff, "vendor": cmd_vendor,
}


def main(argv: List[str], project: Optional[Path]) -> int:
    global _project
    _project = project
    if argv and argv[0] in ("-h", "--help", "help"):
        print(USAGE.format(store=short(K().store())))
        return 0
    command = argv[0] if argv else "status"
    handler = COMMANDS.get(command)
    try:
        if handler is None:
            right = errors.closest(command, list(COMMANDS))
            raise Fail("PK100", f"pk kit has no command '{command}'",
                       fixes=([f"pk kit {right}"] if right else []) + ["pk kit --help"])
        return handler(argv[1:])
    except Fail as fail:
        errors.report(fail.code, f"pk kit {command}: {fail.message}", fail.why, fail.fixes)
        return 2 if fail.code.startswith("PK1") else 1
    except K().KitError as error:
        errors.report(error.code, f"pk kit {command}: {error.message}", error.why, error.fixes)
        return 1
    except OSError as error:
        return errors.crashed(error, ["kit", *argv])
