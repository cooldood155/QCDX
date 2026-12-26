"""pk cross: the systems this project can be built for from another one.
pk presets: the presets in CMakePresets.json, and what they are called."""

from __future__ import annotations

import json
import os
import re
from typing import Dict, List, Sequence

from . import ci, crosses, generators, presets, systems, targets
from .cihost import CIS, FILES
from .common import BUILD_TYPES, C, load_conf, out
from .problems import Problem, closest, fix_hint, fix_run
from .problems import report as report_problem
from .treecmd import Journal, read_file

CROSS_USAGE = """\
usage: {self}                        this project's cross targets, and what is missing here to build each
       {self} add NAME... [-n]       one more: a Conan profile, a CMake toolchain file and presets
       {self} add NAME --like=TARGET one of your own, under any name, that starts as a copy of TARGET
       {self} remove NAME... [-n]    take one out again (--force: also a file you changed)
       {self} list --all             every name 'add' knows

A target is built with '{pk} build -x NAME'. '{pk} test -x NAME' and '{pk} run -x NAME' run it
where something can: QEMU for Linux on another processor, Wine for Windows, Node.js for
WebAssembly.

names: a GNU triple that ends in -linux-gnu or -linux-musl (arm-linux-gnueabihf too),
       {others}"""
PRESETS_USAGE = """\
usage: {self}                        the presets, and what they are called
       {self} names PATTERN [-n]     call them something else
       {self} add [--toolchain=NAME] the ones for this machine, or for a compiler, when the names have it

PATTERN is text with these in it, and with [ ] around what only a cross target has:
  {{target}}      native, or the cross target's name
  {{type}}        debug, release, relwithdebinfo or minsizerel
  {{os}}          linux, macos, windows, ...
  {{arch}}        x86_64, arm64, ...
  {{compiler}}    gcc, clang, msvc, ... (mingw, musl, emcc, ndk for a cross target)
  {{project}}     the project's name

examples:
  {self} names '{{target}}-{{type}}'                  native-debug (what a new project has)
  {self} names '[{{target}}-]{{type}}'                debug, aarch64-linux-gnu-debug
  {self} names '{{os}}-{{arch}}-{{compiler}}-{{type}}'    linux-x86_64-gcc-debug

A build folder has its preset's name, so the next build starts in a new one."""


class Failed(Exception):
    def __init__(self, message: str, why: str = "", fixes: Sequence[Dict[str, object]] = (), code: str = "PK203",
                 status: int = 1) -> None:
        super().__init__(message)
        self.why, self.fixes, self.code, self.status = why, list(fixes), code, status


class Files:
    """What a command changes in the project, all of it or nothing."""

    def __init__(self, pk) -> None:
        self.pk, self.root, self.tree = pk, pk.root, pk.layout
        self.texts: Dict[str, str] = {}
        self.gone: List[str] = []

    def path(self, relative: str) -> str:
        return os.path.join(self.root, *relative.split("/"))

    def there(self, relative: str) -> bool:
        return os.path.isfile(self.path(relative))

    def save(self, dry_run: bool) -> None:
        journal = Journal(self.root)
        verb = "would write" if dry_run else "wrote"
        try:
            for relative, text in self.texts.items():
                data = text.encode("utf-8", "surrogateescape")
                if not dry_run:
                    journal.write(relative, data) if self.there(relative) else journal.create(relative, data)
                out(f"  {verb} {relative}")
            for relative in self.gone:
                if not dry_run:
                    os.remove(self.path(relative))
                out(f"  {'would delete' if dry_run else 'deleted'} {relative}")
        except BaseException:
            journal.undo()
            raise
        journal.done()


def made(files: Files, cross: "crosses.Cross") -> Dict[str, str]:
    """The profile and the toolchain file pk writes for a target, by their path."""
    pk, tree = files.pk, files.tree
    profiles, toolchains = tree.rel("profiles"), tree.rel("toolchains")
    generator = generators.conan_generator(pk.default_generator())
    return {f"{profiles}/{cross.name}": crosses.profile(cross, pk.prefix, profiles, toolchains, generator,
                                                        pk.naming.cross(cross.name, "Release")),
            f"{toolchains}/{cross.name}.cmake": crosses.toolchain(cross, pk.prefix)}


def known(name: str, self_name: str) -> "crosses.Cross":
    cross = crosses.find(name[len("cross-"):] if name.startswith("cross-") else name)
    if cross is None:
        right = crosses.suggestions(name)
        raise Failed(f"no cross target is called '{name}'", "", [
            *(fix_run(["pk", "cross", "add", each], f"{each}: {crosses.find(each).about}") for each in right[:2]),
            fix_hint(f"{self_name} list --all    (every name)"),
            fix_hint(f"{self_name} add {name} --like=aarch64-linux-gnu    (one of your own, to change)")], "PK105", 2)
    return cross


def like(pk, name: str, target: str, self_name: str) -> "crosses.Cross":
    """A target of the project's own, which starts as a copy of one that is known. Conan's files for
    it get a folder of their own."""
    model = known(target, self_name)
    if crosses.find(name):
        raise Failed(f"'{name}' is one of pk's own targets", "", [
            fix_run(["pk", "cross", "add", name], f"{name}: {crosses.find(name).about}", rerun=False)], "PK105", 2)
    if not re.fullmatch(r"[A-Za-z0-9][\w.+-]*", name) or name in ("native", "standards", "default", pk.native_profile) \
            or name.startswith("ci-"):
        raise Failed(f"a cross target can't be called '{name}'", "letters, digits and _ - . +, and not a profile of "
                     "pk's own (native, standards, ci-...)", code="PK105", status=2)
    return model._replace(name=name, extra=name)


def cross_add(pk, wanted: List["crosses.Cross"], dry_run: bool) -> int:
    files = Files(pk)
    text = presets.read(pk.root)
    if "cross-base" not in {each.data.get("name") for each in presets.blocks(text, "configurePresets")}:
        raise Failed(f"{presets.FILE} has no preset 'cross-base', which the ones of a cross target inherit from",
                     "it isn't from pk's template", [fix_hint("compare it with a new project's (pk new NAME)")])
    added = []
    for cross in wanted:
        new = {path: content for path, content in made(files, cross).items() if not files.there(path)}
        with_presets = presets.add_cross(text, cross, pk.naming, files.tree.rel("profiles"))
        if not new and with_presets == text:
            out(f"{cross.name} is here already")
            continue
        text = presets.own_folders(with_presets, [*crosses.conan_folders(), *(
            f"{cross.folder}-{build_type.lower()}" for build_type in BUILD_TYPES)])
        files.texts.update(new)
        added.append(cross)
    if text != presets.read(pk.root):
        files.texts[presets.FILE] = generators.fit_presets(text, pk.default_generator())
    files.save(dry_run)
    for cross in added:
        missing = targets.missing_compiler(f"cross-{cross.name}", cross.compiler)
        out(f"{C.green}{cross.name}{C.reset}: {pk.self_name} build -x {cross.name}"
            + (f"\n  {missing}: {systems.cross_hint(cross)}" if missing else ""))
    return 0


def cross_remove(pk, names: List[str], dry_run: bool, force: bool) -> int:
    files = Files(pk)
    text, here = presets.read(pk.root), pk.cross_names()
    for name in names:
        name = name[len("cross-"):] if name.startswith("cross-") else name
        profile = f"{files.tree.rel('profiles')}/{name}"
        if name not in here and not files.there(profile) or name in ("native", "standards"):
            right = closest(name, here)
            fixes = [fix_run(["pk", "cross", "remove", right], f"{right}, not {name}", rerun=False)] if right else []
            raise Failed(f"this project has no cross target {name}", f"it has {', '.join(here) or 'none'}", fixes,
                         status=2)
        cross = crosses.find(name)
        wrote = made(files, cross) if cross else {}
        paths = [path for path in (profile, f"{files.tree.rel('toolchains')}/{name}.cmake") if files.there(path)]
        yours = [path for path in paths if read_file(files.path(path)).replace("\r\n", "\n") != wrote.get(path)]
        if yours and not force and not dry_run and not in_git(pk, yours):
            raise Failed(f"{' and '.join(yours)} {'is' if len(yours) == 1 else 'are'} not as pk wrote "
                         f"{'it' if len(yours) == 1 else 'them'}, and git doesn't have "
                         f"{'it' if len(yours) == 1 else 'them'}", "it would be gone for good",
                         [fix_run(["pk", "cross", "remove", name, "--force"], "deletes it anyway")])
        files.gone += paths
        text = presets.remove_cross(text, name, pk.naming)
        for relative in [path for each in CIS for path, _kept in FILES[each] if files.there(path)]:
            before = files.texts.get(relative) or read_file(files.path(relative))
            after = ci.without(before, [name])
            if after != before:
                files.texts[relative] = after
    if text != presets.read(pk.root):
        files.texts[presets.FILE] = text
    files.save(dry_run)
    conf = load_conf(pk.root, pk.layout.rel("helpers", "release/release.conf")).get("PK_RELEASE_TARGETS")
    still = [name for name in names if f"cross-{name}" in conf.replace(",", " ").split()]
    if still:
        pk.warn(f"release.conf's PK_RELEASE_TARGETS still has {', '.join(f'cross-{name}' for name in still)}")
    return 0


def in_git(pk, paths: List[str]) -> bool:
    """Whether git has these files as they are."""
    from .common import capture

    return pk.in_git() and capture(["git", "ls-files", "--error-unmatch", "--", *paths], cwd=pk.root)[0] == 0 and \
        not capture(["git", "status", "--porcelain", "--", *paths], cwd=pk.root)[1].strip()


def cross_list(pk, everything: bool, self_name: str) -> int:
    here = pk.cross_names()
    for name in here:
        result = targets.availability(f"cross-{name}", pk.root) or (True, "")
        pk.cross, pk._emulator = name, None
        out(f"  {name:<28} " + (f"{C.green}ready{C.reset}{pk.emulator.runs}" if result[0] else result[1]))
    if not here:
        out("  this project is only built natively")
    if everything:
        out(f"\n{C.bold}{self_name} add{C.reset} also knows")
        for name in crosses.KNOWN:
            if name not in here:
                out(f"  {name:<28} {crosses.find(name).about}")  # type: ignore[union-attr]
    else:
        out(f"\n{self_name} add NAME makes one more; {self_name} list --all shows the names")
    return 0


# -- pk presets -----------------------------------------------------------------------

def presets_list(pk, self_name: str) -> int:
    text = presets.read(pk.root)
    out(f"{C.bold}{pk.naming.pattern}{C.reset}   {', '.join(pk.naming.examples())}, ...")
    crossed = {pk.naming.cross(name, build_type) for name in pk.cross_names() for build_type in BUILD_TYPES}
    here = {pk.native_preset(build_type) for build_type in BUILD_TYPES}
    for each in presets.blocks(text, "configurePresets"):
        name = str(each.data.get("name", ""))
        if not each.data.get("hidden") and name not in crossed:
            out(f"  {name}" + ("   (this machine)" if name in here and pk.naming.machines else ""))
    if crossed:
        out(f"  and {len(crossed)} for cross targets ({pk.self_name} cross)")
    out(f"\n{self_name} names '[{{target}}-]{{type}}' calls them debug, release, ...; {self_name} help says what else")
    return 0


def presets_names(pk, pattern: str, dry_run: bool) -> int:
    wrong = presets.problem(pattern)
    if wrong:
        raise Failed(f"presets can't be called '{pattern}'", wrong,
                     [fix_hint(f"{pk.self_name} presets help    (what a pattern is)")], "PK105", 2)
    text, new = presets.read(pk.root), presets.Names(pattern, pk.project, crosses.find)
    if pattern == pk.naming.pattern:
        out(f"they are called that already: {', '.join(new.examples())}")
        return 0
    try:
        changed = presets.rename(text, pk.naming, new, pk.cross_names(), crosses.conan_folders())
        json.loads(changed)
    except (presets.PresetError, ValueError) as error:
        raise Failed(f"the presets can't be called '{pattern}'", str(error))
    files = Files(pk)
    files.texts[presets.FILE] = changed
    readme = files.path("README.md")
    old, now = readme_names(pk, pk.naming), readme_names(pk, new)
    for relative in ("README.md", "AGENTS.md") if os.path.isfile(readme) else ():
        if files.there(relative):
            before = read_file(files.path(relative))
            after = before
            for was, becomes in zip(old, now):
                after = after.replace(f"--preset {was}\n", f"--preset {becomes}\n")
            if after != before:
                files.texts[relative] = after
    files.save(dry_run)
    out(f"{C.green}{pattern}{C.reset}: {', '.join(new.examples())}, ...")
    if not dry_run:
        update_ides(pk, new)
        out("build folders have the presets' names, so the next build starts in a new one "
            f"('{pk.self_name} full-clean' deletes the old ones)")
    return 0


def readme_names(pk, naming: "presets.Names") -> List[str]:
    """What the README's commands say: the Debug and Release build of this machine."""
    machine = targets.machine(compiler="" if naming.compilers else "-") if naming.machines else None
    return [naming.native(build_type, machine) for build_type in ("Debug", "Release")]


def update_ides(pk, naming: "presets.Names") -> None:
    """The debug configurations of an IDE start programs in the build folders."""
    from . import ide

    pk.naming = naming
    there = ide.present(pk.root)
    if there:
        ide.main(["update"], pk.ide_project(), f"{pk.self_name} ide")


def presets_add(pk, dry_run: bool) -> int:
    naming = pk.naming
    if not naming.machines:
        out(f"'{naming.pattern}' has no system or compiler in it: {naming.native('Debug')} is for every machine")
        return 0
    machine, text = pk.machine(), presets.read(pk.root)
    if machine.os not in presets.SYSTEMS or naming.compilers and machine.compiler not in presets.COMPILERS:
        raise Failed(f"pk can't write presets for {machine.os} and {machine.compiler}")
    if presets.block(text, "configurePresets", naming.native("Debug", machine)):
        out(f"{naming.native('Debug', machine)} is there already")
        return 0
    files = Files(pk)
    files.texts[presets.FILE] = presets.own_folders(presets.add_machine(text, naming, machine),
                                                    crosses.conan_folders())
    files.save(dry_run)
    out(", ".join(naming.native(build_type, machine) for build_type in BUILD_TYPES))
    return 0


def main(which: str, args: List[str], pk) -> int:
    """`which` is cross or presets."""
    self_name = f"{pk.self_name} {which}"
    words = [arg for arg in args if not arg.startswith("-")]
    flags = [arg for arg in args if arg.startswith("-")]
    command = words[0] if words else "list"
    dry_run = bool({"-n", "--dry-run"} & set(flags))
    try:
        if command == "help" or {"-h", "--help"} & set(flags):
            others = [name for name in crosses.KNOWN if "-linux-gnu" not in name and "-musl" not in name]
            listed = ",\n       ".join(", ".join(others[at:at + 4]) for at in range(0, len(others), 4))
            out((CROSS_USAGE if which == "cross" else PRESETS_USAGE).format(self=self_name, pk=pk.self_name,
                                                                            others=listed))
            return 0
        allowed = {"-n", "--dry-run", *({"--force", "--all"} if which == "cross" else ())}
        model = ""
        for flag in flags:
            if which == "presets" and flag.startswith("--toolchain="):
                pk.compiler_name = flag.split("=", 1)[1]
            elif which == "cross" and flag.startswith("--like="):
                model = flag.split("=", 1)[1]
            elif flag not in allowed:
                raise Failed(f"{which}: unknown flag '{flag}'", "", [fix_hint(f"{self_name} help")], "PK102", 2)
        if command in ("list", "ls", "status"):
            return cross_list(pk, "--all" in flags, self_name) if which == "cross" else presets_list(pk, self_name)
        verbs = ("add", "remove") if which == "cross" else ("names", "add")
        command = {"rm": "remove", "rename": "names", "name": "names"}.get(command, command)
        if command not in verbs:
            if which == "cross" and crosses.find(command):
                raise Failed(f"cross: '{command}' is a target; add it or remove it?", "", [
                    fix_run(["pk", "cross", "add", command], "adds it", rerun=False),
                    fix_hint(f"{pk.self_name} build -x {command}    (builds it)")], "PK106", 2)
            right = closest(command, [*verbs, "list"])
            raise Failed(f"{which}: unknown command '{command}'", "", [
                *([fix_hint(f"{self_name} {right}")] if right else []), fix_hint(f"{self_name} help")], "PK105", 2)
        if which == "presets":
            if command == "add":
                return presets_add(pk, dry_run)
            if len(words) != 2:
                raise Failed("presets names takes one pattern, in quotes", "", [
                    fix_hint(f"{self_name} names '[{{target}}-]{{type}}'")], "PK106", 2)
            return presets_names(pk, words[1], dry_run)
        if len(words) < 2:
            raise Failed(f"cross {command}: which target?", "", [fix_hint(f"{self_name} list --all    (the names)")],
                         "PK106", 2)
        if command == "remove":
            return cross_remove(pk, words[1:], dry_run, "--force" in flags)
        return cross_add(pk, [like(pk, name, model, self_name) if model else known(name, self_name)
                              for name in words[1:]], dry_run)
    except Failed as failed:
        report_problem(Problem(failed.code, str(failed), failed.why, failed.fixes, status=failed.status), pk.root,
                       pk.argv, pk.self_name)
        return failed.status
