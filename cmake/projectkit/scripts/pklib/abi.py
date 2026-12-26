"""pk abi: whether programs built against an older version run with this one's shared libraries.

Both versions are built the same way, as shared libraries in RelWithDebInfo
with one compiler, the older one in a git worktree by its own pk, and what
they install is compared. abidiff (libabigail) reads the types out of the
debug information; without it, and where it can't read the libraries, only
the names they export are left to compare.
"""

from __future__ import annotations

import contextlib
import os
import re
import signal
import sys
import threading
import zlib
from typing import Dict, Iterator, List, NamedTuple, Optional, Sequence, Tuple

from . import problems, systems, tools
from . import tree as pktree
from .common import C, capture, child_env, host_platform, lines, out, remove
from .problems import fix_hint, fix_run

FOLDER = os.path.join("build", "abi")
VERSION_TAG = re.compile(r"v?\d+\.\d+\.\d+")
PROJECT_VERSION = re.compile(r"\bproject\s*\([^)]*?\bVERSION\s+([0-9]+(?:\.[0-9]+){0,3})", re.IGNORECASE)
SHOWN = 24  # lines for one library; the report has all of them
# What the compiler made of the C++ library's templates in a library: it comes and goes with any change
STD = r"^_Z(T[VTISC]|GVZ?|Z)?N?[rVK]*(S[tabsiod]|9__gnu_cxx|10__cxxabiv1)"


class Difference(NamedTuple):
    kind: str           # SAME, MORE or BREAKS
    summary: List[str]  # what the terminal shows of it
    report: str


SAME, MORE, BREAKS = "nothing changed", "only additions", "incompatible"


# -- versions -------------------------------------------------------------------

def numbers(version: str) -> Tuple[int, ...]:
    """(1, 4, 0) for v1.4, () for no version."""
    found = [int(part) for part in re.findall(r"\d+", version)[:3]]
    return tuple(found + [0] * (3 - len(found))) if found else ()


def version_in(cmake: str) -> str:
    """The VERSION of project() in the text of a CMakeLists.txt."""
    match = PROJECT_VERSION.search(cmake)
    return match.group(1) if match else ""


def says_so(old: str, new: str) -> bool:
    """Whether the version tells that programs have to be built again: another major one, before 1.0 another minor."""
    a, b = numbers(old), numbers(new)
    return bool(a and b) and (a[0] != b[0] or a[0] == 0 and a[1] != b[1])


def following(version: str) -> Tuple[str, str]:
    """The part 'pk bump' raises for a break, and what comes of it: ('major', '2.0.0'), below 1.0 ('minor', '0.5.0')."""
    major, minor, _patch = numbers(version) or (0, 0, 0)
    return ("major", f"{major + 1}.0.0") if major else ("minor", f"0.{minor + 1}.0")


def default_ref(here: str) -> str:
    """The newest version's tag that isn't this version's, else the newest, of those this commit comes after."""
    tags = [tag for tag in lines(["git", "tag", "--list"]) if VERSION_TAG.fullmatch(tag)]
    before = set(lines(["git", "tag", "--merged", "HEAD"]))
    tags = [tag for tag in tags if tag in before] or tags
    return max([tag for tag in tags if numbers(tag) != numbers(here)] or tags, key=numbers, default="")


def commit_of(pk, given: str, here: str) -> Tuple[str, str]:
    """(the version to compare with, its commit)."""
    if not pk.in_git():
        refused = pk.git_refuses()
        pk.die("git refuses this folder: another user owns it" if refused else "this project isn't in git", "PK707",
               "" if refused else "the older version comes from git, by its tag",
               [fix_run(pk.trust_fix(), "trusts it") if refused else fix_hint("git init")])
    ref = given or default_ref(here)
    if not ref:
        pk.die("this project has no version to compare with: no tag vX.Y.Z", "PK707", fixes=[
            *([fix_run(["git", "fetch", "--tags"], "gets the tags of the remote")] if lines(["git", "remote"]) else []),
            fix_hint(f"{pk.self_name} abi COMMIT    (or a branch)")])
    # ^0 and not ^{commit}: MSYS2's git takes the braces of what a Windows Python gives it for a list of names
    commit = capture(["git", "rev-parse", "--verify", "--quiet", f"{ref}^0"])[1].strip()
    if not commit:
        right = problems.closest(ref, lines(["git", "for-each-ref", "--format=%(refname:short)", "refs/tags",
                                             "refs/heads"]))
        pk.die(f"git knows no '{ref}'", "PK707", fixes=[
            *([fix_run(pk.corrected(ref, right), f"{right}, not {ref}", rerun=False)] if right else []),
            fix_run(["git", "fetch", "--tags"], "gets the tags of the remote")])
    return ref, commit


# -- building the older one -----------------------------------------------------

@contextlib.contextmanager
def undisturbed() -> Iterator[None]:
    """A second Ctrl-C doesn't stop what cleans up after the first."""
    if threading.current_thread() is not threading.main_thread():
        yield
        return
    before = signal.signal(signal.SIGINT, signal.SIG_IGN)
    try:
        yield
    finally:
        signal.signal(signal.SIGINT, before)


def take_away(folder: str) -> None:
    """A worktree, and what git knows of it."""
    with undisturbed():
        if os.path.lexists(folder):
            capture(["git", "worktree", "remove", "--force", folder])
            remove(folder)
        capture(["git", "worktree", "prune"])


def its_pk(root: str) -> str:
    """The pk.py a version has, '' without one."""
    folders = ["scripts", ".pk/scripts"]
    with contextlib.suppress(pktree.TreeError):
        folders.insert(0, pktree.load(root).rel("scripts"))
    found = [os.path.join(root, *folder.split("/"), "pk.py") for folder in folders]
    return next((path for path in found if os.path.isfile(path)), "")


def flags_for_both(argv: Sequence[str], given: Sequence[str]) -> List[str]:
    """The flags of 'pk abi' that say how to build."""
    flags: List[str] = []
    words = iter(argv)
    for word in words:
        if word == "--report":
            next(words, None)
        elif word not in given and word not in ("-n", "--dry-run") and not word.startswith("--report="):
            flags.append(word)
    return flags


def build_old(pk, ref: str, commit: str, inside: str, target: str, flags: List[str]) -> str:
    """Builds that version, installs it into `target` and returns the compiler that did."""
    worktree = os.path.join(pk.root, FOLDER, re.sub(r"[^\w.+-]", "_", ref))
    root = os.path.join(worktree, *inside.split("/")) if inside else worktree
    git = ["git", "-c", f"core.hooksPath={os.path.join(pk.root, FOLDER, 'no-hooks')}"]
    env = dict(child_env(), PK_SELF_NAME="pk")
    env.pop("PK_REPO_ROOT", None)

    def run(argv: List[str], heading: str, cwd: str, tool: str = "pk") -> None:
        result = pk.runner.run(argv, heading, tool, f"abi.{os.path.basename(worktree)}", cwd=cwd, env=env)
        if result.status:
            pk.die(f"{ref} can't be built here", "PK707", "what stopped it is above",
                   [fix_hint(f"{pk.self_name} abi OTHER    (a version that builds here)")], log=result.log)

    if not pk.dry_run:
        take_away(worktree)  # of a run that was killed
    try:
        run([*git, "worktree", "add", "--quiet", "--force", "--detach", worktree, commit], f"get {ref} from git",
            pk.root)
        if os.path.isfile(os.path.join(worktree, ".gitmodules")):
            run([*git, "submodule", "--quiet", "update", "--init", "--recursive"], f"get the submodules of {ref}",
                worktree)
        script = os.path.join(root, *pk.layout.rel("scripts", "pk.py").split("/")) if pk.dry_run else its_pk(root)
        compilers = pk.compiler_values(pk.tree)
        if script:
            if not pk.compiler_asked:
                flags = [*flags, f"--toolchain={pk.compiler_name or 'auto'}"]
            run([sys.executable, script, "install", "relwithdebinfo", "--lib=shared", "--no-apps", "--no-tests",
                 "--variant=abi", f"--prefix={target}", *flags], f"build {ref} with its own pk", root)
        else:
            build = os.path.join(root, "build", "abi")
            run(["cmake", "-S", root, "-B", build, "-G", pk.generator, "-DCMAKE_BUILD_TYPE=RelWithDebInfo",
                 "-DBUILD_SHARED_LIBS=ON", *([f"-DCMAKE_CXX_COMPILER={compilers['COMPILER']}"] if compilers else [])],
                f"configure {ref}, which has no pk", root, "cmake")
            run(["cmake", "--build", build, "--config", "RelWithDebInfo"], f"build {ref}", root, pk.build_tool(pk.tree))
            run(["cmake", "--install", build, "--config", "RelWithDebInfo", "--prefix", target], f"install {ref}", root,
                "cmake-install")
        trees = os.path.join(root, "build")
        found = [pk.compiler_values(os.path.join(trees, name)) for name in
                 (sorted(os.listdir(trees)) if os.path.isdir(trees) else ()) if name.endswith("abi")]
        return next((compiler_name(values) for values in found if values), "")
    finally:
        if not pk.dry_run:
            take_away(worktree)


def compiler_name(values: Dict[str, str]) -> str:
    return " ".join(filter(None, [values.get("COMPILER_ID"), values.get("COMPILER_VERSION")]))


def libraries(prefix: str) -> Dict[str, str]:
    """{its name without the version: the file} of every shared library below a folder."""
    found = {}
    for folder, _dirs, names in os.walk(prefix):
        for name in sorted(names):
            path = os.path.join(folder, name)
            match = re.fullmatch(r"(.+?\.so)(?:\.[\d.]+)?|(.+?)(?:\.\d+)*(\.dylib)|(.+?)(?:-\d+)?(\.dll)", name)
            if match and not os.path.islink(path):
                found["".join(part for part in match.groups() if part)] = path
    return found


# -- comparing them -------------------------------------------------------------

def no_abidiff() -> str:
    """Why abidiff doesn't compare them here, '' when it does."""
    if host_platform() in ("windows", "macos"):
        return "abidiff, which sees them, only reads the libraries of Linux and the BSDs"
    return "" if tools.find("abidiff") else f"abidiff sees them, {systems.hint('abidiff')}"


def with_abidiff(old: str, new: str, headers: Tuple[str, str], rules: str) -> Optional[Difference]:
    """None when abidiff can't read them. What isn't in the public headers is nobody's business."""
    argv = ["abidiff", "--leaf-changes-only", "--impacted-interfaces", "--suppressions", rules]
    for number, folder in enumerate(headers, 1):
        argv += [f"--headers-dir{number}", folder] if os.path.isdir(folder) else []
    code, report = capture([*argv, old, new], merge=True)
    if code & 3 or not 0 <= code < 16:  # an error, or one in how it is called
        return None
    if not code:
        return Difference(SAME, [], report or "nothing changed\n")
    code, breaks = capture([*argv, "--no-added-syms", old, new], merge=True)
    return Difference(BREAKS if code else MORE, short(breaks if code else report), report)


def short(report: str) -> List[str]:
    """abidiff's report without its counts: a line for each function that is gone or new, and what it says of types."""
    said: List[str] = []
    for line in report.splitlines():
        mark = re.match(r"\s*\[([DA])\] (.+?)(?:\s+\{\S+\})?$", line)
        if mark:
            what = re.sub(r"^'(?:function |method )?(.*)'$", r"\1", mark.group(2))
            said.append(f"{'-' if mark.group(1) == 'D' else '+'} {demangled([what])[0]}")
        elif (line.strip() or said and said[-1]) and not re.match(
                r"\d+ (?:Added|Removed) |ELF SONAME changed$|\s+note that this adds|.* summary: \d", line):
            said.append(line.rstrip())
    while said and not said[-1]:
        said.pop()
    return said


def exports(path: str) -> Optional[List[str]]:
    """The names a shared library exports, None when nothing here can read it."""
    windows = path.lower().endswith(".dll")
    apple = path.endswith(".dylib")
    ways = (("llvm-readobj", ["--coff-exports"], r"^\s+Name: (\S+)"),
            ("dumpbin", ["/nologo", "/exports"], r"^\s+\d+\s+[0-9A-F]+\s+[0-9A-F]{8}\s+(\S+)"),
            ("objdump", ["-p"], r"^\s+\[ *\d+\](?: \+base\[ *\d+\])?(?:\s+[0-9a-f]+)?\s+([^\s\[]\S*)$")) if windows \
        else tuple((nm, ["-gU"] if apple else ["-D", "--defined-only"], r"^[0-9a-f]*\s+\S\s+(\S+)$")
                   for nm in ("nm", "llvm-nm"))
    for tool, flags, pattern in ways:
        code, text = capture([tool, *flags, path]) if tools.find(tool) else (1, "")
        if code == 0:
            if tool == "objdump":
                text = text.partition("[Ordinal/Name Pointer]")[2]
            names = {name.split("@@")[0] if not windows else name for name in re.findall(pattern, text, re.MULTILINE)}
            names = {name[1:] if apple and name.startswith("_") else name for name in names}
            return sorted(name for name in names if not re.match(STD, name) and "@std@@" not in name)
    return None


def demangled(names: Sequence[str]) -> List[str]:
    """C++'s names as they are in the code, the others as they are."""
    if any(name.startswith("?") for name in names) and tools.find("undname"):
        found: List[str] = []
        for start in range(0, len(names), 50):  # Windows' command lines end somewhere
            found += re.findall(r'^is :- "(.*)"$', capture(["undname", "0x1000", *names[start:start + 50]])[1],
                                re.MULTILINE)
    else:
        tool = next((name for name in ("c++filt", "llvm-cxxfilt") if tools.find(name)), "")
        wanted = tool and any(name.startswith("_Z") for name in names)
        found = capture([tool], given="\n".join(names) + "\n")[1].splitlines() if wanted else []
    return found if len(found) == len(names) else list(names)


def by_names(old: str, new: str) -> Optional[Difference]:
    before, after = exports(old), exports(new)
    if before is None or after is None:
        return None
    gone = [f"- {name}" for name in demangled([name for name in before if name not in after])]
    added = [f"+ {name}" for name in demangled([name for name in after if name not in before])]
    return Difference(BREAKS if gone else MORE if added else SAME, gone or added,
                      "\n".join([f"{len(before)} names exported, {len(after)} now", *gone, *added]) + "\n")


# -- the command ----------------------------------------------------------------

def main(pk, given: List[str]) -> int:
    if len(given) > 1:
        pk.usage_die(f"abi compares with one version, got: {' '.join(given)}", "PK106")
    with open("CMakeLists.txt", encoding="utf-8", errors="replace") as file:
        now = version_in(file.read())
    ref, commit = commit_of(pk, given[0] if given else "", now)
    inside = capture(["git", "rev-parse", "--show-prefix"])[1].strip().rstrip("/")  # a project that isn't at the top
    then = ref.lstrip("v") if VERSION_TAG.fullmatch(ref) else version_in(
        capture(["git", "show", f"{commit}:{f'{inside}/' if inside else ''}CMakeLists.txt"])[1])
    changed = lines(["git", "status", "--porcelain", "--", "."])
    if not changed and commit == capture(["git", "rev-parse", "HEAD"])[1].strip():
        out(f"this is {ref} itself: there is nothing to compare")
        return 0
    if changed:
        pk.info("what isn't committed is compared too")

    fresh = os.path.join(pk.root, FOLDER, "new")
    pk.type, pk.variant, pk.tests, pk.prefix_dir = "RelWithDebInfo", "abi", "OFF", "build/abi/new"
    flags = flags_for_both(pk.argv[1:], given)
    pk.add_option("LIBRARY_TYPE", "SHARED")
    pk.add_option("BUILD_APPS", "OFF")
    pk.config_defs.append("CMAKE_EXPORT_COMPILE_COMMANDS=OFF")  # your editor stays with the tree it has
    if not pk.dry_run:
        remove(fresh)
    pk.cmd_install()

    # The same commit with the same compiler and flags gives the same library again: built once
    compiler = pk.compiler_values(pk.tree)
    key = zlib.crc32(repr([sorted(compiler.items()), flags, pk.generator]).encode("utf-8", "surrogateescape"))
    kept = os.path.join(pk.root, FOLDER, f"{commit[:12]}-{key:08x}")
    note = os.path.join(kept, ".compiler")
    if os.path.isfile(note) and not pk.update:
        pk.info(f"{ref}: built before, in {pk.relative(kept)}")
    else:
        if not pk.dry_run:
            for name in os.listdir(os.path.dirname(kept)):
                if re.fullmatch(r"[0-9a-f]{12}-[0-9a-f]{8}", name):
                    remove(os.path.join(os.path.dirname(kept), name))
        other = build_old(pk, ref, commit, inside, kept, flags)
        if pk.dry_run:
            return 0
        os.makedirs(kept, exist_ok=True)
        with open(note, "w", encoding="utf-8", newline="\n") as file:
            file.write(other)
    with open(note, encoding="utf-8") as file:
        other = file.read()
    if other and other != compiler_name(compiler):
        pk.warn(f"{ref} was built with {other}, this version with {compiler_name(compiler)}; --toolchain=NAME builds "
                "both with one")
    return compare(pk, (ref, then), now, (kept, fresh))


def compare(pk, older: Tuple[str, str], now: str, prefixes: Tuple[str, str]) -> int:
    """Prints what changed in each library, and whether the version says so."""
    (ref, then), (old, new) = older, (libraries(prefix) for prefix in prefixes)
    if not old and not new:
        out(f"\n{pk.project} installs no shared library, and neither did {ref}: there is nothing a program loads, and "
            "nothing to compare. What headers and static libraries have is in the program itself.")
        return 0
    out(f"\n{C.bold}{pk.project} {now} compared with {ref}{C.reset}")
    rules = os.path.join(pk.root, FOLDER, "suppressions.ini")
    with open(rules, "w", encoding="utf-8", newline="\n") as file:
        file.write("".join(f"[suppress_{what}]\n  symbol_name_regexp = {STD}\n" for what in ("function", "variable")))
    headers = (os.path.join(prefixes[0], "include"), os.path.join(prefixes[1], "include"))
    report = [f"{pk.project} {now} compared with {ref}"]
    names_only = no_abidiff()
    broken = []
    for name in sorted({*old, *new}):
        found: Optional[Difference] = None
        if name not in old or name not in new:
            found = Difference(BREAKS if name in old else MORE, ["it is gone" if name in old else "it is new"], "")
        elif not names_only:
            found = with_abidiff(old[name], new[name], headers, rules)
            names_only = "" if found else f"abidiff can't read {name}"
        found = found or by_names(old[name], new[name])
        if not found:
            pk.die(f"nothing here reads what {name} exports", "PK300", fixes=[
                fix_hint(f"{systems.hint('binutils')}    (nm, objdump)")])
            return 1
        out(f"{name}  {C.red if found.kind == BREAKS else C.green}{found.kind}{C.reset}")
        for line in found.summary[:SHOWN]:
            out(f"  {line}" if line else "")
        if len(found.summary) > SHOWN:
            out(f"  ... ({len(found.summary) - SHOWN} more lines in the report)")
        report += ["", f"== {name}: {found.kind}", *(found.report.rstrip() or found.summary[0]).split("\n")]
        broken += [name] if found.kind == BREAKS else []
    if names_only:
        less = f"only the names a library exports were compared, not its types ({names_only})"
        pk.warn(less)
        report += ["", less]
    path = os.path.abspath(pk.report_to or os.path.join(FOLDER, "report.txt"))
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as file:
            file.write("\n".join(report) + "\n")
    except OSError as error:
        pk.die_refused(error, f"could not write {pk.relative(path)}")
    shown = pk.as_typed.get("report") or pk.relative(path)
    if broken and not says_so(then, now):
        part, wanted = following(then or now)
        pk.die(f"programs built against {ref} can't use this version: {', '.join(broken)}", "PK706",
               "" if not (then and now) else f"the version is still {now}" if numbers(then) == numbers(now) else
               f"{then} -> {now} says that they can", [
                   fix_hint(f"{pk.self_name} bump {part}    ({wanted} says that they have to be built again)"),
                   fix_hint("or keep what they use: the function that is gone, the type's size and members")],
               log=shown)
    if broken:
        out(f"{then} -> {now} says so: programs built against {ref} have to be built again")
    out(f"{C.dim}the whole report: {shown}{C.reset}")
    return 0
