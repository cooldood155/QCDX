"""The code 'pk new' and 'pk add' start a library, an application or a test
with, in C++ and in C. The template's own sample is the C++ library here
(tests/test_kinds.py compares the two).
"""

from __future__ import annotations

import re
from typing import Dict, NamedTuple

LANGS = ("c++", "c")
EXTS = {"c++": ("hpp", "cpp"), "c": ("h", "c")}
MODULE_EXT = "cppm"


def imported(text: str, module: str) -> str:
    """A sample that includes the library's header, with its module instead: an
    import comes after every #include."""
    text = re.sub(r"#include <@NAME@/@HEADER@>\n\n?", "", text, count=1)
    last = [found.end() for found in re.finditer(r"^#include [^\n]*\n", text, re.MULTILINE)][-1:]
    line = f"import {module};\n"
    return f"{text[:last[0]]}\n{line}{text[last[0]:]}" if last else f"{line}\n{text}"


class Library(NamedTuple):
    """How a library's sample is called in code."""
    name: str     # my-lib: its folders, #include <my-lib/core.hpp>, its target
    space: str    # the C++ namespace
    word: str     # my_lib: what a C function's name starts with, and in capitals a macro's
    lang: str
    project: str  # the project's word: PROJECT_VERSION_STRING is the version in every library
    module: str = ""  # the C++ module it is imported as, when that is how, instead of with a header

    @property
    def header(self) -> str:
        return f"core.{MODULE_EXT if self.module else EXTS[self.lang][0]}"

    @property
    def source(self) -> str:
        return f"core.{EXTS[self.lang][1]}"

    @property
    def call(self) -> str:
        """What gives the version."""
        return f"{self.space}::version()" if self.lang == "c++" else f"{self.word}_version()"

    def fill(self, text: str) -> str:
        if self.module:
            text = imported(text, self.module)
        words: Dict[str, str] = {
            "NAME": self.name, "SPACE": self.space, "WORD": self.word, "UPPER": self.word.upper(),
            "PROJECT": self.project.upper(), "HEADER": self.header, "CALL": self.call}
        for key, value in words.items():
            text = text.replace(f"@{key}@", value)
        return text


HEADERS = {
    "c++": """\
#pragma once

#include <@NAME@/export.hpp>

namespace @SPACE@ {

[[nodiscard]] @UPPER@_EXPORT const char *version() noexcept;

} // namespace @SPACE@
""",
    "c": """\
#pragma once

#include <@NAME@/export.h>

#ifdef __cplusplus
extern "C" {
#endif

@UPPER@_EXPORT const char *@WORD@_version(void);

#ifdef __cplusplus
}
#endif
"""}

SOURCES = {
    "c++": """\
#include <@NAME@/@HEADER@>

#ifndef @PROJECT@_VERSION_STRING
#  define @PROJECT@_VERSION_STRING "0.0.0"
#endif

namespace @SPACE@ {

const char *version() noexcept {
    return @PROJECT@_VERSION_STRING;
}

} // namespace @SPACE@
""",
    "c": """\
#include <@NAME@/@HEADER@>

#ifndef @PROJECT@_VERSION_STRING
#  define @PROJECT@_VERSION_STRING "0.0.0"
#endif

const char *@WORD@_version(void) {
    return @PROJECT@_VERSION_STRING;
}
"""}

# The same as a C++ module: its interface, and its source
MODULE = """\
module;

#include <@NAME@/export.hpp>

export module @WORD@;

export namespace @SPACE@ {

[[nodiscard]] @UPPER@_EXPORT const char *version() noexcept;

} // namespace @SPACE@
"""
MODULE_SOURCE = """\
module;

#ifndef @PROJECT@_VERSION_STRING
#  define @PROJECT@_VERSION_STRING "0.0.0"
#endif

module @WORD@;

namespace @SPACE@ {

const char *version() noexcept {
    return @PROJECT@_VERSION_STRING;
}

} // namespace @SPACE@
"""
# ... and of an application alone
MODULE_ALONE = """\
module;

#ifndef @PROJECT@_VERSION_STRING
#  define @PROJECT@_VERSION_STRING "0.0.0"
#endif

export module @WORD@;

export namespace @SPACE@ {

[[nodiscard]] constexpr const char *version() noexcept {
    return @PROJECT@_VERSION_STRING;
}

} // namespace @SPACE@
"""

# A library that is only headers has its version from the header CMake writes
# (pk_create_library(... VERSION_HEADER))
HEADERS_ONLY = {
    "c++": """\
#pragma once

#include <@NAME@/version.hpp>

namespace @SPACE@ {

[[nodiscard]] constexpr const char *version() noexcept {
    return @UPPER@_VERSION_STRING;
}

} // namespace @SPACE@
""",
    "c": """\
#pragma once

#include <@NAME@/version.h>

static inline const char *@WORD@_version(void) {
    return @UPPER@_VERSION_STRING;
}
"""}

# An application with the library, and one without any
APPS = {
    "c++": """\
#include <@NAME@/@HEADER@>

#include <iostream>

int main() {
    std::cout << "@APP@ " << @CALL@ << '\\n';
    return 0;
}
""",
    "c": """\
#include <@NAME@/@HEADER@>

#include <stdio.h>

int main(void) {
    printf("@APP@ %s\\n", @CALL@);
    return 0;
}
"""}
APPS_ALONE = {
    "c++": """\
#include <iostream>

#ifndef @PROJECT@_VERSION_STRING
#  define @PROJECT@_VERSION_STRING "0.0.0"
#endif

int main() {
    std::cout << "@APP@ " << @PROJECT@_VERSION_STRING << '\\n';
    return 0;
}
""",
    "c": """\
#include <stdio.h>

#ifndef @PROJECT@_VERSION_STRING
#  define @PROJECT@_VERSION_STRING "0.0.0"
#endif

int main(void) {
    printf("@APP@ %s\\n", @PROJECT@_VERSION_STRING);
    return 0;
}
"""}

# A program that only sees what is installed ('pk stage' and 'pk verify')
CONSUMER = """\
#include <cstdio>

#include <@NAME@/@HEADER@>

int main() {
    std::printf("%s\\n", @CALL@);
    return 0;
}
"""

# By test framework, for C++ and C libraries; without one a C library has a test in C
TESTS = {
    "catch2": """\
#include <catch2/catch_test_macros.hpp>

#include <@NAME@/@HEADER@>

#include <string_view>

TEST_CASE("@NAME@ reports a version string", "[core]") {
    const std::string_view version{@CALL@};
    REQUIRE_FALSE(version.empty());
}
""",
    "gtest": """\
#include <gtest/gtest.h>

#include <@NAME@/@HEADER@>

#include <string_view>

TEST(core, reports_a_version_string) {
    const std::string_view version{@CALL@};
    EXPECT_FALSE(version.empty());
}
""",
    "doctest": """\
// One test source per executable defines this: doctest's main().
#define DOCTEST_CONFIG_IMPLEMENT_WITH_MAIN
#include <doctest/doctest.h>

#include <@NAME@/@HEADER@>

#include <string_view>

TEST_CASE("@NAME@ reports a version string") {
    const std::string_view version{@CALL@};
    CHECK_FALSE(version.empty());
}
""",
    "boost": """\
#define BOOST_TEST_MODULE @WORD@
#include <boost/test/included/unit_test.hpp>

#include <@NAME@/@HEADER@>

#include <string_view>

BOOST_AUTO_TEST_CASE(reports_a_version_string) {
    const std::string_view version{@CALL@};
    BOOST_TEST(!version.empty());
}
""",
    "none": """\
#include <@NAME@/@HEADER@>

#include <cstdio>
#include <string_view>

// A plain test: it passes when main() returns 0.
int main() {
    const std::string_view version{@CALL@};
    if (version.empty()) {
        std::puts("@CALL@ is empty");
        return 1;
    }
    return 0;
}
"""}
C_TEST = """\
#include <@NAME@/@HEADER@>

#include <stdio.h>

/* A plain test: it passes when main() returns 0. */
int main(void) {
    if (@CALL@[0] == '\\0') {
        puts("@CALL@ is empty");
        return 1;
    }
    return 0;
}
"""


def header(library: Library, only: bool = False) -> str:
    return library._replace(module="").fill(MODULE if library.module else (HEADERS_ONLY if only else HEADERS)[
        library.lang])


def source(library: Library) -> str:
    return library._replace(module="").fill(MODULE_SOURCE if library.module else SOURCES[library.lang])


def alone(library: Library) -> str:
    """The module of an application without a library."""
    return library._replace(module="").fill(MODULE_ALONE)


def app(library: Library, name: str, alone: bool = False, lang: str = "") -> str:
    """An application in `lang`, else in the library's language."""
    return library.fill((APPS_ALONE if alone and not library.module else APPS)[lang or library.lang].replace(
        "@APP@", name))


def consumer(library: Library) -> str:
    return library.fill(CONSUMER)


def test(library: Library, framework: str) -> str:
    return library.fill(C_TEST if framework == "none" and library.lang == "c" else TESTS[framework])


def test_file(library: Library, framework: str) -> str:
    return "tests_core.c" if framework == "none" and library.lang == "c" else "tests_core.cpp"


FUZZ_TESTS = {
    "c++": """\
#include <cstddef>
#include <cstdint>
#include <string>

@INCLUDE@

// Called with one input after the other: 'pk fuzz' looks for ones that reach new code, or break it, and 'pk test'
// runs those in corpus/@STEM@/. Give data to the function that has to stand anything.
extern "C" int LLVMFuzzerTestOneInput(const std::uint8_t* data, std::size_t size);

int LLVMFuzzerTestOneInput(const std::uint8_t* data, std::size_t size) {
    const std::string text(data, data + size);
    static_cast<void>(text);  // parse(text);
    return 0;
}
""",
    "c": """\
#include <stddef.h>
#include <stdint.h>

@INCLUDE@

/* Called with one input after the other: 'pk fuzz' looks for ones that reach new code, or break it, and 'pk test'
 * runs those in corpus/@STEM@/. Give data to the function that has to stand anything. */
int LLVMFuzzerTestOneInput(const uint8_t* data, size_t size);

int LLVMFuzzerTestOneInput(const uint8_t* data, size_t size) {
    (void)data; /* parse(data, size); */
    (void)size;
    return 0;
}
"""}


def fuzz_test(include: str, lang: str, stem: str) -> str:
    return FUZZ_TESTS[lang].replace("@STEM@", stem).replace("@INCLUDE@", comment(include, lang == "c"))


# By what measures them (TestCreator.cmake); with a main() of its own it can be C
BENCHMARKS = {
    "benchmark": """\
#include <benchmark/benchmark.h>

@INCLUDE@

// What is in the loop is measured: 'pk bench' runs it until the time of one turn is known.
static void @FUNCTION@(benchmark::State& state) {
    for (auto _ : state) {
        benchmark::DoNotOptimize(@CALL@);
    }
}
BENCHMARK(@FUNCTION@);
""",
    "catch2": """\
#include <catch2/benchmark/catch_benchmark.hpp>
#include <catch2/catch_test_macros.hpp>

@INCLUDE@

// What is in a BENCHMARK is measured: 'pk bench' runs it until the time of one turn is known.
TEST_CASE("@FUNCTION@") {
    BENCHMARK("@SHOWN@") {
        return @CALL@;
    };
}
""",
    "none": """\
@INCLUDE@

/* 'pk bench' takes the time of the whole program, so it has to do the same work every time. */
int main(void) {
    unsigned long sum = 0;
    for (unsigned long i = 0; i < 10000000; i++) {
        sum += @CALL@;
    }
    return sum == 0;
}
"""}


def benchmark(library: Library, known: bool, include: str, kind: str, name: str) -> str:
    """A benchmark of the library's version(), when that is `known`, else of nothing yet."""
    function = f"measure_{re.sub(r'[^A-Za-z0-9_]', '_', name)}"
    call = library.call if known else {"benchmark": "state.iterations()", "catch2": "1 + 1", "none": "1"}[kind]
    if known and kind == "none":
        call = f"(unsigned char){call}[0]"
    text = BENCHMARKS[kind].replace("@FUNCTION@", function).replace("@SHOWN@", library.call if known else name)
    return text.replace("@CALL@", call).replace("@INCLUDE@", comment(include, kind == "none"))


def comment(include: str, plain: bool) -> str:
    """An #include, or the // line in the place of one, which C had not always."""
    return include.replace("//", "/*") + " */" if plain and include.startswith("//") else include


# 'pk add test' for a library whose code pk doesn't know: its first header
# compiles, and the test is there to be written
EMPTY_TESTS = {
    "catch2": """\
#include <catch2/catch_test_macros.hpp>

@INCLUDE@

TEST_CASE("@NAME@ is used by a test", "[@NAME@]") {
    SUCCEED("its header compiles");
}
""",
    "gtest": """\
#include <gtest/gtest.h>

@INCLUDE@

TEST(@WORD@, is_used_by_a_test) {
    SUCCEED() << "its header compiles";
}
""",
    "doctest": """\
// One test source per executable defines this: doctest's main().
#define DOCTEST_CONFIG_IMPLEMENT_WITH_MAIN
#include <doctest/doctest.h>

@INCLUDE@

TEST_CASE("@NAME@ is used by a test") {
    CHECK(true);
}
""",
    "boost": """\
#define BOOST_TEST_MODULE @WORD@
#include <boost/test/included/unit_test.hpp>

@INCLUDE@

BOOST_AUTO_TEST_CASE(is_used_by_a_test) {
    BOOST_TEST(true);
}
""",
    "none": """\
@INCLUDE@

// A plain test: it passes when main() returns 0.
int main() {
    return 0;
}
"""}


def file_header(space: str, word: str, name: str, lang: str, export: str, inline: bool) -> str:
    """'pk add class' (`name` is the class) and 'pk add file' (no name; in C
    the function it starts with, whose sources can't be empty): the header.
    `export` is the generated one a compiled library's users need."""
    text = "#pragma once\n\n" + (f"#include <{export}>\n\n" if export else "")
    if lang == "c":
        function = f"static inline void {name}(void) {{\n}}" if inline else \
            f"{f'{word.upper()}_EXPORT ' if export else ''}void {name}(void);"
        return text + f'#ifdef __cplusplus\nextern "C" {{\n#endif\n\n{function}\n\n#ifdef __cplusplus\n}}\n#endif\n'
    text += f"namespace {space} {{\n\n"
    if name:
        text += f"class {f'{word.upper()}_EXPORT ' if export else ''}{name} {{\npublic:\n" \
                f"    {name}(){' = default' if inline else ''};\n}};\n\n"
    return text + f"}} // namespace {space}\n"


def module_interface(module: str, space: str, export: str) -> str:
    """'pk add module': the interface, with the export header a compiled library's users need."""
    head = f"module;\n\n#include <{export}>\n\n" if export else ""
    return f"{head}export module {module};\n\nexport namespace {space} {{\n\n}} // namespace {space}\n"


def module_source(module: str, space: str) -> str:
    """... and the source of what it declares."""
    return f"module {module};\n\nnamespace {space} {{\n\n}} // namespace {space}\n"


def file_source(include: str, space: str, name: str, lang: str) -> str:
    """... and the source."""
    if lang == "c":
        return f"#include {include}\n\nvoid {name}(void) {{\n}}\n"
    body = f"{name}::{name}() = default;\n\n" if name else ""
    return f"#include {include}\n\nnamespace {space} {{\n\n{body}}} // namespace {space}\n"
