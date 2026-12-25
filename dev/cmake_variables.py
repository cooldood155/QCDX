"""The appendix of docs/QCDX_CMAKE_VARIABLES.md: every function of the kit with
its parameters, and the variables that only exist inside one of its calls.

    python dev/cmake_variables.py            what differs, and 1 when something does
    python dev/cmake_variables.py --write    write the two tables again

A function's variables are read from the commands that set one. Those a macro
leaves in the caller's scope have a section of their own in the page, written
by hand.
"""

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / "cmake" / "projectkit"
PAGE = ROOT / "docs" / "QCDX_CMAKE_VARIABLES.md"
FILES = ["Layout", "FileCollection", "ConanBuildDir", "ProjectSetup", "CompilerWarnings", "ProjectOptions",
         "StaticAnalysis", "Tooling", "HostTools", "Dependencies", "LibraryCreator", "AppPaths", "ApplicationCreator",
         "TestCreator", "ToolCreator", "Packaging"]
SCRIPT = KIT / "scripts" / "helpers" / "pk" / "presets.cmake"
TITLES = {"locals": ("## Function-local variables", "| File | Function | Locals |\n|------|----------|--------|\n"),
          "parameters": ("## Function parameters",
                         "| File | Function | Parameters |\n|------|----------|------------|\n")}

# Which argument of a command is the variable it sets, by its first word
STRING = {"REPLACE": 3, "TOUPPER": 2, "TOLOWER": 2, "STRIP": 2, "LENGTH": 2, "SUBSTRING": 4, "APPEND": 1, "PREPEND": 1,
          "CONCAT": 1, "JOIN": 2, "FIND": 3, "MAKE_C_IDENTIFIER": 2, "MD5": 1, "SHA256": 1, "REPEAT": 3, "HEX": 2,
          "CONFIGURE": 2, "JSON": 1, "GENEX_STRIP": 2, "TIMESTAMP": 1, "UUID": 1, "RANDOM": -1, "ASCII": -1}
LIST = {"APPEND": 1, "PREPEND": 1, "INSERT": 1, "REMOVE_ITEM": 1, "REMOVE_AT": 1, "REMOVE_DUPLICATES": 1, "FILTER": 1,
        "SORT": 1, "REVERSE": 1, "TRANSFORM": 1, "LENGTH": 2, "GET": -1, "FIND": 3, "JOIN": 3, "SUBLIST": 4,
        "POP_FRONT": 1, "POP_BACK": 1}
FILE = {"READ": 2, "STRINGS": 2, "GLOB": 1, "GLOB_RECURSE": 1, "RELATIVE_PATH": 1, "REAL_PATH": 2, "TO_CMAKE_PATH": 2,
        "TO_NATIVE_PATH": 2, "SHA256": 2, "SIZE": 2, "READ_SYMLINK": 2, "TIMESTAMP": 2}
NAMED = ("OUTPUT_VARIABLE", "ERROR_VARIABLE", "RESULT_VARIABLE", "RESULT")
WORD = re.compile(r'"((?:[^"\\]|\\.)*)"|([^\s()"]+)|([()])', re.DOTALL)


def without_comments(text: str) -> str:
    return re.sub(r'("(?:[^"\\]|\\.)*")|#[^\n]*', lambda match: match.group(1) or "", text)


def commands(text: str):
    """(name, words) of every command, in order."""
    for match in re.finditer(r"^[ \t]*(\w+)[ \t]*\(", text, re.MULTILINE):
        depth, words = 1, []
        for word in WORD.finditer(text, match.end()):
            if word.group(3):
                depth += 1 if word.group(3) == "(" else -1
                if not depth:
                    break
                continue
            words.append(word.group(1) if word.group(1) is not None else word.group(2))
        yield match.group(1).lower(), words


def functions():
    """{file: {function: (kind, parameters, text)}}, in the order of the files."""
    found = {}
    for path in [*(KIT / f"{name}.cmake" for name in FILES), SCRIPT]:
        text = without_comments(path.read_text(encoding="utf-8"))
        found[path.name] = {
            match.group(2): (match.group(1), match.group(3).split(), match.group(4))
            for match in re.finditer(r"^(function|macro)\((\w+)([^)]*)\)(.*?)^end\1\(", text, re.DOTALL | re.MULTILINE)}
    return found


def outputs(everything):
    """{function: the positions of its parameters that name a variable to set}."""
    found = {}
    for file in everything.values():
        for name, (_kind, parameters, text) in file.items():
            places = [index for index, parameter in enumerate(parameters)
                      if re.search(rf"^\s*set\(\s*\$\{{{parameter}\}}", text, re.MULTILINE)
                      or re.match(r"OUT(_|$)|out(_|$)", parameter)]
            if places:
                found[name] = places
    return found


def sets(text: str, own):
    """The variables a function's commands set, in their order."""
    found = []

    def add(name):
        if re.fullmatch(r"[A-Za-z_]\w*", name) and name not in found:
            found.append(name)
        elif re.fullmatch(r"(?:\w|\$\{\w+\})+", name) and "${" in name and not name.startswith("${"):
            shown = re.sub(r"\$\{(\w+)\}", lambda match: f"<{match.group(1)}>", name)
            if shown not in found:
                found.append(shown)

    for command, words in commands(text):
        first = words[0] if words else ""
        if command == "set" and "PARENT_SCOPE" not in words and "CACHE" not in words:
            add(first)
        elif command == "foreach":
            add(first)
        elif command == "string":
            place = {"MATCH": 3, "MATCHALL": 3, "REPLACE": 4}.get(words[1]) if first == "REGEX" else STRING.get(first)
            if place:
                add(words[place])
        elif command == "list" and first in LIST:
            add(words[LIST[first]])
        elif command == "file" and first in FILE and len(words) > FILE[first]:
            add(words[FILE[first]])
        elif command == "math":
            add(words[1])
        elif command in ("get_target_property", "get_property", "get_filename_component", "get_directory_property",
                         "get_cmake_property", "find_program", "find_file", "find_library", "get_source_file_property"):
            if command not in ("find_program", "find_file", "find_library") or "NO_CACHE" in words:
                add(first)
        elif command == "cmake_path" and "OUTPUT_VARIABLE" not in words and first in ("SET", "APPEND", "NORMAL_PATH"):
            add(words[1])
        elif command == "cmake_parse_arguments":
            add(f"{words[0]}_*")
            if f"{words[0]}_*" not in found:
                found.insert(0, f"{words[0]}_*")
        elif command in own:
            for index in own[command]:
                if index < len(words):
                    add(words[index])
        for index, word in enumerate(words[:-1]):
            if word in NAMED and not (command == "execute_process" and word == "RESULT"):
                add(words[index + 1])
    return found


def tables():
    everything = functions()
    own = outputs(everything)
    rows = {"locals": [], "parameters": []}
    for file, defined in everything.items():
        for name, (kind, parameters, text) in defined.items():
            if parameters:
                more = " (and `ARGN`)" if re.search(r"\$\{ARGN\}|\bARGN\b", text) else ""
                rows["parameters"].append((file, name, [f"`{parameter}`" for parameter in parameters], more))
            found = [each for each in sets(text, own) if each not in parameters]
            if found and kind == "function":
                rows["locals"].append((file, name, [f"`{each}`" for each in found], ""))
    texts = {}
    for key, (_title, head) in TITLES.items():
        texts[key] = head + "".join(f"| {file} | `{name}` | {', '.join(words)}{more} |\n"
                                    for file, name, words, more in rows[key])
    return texts


def updated(page: str) -> str:
    for key, text in tables().items():
        title, head = TITLES[key]
        start = page.index(head.split("\n", 1)[0], page.index(title + "\n"))
        end = page.index("\n\n", start) + 1
        page = page[:start] + text + page[end:]
    return page


def main() -> int:
    page = PAGE.read_text(encoding="utf-8")
    new = updated(page)
    if "--write" in sys.argv[1:]:
        PAGE.write_text(new, encoding="utf-8", newline="\n")
        print("up to date" if new == page else f"wrote {PAGE.relative_to(ROOT)}")
        return 0
    old_lines, new_lines = page.splitlines(), new.splitlines()
    for line in old_lines:
        if line not in new_lines:
            print("-", line)
    for line in new_lines:
        if line not in old_lines:
            print("+", line)
    return int(new != page)


if __name__ == "__main__":
    sys.exit(main())
