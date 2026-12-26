"""What a new project is made of: 'pk new --kind=KIND', and in which language.

    full         a library, an application, tests and a build-time tool
    library      no application
    header-only  a library that is only headers, and its tests
    app          an application, no library and no tests

It writes the sample and what the recipe says of it. The parts a kind has none
of (OMIT) are left out with the tree, which takes them out of the CMake files
too; 'pk add' brings one back.
"""

from __future__ import annotations

import os
import re
import shutil

KINDS = {
    "full": "a library, an application, tests and a build-time tool",
    "library": "a library and its tests",
    "header-only": "a library that is only headers, and its tests",
    "app": "an application, nothing else",
}
DEFAULT = "full"
OMIT = {"full": (), "library": ("apps",), "header-only": ("apps", "sources"),
        "app": ("headers", "sources", "tests")}

# The recipe of a package without a compiled library
OPTIONS = re.compile(r"^  options = \{.*?^  \}\n  default_options = \{.*?^  \}\n\n", re.DOTALL | re.MULTILINE)
CONFIG_OPTIONS = re.compile(r"^  def config_options\(self\):\n.*?\n\n", re.DOTALL | re.MULTILINE)
SHARED = re.compile(r"^    if self\.options\.shared:\n      self\.options\.rm_safe\(\"fPIC\"\)\n", re.MULTILINE)
PACKAGE_INFO = re.compile(r"^  def package_info\(self\):\n.*?\n\n", re.DOTALL | re.MULTILINE)
RECIPES = {
    "header-only": ("header-library", """\
  def package_id(self):
    self.info.clear()  # headers are the same for every compiler and system

  def package_info(self):
    self.cpp_info.set_property("cmake_file_name", "{name}")
    self.cpp_info.set_property("cmake_target_name", "{name}::{name}")
    self.cpp_info.bindirs = []
    self.cpp_info.libdirs = []

"""),
    "app": ("application", """\
  def package_info(self):
    self.cpp_info.includedirs = []
    self.cpp_info.libdirs = []

"""),
}


def read(path: str) -> str:
    with open(path, encoding="utf-8", errors="surrogateescape") as file:
        return file.read()


def write(path: str, text: str) -> None:
    with open(path, "w", encoding="utf-8", errors="surrogateescape", newline="\n") as file:
        file.write(text)


def recipe(text: str, name: str, kind: str) -> str:
    """conanfile.py for a package without a compiled library."""
    package_type, info = RECIPES[kind]
    text = text.replace('package_type = "library"', f'package_type = "{package_type}"', 1)
    for pattern in (OPTIONS, CONFIG_OPTIONS, SHARED):
        text = pattern.sub("", text, count=1)
    return PACKAGE_INFO.sub(lambda _match: info.format(name=name), text, count=1)


def apply(root: str, samples, library, kind: str, framework: str) -> None:
    """A freshly made (classic tree) project becomes one of this kind, with
    the samples (samples.py) of `library`."""
    name = library.name

    def path(*parts: str) -> str:
        return os.path.join(root, *parts)

    for file in (("include", name, "core.hpp"), ("src", name, "core.cpp"), ("apps", name, "main.cpp"),
                 ("tests", name, "tests_core.cpp")):
        os.remove(path(*file))
    if kind == "app":
        for folder in ("include", "tests", "src"):
            shutil.rmtree(path(folder, name))
        cmake = read(path("apps", "CMakeLists.txt"))
        write(path("apps", "CMakeLists.txt"), cmake.replace(f"\n  LINK_PRIVATE {name}::{name})", ")", 1))
        # nothing to install a library's package from, and nothing to build against it
        os.remove(path("cmake", f"{name}Config.cmake.in"))
        shutil.rmtree(path("scripts", "helpers", "verify"))
        if library.module:
            write(path("apps", name, library.header), samples.alone(library))
    else:
        write(path("include", name, library.header), samples.header(library, only=kind == "header-only"))
        if library.module:  # which is no header
            cmake = read(path("src", "CMakeLists.txt"))
            write(path("src", "CMakeLists.txt"), cmake.replace("\n  REQUIRE_PUBLIC_HEADERS)", ")", 1))
        write(path("tests", name, samples.test_file(library, framework)), samples.test(library, framework))
        write(path("scripts", "helpers", "verify", "consumer.cpp"), samples.consumer(library))
    write(path("apps", name, f"main.{samples.EXTS[library.lang][1]}"), samples.app(library, name, alone=kind == "app"))

    if kind == "header-only":
        shutil.rmtree(path("src", name))
        cmake = read(path("src", "CMakeLists.txt"))
        write(path("src", "CMakeLists.txt"), cmake.replace("  REQUIRE_SOURCES\n", "  VERSION_HEADER\n", 1))
        if library.lang == "c":
            write(path("src", "CMakeLists.txt"), read(path("src", "CMakeLists.txt")).replace(
                "  VERSION_HEADER\n", "  LANGUAGE C\n  VERSION_HEADER\n", 1))
    elif kind != "app":
        write(path("src", name, library.source), samples.source(library))
    if kind in RECIPES:
        write(path("conanfile.py"), recipe(read(path("conanfile.py")), name, kind))
