"""The project's C and C++ standards, kept in one place.

    <profiles>/standards  a Conan profile the other profiles include; Conan's
                          toolchain hands the standards to CMake
    CMakeLists.txt        pk_project_setup(CXX_STANDARD .. C_STANDARD ..),
                          what CMake uses when it configures without Conan

The standards profile only sets them for the project itself (the '&:'
pattern), never for the dependencies. Dependencies build with the default
profile's standard, so a compiler that can't take the project's C standard
for Conan (gcc 13 and C23) still builds the project, and Conan Center has
prebuilt binaries for them.

'pk std' reads and writes both places, so they never disagree. A project
made with QCDX 0.3.x or older has no standards profile: its profiles set
the standards themselves, and the first 'pk std CXX C' moves them into one.
A project that 'pk adopt' made sets them itself, in its CMakeLists.txt's
set(CMAKE_CXX_STANDARD ..), and that is what 'pk std' reads and writes there.
"""

from __future__ import annotations

import os
import re
from typing import Dict, List, NamedTuple, Optional, Tuple

CXX_STANDARDS = ("17", "20", "23", "26")
C_STANDARDS = ("99", "11", "17", "23")
DEFAULT_CXX = "23"
DEFAULT_C = "23"
PROFILE_NAME = "standards"

PROFILE = """\
# The project's C and C++ standards. Every other profile includes this one.
#
# '&:' sets them for this project only: dependencies build with the default
# profile's standards, which Conan Center has binaries for. Conan's toolchain
# passes them on to CMake, so they win over pk_project_setup()'s.
#
# Change them with 'pk std CXX C' (e.g. 'pk std 20 17'), which keeps
# pk_project_setup() in CMakeLists.txt the same.

[settings]
&:compiler.cppstd={cxx}
&:compiler.cstd={c}
"""

INCLUDE = "include(standards)"
SETUP = re.compile(r"pk_project_setup\s*\(([^)]*)\)", re.IGNORECASE)
OWN = re.compile(r"^[ \t]*set\s*\(\s*CMAKE_(?P<language>CXX|C)_STANDARD\s+\"?(?P<value>\d+)\b",
                 re.MULTILINE | re.IGNORECASE)


class Standards(NamedTuple):
    cxx: str
    c: str


class StandardsError(Exception):
    pass


def said(wanted: Standards) -> str:
    """'C++17 / C11', without a language that has no standard."""
    return " / ".join(name + value for name, value in (("C++", wanted.cxx), ("C", wanted.c)) if value)


def check(cxx: str, c: str) -> None:
    if cxx not in CXX_STANDARDS:
        raise StandardsError(f"C++ standard '{cxx}' is not one of {', '.join(CXX_STANDARDS)}")
    if c not in C_STANDARDS:
        raise StandardsError(f"C standard '{c}' is not one of {', '.join(C_STANDARDS)}")


def read_text(path: str, newline: Optional[str] = None) -> Optional[str]:
    """A text file, or None; newline="" keeps its line endings."""
    try:
        with open(path, encoding="utf-8", errors="surrogateescape", newline=newline) as file:
            return file.read()
    except OSError:
        return None


def write_text(path: str, text: str) -> None:
    with open(path, "w", encoding="utf-8", errors="surrogateescape", newline="\n") as file:
        file.write(text)


def setting(text: str, name: str, scoped: bool) -> Optional[str]:
    """The last value of compiler.<name> in a profile; scoped reads '&:'."""
    prefix = r"&:" if scoped else r"(?<![:\w])"
    found = re.findall(rf"^[ \t]*{prefix}compiler\.{name}[ \t]*=[ \t]*(\S+)", text, re.MULTILINE)
    return found[-1] if found else None


def from_profile(path: str) -> Optional[Standards]:
    text = read_text(path)
    if text is None:
        return None
    cxx = setting(text, "cppstd", True)
    c = setting(text, "cstd", True)
    if cxx is None and c is None:
        return None
    return Standards(cxx or DEFAULT_CXX, c or DEFAULT_C)


def from_cmake(root: str) -> Optional[Standards]:
    text = read_text(os.path.join(root, "CMakeLists.txt"))
    match = SETUP.search(text or "")
    if not match:
        return None
    args = match.group(1)
    cxx = re.search(r"\bCXX_STANDARD\s+(\w+)", args)
    c = re.search(r"\bC_STANDARD\s+(\w+)", args)
    return Standards(cxx.group(1) if cxx else DEFAULT_CXX, c.group(1) if c else DEFAULT_C)


def own(root: str) -> Dict[str, List[Tuple[str, int]]]:
    """What a CMakeLists.txt without pk_project_setup() sets itself: the (value, line)s of
    "cxx" and of "c". They win over Conan's and pk's."""
    text = read_text(os.path.join(root, "CMakeLists.txt")) or ""
    found: Dict[str, List[Tuple[str, int]]] = {"cxx": [], "c": []}
    for match in () if SETUP.search(text) else OWN.finditer(text):
        found[match.group("language").lower()].append((match.group("value"), text.count("\n", 0, match.start()) + 1))
    return found


def set_own(root: str, cxx: str, c: str) -> None:
    """Writes the given standards into those lines, a language without one next to the other's."""
    path = os.path.join(root, "CMakeLists.txt")
    text = read_text(path, newline="") or ""
    for language, value in (("CXX", cxx), ("C", c)):
        lines = list(OWN.finditer(text))
        mine = [match for match in lines if match.group("language").upper() == language]
        if value and mine:
            text = text[:mine[0].start("value")] + value + text[mine[0].end("value"):]
        elif value and lines:
            end = "\r\n" if "\r\n" in text else "\n"
            text = text[:lines[0].start()] + f"set(CMAKE_{language}_STANDARD {value}){end}" + text[lines[0].start():]
    write_text(path, text)


def legacy(profiles: str, native: str) -> Optional[Standards]:
    """What an older project's native profile sets for everything."""
    text = read_text(os.path.join(profiles, native)) or ""
    cxx = setting(text, "cppstd", False)
    c = setting(text, "cstd", False)
    if cxx is None and c is None:
        return None
    return Standards((cxx or DEFAULT_CXX).replace("gnu", ""), (c or DEFAULT_C).replace("gnu", ""))


def current(root: str, profiles: str, native: str) -> Tuple[Standards, str]:
    """The standards and where they came from."""
    found = from_profile(os.path.join(profiles, PROFILE_NAME))
    if found:
        return found, "profile"
    found = legacy(profiles, native)
    if found:
        return found, "native"
    found = from_cmake(root)
    if found:
        return found, "cmake"
    return Standards(DEFAULT_CXX, DEFAULT_C), "default"


def set_cmake(root: str, wanted: Standards) -> bool:
    """Rewrites pk_project_setup()'s CXX_STANDARD and C_STANDARD; False when
    CMakeLists.txt has no pk_project_setup() call."""
    path = os.path.join(root, "CMakeLists.txt")
    text = read_text(path, newline="")
    match = SETUP.search(text or "")
    if text is None or not match:
        return False
    args = match.group(1)
    for key, value in (("CXX_STANDARD", wanted.cxx), ("C_STANDARD", wanted.c)):
        if re.search(rf"\b{key}\s+\w+", args):
            args = re.sub(rf"\b({key}\s+)\w+", lambda m, v=value: m.group(1) + v, args, count=1)
        else:
            args = f"{args.rstrip()} {key} {value}".lstrip()
    write_text(path, text[:match.start(1)] + args + text[match.end(1):])
    return True


def adopt(path: str) -> bool:
    """Makes a profile include the standards profile and drops the project
    standards it sets itself. Native profiles lose their plain compiler.cppstd
    and compiler.cstd (dependencies then take the default profile's), cross
    and CI profiles only their '&:' lines."""
    text = read_text(path)
    if text is None or INCLUDE in text:
        return False
    native = re.search(r"^[ \t]*include\(default\)", text, re.MULTILINE) is not None
    lines = []
    for line in text.splitlines(True):
        bare = line.strip()
        if re.match(r"&:compiler\.(cppstd|cstd)\s*=", bare):
            continue
        if native and re.match(r"compiler\.(cppstd|cstd)\s*=", bare):
            continue
        lines.append(line)
    text = "".join(lines)
    if native:
        text = re.sub(r"^([ \t]*include\(default\)[ \t]*\r?\n)", lambda m: m.group(1) + INCLUDE + "\n", text,
                      count=1, flags=re.MULTILINE)
    else:
        first = re.search(r"^\[", text, re.MULTILINE)
        at = first.start() if first else len(text)
        text = text[:at] + INCLUDE + "\n\n" + text[at:]
    write_text(path, text)
    return True


def profile_text(text: Optional[str], wanted: Standards) -> str:
    """profiles/standards with other standards in it, and every other line of it as it was."""
    for name, value in (("cppstd", wanted.cxx), ("cstd", wanted.c)):
        text, found = re.subn(rf"^([ \t]*&:compiler\.{name}[ \t]*=[ \t]*)\S+", rf"\g<1>{value}", text or "",
                              flags=re.MULTILINE)
        if not found:
            return PROFILE.format(cxx=wanted.cxx, c=wanted.c)
    return text


def profiles_to_adopt(profiles: str) -> List[str]:
    """Profiles that set the project's standards themselves: every profile
    but this one that is a Conan profile with a [settings] section."""
    found = []
    try:
        names = sorted(os.listdir(profiles))
    except OSError:
        return found
    for name in names:
        path = os.path.join(profiles, name)
        if name == PROFILE_NAME or name.startswith(".") or not os.path.isfile(path):
            continue
        text = read_text(path) or ""
        if "[settings]" in text and INCLUDE not in text:
            found.append(name)
    return found


def write(root: str, profiles: str, wanted: Standards) -> List[str]:
    """Writes the standards everywhere; returns what changed."""
    check(wanted.cxx, wanted.c)
    changed = []
    path = os.path.join(profiles, PROFILE_NAME)
    text = profile_text(read_text(path), wanted)
    if read_text(path) != text:
        os.makedirs(profiles, exist_ok=True)
        write_text(path, text)
        changed.append(path)
    for name in profiles_to_adopt(profiles):
        if adopt(os.path.join(profiles, name)):
            changed.append(os.path.join(profiles, name))
    before = read_text(os.path.join(root, "CMakeLists.txt"))
    if set_cmake(root, wanted) and read_text(os.path.join(root, "CMakeLists.txt")) != before:
        changed.append(os.path.join(root, "CMakeLists.txt"))
    return changed


def disagreement(root: str, profiles: str) -> Optional[str]:
    """Why the profile and CMakeLists.txt disagree, or None when they don't."""
    profile = from_profile(os.path.join(profiles, PROFILE_NAME))
    cmake = from_cmake(root)
    if not profile or not cmake or profile == cmake:
        return None
    return (f"profiles say C++{profile.cxx} / C{profile.c}, pk_project_setup() says "
            f"C++{cmake.cxx} / C{cmake.c} (the profile wins when Conan configures)")


# The oldest compiler CMake can ask for each standard with (its compile
# features); newer standards also need a compiler that has their features.
MINIMUMS = {
    "gcc": {"cxx": {"17": 7, "20": 8, "23": 11, "26": 14}, "c": {"99": 4, "11": 5, "17": 8, "23": 9}},
    "clang": {"cxx": {"17": 5, "20": 5, "23": 12, "26": 17}, "c": {"99": 4, "11": 4, "17": 7, "23": 9}},
    "apple-clang": {"cxx": {"17": 10, "20": 10, "23": 13, "26": 16}, "c": {"99": 4, "11": 4, "17": 11, "23": 11}},
}


def compiler_too_old(kind: str, major: int, wanted: Standards) -> List[str]:
    """What this compiler version can't build, e.g. ['C++26 needs gcc 14']."""
    table = MINIMUMS.get(kind)
    if table is None:
        return []
    short = []
    for language, label, value in (("cxx", "C++", wanted.cxx), ("c", "C", wanted.c)):
        need = table[language].get(value)
        if need is not None and major < need:
            short.append(f"{label}{value} needs {kind} {need}+")
    return short


def newest_for(kind: str, major: int, wanted: Standards) -> Standards:
    """The wanted standards, lowered to what this compiler version can take."""
    table = MINIMUMS.get(kind)
    if table is None:
        return wanted

    def pick(language: str, value: str, order: Tuple[str, ...]) -> str:
        fits = [item for item in order if table[language].get(item, 0) <= major]
        if not fits or table[language].get(value, 0) <= major:
            return value
        return fits[-1] if order.index(fits[-1]) < order.index(value) else value

    return Standards(pick("cxx", wanted.cxx, CXX_STANDARDS), pick("c", wanted.c, C_STANDARDS))


# What Conan's settings have no value for, per compiler kind: Conan's msvc
# takes C++14 to 23 and C11 or C17; its intel-cc C++ up to 23 (and no C
# standard at all, which pk leaves out for it).
NOT_IN_CONAN = {
    "msvc": {"cxx": ("26",), "c": ("99", "23")},
    "intel": {"cxx": ("26",), "c": ()},
    "intel-cl": {"cxx": ("26",), "c": ()},
}


def unsupported(kind: str, wanted: Standards) -> List[str]:
    """What a compiler kind can't take through Conan, e.g. ['C23 (msvc: C11, C17)']."""
    table = NOT_IN_CONAN.get(kind)
    if table is None:
        return []
    short = []
    for language, label, value, order in (("cxx", "C++", wanted.cxx, CXX_STANDARDS), ("c", "C", wanted.c, C_STANDARDS)):
        if value in table[language]:
            takes = ", ".join(f"{label}{item}" for item in order if item not in table[language])
            short.append(f"{label}{value} ({kind} takes {takes})")
    return short


def fitting(kind: str, wanted: Standards) -> Standards:
    """The wanted standards moved to the nearest ones the kind takes."""
    table = NOT_IN_CONAN.get(kind)
    if table is None:
        return wanted

    def pick(language: str, value: str, order: Tuple[str, ...]) -> str:
        if value not in table[language]:
            return value
        allowed = [item for item in order if item not in table[language]]
        lower = [item for item in allowed if order.index(item) < order.index(value)]
        return lower[-1] if lower else allowed[0]

    return Standards(pick("cxx", wanted.cxx, CXX_STANDARDS), pick("c", wanted.c, C_STANDARDS))
