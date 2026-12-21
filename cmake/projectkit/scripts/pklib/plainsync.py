"""pk sync without version control: the same 3-way merge 'git apply --3way'
does, file by file, against a copy of the kit as it was last synced.

  base    .pk/sync-base.zip: the QCDX kit files the project's kit was made
          from or last synced to, at their QCDX paths
  ours    the kit files in the project, wherever its tree puts them
  theirs  the new QCDX kit: a QCDX folder (a clone, an unpacked release), a
          release archive (.tar.gz, .zip), or the QCDX that runs pk

A file only QCDX changed takes QCDX's lines; one only the project changed
keeps them; where both changed the same lines the file gets conflict markers,
like git's. The new kit becomes the next base.

Standard library only, Python 3.9+.
"""

from __future__ import annotations

import difflib
import io
import os
import shutil
import stat
import tarfile
import tempfile
import zipfile
from typing import Dict, List, NamedTuple, Optional, Sequence, Tuple

BASE_FILE = ".pk/sync-base.zip"
# PK_SYNC_PATHS' default: the kit, at its QCDX paths
DEFAULT_PATHS = ("cmake/projectkit", "scripts/pk.py", "scripts/verify.py", "scripts/package.py", "scripts/release.py",
                 "scripts/bootstrap.py", ".github/actions/pk-setup")
SKIP = ("__pycache__",)


class SyncError(Exception):
    """A source or a base pk can't use; the message says why."""


# -- merging --------------------------------------------------------------------

def _blocks(a: Sequence[bytes], b: Sequence[bytes]) -> List[Tuple[int, int, int]]:
    matcher = difflib.SequenceMatcher(None, a, b, autojunk=False)
    return [block for block in matcher.get_matching_blocks() if block[2]]


def merge3(base: bytes, ours: bytes, theirs: bytes, ours_label: str, theirs_label: str) -> Tuple[bytes, int]:
    """The merged text and the number of conflicts. Lines unchanged on both
    sides anchor the merge; between anchors a side that kept the base's lines
    takes the other side's, and two different changes are a conflict."""
    if ours == theirs or theirs == base:
        return ours, 0
    if ours == base:
        return theirs, 0
    b, o, t = base.splitlines(True), ours.splitlines(True), theirs.splitlines(True)
    with_ours, with_theirs = _blocks(b, o), _blocks(b, t)
    anchors = []
    i = j = 0
    while i < len(with_ours) and j < len(with_theirs):
        b1, o1, n1 = with_ours[i]
        b2, t2, n2 = with_theirs[j]
        low, high = max(b1, b2), min(b1 + n1, b2 + n2)
        if low < high:
            anchors.append((low, high, o1 + low - b1, t2 + low - b2))
        if b1 + n1 < b2 + n2:
            i += 1
        else:
            j += 1
    anchors.append((len(b), len(b), len(o), len(t)))

    result: List[bytes] = []
    conflicts = 0
    at_b = at_o = at_t = 0
    for low, high, o_low, t_low in anchors:
        mine, base_part, other = o[at_o:o_low], b[at_b:low], t[at_t:t_low]
        if mine == base_part:
            result += other
        elif other == base_part or mine == other:
            result += mine
        else:
            conflicts += 1
            result.append(f"<<<<<<< {ours_label}\n".encode())
            result += _ended(mine)
            result.append(b"=======\n")
            result += _ended(other)
            result.append(f">>>>>>> {theirs_label}\n".encode())
        result += b[low:high]
        at_b, at_o, at_t = high, o_low + (high - low), t_low + (high - low)
    return b"".join(result), conflicts


def _ended(lines: List[bytes]) -> List[bytes]:
    """A last line without its newline gets one inside conflict markers."""
    if lines and not lines[-1].endswith(b"\n"):
        return lines[:-1] + [lines[-1] + b"\n"]
    return lines


# -- the three sides ------------------------------------------------------------

def _walk(folder: str, prefix: str) -> Dict[str, str]:
    """QCDX path -> file path, for every file under folder."""
    found = {}
    for directory, dirs, files in os.walk(folder):
        dirs[:] = sorted(d for d in dirs if d not in SKIP)
        for name in sorted(files):
            if name.endswith(".pyc"):
                continue
            full = os.path.join(directory, name)
            found[f"{prefix}/{os.path.relpath(full, folder).replace(os.sep, '/')}"] = full
    return found


def files_of(root: str, pairs: Sequence[Tuple[str, str]], local: bool) -> Dict[str, str]:
    """QCDX path -> file on disk, for every synced path: under root at the
    QCDX path (a QCDX folder), or at the project's own path (local)."""
    found: Dict[str, str] = {}
    for up, here in pairs:
        where = os.path.join(root, *(here if local else up).split("/"))
        if os.path.isdir(where):
            found.update(_walk(where, up))
        elif os.path.isfile(where):
            found[up] = where
    return found


def local_path(qcdx_path: str, pairs: Sequence[Tuple[str, str]]) -> str:
    for up, here in sorted(pairs, key=lambda pair: -len(pair[0])):
        if qcdx_path == up or qcdx_path.startswith(up + "/"):
            return here + qcdx_path[len(up):]
    return qcdx_path


def read_base(root: str) -> Optional[Dict[str, bytes]]:
    path = os.path.join(root, *BASE_FILE.split("/"))
    if not os.path.isfile(path):
        return None
    try:
        with zipfile.ZipFile(path) as archive:
            return {name: archive.read(name) for name in archive.namelist() if not name.endswith("/")}
    except (OSError, zipfile.BadZipFile) as error:
        raise SyncError(f"{BASE_FILE} can't be read ({error})")


def write_base(root: str, files: Dict[str, bytes]) -> None:
    path = os.path.join(root, *BASE_FILE.split("/"))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name in sorted(files):
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            archive.writestr(info, files[name])
    with open(path, "wb") as file:
        file.write(buffer.getvalue())


def read_files(files: Dict[str, str]) -> Dict[str, bytes]:
    result = {}
    for name, path in files.items():
        with open(path, "rb") as file:
            result[name] = file.read()
    return result


def is_qcdx(folder: str) -> bool:
    return os.path.isfile(os.path.join(folder, "cmake", "projectkit", "VERSION"))


class Source(NamedTuple):
    folder: str    # a folder laid out like QCDX
    label: str     # how messages name it
    version: str
    cleanup: str   # a temporary folder to remove afterwards, or ""


def open_source(spec: str, installed: str) -> Source:
    """The new kit: --from (a folder or an archive), else the QCDX running pk
    (PK_QCDX_KIT, set by the installed 'pk')."""
    if not spec:
        if not installed or not is_qcdx(installed):
            raise SyncError("no QCDX to sync from: run it through the installed 'pk' (it brings its own kit), or "
                            "pass --from with a QCDX folder or a release's .tar.gz")
        return Source(installed, f"QCDX {version_of(installed)}", version_of(installed), "")
    if os.path.isdir(spec):
        folder = spec if is_qcdx(spec) else _single_child(spec)
        if not folder:
            raise SyncError(f"{spec} is not a QCDX folder (no cmake/projectkit/VERSION)")
        return Source(folder, f"QCDX {version_of(folder)} ({spec})", version_of(folder), "")
    if os.path.isfile(spec):
        work = tempfile.mkdtemp(prefix="pk-sync-")
        try:
            if zipfile.is_zipfile(spec):
                with zipfile.ZipFile(spec) as archive:
                    _safe_names(archive.namelist(), spec)
                    archive.extractall(work)
            elif tarfile.is_tarfile(spec):
                with tarfile.open(spec) as archive:
                    _safe_names(archive.getnames(), spec)
                    for member in archive.getmembers():
                        if member.isfile() or member.isdir():
                            archive.extract(member, work)
            else:
                raise SyncError(f"{spec} is neither a folder nor a .zip or .tar.gz archive")
            folder = work if is_qcdx(work) else _single_child(work)
            if not folder:
                raise SyncError(f"{spec} holds no QCDX (no cmake/projectkit/VERSION)")
        except Exception:
            shutil.rmtree(work, ignore_errors=True)
            raise
        return Source(folder, f"QCDX {version_of(folder)} ({os.path.basename(spec)})", version_of(folder), work)
    raise SyncError(f"--from {spec}: no such folder or file (without git, --from takes a QCDX folder or a "
                    "release archive, not a URL)")


def _safe_names(names: List[str], spec: str) -> None:
    for name in names:
        clean = name.replace("\\", "/")
        if clean.startswith("/") or ".." in clean.split("/") or ":" in clean.split("/")[0]:
            raise SyncError(f"{spec}: '{name}' would land outside the folder it is unpacked into")


def _single_child(folder: str) -> str:
    children = [os.path.join(folder, name) for name in os.listdir(folder)
                if os.path.isdir(os.path.join(folder, name))]
    found = [child for child in children if is_qcdx(child)]
    return found[0] if len(found) == 1 else ""


def version_of(folder: str) -> str:
    with open(os.path.join(folder, "cmake", "projectkit", "VERSION"), encoding="utf-8") as file:
        return file.read().strip()


# -- the plan and doing it --------------------------------------------------------

class Change(NamedTuple):
    kind: str      # add, update, delete, conflict, keep (removed by QCDX but changed here)
    qcdx: str      # QCDX path
    local: str     # path in the project
    data: bytes    # what to write (add, update, conflict)
    conflicts: int


def _lf(data: Optional[bytes]) -> Optional[bytes]:
    """Text compared and merged with '\n' line ends: a file an editor saved with
    '\r\n' (Windows) differs only in them."""
    if data is None or b"\0" in data:
        return data
    return data.replace(b"\r\n", b"\n")


def _like(data: bytes, mine: bytes) -> bytes:
    """The result in the line ends the project's file has."""
    if b"\r\n" in mine and b"\0" not in data:
        return data.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
    return data


def plan(root: str, pairs: Sequence[Tuple[str, str]], base: Dict[str, bytes], theirs: Dict[str, bytes],
         label: str) -> List[Change]:
    ours = read_files(files_of(root, pairs, local=True))
    changes = []
    for name in sorted(set(base) | set(ours) | set(theirs)):
        here = local_path(name, pairs)
        raw_mine = ours.get(name)
        old, mine, new = _lf(base.get(name)), _lf(raw_mine), _lf(theirs.get(name))
        if new == old or new == mine:
            continue  # QCDX didn't change it, or the project has it already
        if new is None:  # QCDX removed it
            if mine is None:
                continue
            changes.append(Change("delete" if mine == old else "keep", name, here, b"", 0))
        elif mine is None or raw_mine is None:  # new in QCDX (add), or gone from the project (it stays gone)
            changes.append(Change("add" if old is None else "keep", name, here, theirs[name], 0))
        elif old is None:
            merged, count = merge3(b"", mine, new, "here", label)
            changes.append(Change("conflict" if count else "update", name, here, _like(merged, raw_mine), count))
        else:
            if b"\0" in old + mine + new:
                kind = "update" if mine == old else "conflict"
                changes.append(Change(kind, name, here, theirs[name] if mine == old else raw_mine,
                                      int(kind == "conflict")))
                continue
            merged, count = merge3(old, mine, new, "here", label)
            changes.append(Change("conflict" if count else "update", name, here, _like(merged, raw_mine), count))
    return changes


def perform(root: str, changes: List[Change], theirs_files: Dict[str, str]) -> None:
    for change in changes:
        path = os.path.join(root, *change.local.split("/"))
        if change.kind == "delete":
            os.remove(path)
        elif change.kind in ("add", "update", "conflict"):
            if change.kind == "conflict" and b"\0" in change.data:
                continue  # a binary file both changed stays as it is here
            os.makedirs(os.path.dirname(path), exist_ok=True)
            existed = os.path.exists(path)
            with open(path, "wb") as file:
                file.write(change.data)
            source = theirs_files.get(change.qcdx)
            if not existed and source and os.stat(source).st_mode & stat.S_IXUSR:
                os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
