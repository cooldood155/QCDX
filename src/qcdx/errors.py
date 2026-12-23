"""Errors of the global pk, in the same shape as a project's (the kit's
pklib/problems.py has the codes, the rendering and 'pk explain').

The global pk must not import a project's kit, so it loads the kit QCDX
itself ships, from real files like resources.kit_tree(). When even that
fails, errors are still printed, plainly.
"""

from __future__ import annotations

import sys
from typing import List, Sequence

from . import resources

_loaded = None


def _ensure_utf8() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def kit_problems():  # -> module pklib.problems, or None
    global _loaded
    if _loaded is None:
        try:
            scripts = resources.cmake_dir() / "projectkit" / "scripts"
            if not (scripts / "pklib" / "problems.py").is_file():  # extracted by an older QCDX of this version
                resources.copy_tree(resources.kit_root() / "cmake" / "projectkit", scripts.parent)
            if str(scripts) not in sys.path:
                sys.path.insert(0, str(scripts))
            from pklib import common, problems  # type: ignore[import-not-found]

            common.setup_output()
            _loaded = problems
        except Exception as exc:  # noqa: BLE001
            sys.stderr.write(f"kit_problems failed: {exc!r}\n")
            _loaded = False
    return _loaded or None


def kit_module(name: str):  # -> module pklib.<name>, or None
    if kit_problems() is None:
        return None
    import importlib

    return importlib.import_module(f"pklib.{name}")


def report(code: str, message: str, why: str = "", fixes: Sequence[str] = (), details: Sequence[str] = ()) -> None:
    """Prints an error; `fixes` are what to do, one line each. Outside a
    project nothing is recorded, so there is no 'pk fix' here."""
    _ensure_utf8()
    problems = kit_problems()
    if problems is None:
        for line in details:
            sys.stderr.write(f"{line}\n")
        sys.stderr.write(f"error[{code}]: {message}\n" + (f"   why  {why}\n" if why else ""))
        for index, hint in enumerate(fixes):
            sys.stderr.write(f"   {'fix' if index == 0 else ' or'}  {hint}\n")
        sys.stderr.write(f"  docs  pk explain {code}\n")
        return
    # The code's own page first, then how the global pk runs.
    entry = problems.CATALOG.get(code)
    docs = [*(entry.docs[:1] if entry else ()), f"{problems.REPO_URL}/blob/v{resources.version()}/docs/RUNNING_PK.md"]
    problems.report(problems.Problem(code, message, why, [problems.fix_hint(hint) for hint in fixes], details,
                                     docs=docs))


def begin(project, argv: Sequence[str]) -> None:
    """What fails from here on is the project's last error, for its 'pk fix'."""
    problems = kit_problems()
    if problems is not None:
        problems.begin(str(project), argv)


def crashed(error: BaseException, argv: Sequence[str]) -> int:
    """An exception nothing handled: the system refused a file (a full disk, a
    folder that can't be written), or a bug in pk. See the kit's problems.py."""
    problems = kit_problems()
    if problems is None:
        report("PK999", f"pk itself failed: {type(error).__name__}: {error}",
               fixes=["report it: https://github.com/cooldood155/QCDX/issues"])
        return 1
    return problems.crashed(error, argv, None, "pk")


def explain(argv: List[str]) -> int:
    _ensure_utf8()
    problems = kit_problems()
    if problems is None:
        sys.stderr.write("pk explain: the kit's error catalog could not be loaded\n")
        return 1
    return problems.explain(argv, None)


def closest(word: str, choices: Sequence[str]) -> str:
    """The choice `word` most likely meant (a typo), or ""."""
    import difflib

    names = {choice.lstrip("-"): choice for choice in reversed(choices)}
    word = word.lstrip("-")
    # rnu is run, and remove isn't rename
    found = difflib.get_close_matches(word, list(names), n=1, cutoff=0.6 if len(word) < 5 else 0.7)
    return names[found[0]] if found else ""
