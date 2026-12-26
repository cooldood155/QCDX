"""pk sbom: the libraries of others that are in what a project builds, and their licenses.

  THIRD_PARTY_LICENSES.txt   each one's name, version and license, with its whole text
  NAME-VERSION.cdx.json      the same list as an SBOM (CycloneDX, JSON), without the texts

What is known of a library comes from where it is from: Conan's graph and its packages' licenses/ folders, vcpkg's
share/NAME, the source that was fetched, a conda or Spack environment. Only what ends up in the result is listed.
Test frameworks and the build's tools aren't, nor is a package of deps.json that nothing links: the build tree's
pk-deps-usage.json says what the libraries and apps have behind them.

The same build gives the same files: sorted, without a path of this machine, and dated by SOURCE_DATE_EPOCH or the
commit.

Inside 'conan create' this file runs on its own (package.py), so it imports nothing from pklib.
"""

from __future__ import annotations

import codecs
import datetime
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import uuid
from functools import lru_cache
from typing import Dict, Iterable, List, NamedTuple, Optional, Sequence, Set, Tuple
from urllib.parse import quote

LICENSES = "THIRD_PARTY_LICENSES.txt"
SPEC = "1.6"
RULE = "=" * 79
FIRST = "Third-party licenses of "

# LICENSE, LICENSE_1_0.txt, COPYING.LESSER, LICENSE-MIT, zlib-license.md, NOTICE, copyright
_FILE = re.compile(r"(?:.*[-_.])?(?:(?:un)?licen[cs]es?|copying|copyright|notice)(?:[-_. ].*)?", re.IGNORECASE)
_NO_TEXT = (".py", ".cmake", ".in", ".h", ".hpp", ".hh", ".c", ".cc", ".cpp", ".cxx", ".js", ".ts", ".json", ".yml",
            ".yaml", ".toml", ".xml", ".sh", ".ps1", ".bat", ".html", ".css", ".png", ".svg", ".pdf", ".rtf")

# The SPDX names an SBOM can use as one; any other goes in as text
SPDX = frozenset("""
0BSD AFL-2.1 AFL-3.0 AGPL-3.0-only AGPL-3.0-or-later Apache-1.1 Apache-2.0 Artistic-1.0 Artistic-2.0 BSD-1-Clause
BSD-2-Clause BSD-2-Clause-Patent BSD-3-Clause BSD-3-Clause-Clear BSD-4-Clause BSL-1.0 CC-BY-3.0 CC-BY-4.0
CC-BY-SA-4.0 CC0-1.0 CDDL-1.0 CDDL-1.1 CECILL-2.1 CPL-1.0 EPL-1.0 EPL-2.0 EUPL-1.2 FSFAP FTL GFDL-1.3-or-later
GPL-1.0-or-later GPL-2.0-only GPL-2.0-or-later GPL-3.0-only GPL-3.0-or-later HPND ICU IJG IPL-1.0 ISC Intel
JasPer-2.0 LGPL-2.0-only LGPL-2.0-or-later LGPL-2.1-only LGPL-2.1-or-later LGPL-3.0-only LGPL-3.0-or-later
LPPL-1.3c Libpng MIT MIT-0 MIT-CMU MIT-open-group MPL-1.1 MPL-2.0 MPL-2.0-no-copyleft-exception MS-PL MS-RL MirOS
NCSA NTP OFL-1.1 OLDAP-2.8 OpenSSL PHP-3.01 PSF-2.0 PostgreSQL Python-2.0 QPL-1.0 RSA-MD Ruby SGI-B-2.0 SMLNJ SSH-short
Sleepycat TCL UPL-1.0 Unicode-3.0 Unicode-DFS-2016 Unicode-TOU Unlicense Vim W3C WTFPL X11 ZPL-2.1 Zlib blessing
bzip2-1.0.6 curl libpng-2.0 libselinux-1.0 libtiff mpich2 zlib-acknowledgement
""".split())
_OPERATORS = ("AND", "OR", "WITH")
_EXCEPTIONS = ("LLVM-exception", "GCC-exception-3.1", "GCC-exception-2.0", "Classpath-exception-2.0",
               "WxWindows-exception-3.1", "Bison-exception-2.2", "Qt-LGPL-exception-1.1")

# What only these licenses say, for a source that has a text and nowhere its name. Punctuation doesn't count
_SAYS = (
    ("Apache-2.0", "apache license version 2 0"),
    ("BSL-1.0", "boost software license version 1 0"),
    ("MPL-2.0", "mozilla public license version 2 0"),
    ("MIT", "to any person obtaining a copy of this software and associated documentation files the software to deal "
            "in the software without restriction"),
    ("Zlib", "in no event will the authors be held liable for any damages arising from the use of this software "
             "permission is granted to anyone to use this software for any purpose"),
    ("ISC", "for any purpose with or without fee is hereby granted provided that the above copyright notice"),
    ("Unlicense", "this is free and unencumbered software released into the public domain"),
    ("CC0-1.0", "cc0 1 0 universal"),
    ("OFL-1.1", "sil open font license version 1 1"),
)
# Other licenses name these, so only in a text's first words. Whether 'or later' holds isn't in the text
_GNU = (
    ("AGPL-3.0", "gnu affero general public license version 3"),
    ("LGPL-3.0", "gnu lesser general public license version 3"),
    ("LGPL-2.1", "gnu lesser general public license version 2 1"),
    ("LGPL-2.0", "gnu library general public license version 2"),
    ("GPL-3.0", "gnu general public license version 3"),
    ("GPL-2.0", "gnu general public license version 2"),
)
_BSD = "redistribution and use in source and binary forms with or without modification are permitted provided that"

# A toolchain's own libraries that ship with a program, by their files: what they belong to, the license, and the
# folders with its text (MSYS2's share/licenses, Debian's share/doc)
_RUNTIMES = (
    (r"lib(?:stdc\+\+|gcc_s|gomp|atomic|quadmath|ssp)(?![A-Za-z0-9])", "GCC runtime library",
     "GPL-3.0-or-later WITH GCC-exception-3.1", ("gcc-libs", "gcc-mingw-w64-*-runtime", "libstdc++6", "gcc-libs*")),
    (r"libwinpthread(?![A-Za-z0-9])", "winpthreads", "", ("*winpthread*", "mingw-w64-common")),
    (r"lib(?:c\+\+(?:abi)?|unwind)(?![A-Za-z0-9])", "LLVM runtime libraries", "Apache-2.0 WITH LLVM-exception",
     ("libc++*", "libunwind*", "compiler-rt*")),
)
_MICROSOFT = re.compile(r"(?:vcruntime|msvcp|concrt|vccorlib|vcomp|vcamp)\d+\w*\.dll", re.IGNORECASE)
_MICROSOFT_TEXT = """\
Microsoft's redistributable code, under the Microsoft Software License Terms of
the Visual Studio it came with: https://visualstudio.microsoft.com/license-terms/"""


class Library:
    """A library of somebody else: what it is, and what its license says."""

    def __init__(self, name: str, version: str = "", manager: str = "", licenses: Sequence[str] = (),
                 texts: Sequence[Tuple[str, str]] = (), url: str = "", purl: str = "", needs: Iterable[str] = (),
                 missing: str = "", direct: bool = True) -> None:
        self.name, self.version, self.manager, self.url = name, version, manager, url
        self.texts = list(texts)
        self.licenses = list(licenses) or named(self.texts)
        self.purl = purl or package_url("generic", name, version)
        self.needs = set(needs)
        self.missing = missing  # why there is no text
        self.direct = direct

    @property
    def label(self) -> str:
        return f"{self.name} {self.version}".strip()

    @property
    def ref(self) -> str:
        """Its name inside an SBOM."""
        return f"{self.manager}/{self.name}" + (f"@{self.version}" if self.version else "")

    @property
    def license(self) -> str:
        return ", ".join(self.licenses)


class Found(NamedTuple):
    libraries: List[Library]
    idle: List[str]  # packages of deps.json that nothing links
    unknown: List[str]  # targets that are linked, of packages that aren't in deps.json


# -- texts ----------------------------------------------------------------------

def read_text(path: str) -> str:
    """A text file as UTF-8 with plain line ends, '' for one that isn't text."""
    try:
        with open(path, "rb") as file:
            data = file.read()
    except OSError:
        return ""
    if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        text = data.decode("utf-16", "replace")
    elif b"\0" in data:
        return ""
    else:
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = data.decode("cp1252", "replace")
    lines = re.sub(r"\r\n?", "\n", text).replace("\f", "").split("\n")
    return "\n".join(line.rstrip() for line in lines).strip("\n")


def license_files(folder: str) -> List[str]:
    """The names of a folder's license files."""
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return []
    return [name for name in names if _FILE.fullmatch(name) and not name.lower().endswith(_NO_TEXT)
            and os.path.isfile(os.path.join(folder, name))]


@lru_cache(maxsize=None)
def texts_in(folder: str, every: bool = False) -> Tuple[Tuple[str, str], ...]:
    """(name, text) of a folder's license files, and of all that is in its LICENSES (REUSE's); with `every` of all
    files below it. The same text twice counts once."""
    names = [] if every else license_files(folder)
    for below in ([""] if every else [name for name in ("LICENSES", "licenses") if name in listing(folder)]):
        for here, folders, files in os.walk(os.path.join(folder, below)):
            folders.sort()
            names += [os.path.relpath(os.path.join(here, name), folder).replace(os.sep, "/") for name in sorted(files)]
    found: List[Tuple[str, str]] = []
    for name in names:
        text = read_text(os.path.join(folder, *name.split("/")))
        if text and text not in [known for _name, known in found]:
            found.append((name, text))
    return tuple(found)


def listing(folder: str) -> List[str]:
    try:
        return os.listdir(folder)
    except OSError:
        return []


def named(texts: Sequence[Tuple[str, str]]) -> List[str]:
    """The licenses these texts are, those of them that are well known."""
    found: List[str] = []
    for _name, text in texts:
        words = re.sub(r"[\W_]+", " ", text.lower())
        names = [name for name, says in _SAYS if says in words]
        names += [name for name, says in _GNU if says in words[:400]][:1]
        if _BSD in words:
            names.append("BSD-4-Clause" if "all advertising materials mentioning" in words else "BSD-3-Clause"
                         if re.search(r"neither the names? |endorse or promote products", words) else "BSD-2-Clause")
        found += [name for name in names if name not in found]
    return found


def package_url(kind: str, name: str, version: str, folder: str = "", **more: str) -> str:
    """A package's purl: pkg:conan/fmt@11.0.2."""
    def safe(text: str) -> str:
        return quote(text, safe=".-_~")

    extra = "&".join(f"{key}={quote(value, safe='.-_~:/')}" for key, value in sorted(more.items()) if value)
    return (f"pkg:{kind}/" + (f"{safe(folder)}/" if folder else "") + safe(name)
            + (f"@{safe(version)}" if version else "") + (f"?{extra}" if extra else ""))


# -- where they come from --------------------------------------------------------

def manager_of(data: Dict[str, object], entry: Dict[str, object]) -> str:
    return str(entry.get("manager") or data.get("manager") or "conan")


def packages(data: Dict[str, object]) -> Dict[str, Dict[str, object]]:
    found = data.get("packages")
    return {name: entry for name, entry in found.items() if isinstance(entry, dict)} if isinstance(found, dict) else {}


def reference(name: str, entry: Dict[str, object]) -> Tuple[str, str]:
    """(name, version) of a package's ref; the version is '' for a range."""
    word, _, version = str(entry.get("ref") or name).partition("/")
    return word, "" if version.startswith("[") else version.split("@")[0]


def plain_version(tag: str) -> str:
    """1.2.3 for v1.2.3 and release-1.2.3, '' for a commit."""
    found = re.search(r"(?:^|[^0-9a-z])v?(\d+(?:[._]\d+)+[0-9A-Za-z.+-]*)$", tag, re.IGNORECASE)
    return found.group(1).replace("_", ".") if found else ""


def reached(graph: Dict[str, object], idle: Sequence[str] = ()) -> List[str]:
    """The ids of the packages in Conan's graph that a program gets something from, the consumer's own first."""
    nodes = graph.get("graph", {}).get("nodes", {})
    order: List[str] = []
    queue = ["0"]
    while queue:
        node = queue.pop(0)
        for key, edge in (nodes.get(node, {}).get("dependencies") or {}).items():
            if not edge.get("direct") or edge.get("build") or edge.get("test") or key in order or key not in nodes:
                continue
            if node == "0" and nodes[key].get("name") in idle:
                continue
            order.append(key)
            queue.append(key)
    return order


def from_conan(graph: Dict[str, object], idle: Sequence[str] = ()) -> List[Library]:
    nodes = graph.get("graph", {}).get("nodes", {})
    keys = reached(graph, idle)
    found = []
    for key in keys:
        node = nodes[key]
        name, version, folder = str(node.get("name")), str(node.get("version")), node.get("package_folder") or ""
        licenses = node.get("license") or []
        texts = texts_in(os.path.join(folder, "licenses"), every=True) or texts_in(folder) if folder else []
        user = {word: str(node[word]) for word in ("user", "channel") if node.get(word)}
        edges = node.get("dependencies") or {}
        page = str(node.get("homepage") or node.get("url") or "")
        found.append(Library(
            name, version, "conan", [licenses] if isinstance(licenses, str) else [str(each) for each in licenses],
            texts,
            "" if "conan-center-index" in page else page,  # the recipe's page, not the library's
            package_url("conan", name, version, user.get("user", ""), **user),
            [str(nodes[each]["name"]) for each, edge in edges.items() if edge.get("direct") and each in keys],
            "its Conan package has no licenses folder" if folder else "its Conan package isn't on this machine",
            key in (nodes["0"].get("dependencies") or {}) and bool(nodes["0"]["dependencies"][key].get("direct"))))
        if version == "system" and not texts:  # opengl/system: a name for what the system has
            found[-1].texts = [("", "Part of the system: nothing of it is in here.")]
    return found


def from_vcpkg(installed: str, triplet: str, ports: Sequence[str]) -> List[Library]:
    """The ports and what they need, as far as they have something to link or include: vcpkg's helpers for
    portfiles are ports too."""
    fields: Dict[str, Dict[str, str]] = {}
    needs: Dict[str, List[str]] = {}
    for paragraph in read_text(os.path.join(installed, "vcpkg", "status")).split("\n\n"):
        said = dict(re.findall(r"^([\w-]+): (.*)$", paragraph, re.MULTILINE))
        name = said.get("Package", "")
        if said.get("Architecture") != triplet or not said.get("Status", "install ok installed").endswith(" installed"):
            continue
        if "Feature" not in said:
            fields[name] = said
        for word, of in re.findall(r"([a-z0-9][a-z0-9.-]*)(?:\[[^\]]*\])?(?::([\w-]+))?", said.get("Depends", "")):
            if not of or of == triplet:
                needs.setdefault(name, []).append(word)

    def helper(port: str) -> bool:
        lists = glob.glob(os.path.join(glob.escape(os.path.join(installed, "vcpkg", "info")),
                                       f"{port}_*_{triplet}.list"))
        return bool(lists) and not re.search(rf"^{re.escape(triplet)}/(?:include|lib|bin)/.", read_text(lists[0]),
                                             re.MULTILINE)

    order, queue = [], list(ports)
    while queue:
        port = queue.pop(0)
        if port not in order and not helper(port):
            order.append(port)
            queue += needs.get(port, [])
    found = []
    for port in order:
        share = os.path.join(installed, triplet, "share", port)
        try:
            with open(os.path.join(share, "vcpkg.spdx.json"), encoding="utf-8") as file:
                listed = json.load(file).get("packages", [])
        except (OSError, ValueError, AttributeError):
            listed = []
        own = next((each for each in listed if each.get("SPDXID") == "SPDXRef-port"), {})
        said = own.get("licenseConcluded") or ""
        # 1.4#2 is the port's second change for 1.4
        version = str(own.get("versionInfo") or fields.get(port, {}).get("Version", "")).split("#")[0]
        found.append(Library(
            port, version, "vcpkg", [said] if said not in ("", "NOASSERTION", "NONE") else [], texts_in(share),
            str(own.get("homepage") or ""), "", [each for each in needs.get(port, []) if each in order],
            "vcpkg has no copyright file for it", port in ports))
    return found


def source_url(git: str, url: str, tag: str) -> Tuple[str, str]:
    """(the page of a source, 'owner/name' on GitHub)."""
    found = re.match(r"(?:https?://|git@|ssh://git@)github\.com[/:]([\w.-]+)/([\w.-]+?)(?:\.git)?(?:/.*)?$", git or url)
    if found:
        return f"https://github.com/{found.group(1)}/{found.group(2)}", f"{found.group(1)}/{found.group(2)}"
    return re.sub(r"\.git$", "", git) if git.startswith("http") else url if url.startswith("http") else "", ""


def from_source(name: str, entry: Dict[str, object], manager: str, folder: str, version: str) -> Library:
    """A package whose source CMake fetched, from its "fetch" or "cpm" entry."""
    section = entry.get(manager) if isinstance(entry.get(manager), dict) else {}
    git, url, tag = (str(section.get(key) or "") for key in ("git", "url", "tag"))
    short = re.match(r"(gh|gl|bb):([\w.-]+/[\w.-]+)(?:([@#])(.+))?$", str(section.get("source") or ""))
    if short:
        host = {"gh": "github.com", "gl": "gitlab.com", "bb": "bitbucket.org"}[short.group(1)]
        git, tag = f"https://{host}/{short.group(2)}", ("v" if short.group(3) == "@" else "") + (short.group(4) or tag)
    elif section.get("source"):
        git, _, tag = str(section["source"]).rpartition("@") if "@" in str(section["source"])[4:] else (
            str(section["source"]), "", "")
    known = plain_version(tag) or str(section.get("version") or "") or version or reference(name, entry)[1]
    page, github = source_url(git, url, tag)
    purl = package_url("github", github.split("/")[1], tag or known, github.split("/")[0]) if github else \
        package_url("generic", name, known, vcs_url=f"git+{git}@{tag}" if git.startswith("http") else "",
                    download_url=url if url.startswith("http") else "")
    return Library(name, known, manager, (), texts_in(folder) if folder else (), page, purl, (),
                   "its source has no LICENSE, COPYING or NOTICE" if folder else "its source isn't on this machine")


def submodules(root: str) -> List[str]:
    return [os.path.normpath(os.path.join(root, path.strip())) for path in
            re.findall(r"^[ \t]*path[ \t]*=(.*)$", read_text(os.path.join(root, ".gitmodules")), re.MULTILINE)]


def beginning(folder: str, root: str, own: Sequence[str]) -> str:
    """The folder that the library which has `folder` in it begins at: the first above it with a license, or where it
    was unpacked. '' for the project's own code."""
    inside = below(folder, root)
    here = folder
    for _level in range(64 if inside else 4):
        if same(here, root) or os.path.dirname(here) == here:
            return ""
        if any(text not in own for name, text in texts_in(here) if name != LICENSES):  # that one is of 'pk sbom'
            return here
        if here.endswith("-src") or any(os.path.exists(os.path.join(here, name)) for name in (".git", ".pk-fetched")):
            return here
        here = os.path.dirname(here)
    return folder


def same(one: str, other: str) -> bool:
    return os.path.normcase(os.path.normpath(one)) == os.path.normcase(os.path.normpath(other))


def below(path: str, folder: str) -> bool:
    path, folder = (os.path.normcase(os.path.normpath(each)) for each in (path, folder))
    return path == folder or path.startswith(folder.rstrip(os.sep) + os.sep)


def from_tree(report: Dict[str, object], root: str, known: Dict[str, str]) -> List[Library]:
    """What the build has the source of, but deps.json doesn't: what a fetched package fetched, git's submodules, and
    copies in the project, which a license of their own tells from its code. `known` is where each package of
    deps.json is."""
    own = [text for _name, text in texts_in(root)]
    modules = submodules(root)
    places: Dict[str, Tuple[str, str]] = {}
    for line in report.get("shipped_sources") or []:
        name, version, folder = str(line).split("|", 2)
        top = beginning(folder, root, own)
        if top and (top not in places or same(top, folder)):
            places[top] = (name if same(top, folder) else "", version)
    for folder in report.get("shipped_folders") or []:
        top = beginning(str(folder), root, own) if os.path.isdir(str(folder)) else ""
        if top and (below(top, root) or top.endswith("-src")):
            places.setdefault(top, ("", ""))
    found = []
    for top, (name, version) in sorted(places.items()):
        if any(folder and (below(top, folder) or below(folder, top)) for folder in known.values()):
            continue
        name = name or re.sub(r"-src$", "", os.path.basename(top))
        if not version and os.path.exists(os.path.join(top, ".git")) and shutil.which("git"):
            said = subprocess.run(["git", "-C", top, "describe", "--tags", "--always"], capture_output=True, text=True)
            version = plain_version(said.stdout.strip()) or said.stdout.strip()
        manager = "submodule" if any(same(top, module) for module in modules) else \
            "source" if below(top, root) and not top.endswith("-src") else "fetch"
        found.append(Library(name, version, manager, (), texts_in(top), "", "", (),
                             "its source has no LICENSE, COPYING or NOTICE"))
    return found


def from_conda(prefix: str, names: Sequence[str]) -> List[Library]:
    """What conda installed for these packages; the texts are in the packages' own folders, in conda's cache."""
    known: Dict[str, Dict[str, object]] = {}
    for path in sorted(glob.glob(os.path.join(glob.escape(os.path.join(prefix, "conda-meta")), "*.json"))):
        try:
            with open(path, encoding="utf-8") as file:
                record = json.load(file)
            known[record["name"]] = record
        except (OSError, ValueError, KeyError, TypeError):
            continue

    def needs(name: str) -> List[str]:
        words = [str(each).split()[0] for each in known.get(name, {}).get("depends") or [] if str(each).strip()]
        return [word for word in words if word in known]

    order, queue = [], list(names)
    while queue:
        name = queue.pop(0)
        if name not in order:
            order.append(name)
            queue += needs(name)
    found = []
    for name in order:
        record = known.get(name, {})
        link = record.get("link") if isinstance(record.get("link"), dict) else {}
        folder = str(record.get("extracted_package_dir") or link.get("source") or "")
        texts = texts_in(os.path.join(folder, "info", "licenses"), every=True) if folder else []
        version = str(record.get("version") or "")
        found.append(Library(
            name, version, "conda", [str(record["license"])] if record.get("license") else [], texts, "",
            package_url("conda", name, version, build=str(record.get("build") or ""), subdir=str(
                record.get("subdir") or "")), needs(name), "its conda package has none", name in names))
    return found


def from_spack(folder: str, names: Sequence[str]) -> List[Library]:
    """What Spack installed for these packages, from the environment's spack.lock."""
    try:
        with open(os.path.join(folder, "spack.lock"), encoding="utf-8") as file:
            specs = json.load(file).get("concrete_specs", {})
    except (OSError, ValueError, AttributeError):
        specs = {}

    def needs(key: str) -> List[str]:
        return [str(each.get("hash")) for each in specs.get(key, {}).get("dependencies") or [] if set(
            (each.get("parameters") or {}).get("deptypes") or each.get("type") or ["link"]) & {"link", "run"}]

    order: List[str] = []
    queue = [key for key, spec in specs.items() if spec.get("name") in names]
    direct = list(queue)
    while queue:
        key = queue.pop(0)
        if key in specs and key not in order:
            order.append(key)
            queue += needs(key)
    view = os.path.join(folder, "view")
    found = [Library(name, "", "spack", (), prefix_texts(view, [name]), missing="its Spack package has none")
             for name in names if name not in [specs[key].get("name") for key in order]]
    for key in order:
        name, version = str(specs[key]["name"]), str(specs[key].get("version") or "")
        recipes = glob.glob(os.path.join(glob.escape(os.path.join(view, ".spack")), "**", name.replace("-", "_"),
                                         "package.py"), recursive=True) or glob.glob(
            os.path.join(glob.escape(os.path.join(view, ".spack")), "**", name, "package.py"), recursive=True)
        said = re.findall(r'^\s*license\(\s*"([^"]+)"', read_text(recipes[0]), re.MULTILINE) if recipes else []
        found.append(Library(name, version, "spack", said, prefix_texts(view, [name]), needs=[
            str(specs[each]["name"]) for each in needs(key) if each in order],
            missing="its Spack package has none", direct=key in direct))
    return found


def prefix_texts(prefix: str, names: Sequence[str]) -> Sequence[Tuple[str, str]]:
    """The license files that a package installed under a prefix left there, in the folder its system has for them."""
    for name in dict.fromkeys(each.lower() for each in names if each):
        for place in (f"share/licenses/{name}", f"share/doc/{name}", f"share/doc/lib{name}-dev",
                      f"share/doc/{name}-dev", f"share/doc/lib{name}", f"share/{name}", f"licenses/{name}"):
            texts = texts_in(os.path.join(prefix, *place.split("/")))
            if texts:
                return texts
    return ()


def from_prefix(name: str, entry: Dict[str, object], manager: str, seen: Dict[str, object]) -> Library:
    """A package that find_package() found: the system's, or xrepo's (its manifest.txt names the license)."""
    folder = str(seen.get("folder") or "")
    prefix = folder
    while prefix and os.path.dirname(prefix) != prefix and not os.path.isdir(os.path.join(prefix, "include")):
        prefix = os.path.dirname(prefix)
    if not prefix or os.path.dirname(prefix) == prefix:
        prefix = ""
    texts = prefix_texts(prefix, [name, str(seen.get("package") or "")]) if prefix else ()
    version, licenses = str(seen.get("found_version") or "") or reference(name, entry)[1], []
    if manager == "xrepo" and prefix:
        texts = texts or texts_in(prefix)
        said = dict(re.findall(r'^ {2,8}(license|version) = "([^"]*)"', read_text(os.path.join(prefix, "manifest.txt")),
                               re.MULTILINE))
        version, licenses = version or said.get("version", ""), [said["license"]] if said.get("license") else []
    return Library(name, version, manager, licenses, texts,
                   missing="the system has none for it" if manager == "system" else f"{manager} has none for it")


def from_stage(stage: str, compiler: str) -> List[Library]:
    """The toolchain's own libraries that are in an installed tree: MinGW's DLLs, Visual C++'s."""
    names = [name for _here, _folders, files in os.walk(stage) for name in files]
    base = os.path.dirname(os.path.realpath(compiler)) if compiler else ""
    prefixes = [os.path.dirname(base), "/usr"] if base else []
    found = []
    for pattern, name, said, places in _RUNTIMES:
        if not any(re.match(pattern, each) and re.search(r"\.(?:dll|dylib|so)(?:\.|$)", each) for each in names):
            continue
        texts: Sequence[Tuple[str, str]] = ()
        for prefix in prefixes:
            for place in places:
                for share in ("share/licenses", "share/doc"):
                    for folder in sorted(glob.glob(os.path.join(glob.escape(prefix), *share.split("/"), place))):
                        texts = texts or texts_in(folder)
            texts = texts or (texts_in(prefix) if "LLVM" in name and prefix != "/usr" else ())
        found.append(Library(name, "", "toolchain", [said] if said else [], texts,
                             missing="the toolchain has none for it"))
    if any(_MICROSOFT.fullmatch(each) for each in names):
        found.append(Library("Microsoft Visual C++ Runtime", "", "toolchain", ["Microsoft Software License Terms"],
                             [("", _MICROSOFT_TEXT)], "https://visualstudio.microsoft.com/license-terms/"))
    return found


def given(root: str, setting: str) -> List[Tuple[str, str, str]]:
    """(name, version, file) of each NAME[@VERSION]=FILE in PK_RELEASE_LICENSE_FILES. ValueError for one that is
    something else, or names no file."""
    found = []
    for word in setting.split():
        name, _, path = word.partition("=")
        name, _, version = name.partition("@")
        if not name or not path:
            raise ValueError(f"'{word}' is not NAME=FILE or NAME@VERSION=FILE")
        if not os.path.isfile(os.path.join(root, path)):
            raise ValueError(f"there is no file {path}")
        found.append((name, version, path))
    return found


def gather(root: str, tree: str, data: Dict[str, object], graph: Optional[Dict[str, object]] = None,
           cache: Optional[Dict[str, str]] = None, stage: str = "", extra: Sequence[Tuple[str, str, str]] = (),
           own: str = "") -> Found:
    """Every library of others in what `tree` builds. `data` is deps.json, `graph` Conan's, `cache` the CMakeCache.txt
    entries (vcpkg's folder, the compiler), `extra` the files the project gives itself."""
    cache = cache or {}
    try:
        with open(os.path.join(tree, "pk-deps-usage.json"), encoding="utf-8", errors="surrogateescape") as file:
            report = json.load(file)
    except (OSError, ValueError):
        report = {}  # a project without pk_project_setup(): everything in deps.json counts
    seen = report.get("packages") if isinstance(report.get("packages"), dict) else {}
    ships = report.get("shipped_packages")
    shipped, idle, known = {}, [], {}
    for name, entry in packages(data).items():
        folder = str((seen.get(name) or {}).get("folder") or "")
        manager = manager_of(data, entry)
        if manager in ("fetch", "cpm"):
            known[name] = folder
        if entry.get("kind", "requires") != "requires":
            continue
        if ships is None or name in ships or entry.get("cmake") is False:
            shipped[name] = entry
        else:
            idle.append(name)

    found: List[Library] = []
    by_manager: Dict[str, List[str]] = {}
    for name, entry in shipped.items():
        by_manager.setdefault(manager_of(data, entry), []).append(name)
    if graph:
        found += from_conan(graph, [reference(name, packages(data)[name])[0] for name in idle])
    for manager, names in by_manager.items():
        def section(name: str, key: str, manager: str = manager) -> str:
            own_entry = shipped[name].get(manager)
            return str(own_entry.get(key) or "") if isinstance(own_entry, dict) else ""

        if manager == "vcpkg":
            found += from_vcpkg(cache.get("VCPKG_INSTALLED_DIR") or os.path.join(tree, "vcpkg_installed"),
                                cache.get("VCPKG_TARGET_TRIPLET", ""),
                                [section(name, "port") or name for name in names])
        elif manager == "conda":
            found += from_conda(os.path.join(root, "build", "conda"),
                                [section(name, "package") or name for name in names])
        elif manager == "spack":
            found += from_spack(os.path.join(root, "build", "spack"), [
                re.split(r"[@+~ %]", section(name, "spec") or reference(name, shipped[name])[0])[0] for name in names])
        elif manager in ("fetch", "cpm"):
            versions = {folder: version for _name, version, folder in (
                str(line).split("|", 2) for line in report.get("shipped_sources") or [])}
            found += [from_source(name, shipped[name], manager, known[name], versions.get(known[name], ""))
                      for name in names]
        elif manager in ("system", "xrepo"):
            found += [from_prefix(name, shipped[name], manager, seen.get(name) or {}) for name in names]
    found += from_tree(report, own or root, known)
    if stage:
        found += from_stage(stage, cache.get("CMAKE_CXX_COMPILER") or cache.get("CMAKE_C_COMPILER") or "")

    for name, version, path in extra:
        text = [(os.path.basename(path), read_text(os.path.join(root, path)))]
        library = next((each for each in found if each.name.lower() == name.lower()), None)
        if library is None:
            found.append(Library(name, version, "source", (), text))
        else:
            library.texts, library.version = text, version or library.version
            library.licenses = library.licenses or named(text)
    unknown: Set[str] = set()
    listed = [reference(name, entry)[0] for name, entry in packages(data).items()]
    # A recipe that requires more than deps.json says: they can be from that
    if not any(each.manager == "conan" and each.direct and each.name not in listed for each in found):
        for target in (report.get("targets") or {}).values():
            if target.get("role") in ("LIBRARY", "APPLICATION"):
                unknown.update(each for each in target.get("unmanaged") or [] if not each.startswith((
                    "Threads::", "OpenMP::")))
    unique = {(library.name.lower(), library.version): library for library in reversed(found)}
    names = {library.name for library in found}
    idle = sorted(name for name in idle if reference(name, packages(data)[name])[0] not in names)
    return Found([unique[key] for key in sorted(unique)], idle, sorted(unknown))


# -- the two files --------------------------------------------------------------

def date(root: str) -> Optional[int]:
    """When this was made, for the SBOM: SOURCE_DATE_EPOCH, or when the commit was."""
    said = os.environ.get("SOURCE_DATE_EPOCH", "").strip()
    if said.isdigit():
        return int(said)
    if not os.path.exists(os.path.join(root, ".git")) or not shutil.which("git"):
        return None
    asked = subprocess.run(["git", "-C", root, "log", "-1", "--format=%ct"], capture_output=True, text=True)
    return int(asked.stdout) if asked.stdout.strip().isdigit() else None


def table(libraries: Sequence[Library]) -> List[Tuple[str, str]]:
    return [(library.label, library.license or "license not named, see its text" if library.texts else
             f"{library.license or 'license not known'} (no license text)") for library in libraries]


def licenses_text(project: str, version: str, libraries: Sequence[Library]) -> str:
    """THIRD_PARTY_LICENSES.txt."""
    rows = table(libraries)
    wide = max((len(label) for label, _license in rows), default=0)
    lines = [f"{FIRST}{project} {version}", "",
             f"{project} has these libraries of others in it, or needs them to run. The",
             "license of each one follows.", ""]
    lines += [f"  {label:<{wide}}  {license_}" for label, license_ in rows] + [""]
    for library in libraries:
        lines += [RULE, library.label, *([library.license] if library.license else []),
                  *([library.url] if library.url else []), RULE, ""]
        for name, text in library.texts:
            if len(library.texts) > 1:
                lines += [f"---- {name} ----", ""]
            lines += [text, ""]
        if not library.texts:
            lines += [f"No license text: {library.missing or 'none was found'}.", ""]
    return "\n".join(lines)


def license_items(licenses: Sequence[str]) -> List[Dict[str, object]]:
    """CycloneDX's "licenses": SPDX names as ids, an expression of them as one, anything else as text."""
    def understood(text: str) -> bool:
        words = re.findall(r"[^\s()]+", text)
        return bool(words) and all(word in SPDX or word in _OPERATORS or word in _EXCEPTIONS for word in words)

    if any(" " in each for each in licenses) and all(understood(each) for each in licenses):
        return [{"expression": licenses[0] if len(licenses) == 1 else " AND ".join(
            f"({each})" if " OR " in each else each for each in licenses)}]
    return [{"license": {"id": each} if each in SPDX else {"name": each}} for each in licenses]


def cyclonedx(project: str, version: str, libraries: Sequence[Library], tool: str, kind: str = "library",
              licenses: Sequence[str] = (), when: Optional[int] = None, about: Optional[Dict[str, str]] = None) -> str:
    """The SBOM of a project's build."""
    own = f"{project}@{version}"
    refs = {library.name: library.ref for library in libraries}
    subject: Dict[str, object] = {"type": kind, "bom-ref": own, "name": project, "version": version}
    if licenses:
        subject["licenses"] = license_items(licenses)
    if about:
        subject["properties"] = [{"name": f"pk:{name}", "value": value} for name, value in sorted(about.items())]
    meta: Dict[str, object] = {}
    if when is not None:
        meta["timestamp"] = datetime.datetime.fromtimestamp(when, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    meta.update(tools={"components": [{"type": "application", "name": "pk", "version": tool}]}, component=subject)
    components: List[Dict[str, object]] = []
    for library in libraries:
        item: Dict[str, object] = {"type": "library", "bom-ref": library.ref, "name": library.name}
        if library.version:
            item["version"] = library.version
        if library.licenses:
            item["licenses"] = license_items(library.licenses)
        item["purl"] = library.purl
        if library.url:
            item["externalReferences"] = [{"type": "website", "url": library.url}]
        item["properties"] = [{"name": "pk:from", "value": library.manager}]
        components.append(item)
    edges = [{"ref": own, "dependsOn": sorted({library.ref for library in libraries if library.direct})}]
    edges += [{"ref": library.ref, "dependsOn": sorted({refs[name] for name in library.needs if name in refs})}
              for library in libraries]
    return finished(meta, components, edges)


def finished(meta: Dict[str, object], components: List[Dict[str, object]], edges: List[Dict[str, object]]) -> str:
    """The document, with a serial number made of what is in it: the same list has the same one."""
    body = {"metadata": meta, "components": components,
            "dependencies": [edge if edge["dependsOn"] else {"ref": edge["ref"]} for edge in edges]}
    serial = uuid.uuid5(uuid.NAMESPACE_URL, json.dumps(body, sort_keys=True))
    return json.dumps({"$schema": f"http://cyclonedx.org/schema/bom-{SPEC}.schema.json", "bomFormat": "CycloneDX",
                       "specVersion": SPEC, "serialNumber": f"urn:uuid:{serial}", "version": 1, **body},
                      indent=2, ensure_ascii=False) + "\n"


def write(path: str, text: str, when: Optional[int] = None) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8", errors="replace", newline="\n") as file:
        file.write(text)
    if when is not None:  # an archive keeps it
        os.utime(path, (when, when))


# -- inside 'conan create' --------------------------------------------------------

def main(argv: Sequence[str]) -> int:
    """sbom.py REQUEST TREE: what goes in a Conan package's licenses/ folder, written to TREE/pk-licenses. The
    install step of a package runs it (Packaging.cmake), with the request 'pk package' wrote."""
    with open(argv[0], encoding="utf-8") as file:
        request = json.load(file)
    root, tree = request["root"], argv[1]
    folder = os.path.join(tree, "pk-licenses")
    shutil.rmtree(folder, ignore_errors=True)
    os.makedirs(folder)
    source = (re.findall(r"^CMAKE_HOME_DIRECTORY:INTERNAL=(.*)$", read_text(os.path.join(tree, "CMakeCache.txt")),
                         re.MULTILINE) or [root])[0]
    found = gather(root, tree, request["deps"], request.get("graph"), extra=request.get("extra") or (), own=source)
    for name, text in texts_in(root):
        write(os.path.join(folder, *name.split("/")), text + "\n")
    if found.libraries:
        write(os.path.join(folder, LICENSES), licenses_text(request["project"], request["version"], found.libraries))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
