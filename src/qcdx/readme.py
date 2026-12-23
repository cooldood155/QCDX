"""README.md follows the project: 'pk new' fits the template's to what was asked
for, a shared kit's docs are on GitHub, and 'pk eject' leaves no pk in it.

Only the lines the template wrote are touched; a README that has none of them
stays as it is.
"""

from __future__ import annotations

import re

DOCS = "https://github.com/cooldood155/QCDX/blob/v{version}/cmake/projectkit/docs/"
TESTS = {"gtest": "GoogleTest tests", "doctest": "doctest tests", "boost": "Boost.Test tests", "none": "tests"}
NEEDS = {"vcpkg": "vcpkg, ", "xrepo": "xmake (xrepo), ", "conda": "conda, ", "spack": "Spack, "}
PLAIN = re.compile(r"\nCMake builds it without pk as well, [^\n]*\n\n```bash\n(?P<conan>(?:conan [^\n]*\n)*)[^`]*```\n")


def fit(text: str, tests: str, manager: str, packages: bool) -> str:
    """The template's README for a project with these tests and this package manager."""
    if tests in TESTS:
        text = text.replace("| Catch2 tests |", f"| {TESTS[tests]} |", 1)
    if manager != "conan":
        text = text.replace("Conan 2.4+, ", NEEDS.get(manager, ""), 1)
        plain = PLAIN.search(text)
        if plain:
            # pk makes conda's and Spack's environment, CMake can't by itself
            block = "" if manager in ("conda", "spack") else plain.group(0).replace(plain.group("conan"), "", 1)
            if manager == "vcpkg":
                block = block.replace("as well, from", "as well (with `VCPKG_ROOT` set), from", 1)
            text = text[:plain.start()] + block + text[plain.end():]
    if not packages:
        text = text.replace("# install dependencies, configure and build (Debug)", "# configure and build (Debug)", 1)
    return text


def share_docs(text: str, kit: str, version: str, shared: bool) -> str:
    """The links to the kit's docs and its row in the layout, for a kit outside or in the project."""
    here, there = f"]({kit}/docs/", f"]({DOCS.format(version=version)}"
    own = re.compile(rf"^\| `{re.escape(kit)}/`, (`[^`\n]*`) \| [^\n]*\|$", re.MULTILINE)
    other = re.compile(r"^\| `\.pk/kit\.conf`, (`[^`\n]*`) \| [^\n]*\|$", re.MULTILINE)
    if shared:
        return own.sub(r"| `.pk/kit.conf`, \1 | the shared kit it is built with (`pk kit`), and pk's launchers |",
                       text.replace(here, there))
    text = re.sub(r"\]\(" + re.escape(DOCS).replace(r"\{version\}", r"[^/\s)]+"), lambda _match: here, text)
    return other.sub(lambda match: f"| `{kit}/`, {match.group(1)} | the kit, updated with `pk sync` |", text)


def ejected(text: str, building: str, modules: str) -> str:
    """The README without pk: `building` where pk's commands were, and nothing about what is gone."""
    kept = []
    placed = "\n## Building\n" in text
    for section in re.split(r"^(?=## )", text, flags=re.MULTILINE):
        title, _, body = section.partition("\n")
        footer = section[section.index("\n---\n"):] if "\n---\n" in section else ""
        if title == "## Build" and "\npk build" in body:
            if not placed:
                kept.append(building.strip("\n") + "\n" + (footer or "\n"))
            placed = True
            continue
        if title == "## Releases" and "release.conf" in body:
            kept.append(footer.lstrip("\n"))
            continue
        if title == "## Documentation" and "/projectkit/docs/" in body:
            section = re.sub(r"^\|[^\n]*/projectkit/docs/[^\n]*\n", "", section, flags=re.MULTILINE)
            if "](" not in section[:len(section) - len(footer)]:
                kept.append(footer.lstrip("\n"))
                continue
        section = re.sub(r"^\| `[^`\n]*`, `[^`\n]*\*\.py` \| [^\n]*\n",
                         f"| `{modules}/` | the CMake functions the build uses |\n", section, flags=re.MULTILINE)
        kept.append(section.replace(" (`pk dep add ...`)", ""))
    text = "".join(kept)
    return text if placed else text.rstrip("\n") + "\n" + building
