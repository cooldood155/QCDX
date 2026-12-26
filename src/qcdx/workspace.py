"""pk workspace: projects side by side, worked on as one.

The folder above them has a .pk/workspace.conf that lists them. It is no
project itself, which is why the installed pk has the commands: it runs each
member's own pk, whatever kit version that is, in the order they need each
other. How a member takes the package of another one from its folder is in the
kit (pklib/workspace.py), for a 'pk build' in one of them does it too.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import List, Optional, Sequence, Tuple

from . import errors, kit, resources, system
from .kit import Fail

USAGE = """\
usage: pk workspace [COMMAND] [ARG...]

Projects side by side, worked on as one. A workspace is the folder above them, with a
.pk/workspace.conf that lists them. A project in it that needs a package another one of
them makes takes it from that one's folder, not a released one: 'pk build' there does too.

  pk workspace init [NAME]        make this folder one, with the projects in it
  pk workspace add PATH...        one more project; 'libs/*' is every one in libs, new ones too
  pk workspace remove PATH        one less (its folder stays)
  pk workspace list               the projects in the order they need each other, and what each
                                  one takes from the others
  pk workspace sync [-n] [--no-commit]
                                  every project's kit to this pk's version
  pk workspace COMMAND [flag...]  a project's command (build, test, clean, format, status, ...)
                                  in each of them, in that order, up to the first that fails

  --only=NAME[,NAME]              only these projects
  --keep-going                    the others too when one fails, but for those that need it

'pk new' in a workspace adds the new project to it."""

HEADER = """\
# The projects of this workspace ('pk workspace --help'). A member is a folder
# below this one, libs/* every project in libs; exclude leaves one of them out.
name = {name}

"""

OWN = ("init", "add", "remove", "list", "sync")
# What is no command for one project after the other
ALONE = {"watch": "it never ends", "shell-init": "it is for your shell", "help": "it is the same for all of them",
         "explain": "it is the same for all of them", "rename": "each one has a name of its own"}
# These need what the projects before them made
BUILDS = ("configure", "build", "rebuild", "run", "test", "debug", "install", "stage", "verify", "package", "release",
          "analyze", "sanitize", "memcheck", "coverage", "fuzz", "deps")


def kit_side():  # -> pklib.workspace of this QCDX
    module = errors.kit_module("workspace")
    if module is None:
        raise Fail("PK912", "the kit of this QCDX can't be loaded", fixes=["pipx reinstall qcdx"])
    return module


def write(root: Path, text: str) -> None:
    system.write_atomic(root / ".pk" / "workspace.conf", text)


def conf_text(root: Path) -> str:
    text = system.read_text(root / ".pk" / "workspace.conf")
    return text if text.endswith("\n") else f"{text}\n"


def need() -> Path:
    here = system.cwd()
    found = kit_side().above(str(here)) if here else ""
    if not found:
        raise Fail("PK217", f"no workspace in {here} or above", fixes=[
            "pk workspace init    (in the folder above your projects: makes it one)"])
    return Path(found)


def load(root: Path, check: bool = True):  # -> pklib.workspace.Workspace
    found = kit_side().Workspace(str(root))
    return found.check() if check else found


def place_of(root: Path, given: str) -> str:
    """A path as it was typed, from the workspace's folder down."""
    path = os.path.abspath(os.path.expanduser(given))
    if os.path.isdir(path):
        path, root = str(system.full_path(Path(path))), system.full_path(root)
    try:
        place = os.path.relpath(path, str(root))
    except ValueError:  # another drive
        place = path
    return kit_side().clean(place)


def table(rows: Sequence[Sequence[str]], right: Sequence[int] = ()) -> None:
    widths = [max(len(row[column]) for row in rows) for column in range(len(rows[0]))]
    for row in rows:
        print("  ".join(cell.rjust(width) if column in right else cell.ljust(width)
                        for column, (cell, width) in enumerate(zip(row, widths))).rstrip())


# -- the list --------------------------------------------------------------------

def cmd_init(args: List[str]) -> int:
    if len(args) > 1 or any(arg.startswith("-") for arg in args):
        raise Fail("PK106", "pk workspace init takes one name", fixes=["pk workspace init [NAME]"])
    here = system.cwd()
    assert here is not None
    if kit_side().is_project(str(here)):
        raise Fail("PK912", f"{here} is a project itself", "a workspace is the folder above its projects",
                   ["cd .. && pk workspace init"])
    if (here / ".pk" / "workspace.conf").is_file():
        raise Fail("PK912", f"{here} is a workspace already", fixes=["pk workspace list", "pk workspace add PATH"])
    name = args[0] if args else here.name or "workspace"
    if re.search(r"[\n#\"']", name):
        raise Fail("PK105", f"'{name}' has a sign in it that .pk/workspace.conf reads as something else")
    write(here, HEADER.format(name=name))
    try:
        workspace = kit_side().Workspace(str(here))
        found = [each for pattern in ("*", "*/*") for each in workspace.matching(pattern)]
        if found:
            write(here, HEADER.format(name=name) + "".join(f"member = {each}\n" for each in found))
            load(here, check=False)
    except kit_side().WorkspaceError:
        (here / ".pk" / "workspace.conf").unlink()
        raise
    print(f"workspace {name}: {system.shown(here / '.pk' / 'workspace.conf')}")
    if found:
        print(f"  {kit.plural(len(found), 'project')} in it: {', '.join(found)}")
    print("next:\n  " + ("pk workspace build    builds them, in the order they need each other" if found else
                         "pk workspace add PATH    (or 'pk new NAME' here)"))
    return 0


def cmd_add(args: List[str]) -> int:
    given = [arg for arg in args if not arg.startswith("-")]
    if not given or len(given) != len(args):
        raise Fail("PK106", "pk workspace add: which folders?", fixes=["pk workspace add PATH...    (libs/* too)"])
    root = need()
    before = conf_text(root)
    side = kit_side()
    for each in given:
        text = conf_text(root)
        workspace = load(root, check=False)
        place = place_of(root, each)
        folder = root.joinpath(*place.split("/"))
        pattern = not folder.is_dir() and re.search(r"[*?[]", place) is not None
        if not pattern and not side.is_project(str(folder)):
            if len(given) > 1 and folder.exists():  # 'add *', which the shell made a list of
                print(f"  {place}: no project")
                continue
            write(root, before)
            raise Fail("PK912", f"{place} is no project made with pk" if folder.exists() else f"no folder {folder}",
                       fixes=[f"pk new NAME \"{each}\"", f"pk adopt \"{each}\"    (a CMake project)"]
                       if folder.exists() else [f"pk new NAME \"{each}\""])
        text = re.sub(rf"^[ \t]*exclude[ \t]*=[ \t]*[\"']?{re.escape(place)}[\"']?[ \t]*\n", "", text,
                      flags=re.MULTILINE)
        if place in workspace.listed or not pattern and text == conf_text(root) and workspace.at(str(folder)):
            print(f"  {place} is in it already")
            continue
        write(root, text)
        if pattern or load(root, check=False).at(str(folder)) is None:
            write(root, f"{text}member = {place}\n")
        try:
            now = load(root, check=False)
        except side.WorkspaceError:
            write(root, before)
            raise
        if pattern:
            print(f"  {place}: {', '.join(now.matching(place)) or 'no project there yet'}")
        else:
            member = now.at(str(folder))
            print(f"  {member.said if member else place} ({place})")
    return 0


def cmd_remove(args: List[str]) -> int:
    if not args or any(arg.startswith("-") for arg in args):
        raise Fail("PK106", "pk workspace remove: which project?", fixes=["pk workspace remove PATH    (or its name)"])
    root = need()
    side = kit_side()
    for each in args:
        workspace = side.Workspace(str(root), twins=True)
        member = workspace.member(each)
        try:
            place = member.place if member else place_of(root, each)
        except side.WorkspaceError:
            place = each
        text = re.sub(rf"^[ \t]*member[ \t]*=[ \t]*[\"']?{re.escape(place)}[\"']?[ \t]*(?:#.*)?\n?", "",
                      conf_text(root), flags=re.MULTILINE)
        if member is None and text == conf_text(root):
            right = errors.closest(each, [known for one in workspace.members for known in (one.name, one.place)])
            raise Fail("PK912", f"{each} is no member of {workspace.name}",
                       fixes=[*([f"pk workspace remove {right}"] if right else []), "pk workspace list"])
        write(root, text)
        still = side.Workspace(str(root), twins=True).at(str(root.joinpath(*place.split("/"))))
        if still:  # libs/* has it
            write(root, f"{text}exclude = {place}\n")
        print(f"  {place} is not in {workspace.name} any more; the folder stays")
    return 0


def cmd_list(args: List[str]) -> int:
    if args:
        raise Fail("PK106", f"pk workspace list: unexpected argument {args[0]}")
    side = kit_side()
    root = need()
    workspace = load(root, check=False)
    print(f"{workspace.name}  ({kit.short(root)})")
    rows, notes = [], []
    for member in workspace.order():
        local = side.Local(workspace, member)
        taken = ", ".join(each.member.name for each in local.taken.values())
        if taken and not member.joins:
            notes.append(f"{member.name} has kit {member.kit_version}, which only takes released packages: "
                         "'pk workspace sync' brings it to this pk's")
            taken = f"({taken})"
        notes += [f"{member.name}: {note}" for note in local.notes]
        rows.append((member.name, member.version or "-", member.kit_version, taken or "-", member.place))
    rows += [("?", "", "", "", f"{place}    (missing)") for place in workspace.missing]
    if rows:
        print()
        table([("PROJECT", "VERSION", "KIT", "USES", "FOLDER"), *rows])
    else:
        print("no projects yet: 'pk workspace add PATH', or 'pk new NAME' in here")
    if notes:
        print("\n" + "\n".join(notes))
    workspace.check()
    return 0


def join(target: Path) -> None:
    """A project that was just made or adopted belongs to the workspace it is in."""
    side = kit_side()
    root = side.above(str(target.parent))
    if not root:
        return
    try:
        workspace = load(Path(root), check=False)
        if workspace.at(str(target)):
            print(f"\nworkspace {workspace.name} has it, by its .pk/workspace.conf")
            return
        before = conf_text(Path(root))
        place = place_of(Path(root), str(target))
        write(Path(root), f"{before}member = {place}\n")
        try:
            load(Path(root), check=False)
        except side.WorkspaceError:
            write(Path(root), before)
            raise
        print(f"\nadded to the workspace {workspace.name} ({kit.short(Path(root) / '.pk' / 'workspace.conf')})")
    except (side.WorkspaceError, OSError) as error:
        sys.stderr.write(f"warning: not added to the workspace in {root}: {error}\n")


def taken_name(name: str, target: Path) -> str:
    """The folder of the project in target's workspace that has this name already, or ''."""
    side = kit_side()
    root = side.above(str(target.parent))
    try:
        found = load(Path(root), check=False).named.get(name.lower()) if root else None
    except side.WorkspaceError:
        return ""
    return found.place if found else ""


# -- a command in every project -----------------------------------------------------

def chosen(workspace, only: Sequence[str]) -> List[object]:
    members = workspace.order()
    if not only:
        return members
    wanted = []
    for word in only:
        member = workspace.member(word)
        if member is None:
            right = errors.closest(word, [each.name for each in members])
            raise Fail("PK912", f"--only: {workspace.name} has no project {word}", fixes=[
                *([f"--only={right}"] if right else []), "pk workspace list"])
        wanted.append(member)
    return [member for member in members if member in wanted]


def run_in(member, argv: Sequence[str]) -> int:
    """A command of the project's own pk; 'kit' is this one's."""
    from . import cli

    project = Path(member.path)
    if argv[0] == "kit":
        return kit.main(list(argv[1:]), project)
    if not member.joins:
        argv = [arg for arg in argv if arg != "--no-workspace"]
    env = cli.project_env(project)
    env.pop("PK_REPO_ROOT", None)
    sys.stdout.flush()
    return cli.exit_code(subprocess.call([sys.executable, kit_side().script(member.path), *argv], env=env,
                                         cwd=member.path))


def results(rows: Sequence[Tuple[str, str, Optional[float]]]) -> None:
    print()
    table([("PROJECT", "RESULT", "SECONDS"),
           *[(name, result, "-" if seconds is None else f"{seconds:.1f}") for name, result, seconds in rows]],
          right=(2,))


def every(argv: List[str], only: Sequence[str], keep: bool, run=run_in) -> int:
    """`argv` in each project, and a table of how it went."""
    side = kit_side()
    workspace = load(need())
    members = chosen(workspace, only)
    if not members:
        raise Fail("PK912", f"{workspace.name} has no projects yet", fixes=["pk workspace add PATH"])
    side.done()  # what one of them installs for the others is done once in this run
    bold, reset = side_colors()
    rows: List[Tuple[str, str, Optional[float]]] = []
    failed: List[object] = []
    for index, member in enumerate(members, 1):
        needed = [other.name for other in failed if argv[0] in BUILDS and reaches(workspace, member, other)]
        if failed and not keep:
            rows.append((member.name, "not run", None))
            continue
        if needed:
            rows.append((member.name, f"not run: {needed[0]} failed", None))
            continue
        print(f"\n{bold}-- {member.name}{reset}  ({index} of {len(members)}, {member.place})")
        started = time.monotonic()
        status = run(member, argv)
        if status == 130:
            return 130
        rows.append((member.name, "ok" if status == 0 else f"failed ({status})", time.monotonic() - started))
        if status:
            failed.append(member)
    results(rows)
    if not failed:
        return 0
    print()
    names = ", ".join(member.name for member in failed)
    stopped = any(result == "not run" for _name, result, _seconds in rows)
    errors.report("PK912", f"pk {argv[0]} failed in {names}", "its own error is above, with what to do", [
        f"cd {system.shown(Path(failed[0].path))} && pk {' '.join(argv)}",
        *(["pk workspace --keep-going ...    (the others all the same)"] if stopped else [])])
    return 1


def side_colors() -> Tuple[str, str]:
    common = errors.kit_module("common")
    return (common.C.bold, common.C.reset) if common else ("", "")


def reaches(workspace, member, other) -> bool:
    """Whether `member` needs `other`, itself or through one between them."""
    below = workspace.uses(member)
    return other in below or any(reaches(workspace, each, other) for each in below)


def cmd_every(argv: List[str], only: Sequence[str], keep: bool) -> int:
    core = errors.kit_module("pk")
    name, problem = (argv[0], "") if argv[0] == "kit" else core.resolve_command(argv[0])
    if not name:
        right = errors.closest(argv[0], [*OWN, *core.NAMES])
        raise Fail("PK100", f"no command '{argv[0]}', of its own or of a project"
                   + (f" ({problem})" if " " in problem else ""),
                   fixes=([f"pk workspace {right}"] if right else []) + ["pk workspace --help"])
    if name in ALONE:
        raise Fail("PK106", f"'pk {name}' is for one project: {ALONE[name]}", fixes=[f"pk {name}    (in one of them)"])
    return every([name, *argv[1:]], only, keep)


# -- one kit version ---------------------------------------------------------------------

def sync_one(member, dry_run: bool, commit: bool) -> int:
    root = Path(member.path)
    own = resources.version()
    kits = resources.kits()
    ref = kits.shared_ref(str(root))
    if ref and not kits.is_version(ref):
        print(f"  on the saved kit {ref}, which stays    (pk kit use {own} moves it)")
        return 0
    if ref:
        print(f"  shared kit {ref}" + (", this pk's" if ref == own else f" -> {own}"))
        return 0 if ref == own or dry_run else kit.main(["use", own], root)
    version = member.kit_version
    if older(own, version):
        print(f"  its kit {version} is newer than this pk ({own}), and stays    (pipx upgrade qcdx)")
        return 0
    return merge_kit(root, version, own, dry_run, commit)


def older(first: str, second: str) -> bool:
    numbers = [[int(part) for part in re.findall(r"\d+", text.split("-")[0])[:3]] for text in (first, second)]
    return numbers[0] < numbers[1]


def merge_kit(root: Path, version: str, own: str, dry_run: bool, commit: bool) -> int:
    """What 'pk sync' does without version control, with this pk's kit: only what QCDX changed since the project's
    version, so what the project changed in its kit stays."""
    plain, trees = errors.kit_module("plainsync"), errors.kit_module("tree")
    tree = trees.load(str(root))
    pairs = [(up, here) for up, here in trees.sync_map(tree)
             if (root.joinpath(*here.split("/"))).exists() or up != trees.PK_SETUP]
    in_git = system.git(["rev-parse", "--is-inside-work-tree"], root).stdout.strip() == "true" if has_git() else False
    paths = [here for _up, here in pairs]
    if in_git and not dry_run:
        dirty = system.git(["status", "--porcelain", "--", *paths], root).stdout.splitlines()
        if dirty or system.git(["diff", "--cached", "--quiet"], root).returncode:
            raise Fail("PK800", "uncommitted changes in the kit" if dirty else "staged changes",
                       "the update is a commit of its own", ["commit or stash them, then: pk workspace sync"])
    theirs_files = plain.files_of(str(resources.kit_root()), pairs, local=False)
    theirs = plain.read_files(theirs_files)
    base = None if in_git else plain.read_base(str(root))
    if base is None:
        with tempfile.TemporaryDirectory(prefix="pk-workspace.") as temporary:
            stock = kit.stock_layout(version)
            if stock is None:
                print(f"  downloading QCDX {version}, to tell your changes in the kit from QCDX's")
                stock = str(kit.extract(kit.download(version, Path(temporary)), Path(temporary) / "x"))
                stock = resources.kits().layout_of(stock) or stock
            base = plain.read_files(plain.files_of(stock, pairs, local=False))
    changes = plain.plan(str(root), pairs, base, theirs, f"QCDX {own}")
    marks = {"add": "A", "update": "M", "delete": "D", "conflict": "C", "keep": "-"}
    conflicts = [change.local for change in changes if change.kind == "conflict"]
    print(f"  kit {version if version == own else f'{version} -> {own}'}: {kit.plural(len(changes), 'file')} to change")
    for change in changes if dry_run else [each for each in changes if each.kind in ("conflict", "keep")]:
        print(f"  {marks[change.kind]} {change.local}")
    if dry_run or not changes:
        return 0
    plain.perform(str(root), changes, theirs_files)
    if resources.commit():
        kit.record_upstream(root, resources.commit())
    if conflicts:
        raise Fail("PK803", f"you and QCDX changed the same lines: {', '.join(conflicts[:3])}",
                   "the kit is QCDX's new one but for the <<<<<<< ======= >>>>>>> parts in there",
                   ["decide those, then commit"])
    if not in_git:
        plain.write_base(str(root), theirs)
    elif commit:
        where = [*paths, str(Path(tree.rel("helpers", "pk/upstream.conf")))]
        system.git(["add", "-A", "--", *[each for each in where if root.joinpath(*each.split("/")).exists()]], root)
        made = subprocess.run(["git", "-c", "gc.auto=0", "commit", "-q", "-m", f"Sync projectkit from QCDX {own}"],
                              cwd=str(root), env=system.git_env()).returncode
        if made:
            raise Fail("PK803", "the commit failed; the update is staged", fixes=[
                f'cd {system.shown(root)} && git commit -m "Sync projectkit from QCDX {own}"'])
        print("  committed")
    return 0


def has_git() -> bool:
    import shutil

    return shutil.which("git") is not None


def cmd_sync(args: List[str], only: Sequence[str], keep: bool) -> int:
    unknown = [arg for arg in args if arg not in ("-n", "--dry-run", "--no-commit")]
    if unknown:
        raise Fail("PK102", f"pk workspace sync: unknown argument {unknown[0]}",
                   fixes=["pk workspace sync [-n] [--no-commit] [--only=NAME]"])
    dry_run, commit = bool({"-n", "--dry-run"} & set(args)), "--no-commit" not in args

    def run(member, _argv: Sequence[str]) -> int:
        try:
            return sync_one(member, dry_run, commit)
        except Fail as fail:
            errors.report(fail.code, f"{member.name}: {fail.message}", fail.why, fail.fixes)
        except errors.kit_module("plainsync").SyncError as error:
            errors.report("PK801", f"{member.name}: {error}")
        return 1

    return every(["sync", *args], only, keep, run)


COMMANDS = {"init": cmd_init, "add": cmd_add, "remove": cmd_remove, "rm": cmd_remove, "list": cmd_list, "ls": cmd_list}


def words() -> List[str]:
    """For completion."""
    core = errors.kit_module("pk")
    known = [name for name in core.NAMES if name not in ALONE] if core else []
    return [*OWN, *known, "kit", "--only=", "--keep-going", "--help"]


def options(argv: Sequence[str]) -> Tuple[List[str], List[str], bool]:
    """pk workspace's own flags, wherever they are before a '--', and the rest."""
    rest: List[str] = []
    only: List[str] = []
    keep, index = False, 0
    argv = list(argv)
    while index < len(argv):
        arg = argv[index]
        index += 1
        if arg == "--":
            return rest + argv[index - 1:], only, keep
        if arg in ("--keep-going", "-k"):
            keep = True
        elif arg == "--only" and index < len(argv):
            only += [word for word in argv[index].split(",") if word]
            index += 1
        elif arg.startswith("--only="):
            only += [word for word in arg[len("--only="):].split(",") if word]
        elif arg == "--only":
            raise Fail("PK104", "--only needs names", fixes=["--only=NAME[,NAME]"])
        else:
            rest.append(arg)
    return rest, only, keep


def main(argv: List[str]) -> int:
    side = kit_side()
    try:
        rest, only, keep = options(argv)
        if rest[:1] in (["-h"], ["--help"], ["help"]):
            print(USAGE)
            return 0
        if not rest:
            if system.cwd() and side.above(str(system.cwd())):
                return cmd_list([])
            print(USAGE)
            return 0
        command = rest[0]
        if command in COMMANDS:
            if len(rest) > 1 and rest[1] in ("-h", "--help"):
                print(USAGE)
                return 0
            return COMMANDS[command](rest[1:])
        if command == "sync":
            return cmd_sync(rest[1:], only, keep)
        if command.startswith("-"):
            raise Fail("PK102", f"pk workspace: unknown flag {command}", fixes=["pk workspace --help"])
        return cmd_every(rest, only, keep)
    except Fail as fail:
        errors.report(fail.code, f"pk workspace: {fail.message}" if fail.code != "PK217" else fail.message, fail.why,
                      fail.fixes)
        return 2 if fail.code.startswith("PK1") else 1
    except side.WorkspaceError as error:
        errors.report(error.code, error.message, error.why, error.fixes)
        return 1
