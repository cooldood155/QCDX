"""What a Markdown document links to or names exists, and the CMake reference has the kit's functions as they are."""

import re
import subprocess
import sys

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


def anchors(doc):
    """GitHub's name of every heading: lower case, spaces are -, signs are gone, the second one of a name gets -1."""
    found, fenced = [], False
    for line in doc.read_text(encoding="utf-8").splitlines():
        if line.startswith("```"):
            fenced = not fenced
        heading = None if fenced else re.match(r"#{1,6} (.+?)\s*$", line)
        if heading:
            words = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", heading.group(1)).lower()
            anchor = re.sub(r"[^\w\- ]", "", words).replace(" ", "-")
            found.append(f"{anchor}-{found.count(anchor)}" if anchor in found else anchor)
    return found


# Every heading a doc links to is there, in the same file or another one
@pytest.mark.parametrize("doc", DOCS + PROJECT_DOCS, ids=name)
def test_doc_anchors_exist(doc):
    base = ROOT if doc in PROJECT_DOCS else doc.parent
    missing = []
    for link in LINK.findall(doc.read_text(encoding="utf-8")):
        file, _, anchor = link.partition("#")
        if anchor and not re.match(r"[a-z]+:", link):
            target = base / file if file else doc
            if target.suffix == ".md" and anchor not in anchors(target):
                missing.append(link)
    assert not missing


# CMAKE.md has every argument of the functions it is about, and none that isn't there
def test_every_cmake_argument_is_documented():
    code = "\n".join(path.read_text(encoding="utf-8") for path in (ROOT / "cmake" / "projectkit").glob("*.cmake"))
    page = (ROOT / "cmake" / "projectkit" / "docs" / "CMAKE.md").read_text(encoding="utf-8")
    sections = {part.split("\n", 1)[0].strip(): part for part in page.split("\n## ")}
    before = sections.pop("Before and after project()")
    for line in before.splitlines():
        function = re.match(r"\| `(pk_\w+)\(\)`", line)
        if function:
            sections[function.group(1)] = line.split("|", 2)[2]
    checked = 0
    for name, text in sections.items():
        if not name.startswith("pk_"):
            continue
        body = re.search(rf"^(?:function|macro)\({name}\b[^)]*\)(.*?)^end(?:function|macro)\(", code,
                         re.DOTALL | re.MULTILINE)
        assert body, f"the kit has no {name}()"
        found = set()
        for words in re.findall(r"set\((?:_pk_)?(?:options|one_value_args|multi_value_args)\s([^)]*)\)", body.group(1)):
            found |= set(words.split())
        for words in re.findall(r'cmake_parse_arguments\(\s*\w+\s+"([^"$]*)"\s+"([^"$]*)"\s+"([^"$]*)"', body.group(1)):
            found |= {word for group in words for word in group.split(";") if word}
        cells = " ".join(line.split("|")[1] for line in text.splitlines() if line.startswith("| ")) if \
            text not in before else text
        said = set(re.findall(r"`([A-Z][A-Z_]+)`", cells)) - {"BUILD_SHARED_LIBS"}
        assert said == found, name
        checked += 1
    assert checked > 18


# The tables of every function's variables and parameters are what dev/cmake_variables.py reads in the kit
def test_cmake_reference_is_up_to_date():
    result = subprocess.run([sys.executable, str(ROOT / "dev" / "cmake_variables.py")], capture_output=True, text=True)
    assert result.returncode == 0, f"python dev/cmake_variables.py --write\n{result.stdout}{result.stderr}"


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
