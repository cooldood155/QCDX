"""Release builds: the release jobs of GitHub, GitLab and Azure use this script
entirely, runnable locally.

  plan      check the tag against project(VERSION) from CMake and print the CI
            build matrix
  stage     build (and test) a target, install it into
            build/release/<target>/stage and run the project hook, and finally
            check that it runs on *user* machine (no non-native deps)
  pack      archive one staged target into build/release/dist/
  finalize  add release-wide files and write the SHA256SUMS and release notes
  publish   make the GitLab release of them (GitHub's workflow makes its own)
  manifests a Homebrew formula and a winget manifest for the released archives
  list      every target, its CI runner and if is is capable of being built
            under the current shell

Project release settings reside at 'scripts/helpers/release/release.conf';
every setting has a default, projects will only list set settings differing
from their defaults.
"""

from __future__ import annotations

import fnmatch
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tarfile
import urllib.error
import urllib.request
import zipfile
from typing import Dict, List, Optional, Set, Tuple

from urllib.parse import quote

from . import cihost, crosses, presets, sbom, targets
from . import tree as pktree
from .problems import Problem
from .problems import report as report_problem
from .common import (BUILD_TYPES, C, capture, detect_project, entry, err, have, load_conf, mend_times, out,
                     remove, repo_root, run, has_file, setup_output, walk_files)

CONF = "scripts/helpers/release/release.conf"
WORK = os.path.join("build", "release")
DIST = os.path.join(WORK, "dist")

# Override an entry with the PK_RELEASE_RUNNERS release setting!
RUNNERS: Dict[str, str] = {
    "linux-x86_64": "ubuntu-24.04",
    "linux-armv8": "ubuntu-24.04-arm",
    "macos-x86_64": "macos-15-intel",
    "macos-armv8": "macos-15",
    "windows-ucrt64": "windows-2022",
    "windows-clang64": "windows-2022",
    "windows-clangarm64": "windows-11-arm",
    "cross-x86_64-linux-gnu": "ubuntu-24.04-arm",
    "cross-aarch64-linux-gnu": "ubuntu-24.04",
    "cross-x86_64-mingw-w64": "ubuntu-24.04",
    "cross-aarch64-mingw-llvm-w64": "ubuntu-24.04",
    "cross-x86_64-linux-musl": "ubuntu-24.04",
    "cross-aarch64-linux-musl": "ubuntu-24.04",
    "cross-wasm32-emscripten": "ubuntu-24.04",
    "cross-aarch64-linux-android": "ubuntu-24.04",
    "cross-arm64-apple-ios": "macos-15",
}
# GitLab.com's, as TAG@IMAGE: without a tag any runner takes the job, without an
# image it is the one of .linux in .gitlab-ci.yml
RUNNERS_GITLAB: Dict[str, str] = {
    "linux-x86_64": "",
    "linux-armv8": "saas-linux-small-arm64",
    "macos-armv8": "saas-macos-medium-m1",
    "windows-ucrt64": "saas-windows-medium-amd64",
    "windows-clang64": "saas-windows-medium-amd64",
    "cross-x86_64-linux-gnu": "saas-linux-small-arm64",
    "cross-aarch64-linux-gnu": "",
    "cross-x86_64-mingw-w64": "",
    "cross-aarch64-mingw-llvm-w64": "",
    "cross-x86_64-linux-musl": "@alpine:3.22",
    "cross-aarch64-linux-musl": "saas-linux-small-arm64@alpine:3.22",
    "cross-wasm32-emscripten": "",
    "cross-arm64-apple-ios": "saas-macos-medium-m1",
}
# Microsoft's machines, by the name of their image. Its Macs are Intel ones
RUNNERS_AZURE: Dict[str, str] = {
    "linux-x86_64": "ubuntu-24.04",
    "macos-x86_64": "macOS-15",
    "windows-ucrt64": "windows-2022",
    "windows-clang64": "windows-2022",
    "cross-aarch64-linux-gnu": "ubuntu-24.04",
    "cross-x86_64-mingw-w64": "ubuntu-24.04",
    "cross-aarch64-mingw-llvm-w64": "ubuntu-24.04",
    "cross-wasm32-emscripten": "ubuntu-24.04",
    "cross-aarch64-linux-android": "ubuntu-24.04",
    "cross-arm64-apple-ios": "macOS-15",
}
MACHINES = {"github": RUNNERS, "gitlab": RUNNERS_GITLAB, "azure": RUNNERS_AZURE}
# What a CI releases where release.conf doesn't say: what everybody's plan has there
CI_TARGETS = {
    "gitlab": "linux-x86_64 linux-armv8 windows-ucrt64",
    "azure": "linux-x86_64 macos-x86_64 windows-ucrt64",
}

DEFAULTS = {
    "PK_RELEASE_TARGETS": "linux-x86_64 linux-armv8 macos-armv8 windows-ucrt64 windows-clangarm64",
    "PK_RELEASE_RUNNERS": "",
    "PK_RELEASE_TYPE": "Release",
    "PK_RELEASE_TESTS": "ON",
    "PK_RELEASE_PK_FLAGS": "",
    "PK_RELEASE_STRIP": "ON",
    "PK_RELEASE_EXCLUDE": "",
    "PK_RELEASE_HOOK": "",
    "PK_RELEASE_RUNTIME": "bundle",
    "PK_RELEASE_MACOS_MIN": "",
    "PK_RELEASE_ARCHIVE": "ON",
    "PK_RELEASE_NAME": "{project}-{version}-{target}",
    "PK_RELEASE_FILES": "LICENSE",
    "PK_RELEASE_ASSETS": "",
    "PK_RELEASE_EXTRA": "",
    "PK_RELEASE_THIRD_PARTY": "licenses sbom",
    "PK_RELEASE_LICENSE_FILES": "",
    "PK_RELEASE_NOTES": "scripts/helpers/release/NOTES.md",
    "PK_RELEASE_HASH_LINK": "",
    "PK_RELEASE_DRAFT": "ON",
    "PK_RELEASE_README": "",
    "PK_RELEASE_SYNC": "",
    "PK_RELEASE_INSTALLERS": "",
    "PK_RELEASE_PUBLISHER": "",
    "PK_RELEASE_LICENSE": "",
    "PK_RELEASE_DESCRIPTION": "",
    "PK_RELEASE_HOMEPAGE": "",
}

# The CPack generators PK_RELEASE_INSTALLERS can name, per target OS.
INSTALLERS = {
    "linux": ("DEB", "RPM"),
    "windows": ("WIX", "NSIS"),
    "macos": ("DragNDrop", "productbuild"),
}
INSTALLER_EXTS = (".deb", ".rpm", ".msi", ".exe", ".dmg", ".pkg")
# The program CPack needs for each, and how it usually comes
INSTALLER_TOOLS = {
    "RPM": (("rpmbuild",), "sudo apt install rpm   (dnf: rpm-build)"),
    "WIX": (("wix", "candle"), "dotnet tool install --global wix   (WiX v4+; or WiX v3's candle and light)"),
    "NSIS": (("makensis",), "install NSIS (https://nsis.sourceforge.io), or pacman -S mingw-w64-ucrt-x86_64-nsis"),
    "DragNDrop": (("hdiutil",), "it comes with macOS"),
    "productbuild": (("productbuild",), "it comes with Xcode's command line tools"),
}
WINGET_SCHEMA = "1.9.0"
# The installers whose files land among everybody else's, and need a folder of the project's own for its documents
SHARED_PREFIX = ("DEB", "RPM", "productbuild")
# CPack runs it when the installer's files are in place
INSTALL_LICENSES = """\
set(folder "${{CPACK_TEMPORARY_INSTALL_DIRECTORY}}")
foreach(component IN LISTS CPACK_COMPONENTS_ALL)  # an installer made of components has a folder for each
  if(IS_DIRECTORY "${{folder}}/${{component}}")
    string(APPEND folder "/${{component}}")
    break()
  endif()
endforeach()
if(CPACK_SET_DESTDIR)
  string(APPEND folder "/${{CPACK_INSTALL_PREFIX}}")
else()
  string(APPEND folder "/${{CPACK_PACKAGING_INSTALL_PREFIX}}")
endif()
file(COPY "{path}" DESTINATION "${{folder}}/{where}")  # not INSTALL: that puts DESTDIR in front
"""

DEFAULT_NOTES = """\
{assets}

Verify a download with `sha256sum -c SHA256SUMS --ignore-missing`.
"""

USAGE = """\
usage: {self} command [args...]

commands:
  plan [--tag=TAG] [--targets=LIST] [--ci=CI] [--pipeline=FILE]
                    check TAG against project(VERSION) and print the matrix (on
                    GitHub and Azure it's also an output of the step). On GitLab
                    FILE is a pipeline with a job for every target
  stage <target>
                    build, test and install <target> into
                    build/release/TARGET/stage, then run the hook and
                    portability checks
  pack <target> [--plain]
                    archive the staged <target> into build/release/dist/;
                    --plain keeps PK_RELEASE_ASSETS names as they are
  finalize [--tag=TAG]
                    add PK_RELEASE_EXTRA, write SHA256SUMS and
                    build/release/notes.md
  publish [--tag=TAG]
                    in a GitLab job: upload build/release/dist/ to the project's
                    package registry and make the release that links the files
  manifests [--tag=TAG] [--repository=OWNER/NAME]
                    a Homebrew formula and a winget manifest for the archives
                    in build/release/dist/, in build/release/manifests/
  list [--ci=CI]
                    every target, its CI runner and if it's capable of building
                    here
  help
                    show this message

TAG is the tag the CI runs for without it. CI is github, gitlab or azure, without
it the one this runs on, or the first one the project has.

settings: {conf} (see cmake/projectkit/docs/RELEASE.md)

examples:
  {self} list
  {self} stage linux-x86_64 && {self} pack linux-x86_64
  {self} plan --tag=v1.2.0
  {self} finalize --tag=v1.2.0"""

SELF = "./scripts/release.py"


def write_text(path: str, text: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", errors="surrogateescape", newline="\n") as file:
        file.write(text)


def formula_name(project: str) -> str:
    """Homebrew's file name for a project: lower case, '-' between words."""
    return re.sub(r"[^a-z0-9]+", "-", project.lower()).strip("-")


def formula_class(project: str) -> str:
    """Homebrew's class name for that file name: my-lib is MyLib."""
    return "".join(part.capitalize() for part in formula_name(project).split("-") if part) or "Project"


# The release targets Homebrew installs: (on_macos/on_linux, on_arm/on_intel)
BREW_TARGETS = {
    "macos-armv8": ("on_macos", "on_arm"), "macos-x86_64": ("on_macos", "on_intel"),
    "linux-armv8": ("on_linux", "on_arm"), "linux-x86_64": ("on_linux", "on_intel"),
}


def homebrew_formula(project: str, version: str, description: str, homepage: str, license_id: str,
                     archives: Dict[str, Tuple[str, str]]) -> str:
    """A formula for the release's macOS and Linux archives (url, sha256 by
    file name); '' when there is none of them."""
    blocks: Dict[str, List[str]] = {}
    for name, (url, digest) in sorted(archives.items()):
        target = next((t for t in BREW_TARGETS if name.endswith(f"-{t}.tar.gz")), "")
        if not target:
            continue
        system, cpu = BREW_TARGETS[target]
        blocks.setdefault(system, []).append(f'    {cpu} do\n      url "{url}"\n      sha256 "{digest}"\n    end')
    if not blocks:
        return ""
    lines = [f"class {formula_class(project)} < Formula",
             f'  desc "{(description or project).replace(chr(34), chr(39))}"',
             f'  homepage "{homepage}"',
             f'  version "{version}"']
    if license_id:
        lines.append(f'  license "{license_id}"')
    for system in ("on_macos", "on_linux"):
        if system in blocks:
            lines += ["", f"  {system} do", *blocks[system], "  end"]
    lines += ["", "  def install", '    prefix.install Dir["*"]', "  end",
              "", "  test do", '    assert_predicate prefix/"bin", :exist?', "  end", "end"]
    return "\n".join(lines) + "\n"


def zip_programs(path: str) -> List[str]:
    """The .exe files in a release zip's bin/ (backslashes, as winget wants)."""
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
    return sorted(name.replace("/", "\\") for name in names
                  if name.lower().endswith(".exe") and "/bin/" in "/" + name)


def winget_manifests(project: str, version: str, publisher: str, description: str, license_id: str,
                     homepage: str, archives: Dict[str, Tuple[str, str, List[str]]]) -> Dict[str, str]:
    """winget's three manifests (version, installer, defaultLocale) for the
    release's Windows zips, as portable programs; {} when there is no zip."""
    installers = []
    programs: List[str] = []
    for name, (url, digest, exes) in sorted(archives.items()):
        arch = "arm64" if "arm64" in name or "armv8" in name else "x64"
        if any(item.startswith(f"  - Architecture: {arch}") for item in installers):
            continue  # one zip per architecture
        installers.append(f"  - Architecture: {arch}\n    InstallerUrl: {url}\n    InstallerSha256: {digest.upper()}")
        programs = programs or exes
    if not installers or not programs:
        return {}
    clean = re.sub(r"[^A-Za-z0-9-]+", "", publisher) or "Publisher"
    identifier = f"{clean}.{re.sub(r'[^A-Za-z0-9-]+', '', project) or 'Project'}"
    head = f"# yaml-language-server: $schema=https://aka.ms/winget-manifest.{{kind}}.{WINGET_SCHEMA}.schema.json\n\n" \
           f"PackageIdentifier: {identifier}\nPackageVersion: {version}\n"
    tail = f"ManifestVersion: {WINGET_SCHEMA}\n"
    nested = "".join(f"  - RelativeFilePath: {exe}\n    PortableCommandAlias: "
                     f"{os.path.splitext(exe.split(chr(92))[-1])[0]}\n" for exe in programs)
    folder = f"{identifier[0].lower()}/{identifier.replace('.', '/')}/{version}"
    quoted = description.replace("'", "''")
    return {
        f"{folder}/{identifier}.yaml": head.format(kind="version")
        + "DefaultLocale: en-US\nManifestType: version\n" + tail,
        f"{folder}/{identifier}.installer.yaml": head.format(kind="installer")
        + "InstallerType: zip\nNestedInstallerType: portable\nNestedInstallerFiles:\n" + nested
        + "Installers:\n" + "\n".join(installers) + "\nManifestType: installer\n" + tail,
        f"{folder}/{identifier}.locale.en-US.yaml": head.format(kind="defaultLocale")
        + f"PackageLocale: en-US\nPublisher: {publisher}\nPackageName: {project}\nPackageUrl: {homepage}\n"
        + f"License: {license_id}\nShortDescription: '{quoted}'\nManifestType: defaultLocale\n" + tail,
    }


class Failure(Exception):
    pass


def fail(message: str) -> None:
    raise Failure(message)


def is_on(value: str) -> bool:
    return value.strip().upper() in ("ON", "1", "TRUE", "YES")


def commas_to_spaces(value: str) -> List[str]:
    return value.replace(",", " ").split()


def format_disk_size(size: int) -> str:
    value = float(size)
    for unit in ("B", "KiB", "MiB"):
        if value < 1024 or unit == "MiB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{size} B"


def sha256(path: str) -> str:
    hash_obj = hashlib.sha256()
    with open(path, "rb") as file:
        for block in iter(lambda: file.read(1 << 20), b""):
            hash_obj.update(block)
    return hash_obj.hexdigest()


class Release:
    def __init__(self, root: str) -> None:
        self.root = root
        self.conf_path = pktree.helper(root, "release/release.conf")
        self.conf = load_conf(root, self.conf_path)
        self.ci = cihost.host() or next(iter(cihost.present(root)), "github")
        self.project = detect_project(root)
        self.version = self.read_version()

    def get(self, name: str) -> str:
        """Get the release configuration setting `name`. One with a CI's name
        at its end (PK_RELEASE_TARGETS_GITLAB) is for that CI only."""
        if self.conf.is_set(f"{name}_{self.ci.upper()}"):
            return self.conf.get(f"{name}_{self.ci.upper()}")
        if name == "PK_RELEASE_TARGETS":
            return self.conf.get(name, CI_TARGETS.get(self.ci, DEFAULTS[name]))
        if name == "PK_RELEASE_NOTES":
            return self.conf.get(name, pktree.helper(self.root, "release/NOTES.md"))
        return self.conf.get(name, DEFAULTS[name])

    def read_version(self) -> str:
        with open(os.path.join(self.root, "CMakeLists.txt"), encoding="utf-8", errors="replace") as file:
            match = re.search(r"project\s*\([^)]*\bVERSION\s+([0-9]+(?:\.[0-9]+){0,3})", file.read(),
                              re.IGNORECASE)
        if not match:
            fail("no VERSION in the top-level project() call of CMakeLists.txt")
        return match.group(1) if match else ""

    def tag(self, args: List[str], command: str) -> Tuple[str, Dict[str, str]]:
        """--tag= (or the tag the CI runs for) and the command's other flags."""
        given: Dict[str, str] = {}
        known = {"plan": ("targets", "ci", "pipeline"), "manifests": ("repository",), "list": ("ci",)}.get(command, ())
        for arg in args:
            name, sep, value = arg[2:].partition("=")
            if not arg.startswith("--") or not sep or name not in ("tag", *known):
                fail(f"{command}: unknown argument '{arg}'")
            given[name] = value
        if given.get("ci"):
            if given["ci"] not in cihost.CIS:
                fail(f"--ci is one of {', '.join(cihost.CIS)}, not '{given['ci']}'")
            self.ci = given["ci"]
        return given.get("tag", cihost.tag()), given

    def runners(self) -> Dict[str, str]:
        table = dict(MACHINES[self.ci])
        for pair in commas_to_spaces(self.get("PK_RELEASE_RUNNERS")):
            name, sep, runner = pair.partition("=")
            if not sep or not runner:
                fail(f"PK_RELEASE_RUNNERS: expected TARGET=RUNNER, got '{pair}'")
            table[name] = runner
        return table

    # targets -----------------------------------------------------------------

    def target_os(self, name: str) -> str:
        known = targets.cross(name[len("cross-"):], self.root) if self.is_cross(name) else None
        if known:
            return {"Windows": "windows", "iOS": "macos", "Macos": "macos"}.get(known.system, "linux")
        entry_ = targets.record(name)
        return entry_[2] if entry_ else "linux"

    @staticmethod
    def is_cross(name: str) -> bool:
        return name.startswith("cross-")

    def stage_dir(self, target: str) -> str:
        return os.path.join(self.root, WORK, target, "stage")

    def pipeline(self, names: List[str], runners: Dict[str, str], tag: str, draft: bool) -> Dict[str, object]:
        """GitLab's: a job for every target, on the machines .gitlab-ci.yml
        describes, and with a tag the one that makes the release."""
        scripts = pktree.load_or_exit(self.root).rel("scripts")
        jobs: Dict[str, object] = {
            "include": [{"local": "/" + (os.environ.get("CI_CONFIG_PATH") or ".gitlab-ci.yml").lstrip("/")}],
            "workflow": {"rules": [{"when": "always"}]},
            "variables": {"PK_RELEASE": "true"},  # keeps that file's own jobs out of this one
            "stages": ["verify", "release", "build", "publish"],
        }
        for name in names:
            record = targets.record(name)
            system = record[2] if record and record[2] in ("macos", "windows") else "linux"
            python = "python" if system == "windows" else "python3"
            job: Dict[str, object] = {
                "extends": f".{system}", "stage": "build", "variables": {"TARGET": name},
                "script": [f"{python} {scripts}/pk.py ci release {name}{' --plain' if len(names) == 1 else ''}"],
                "artifacts": {"paths": [DIST.replace(os.sep, "/") + "/"], "expire_in": "1 week"},
            }
            runner, _, image = runners[name].partition("@")
            if runner:
                job["tags"] = [runner]
            if image:
                job["image"] = image
            jobs[name] = job
        if tag:
            jobs["publish"] = {
                "extends": ".linux", "stage": "publish", "cache": [],
                # GitLab has no draft of a release: nothing is public before somebody starts this job
                "rules": [{"when": "manual", "allow_failure": True} if draft else {"when": "on_success"}],
                "script": [f"python3 {scripts}/release.py {each} --tag={tag}" for each in ("finalize", "publish")],
            }
        return jobs

    def matrix_entry(self, target: str, runner: str, plain: bool) -> Dict[str, object]:
        entry_ = targets.record(target)
        msystem = entry_[4] if entry_ and entry_[4] != "-" else ""
        windows_runner = runner.startswith("windows")
        return {
            "target": target,
            "runner": runner,
            "shell": "msys2 {0}" if msystem else "bash",
            "msystem": msystem,
            "signable": self.target_os(target) == "windows" and windows_runner,
            "timeout": 90 if windows_runner else 60,
            "plain": plain,
        }

    # plan --------------------------------------------------------------------

    def cmd_plan(self, args: List[str]) -> int:
        tag, given = self.tag(args, "plan")
        names = commas_to_spaces(given.get("targets", "")) or commas_to_spaces(self.get("PK_RELEASE_TARGETS"))
        if not names:
            fail("no targets: set PK_RELEASE_TARGETS in " + self.conf_path)

        runners = self.runners()
        suffix = "" if self.ci == "github" else f"_{self.ci.upper()}"
        problems = []
        for name in names:
            if targets.record(name, self.root) is None:
                problems.append(f"unknown target '{name}' (known: {' '.join(r[0] for r in targets.RECORDS)})")
            elif name not in runners:
                problems.append(f"no CI runner for '{name}', add it to PK_RELEASE_RUNNERS{suffix} or leave it out of "
                                f"PK_RELEASE_TARGETS{suffix}")
            elif self.is_cross(name) and not os.path.isfile(pktree.profile(self.root, name[len("cross-"):])):
                problems.append(f"'{name}' needs "
                                f"{pktree.load_or_exit(self.root).rel('profiles', name[len('cross-'):])}")
        if len(set(names)) != len(names):
            problems.append("a target is listed twice")

        prerelease = False
        if tag:
            match = re.fullmatch(r"v([0-9]+(?:\.[0-9]+){0,3})(-[0-9A-Za-z.-]+)?", tag)
            if not match:
                problems.append(f"tag '{tag}' is not vMAJOR.MINOR.PATCH[-suffix]")
            elif match.group(1) != self.version:
                problems.append(f"tag '{tag}' but project(VERSION) is {self.version}: update VERSION in "
                                "CMakeLists.txt then move the tag and push it again")
            else:
                prerelease = bool(match.group(2))

        signing = is_on(os.environ.get("PK_SIGNING", ""))
        if signing:
            if not is_on(os.environ.get("PK_SIGNING_READY", "ON")):
                problems.append("SIGNING_ENABLED is true but a secret (AZURE_*) or a variable (SIGNING_*) is empty")

            for name in names:
                if self.target_os(name) == "windows" and not runners.get(name, "").startswith("windows"):
                    problems.append(f"'{name}' is built on {runners.get(name)}, Windows signing needs a "
                                    "Windows runner")

        repo = os.environ.get("PK_RELEASES_REPO", "")
        if tag and repo and repo != os.environ.get("GITHUB_REPOSITORY", repo):
            if not is_on(os.environ.get("PK_HAS_RELEASES_TOKEN", "ON")):
                problems.append(f"releases go to {repo} but it's RELEASES_TOKEN secret is not set")

        if problems:
            for problem in problems:
                annotate(problem)
            return 1

        plain = len(names) == 1
        if self.ci == "azure":  # a name for every job, of letters, digits and _
            matrix: Dict[str, object] = {name.replace("-", "_"): {
                "target": name, "image": runners[name], "flags": "--plain" if plain else ""} for name in names}
        else:
            matrix = {"include": [self.matrix_entry(n, runners[n], plain) for n in names]}
        draft = is_on(self.get("PK_RELEASE_DRAFT"))
        out(f"{C.bold}{self.project} {self.version}{C.reset}  tag {tag or '(none, build only)'}")
        out(f"{'TARGET':<30} RUNNER")
        for name in names:
            out(f"{name:<30} {runners[name] or 'any'}")
        if given.get("pipeline"):
            if self.ci != "gitlab":
                fail(f"--pipeline is for GitLab, and this is {self.ci} (--ci=gitlab)")
            # JSON is YAML too
            write_text(os.path.abspath(given["pipeline"]),
                       json.dumps(self.pipeline(names, runners, tag, draft), indent=2) + "\n")

        cihost.outputs(project=self.project, version=self.version, tag=tag,
                       prerelease=str(prerelease).lower(), draft=str(draft).lower(),
                       matrix=json.dumps(matrix, separators=(",", ":")))

        rows = "\n".join(f"| `{name}` | `{runners[name] or 'any'}` |" for name in names)
        self.summary(f"### {self.project} {self.version} {tag}\n\n| Target | Runner |\n| :-- | :-- |\n{rows}")
        return 0

    def summary(self, text: str) -> None:
        cihost.summary(text, os.path.join(self.root, WORK, "summary"))

    # stage -------------------------------------------------------------------

    # Wherever project's tree keeps scripts (.pk/scripts, etc.)
    def pk(self, *args: str, env: Optional[Dict[str, str]] = None) -> None:
        pk_py = pktree.load_or_exit(self.root).path(self.root, "scripts", "pk.py")
        if run([sys.executable, pk_py, *args], cwd=self.root, env=env) != 0:
            fail(f"pk {' '.join(args)} failed")

    def build_tree(self, target: str, build_type: str) -> str:
        from .pk import preset_query

        naming = presets.names(self.root, self.project, crosses.find)
        if self.is_cross(target):
            preset = naming.cross(target[len("cross-"):], build_type)
        else:
            preset = naming.native(build_type, targets.machine(target) if naming.machines else None)
        binary = next((line[len("binary|"):] for line in
                       preset_query("dirs", preset) if
                       line.startswith("binary|")), "")
        if not binary:
            fail(f"CMakePresets.json has no configure preset '{preset}'")
        return os.path.join(self.root, binary)

    def cmd_stage(self, args: List[str]) -> int:
        if len(args) != 1:
            fail("stage takes one TARGET")

        target = args[0]
        result = targets.availability(target, self.root, "strict")
        if result is None:
            fail(f"unknown target '{target}', view available targets via '{SELF} list'")
        if result and not result[0]:
            fail(f"{target} cannot build in this shell: {result[1]}")

        build_type = self.get("PK_RELEASE_TYPE")
        if build_type not in BUILD_TYPES:
            fail(f"PK_RELEASE_TYPE='{build_type}' is not one of {', '.join(BUILD_TYPES)}")
        cross = self.is_cross(target)
        target_os = self.target_os(target)

        env = dict(os.environ)
        macos_min = self.get("PK_RELEASE_MACOS_MIN")
        if target_os == "macos" and macos_min:
            env["MACOSX_DEPLOYMENT_TARGET"] = macos_min

        flags = [build_type, *self.get("PK_RELEASE_PK_FLAGS").split()]
        if cross:
            self.pk("build", *flags, "-x", target[len("cross-"):], "--no-tests", env=env)
        elif is_on(self.get("PK_RELEASE_TESTS")):
            self.pk("test", *flags, env=env)
        else:
            self.pk("build", *flags, "--no-tests", env=env)

        stage = self.stage_dir(target)
        if not remove(stage):
            fail(f"cannot empty {stage}")

        install = ["cmake", "--install", self.build_tree(target, build_type), "--config", build_type, "--prefix", stage]
        if is_on(self.get("PK_RELEASE_STRIP")):
            install.append("--strip")
        if run(install, cwd=self.root) != 0:
            fail("cmake --install failed")

        self.exclude(stage)
        self.hook(target, stage)
        if not any(True for _ in walk_files(stage)):
            fail(f"nothing was installed into {stage}: check install() rules and PK_RELEASE_EXCLUDE setting")

        notes = Portability(self, target, target_os, stage, cross).check()
        self.third_party(target, build_type, stage, env)
        report = self.report(target, stage, notes)
        with open(os.path.join(self.root, WORK, target, "report.md"), "w", encoding="utf-8", errors="surrogateescape",
                  newline="\n") as file:
            file.write(report)

        out("\n" + report)
        self.summary(report)
        cihost.outputs(stage=os.path.abspath(stage))
        return 0

    def wanted(self) -> List[str]:
        """What PK_RELEASE_THIRD_PARTY wants made about the libraries of others: licenses, sbom."""
        words = commas_to_spaces(self.get("PK_RELEASE_THIRD_PARTY").lower())
        if len(words) == 1 and words[0] in ("off", "none", "on"):
            return ["licenses", "sbom"] if words[0] == "on" else []
        wrong = [word for word in words if word not in ("licenses", "sbom")]
        if wrong:
            fail(f"PK_RELEASE_THIRD_PARTY: '{wrong[0]}' is not licenses, sbom or OFF")
        return words

    def sbom_file(self, target: str) -> str:
        return os.path.join(self.root, WORK, target, "sbom.cdx.json")

    def third_party(self, target: str, build_type: str, stage: str, env: Dict[str, str]) -> None:
        """The licenses of the libraries that are linked or shipped, in the installed tree, and the SBOM for beside the
        archive. A project that has a THIRD_PARTY_LICENSES.txt of its own keeps that."""
        wanted, licenses = self.wanted(), os.path.join(stage, sbom.LICENSES)
        remove(self.sbom_file(target))
        files = []
        if "sbom" in wanted:
            files.append(f"--output={self.sbom_file(target)}")
        if "licenses" in wanted and not os.path.exists(licenses) and sbom.LICENSES not in [
                os.path.basename(path) for path in commas_to_spaces(self.get("PK_RELEASE_FILES"))]:
            files.append(f"--licenses={licenses}")
        if files:
            out(f"\n{C.bold}third-party licenses{C.reset} {target}")
            cross = ["-x", target[len("cross-"):]] if self.is_cross(target) else []
            self.pk("sbom", build_type, *cross, f"--shipped={stage}", *files, env=env)

    def exclude(self, stage: str) -> None:
        patterns = commas_to_spaces(self.get("PK_RELEASE_EXCLUDE"))
        if not patterns:
            return

        for path in sorted(walk_files(stage)):
            relative = os.path.relpath(path, stage).replace(os.sep, "/")
            if any(fnmatch.fnmatchcase(relative, pattern) for pattern in patterns):
                os.remove(path)

        # Bottom-up
        for directory, _dirs, _files in os.walk(stage, topdown=False):
            if directory != stage and not os.listdir(directory):
                os.rmdir(directory)

    def hook(self, target: str, stage: str) -> None:
        script = self.get("PK_RELEASE_HOOK")
        if not script:
            return

        path = os.path.join(self.root, script)
        if not os.path.isfile(path):
            fail(f"PK_RELEASE_HOOK: no file {script}")

        out(f"\n{C.bold}hook{C.reset} {script}")

        env = dict(os.environ, PK_RELEASE_TARGET=target, PK_RELEASE_STAGE=stage,
                   PK_RELEASE_PROJECT=self.project, PK_RELEASE_VERSION=self.version, PK_REPO_ROOT=self.root)
        if run([sys.executable, path, target, stage], cwd=self.root, env=env) != 0:
            fail(f"PK_RELEASE_HOOK {script} failed")

    def report(self, target: str, stage: str, notes: List[str]) -> str:
        files = sorted(walk_files(stage))
        total = sum(os.path.getsize(path) for path in files)
        rows = "\n".join(f"| `{os.path.relpath(path, stage).replace(os.sep, '/')}` | "
                         f"{format_disk_size(os.path.getsize(path))} |" for path in files[:40])
        more = f"\n\n{len(files) - 40} more files not shown." if len(files) > 40 else ""
        lines = "".join(f"- {note}\n" for note in notes)
        return (f"#### {target}: {len(files)} files, {format_disk_size(total)}\n\n{lines}\n"
                f"| File | Size |\n| :-- | --: |\n{rows}{more}\n")

    # pack --------------------------------------------------------------------

    def name(self, target: str) -> str:
        """What a target's archive is called, without its extension."""
        name = self.get("PK_RELEASE_NAME")
        for key, value in (("project", self.project), ("version", self.version), ("target", target)):
            name = name.replace("{" + key + "}", value)
        return name

    def cmd_pack(self, args: List[str]) -> int:
        plain = "--plain" in args
        names = [a for a in args if a != "--plain"]
        if len(names) != 1 or names[0].startswith("-"):
            fail("pack takes one TARGET and optionally --plain")

        target = names[0]
        stage = self.stage_dir(target)
        if not os.path.isdir(stage):
            fail(f"{target} is not staged, run '{SELF} stage {target}' first")

        dist = os.path.join(self.root, DIST)
        os.makedirs(dist, exist_ok=True)
        windows = self.target_os(target) == "windows"
        made: List[str] = []

        if is_on(self.get("PK_RELEASE_ARCHIVE")):
            name = self.name(target)
            extras = []
            for relative in commas_to_spaces(self.get("PK_RELEASE_FILES")):
                path = os.path.join(self.root, relative)
                if not os.path.isfile(path):
                    fail(f"PK_RELEASE_FILES: no file {relative}")
                extras.append(path)

            archive = os.path.join(dist, name + (".zip" if windows else ".tar.gz"))
            remove(archive)
            if windows:
                write_zip(archive, name, stage, extras)
            else:
                write_tar(archive, name, stage, extras)
            made.append(archive)

        for relative in commas_to_spaces(self.get("PK_RELEASE_ASSETS")):
            source = os.path.join(stage, relative)
            if windows and not os.path.isfile(source) and os.path.isfile(source + ".exe"):
                source += ".exe"
            if not os.path.isfile(source):
                fail(f"PK_RELEASE_ASSETS: {relative} is not in the staged {target}")

            stem, ext = os.path.splitext(os.path.basename(source))
            asset = os.path.join(dist, f"{stem}{ext}" if plain else f"{stem}-{target}{ext}")
            shutil.copy2(source, asset)
            made.append(asset)

        made += self.installers(target, dist)

        if not made:
            fail("nothing to pack: PK_RELEASE_ARCHIVE is OFF and PK_RELEASE_ASSETS is empty")
        licenses = os.path.join(stage, sbom.LICENSES)
        if not is_on(self.get("PK_RELEASE_ARCHIVE")) and os.path.isfile(licenses):  # an asset has no room for them
            stem, ext = os.path.splitext(sbom.LICENSES)
            made.append(shutil.copy2(licenses, os.path.join(dist, sbom.LICENSES if plain else f"{stem}-{target}{ext}")))
        if os.path.isfile(self.sbom_file(target)) and "sbom" in self.wanted():
            made.append(shutil.copy2(self.sbom_file(target), os.path.join(dist, self.name(target) + ".cdx.json")))
        for path in made:
            out(f"{format_disk_size(os.path.getsize(path)):>10}  {os.path.relpath(path, self.root)}")
        return 0

    def installers(self, target: str, dist: str) -> List[str]:
        """PK_RELEASE_INSTALLERS' generators for this target's OS, made with
        CPack in the target's build tree, named like the archive."""
        wanted = commas_to_spaces(self.get("PK_RELEASE_INSTALLERS"))
        unknown = [name for name in wanted if not any(name in gens for gens in INSTALLERS.values())]
        if unknown:
            fail(f"PK_RELEASE_INSTALLERS: {', '.join(unknown)} is not one of "
                 f"{', '.join(g for gens in INSTALLERS.values() for g in gens)}")
        chosen = [name for name in wanted if name in INSTALLERS.get(self.target_os(target), ())]
        if not chosen:
            return []
        build_type = self.get("PK_RELEASE_TYPE")
        tree = self.build_tree(target, build_type)
        config = os.path.join(tree, "CPackConfig.cmake")
        if not os.path.isfile(config):
            fail(f"{os.path.relpath(tree, self.root)} has no CPackConfig.cmake: CMakeLists.txt needs pk_enable_cpack()")
        name = self.name(target)
        work = os.path.join(self.root, WORK, target, "installers")
        made: List[str] = []
        for generator in chosen:
            programs, hint = INSTALLER_TOOLS.get(generator, ((), ""))
            if programs and not any(have(program) for program in programs):
                fail(f"PK_RELEASE_INSTALLERS has {generator}, which needs {' or '.join(programs)}: {hint}")
            if generator == "WIX" and have("wix"):
                os.environ.setdefault("CPACK_WIX_VERSION", "4")
            folder = os.path.join(work, generator)
            remove(folder)
            os.makedirs(folder, exist_ok=True)
            tries = 3 if generator == "DragNDrop" else 1  # hdiutil: 'Resource busy' while macOS scans the files
            while run(["cpack", "-G", generator, "-C", build_type, "--config", config,
                       *self.with_licenses(target, generator, config), "-B", folder], cwd=tree) != 0:
                tries -= 1
                if not tries:
                    fail(f"cpack -G {generator} failed for {target}")
            outputs = [entry_ for entry_ in sorted(os.listdir(folder))
                       if entry_.lower().endswith(INSTALLER_EXTS) and os.path.isfile(os.path.join(folder, entry_))]
            if not outputs:
                fail(f"cpack -G {generator} made no installer in {os.path.relpath(folder, self.root)}")
            for output in outputs:
                asset = os.path.join(dist, name + os.path.splitext(output)[1].lower())
                shutil.copy2(os.path.join(folder, output), asset)
                made.append(asset)
        return made

    def with_licenses(self, target: str, generator: str, config: str) -> List[str]:
        """The flags that have CPack put THIRD_PARTY_LICENSES.txt in an installer: at its top, or in share/doc."""
        path = os.path.join(self.stage_dir(target), sbom.LICENSES)
        if not os.path.isfile(path):
            return []
        script = os.path.join(self.root, WORK, target, f"licenses-{generator}.cmake").replace(os.sep, "/")
        write_text(script, INSTALL_LICENSES.format(path=path.replace(os.sep, "/"), where=f"share/doc/{self.project}"
                                                   if generator in SHARED_PREFIX else "."))
        with open(config, encoding="utf-8", errors="surrogateescape") as file:
            own = re.search(r'^set\(CPACK_PRE_BUILD_SCRIPTS "([^"]*)"\)', file.read(), re.MULTILINE)
        return ["-D", f"CPACK_PRE_BUILD_SCRIPTS={own.group(1) + ';' if own and own.group(1) else ''}{script}"]

    # manifests ---------------------------------------------------------------

    def cmd_manifests(self, args: List[str]) -> int:
        tag, given = self.tag(args, "manifests")
        tag = tag or f"v{self.version}"
        repository = given.get("repository") or os.environ.get("PK_RELEASES_REPO") or \
            os.environ.get("GITHUB_REPOSITORY", "")
        page = os.environ.get("CI_PROJECT_URL", "") if cihost.host() == "gitlab" and not repository else ""
        if not page and not re.match(r"^[\w.-]+/[\w.-]+$", repository):
            fail("manifests: give --repository=OWNER/NAME (where the release's files are downloaded from)")
        base = f"{page}/-/releases/{tag}/downloads" if page else f"https://github.com/{repository}/releases/download/{tag}"
        page = page or f"https://github.com/{repository}"
        owner = repository.split("/")[0] or os.environ.get("CI_PROJECT_NAMESPACE", "").split("/")[0]
        dist = os.path.join(self.root, DIST)
        if not os.path.isdir(dist):
            fail(f"{DIST} is not there: pack (and finalize) first")
        archives = sorted(name for name in os.listdir(dist) if name.endswith((".tar.gz", ".zip")))
        out_dir = os.path.join(self.root, WORK, "manifests")
        remove(out_dir)
        written = []
        formula = homebrew_formula(self.project, self.version, self.get("PK_RELEASE_DESCRIPTION"),
                                   self.get("PK_RELEASE_HOMEPAGE") or page,
                                   self.get("PK_RELEASE_LICENSE"),
                                   {name: (f"{base}/{name}", sha256(os.path.join(dist, name)))
                                    for name in archives if name.endswith(".tar.gz")})
        if formula:
            path = os.path.join(out_dir, "homebrew", f"{formula_name(self.project)}.rb")
            write_text(path, formula)
            written.append(path)
        publisher = self.get("PK_RELEASE_PUBLISHER") or owner
        windows = {}
        for name in archives:
            if name.endswith(".zip"):
                path = os.path.join(dist, name)
                windows[name] = (f"{base}/{name}", sha256(path), zip_programs(path))
        for relative, text in winget_manifests(self.project, self.version, publisher,
                                               self.get("PK_RELEASE_DESCRIPTION") or self.project,
                                               self.get("PK_RELEASE_LICENSE") or "Proprietary",
                                               self.get("PK_RELEASE_HOMEPAGE") or page,
                                               windows).items():
            path = os.path.join(out_dir, "winget", relative)
            write_text(path, text)
            written.append(path)
        if not written:
            fail(f"no .tar.gz (Homebrew) or Windows .zip (winget) in {DIST}")
        for path in written:
            out(os.path.relpath(path, self.root).replace(os.sep, "/"))
        cihost.outputs(manifests=out_dir)
        return 0

    # finalize ----------------------------------------------------------------

    def cmd_finalize(self, args: List[str]) -> int:
        tag = self.tag(args, "finalize")[0] or f"v{self.version}"
        dist = os.path.join(self.root, DIST)
        os.makedirs(dist, exist_ok=True)

        for relative in commas_to_spaces(self.get("PK_RELEASE_EXTRA")):
            source = os.path.join(self.root, relative)
            if not os.path.isfile(source):
                fail(f"PK_RELEASE_EXTRA: no file {relative}")

            target = os.path.join(dist, os.path.basename(source))
            if os.path.exists(target):
                fail(f"PK_RELEASE_EXTRA: {os.path.basename(source)} clashes with a built asset")
            shutil.copy2(source, target)

        sums = os.path.join(dist, "SHA256SUMS")
        remove(sums)
        assets = sorted(name for name in os.listdir(dist) if os.path.isfile(os.path.join(dist, name)))
        if not assets:
            fail(f"{DIST} is empty, nothing to release")

        hashes = {name: sha256(os.path.join(dist, name)) for name in assets}
        with open(sums, "w", encoding="ascii", newline="\n") as file:
            file.writelines(f"{hashes[name]}  {name}\n" for name in assets)

        link = self.get("PK_RELEASE_HASH_LINK")
        rows = []
        for name in assets:
            digest = f"`{hashes[name]}`"
            if link:
                digest = f"[{digest}]({link.replace('{sha256}', hashes[name])})"
            rows.append(f"| `{name}` | {format_disk_size(os.path.getsize(os.path.join(dist, name)))} | {digest} |")
        table = "| File | Size | SHA-256 |\n| :-- | --: | :-- |\n" + "\n".join(rows)

        template_path = os.path.join(self.root, self.get("PK_RELEASE_NOTES"))
        template = DEFAULT_NOTES
        if os.path.isfile(template_path):
            with open(template_path, encoding="utf-8", errors="surrogateescape") as file:
                template = file.read()
        notes = template
        for key, value in (("project", self.project), ("version", self.version), ("tag", tag),
                           ("assets", table), ("repository", cihost.repository())):
            notes = notes.replace("{" + key + "}", value)

        notes_path = os.path.join(self.root, WORK, "notes.md")
        with open(notes_path, "w", encoding="utf-8", errors="surrogateescape", newline="\n") as file:
            file.write(notes)

        readme = self.get("PK_RELEASE_README")
        if readme and not os.path.isfile(os.path.join(self.root, readme)):
            fail(f"PK_RELEASE_README: no file {readme}")

        sync = [f"{readme}=README.md"] if readme else []
        for relative in commas_to_spaces(self.get("PK_RELEASE_SYNC")):
            if "=" in relative:
                fail(f"PK_RELEASE_SYNC: '{relative}' contains '='")
            if not os.path.isfile(os.path.join(self.root, relative)):
                fail(f"PK_RELEASE_SYNC: no file {relative}")
            name = os.path.basename(relative)
            if any(pair.endswith("=" + name) for pair in sync):
                fail(f"PK_RELEASE_SYNC: {name} is already synced to the releases repository")
            sync.append(f"{relative}={name}")

        out(notes)
        if cihost.host() == "azure":  # the run's page is where these are found
            self.summary(notes)
        cihost.outputs(notes=notes_path, sums=sums, dist=dist, readme=readme, sync=" ".join(sync),
                       title=self.title(tag))
        return 0

    def title(self, tag: str) -> str:
        return f"{self.project} {tag[1:] if tag.startswith('v') else tag}"

    # publish -----------------------------------------------------------------

    def cmd_publish(self, args: List[str]) -> int:
        tag = self.tag(args, "publish")[0] or f"v{self.version}"
        if cihost.host() != "gitlab":
            fail("publish makes the GitLab release, in a GitLab job: GitHub's workflow makes its own, and Azure keeps "
                 "the files as the run's 'release' artifact")
        dist, notes = os.path.join(self.root, DIST), os.path.join(self.root, WORK, "notes.md")
        if not os.path.isfile(os.path.join(dist, "SHA256SUMS")) or not os.path.isfile(notes):
            fail(f"no {DIST}/SHA256SUMS: '{SELF} finalize' comes first")
        with open(notes, encoding="utf-8", errors="replace") as file:
            description = file.read()
        api = f"{os.environ['CI_API_V4_URL']}/projects/{os.environ['CI_PROJECT_ID']}"
        if gitlab("GET", f"{api}/releases/{quote(tag, safe='')}", missing=True):
            fail(f"release {tag} is already published: delete it or push a new tag")
        # letters, digits and . _ - are all a package's name can have
        package = re.sub(r"[^A-Za-z0-9._-]+", "-", self.project.replace("++", "pp")).strip("-")
        links = []
        for name in sorted(os.listdir(dist)):
            path = os.path.join(dist, name)
            if not os.path.isfile(path):
                continue
            url = f"{api}/packages/generic/{package}/{quote(tag[1:] if tag.startswith('v') else tag)}/{quote(name)}"
            out(f"{format_disk_size(os.path.getsize(path)):>10}  {name}")
            gitlab("PUT", url, path=path)
            links.append({"name": name, "url": url, "direct_asset_path": f"/{name}",
                          "link_type": "other" if name.endswith(("SHA256SUMS", ".cdx.json")) else "package"})
        gitlab("POST", f"{api}/releases", {"tag_name": tag, "name": self.title(tag), "description": description,
                                           "assets": {"links": links}})
        out(f"{C.green}released{C.reset} {os.environ.get('CI_PROJECT_URL', '')}/-/releases/{tag}")
        return 0

    # list --------------------------------------------------------------------

    def cmd_list(self, args: List[str]) -> int:
        self.tag(args, "list")
        chosen = set(commas_to_spaces(self.get("PK_RELEASE_TARGETS")))
        runners = self.runners()
        where = {"github": "GitHub", "gitlab": "GitLab", "azure": "Azure"}[self.ci]
        out(f"{self.project} {self.version} on {where}, released targets marked *\n")
        wide = max(18, *(len(runner) for runner in runners.values()))
        out(f"  {'TARGET':<30} {'CI RUNNER':<{wide}} {'HERE':<5} NOTE")

        for name, *_rest in targets.here(self.root):
            ok, reason = targets.availability(name, self.root, "strict") or (False, "")
            mark = "*" if name in chosen else " "
            out(f"{mark} {name:<30} {(runners[name] or 'any') if name in runners else '-':<{wide}} "
                f"{'yes' if ok else 'no':<5} {reason}")
        return 0


# archives --------------------------------------------------------------------

def archive_members(stage: str, extras: List[str]) -> List[Tuple[str, str]]:
    members = [(path, os.path.relpath(path, stage).replace(os.sep, "/")) for path in sorted(walk_files(stage))]
    taken = {name for _path, name in members}

    for path in extras:
        name = os.path.basename(path)
        if name in taken:
            fail(f"PK_RELEASE_FILES: {name} is already in the install tree")

        members.append((path, name))
    return members


def write_zip(archive: str, top: str, stage: str, extras: List[str]) -> None:
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as handle:
        for path, name in archive_members(stage, extras):
            handle.write(path, f"{top}/{name}")


def write_tar(archive: str, top: str, stage: str, extras: List[str]) -> None:
    def clean(info: tarfile.TarInfo) -> tarfile.TarInfo:
        info.uid = info.gid = 0
        info.uname = info.gname = ""
        return info

    with tarfile.open(archive, "w:gz", compresslevel=9) as handle:
        for path, name in archive_members(stage, extras):
            handle.add(path, f"{top}/{name}", recursive=False, filter=clean)


# portability -----------------------------------------------------------------

WINDOWS_TRIPLES = ("x86_64-w64-mingw32", "aarch64-w64-mingw32", "i686-w64-mingw32")


def pe_imports(path: str) -> Optional[List[str]]:
    """*Portable Executable (Windows-like).*

    Retrieves DLLs implicitly linked by a PE.

    **Returns** a list of DLL names loaded automatically at startup, or None if
    the file is not a valid PE binary."""
    try:
        with open(path, "rb") as file:
            data = file.read()
    except OSError:
        return None
    if len(data) < 0x40 or data[:2] != b"MZ":
        return None

    pe = struct.unpack_from("<I", data, 0x3C)[0]
    if pe + 24 > len(data) or data[pe:pe + 4] != b"PE\0\0":
        return None

    sections, optional_size = struct.unpack_from("<H12xH", data, pe + 6)
    optional = pe + 24
    magic = struct.unpack_from("<H", data, optional)[0]
    directories = optional + (112 if magic == 0x20B else 96)
    if magic not in (0x10B, 0x20B) or directories + 16 > optional + optional_size:
        return []

    import_rva = struct.unpack_from("<I", data, directories + 8)[0]
    table = optional + optional_size
    spans = [struct.unpack_from("<8xII4xI", data, table + 40 * i) for i in range(sections)]

    def offset(rva: int) -> int:
        for virtual_size, address, raw in spans:
            if address <= rva < address + max(virtual_size, 1):
                return rva - address + raw
        return -1

    names: List[str] = []
    cursor = offset(import_rva) if import_rva else -1
    while 0 <= cursor and cursor + 20 <= len(data):
        name_rva = struct.unpack_from("<12xI", data, cursor)[0]
        if not name_rva:
            break

        start = offset(name_rva)
        if start < 0:
            break

        names.append(data[start:data.index(b"\0", start)].decode("ascii", "replace"))
        cursor += 20
    return names


def elf_like(path: str) -> bool:
    """*Executable and Linkable Format (Unix-like).*

    Checks if a file is an ELF binary by reading its *magic number*.

    **Returns** True if the file signature is of ELF format, or False if the
    file is not an ELF binary or cannot be read."""
    try:
        with open(path, "rb") as file:
            return file.read(4) == b"\x7fELF"
    except OSError:
        return False


def macho_like(path: str) -> bool:
    """*Mach Object (Apple-like).*

    Checks if a file is a Mach-O binary by matching 32-bit, 64-bit, or
    Universal Fat binary *magic numbers*.

    **Returns** True if the signature matches Mach-O format, or False if it
    doesn't match or cannot be read."""
    try:
        with open(path, "rb") as file:
            return file.read(4) in (b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe", b"\xca\xfe\xba\xbe")
    except OSError:
        return False


def version_key(text: str) -> Tuple[int, ...]:
    return tuple(int(part) for part in text.split("."))


class Portability:
    """Prove the staged tree runs on a machine without the dev toolchain, reporting what it needs."""

    def __init__(self, release: Release, target: str, target_os: str, stage: str, cross: bool) -> None:
        self.release = release
        self.target = target
        self.target_os = target_os
        self.stage = stage
        self.cross = cross
        self.notes: List[str] = []

    def check(self) -> List[str]:
        out(f"\n{C.bold}portability{C.reset} {self.target}")
        if self.target_os == "windows":
            self.windows()
        elif self.target_os == "linux":
            self.linux()
        elif self.target_os == "macos":
            self.macos()
        return self.notes

    def compilers(self) -> List[str]:
        """Paths to available profile cross-compilers, fallback to system
        compilers (CC, gcc, clang, cc)."""

        found: List[str] = []
        if self.cross:
            with open(pktree.profile(self.release.root, self.target[len("cross-"):]), encoding="utf-8",
                      errors="surrogateescape") as file:
                text = file.read()
            found += re.findall(r'"c":\s*"([^"]+)"', text)
            found += re.findall(r'detect_\w+_compiler\("([^"]+)"\)', text)
        else:
            found += [os.environ.get("CC", ""), "gcc", "clang", "cc"]
        return [path for path in (shutil.which(name) for name in found if name) if path]

    def runtime_finder(self):
        compilers = self.compilers()
        directories: List[str] = []
        for compiler in compilers:
            bin_dir = os.path.dirname(os.path.realpath(compiler))
            directories.append(bin_dir)
            for triple in WINDOWS_TRIPLES:
                directories.append(os.path.join(os.path.dirname(bin_dir), triple, "bin"))

        listing: Dict[str, str] = {}
        for directory in directories:
            if os.path.isdir(directory):
                for name in os.listdir(directory):
                    listing.setdefault(name.lower(), os.path.join(directory, name))

        def find(dll: str) -> str:
            if dll.lower() in listing:
                return listing[dll.lower()]

            for compiler in compilers:
                code, text = capture([compiler, f"-print-file-name={dll}"])
                text = text.strip()
                if code == 0 and os.path.isabs(text) and os.path.isfile(text):
                    return text
            return ""
        return find

    def windows(self) -> None:
        """Ensures PE binaries resolve dependencies and bundles toolchain DLLs
        according to the PK_RELEASE_RUNTIME setting."""

        mode = self.release.get("PK_RELEASE_RUNTIME").lower()
        if mode not in ("bundle", "forbid", "ignore"):
            fail(f"PK_RELEASE_RUNTIME='{mode}' is not bundle, forbid or ignore")

        find = self.runtime_finder()
        bundled: List[str] = []
        missing: Set[str] = set()
        queue = sorted(walk_files(self.stage))
        seen: Set[str] = set()
        while queue:
            binary = queue.pop(0)
            if binary in seen:
                continue

            seen.add(binary)
            imports = pe_imports(binary)
            if not imports:
                continue

            shipped = {name.lower() for name in os.listdir(os.path.dirname(binary))}
            for dll in imports:
                if dll.lower() in shipped:
                    continue

                source = find(dll)
                if not source:
                    continue

                if mode != "bundle":
                    missing.add(dll)
                else:
                    copy = os.path.join(os.path.dirname(binary), os.path.basename(source))
                    shutil.copy2(source, copy)
                    bundled.append(os.path.relpath(copy, self.stage).replace(os.sep, "/"))
                    queue.append(copy)

        if missing and mode == "forbid":
            fail(f"{self.target} needs toolchain DLLs not shipped: {', '.join(sorted(missing))}. "
                 "Link them statically (e.g. -static) or set the setting PK_RELEASE_RUNTIME=bundle")

        if missing:
            self.notes.append(f"NOT shipped (PK_RELEASE_RUNTIME=ignore): {', '.join(sorted(missing))}")
        elif bundled:
            self.notes.append(f"bundled toolchain runtime: {', '.join(f'`{name}`' for name in bundled)}")
        else:
            self.notes.append("no toolchain DLLs needed, only Windows system DLLs")

    def linux(self) -> None:
        """Ensure ELF binaries used libraries resolve **and nothing** points
        into the build machine and reports the newest glibc/libstdc++ symbol
        versions."""

        glibc, glibcxx = "", ""
        problems: List[str] = []
        system = ("/lib/", "/lib64/", "/usr/lib/", "/usr/lib64/", "/usr/lib32/")
        binaries = [path for path in sorted(walk_files(self.stage)) if elf_like(path)]
        for binary in binaries:
            with open(binary, "rb") as file:
                data = file.read()

            for match in re.findall(rb"GLIBC_([0-9]+\.[0-9]+(?:\.[0-9]+)?)", data):
                text = match.decode()
                if not glibc or version_key(text) > version_key(glibc):
                    glibc = text
            for match in re.findall(rb"GLIBCXX_(3\.4\.[0-9]+)", data):
                text = match.decode()
                if not glibcxx or version_key(text) > version_key(glibcxx):
                    glibcxx = text

            if self.cross or not have("ldd"):
                continue

            _code, text = capture(["ldd", binary], merge=True)
            shipped = {os.path.basename(p) for p in binaries}
            for line in text.splitlines():
                name, arrow, where = line.strip().partition(" => ")
                if not arrow:
                    continue

                where = where.split(" (", 1)[0].strip()
                relative = os.path.relpath(binary, self.stage)
                if where == "not found":
                    problems.append(f"{relative}: {name} not found")
                elif not where.startswith(system) and name not in shipped:
                    problems.append(f"{relative}: {name} resolves to {where}, which users will not have")

        if problems:
            fail(f"{self.target} is not self-contained:\n  " + "\n  ".join(problems))
        if glibc:
            self.notes.append(f"needs glibc {glibc} or newer")
        if glibcxx:
            self.notes.append(f"needs libstdc++ with GLIBCXX_{glibcxx} (link with -static-libstdc++ to drop this)")
        if not binaries:
            self.notes.append("no ELF binaries")

    def macos(self) -> None:
        """Ensures Mach-O binaries only use system libraries or
        shipped/packaged libraries and reports the minimum macOS version
        required."""

        if not have("otool"):
            self.notes.append("otool not found, dependency check skipped")
            return

        problems: List[str] = []
        minimum = ""
        binaries = [path for path in sorted(walk_files(self.stage)) if macho_like(path)]
        shipped = {os.path.basename(p) for p in binaries}
        for binary in binaries:
            relative = os.path.relpath(binary, self.stage)
            _code, text = capture(["otool", "-L", binary])
            for line in text.splitlines()[1:]:
                library = line.strip().split(" (", 1)[0]
                if not library or library.startswith(("/usr/lib/", "/System/Library/")):
                    continue

                if library.startswith(("@rpath/", "@loader_path/", "@executable_path/")):
                    if os.path.basename(library) not in shipped:
                        problems.append(f"{relative}: {library} is not shipped")
                    continue
                problems.append(f"{relative}: {library} is outside the system, users will not have it")

            _code, text = capture(["otool", "-l", binary])
            for match in re.findall(r"\bminos\s+([0-9.]+)", text):
                if not minimum or version_key(match) > version_key(minimum):
                    minimum = match

        if problems:
            fail(f"{self.target} is not self-contained:\n  " + "\n  ".join(problems))
        if minimum:
            self.notes.append(f"needs macOS {minimum} or newer (PK_RELEASE_MACOS_MIN lowers it)")


def gitlab(method: str, url: str, data: Optional[Dict[str, object]] = None, path: str = "",
           missing: bool = False) -> bool:
    """One call of GitLab's API with the job's own token. False when there is
    no such thing and `missing` allows that."""
    headers = {"JOB-TOKEN": os.environ.get("CI_JOB_TOKEN", "")}
    body = None
    if path:
        headers.update({"Content-Type": "application/octet-stream", "Content-Length": str(os.path.getsize(path))})
        body = open(path, "rb")
    elif data is not None:
        headers["Content-Type"] = "application/json"
        body = json.dumps(data).encode("utf-8")
    try:
        with urllib.request.urlopen(urllib.request.Request(url, body, headers, method=method), timeout=600) as answer:
            answer.read()
        return True
    except urllib.error.HTTPError as error:
        if missing and error.code in (403, 404):
            return False
        said = error.read().decode("utf-8", "replace").strip()
        fail(f"GitLab refused {method} {url}: {error.code} {error.reason}\n{said}")
    except OSError as error:
        fail(f"{method} {url} failed: {error}")
    finally:
        if path:
            body.close()
    return False


def annotate(message: str) -> None:
    if not cihost.error(message):
        first, _, rest = message.partition("\n")
        report_problem(Problem("PK902", first, details=[line for line in rest.splitlines() if line.strip()]))


def usage() -> None:
    root = pktree.find_root(os.getcwd())
    out(USAGE.format(self=SELF, conf=pktree.helper(root, "release/release.conf") if root else CONF))


def main(argv: List[str], root: Optional[str] = None) -> int:
    return entry(_main, argv, root)


def _main(argv: List[str], given_root: Optional[str]) -> int:
    root = repo_root(given_root, has_file("CMakeLists.txt", "CMakePresets.json"),
                     "no CMakeLists.txt + CMakePresets.json above {cwd}: set PK_REPO_ROOT")
    setup_output()
    mend_times(root)
    os.chdir(root)
    command, args = (argv[0], argv[1:]) if argv else ("help", [])

    try:
        release = Release(root)
        if command == "plan":
            return release.cmd_plan(args)
        if command == "stage":
            return release.cmd_stage(args)
        if command == "pack":
            return release.cmd_pack(args)
        if command == "finalize":
            return release.cmd_finalize(args)
        if command == "manifests":
            return release.cmd_manifests(args)
        if command == "publish":
            return release.cmd_publish(args)
        if command == "list":
            return release.cmd_list(args)
        if command in ("help", "-h", "--help"):
            usage()
            return 0
        err(f"unknown command: {command}\n")
        usage()
        return 2

    except Failure as failure:
        annotate(str(failure))
        return 1
    except subprocess.CalledProcessError as error:
        annotate(str(error))
        return 1
