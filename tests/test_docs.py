"""Every file a Markdown document links to or names exists."""

import re

import pytest

from conftest import ROOT

PROJECT_DOCS = [
    ROOT / "template" / "README.md",
    ROOT / "dev" / "template-repo" / "README.md",
]
DOCS = sorted([
    *ROOT.glob("*.md"),
    *(ROOT / "docs").glob("*.md"),
    *(ROOT / "cmake" / "projectkit" / "docs").glob("*.md"),
])
LINK = re.compile(r"\]\(([^)\s]+)\)")
NAMED = re.compile(r"`((?:docs|cmake/projectkit/docs)/[\w.-]+\.md)`")


def name(doc):
    return doc.relative_to(ROOT).as_posix()


# Every file a Markdown doc links to or names exists
@pytest.mark.parametrize("doc", DOCS + PROJECT_DOCS, ids=name)
def test_doc_references_exist(doc):
    text = doc.read_text(encoding="utf-8")
    base = ROOT if doc in PROJECT_DOCS else doc.parent
    links = [link.split("#")[0] for link in LINK.findall(text)
             if not re.match(r"[a-z]+:|#", link)]
    missing = [link for link in links if not (base / link).exists()]
    missing += [path for path in NAMED.findall(text)
                if not (ROOT / path).exists()]
    assert not missing


# Misspellings that made it into the docs or code once
TYPOS = ("writting", "funtion", "corrosponds", "intalling", "conan profile detec ", "compiler.cpstd", "ompmiler",
         "of of ", "fom Xcode", "gloabl", "wehn", "pd dep", "teh ", "seperate", "occured", "recieve", "untill",
         "enviroment", "dependancy", "dependancies", "neccessary", "succesful", "accross", "Coming Soon",
         "rlease", "Piblish", "cheksum", "defualt", "deault", "prunned")
TEXT_FILES = sorted(path for path in [*ROOT.glob("*.md"), *(ROOT / "docs").rglob("*.md"), *(ROOT / "src").rglob("*.py"),
                                      *(ROOT / "cmake").rglob("*"), *(ROOT / "template").rglob("*"),
                                      *(ROOT / "dev").rglob("*")]
                    if path.is_file() and "__pycache__" not in path.parts and "notes" not in path.parts)


@pytest.mark.parametrize("typo", TYPOS)
def test_no_known_typos(typo):
    found = []
    for path in TEXT_FILES:
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        if typo in text and path.name != "test_docs.py":
            found.append(path.relative_to(ROOT).as_posix())
    assert not found, f"'{typo.strip()}' in {found}"
