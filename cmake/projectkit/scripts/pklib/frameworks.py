"""The test framework of a new project: 'pk new --tests=FRAMEWORK'.

    catch2   Catch2 3 (the default)
    gtest    GoogleTest
    doctest  doctest
    boost    Boost.Test, header-only ('included' variant)
    none     plain test executables: a test passes when main() returns 0,
             and the project needs no test package at all

It sets the framework's package in deps.json (and drops Catch2's), the
FRAMEWORK of pk_create_test() in tests/CMakeLists.txt, and the sample test.
A conan.lock that doesn't pin the new package yet is extended by the first
'pk build' (pk dep lock). pk_create_test() finds the package and includes
its CMake module itself.
"""

from __future__ import annotations

import json
import os
import re
from typing import Dict

FRAMEWORKS = ("catch2", "gtest", "doctest", "boost", "none")
DEFAULT = "catch2"

PACKAGES: Dict[str, Dict[str, object]] = {
    "catch2": {
        "ref": "catch2/[>=3.7.1 <4]", "kind": "test",
        "cmake": {"package": "Catch2", "version": "3", "targets": ["Catch2::Catch2WithMain"],
                  "extra_targets": ["Catch2::Catch2"]},
        "notes": "Unit tests; auto linked by the CMake command 'pk_create_test'.",
    },
    "gtest": {
        "ref": "gtest/[>=1.14 <2]", "kind": "test",
        "cmake": {"package": "GTest", "targets": ["GTest::gtest_main"],
                  "extra_targets": ["GTest::gtest", "GTest::gmock", "GTest::gmock_main"]},
        "notes": "Unit tests (GoogleTest); auto linked by the CMake command 'pk_create_test'.",
    },
    "doctest": {
        "ref": "doctest/[>=2.4.11 <3]", "kind": "test",
        "cmake": {"package": "doctest", "targets": ["doctest::doctest"]},
        "notes": "Unit tests (doctest); auto linked by the CMake command 'pk_create_test'.",
    },
    "boost": {
        "ref": "boost/[>=1.83 <2]", "kind": "test",
        "options": {"header_only": "True"},
        "cmake": {"package": "Boost", "targets": ["Boost::headers"]},
        "notes": "Unit tests (Boost.Test, header-only); auto linked by the CMake command 'pk_create_test'.",
    },
}

SAMPLES = {
    "catch2": """\
#include <catch2/catch_test_macros.hpp>

#include <{name}/core.hpp>

#include <string_view>

TEST_CASE("{name} reports a version string", "[core]") {{
    const std::string_view version{{{name}::version()}};
    REQUIRE_FALSE(version.empty());
}}
""",
    "gtest": """\
#include <gtest/gtest.h>

#include <{name}/core.hpp>

#include <string_view>

TEST(core, reports_a_version_string) {{
    const std::string_view version{{{name}::version()}};
    EXPECT_FALSE(version.empty());
}}
""",
    "doctest": """\
// One test source per executable defines this: doctest's main().
#define DOCTEST_CONFIG_IMPLEMENT_WITH_MAIN
#include <doctest/doctest.h>

#include <{name}/core.hpp>

#include <string_view>

TEST_CASE("{name} reports a version string") {{
    const std::string_view version{{{name}::version()}};
    CHECK_FALSE(version.empty());
}}
""",
    "boost": """\
#define BOOST_TEST_MODULE {name}
#include <boost/test/included/unit_test.hpp>

#include <{name}/core.hpp>

#include <string_view>

BOOST_AUTO_TEST_CASE(reports_a_version_string) {{
    const std::string_view version{{{name}::version()}};
    BOOST_TEST(!version.empty());
}}
""",
    "none": """\
#include <{name}/core.hpp>

#include <cstdio>
#include <string_view>

// A plain test: it passes when main() returns 0.
int main() {{
    const std::string_view version{{{name}::version()}};
    if (version.empty()) {{
        std::puts("{name}::version() is empty");
        return 1;
    }}
    return 0;
}}
""",
}


class FrameworkError(Exception):
    pass


def read_text(path: str) -> str:
    with open(path, encoding="utf-8", errors="surrogateescape") as file:
        return file.read()


def write_text(path: str, text: str) -> None:
    with open(path, "w", encoding="utf-8", errors="surrogateescape", newline="\n") as file:
        file.write(text)


def apply(root: str, name: str, framework: str) -> None:
    """A freshly made (classic tree) project gets `framework`."""
    if framework not in FRAMEWORKS:
        raise FrameworkError(f"'{framework}' is not one of {', '.join(FRAMEWORKS)}")
    if framework == DEFAULT:
        return

    deps_path = os.path.join(root, "deps.json")
    data = json.loads(read_text(deps_path))
    packages = data.setdefault("packages", {})
    packages.pop("catch2", None)
    if framework in PACKAGES:
        packages[framework] = json.loads(json.dumps(PACKAGES[framework]))
    data["packages"] = dict(sorted(packages.items()))
    write_text(deps_path, json.dumps(data, indent=2) + "\n")

    lock_path = os.path.join(root, "conan.lock")
    if os.path.isfile(lock_path):
        lock = json.loads(read_text(lock_path))
        lock["requires"] = [ref for ref in lock.get("requires", []) if not ref.startswith("catch2/")]
        write_text(lock_path, json.dumps(lock, indent=4) + "\n")

    tests = os.path.join(root, "tests")
    cmake = os.path.join(tests, "CMakeLists.txt")
    if os.path.isfile(cmake):
        text = read_text(cmake)
        text = re.sub(r"^pk_deps_find\(catch2\)\n|^include\(Catch\)\n", "", text, flags=re.MULTILINE).lstrip("\n")
        text = re.sub(rf"pk_create_test\(NAME {re.escape(name)}\b", f"pk_create_test(NAME {name} FRAMEWORK {framework}",
                      text, count=1)
        write_text(cmake, text)
    sample = os.path.join(tests, name, "tests_core.cpp")
    if os.path.isfile(sample):
        write_text(sample, SAMPLES[framework].format(name=name))
