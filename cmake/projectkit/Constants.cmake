# What the modules' functions read. Every other module of the kit runs once
# per build (include_guard(GLOBAL)), which leaves its functions to every
# project of the build; a variable stays with the project that included the
# module first. So this one has no guard, and each include(ProjectKit) reads it.

# The project tree (Layout.cmake): every folder's classic place. A project's
# own .pk/tree.conf comes before these.
set(PK_TREE_DEFAULTS
  "kit=cmake/projectkit"
  "scripts=scripts"
  "helpers=scripts/helpers"
  "profiles=profiles"
  "toolchains=cmake/toolchains"
  "cmake=cmake"
  "headers=include"
  "sources=src"
  "apps=apps"
  "tests=tests"
  "tools=tools"
  "deps=deps.json"
  "lock=conan.lock"
  "recipe=conanfile.py")
set(PK_TREE_OMITTED "")

# What counts as code (FileCollection.cmake)
set(PK_SOURCE_EXTENSIONS c cc cpp cxx c++)
set(PK_HEADER_EXTENSIONS h hh hpp hxx h++ ipp tpp txx inl)
set(PK_MODULE_EXTENSIONS cppm ixx mpp ccm cxxm c++m)
set(PK_SOURCE_REGEX "\\.(c|cc|cpp|cxx|c\\+\\+)$")
set(PK_HEADER_REGEX "\\.(h|hh|hpp|hxx|h\\+\\+|ipp|tpp|txx|inl)$")
set(PK_MODULE_REGEX "\\.(cppm|ixx|mpp|ccm|cxxm|c\\+\\+m)$")
set(PK_CXX_HEADER_REGEX "\\.(hh|hpp|hxx|h\\+\\+|ipp|tpp|txx)$")

# deps.json (Dependencies.cmake)
set(PK_DEPS_KINDS requires test tool)
set(PK_DEPS_MANAGERS conan vcpkg fetch cpm xrepo system conda spack)
# The CPM.cmake and xrepo.cmake the cpm and xrepo managers use: a git tag and
# a commit, fetched once into the fetch cache. PK_CPM_FILE and
# PK_XREPO_CMAKE_FILE (cache variable or environment) use another file.
set(PK_CPM_TAG v0.43.2)
set(PK_XREPO_CMAKE_COMMIT e9577778eea020a59a9ececca04958ef905199cc)

# The test frameworks pk_create_test(FRAMEWORK ...) knows (TestCreator.cmake).
# For each: the deps.json package it comes from, the CMake module with its
# discovery command (none: one CTest test per executable), and what the test
# links.
#
#   catch2   Catch2 3      Catch          catch_discover_tests  Catch2::Catch2WithMain
#   gtest    GoogleTest    GoogleTest     gtest_discover_tests  GTest::gtest_main
#   doctest  doctest       doctest        doctest_discover_tests  doctest::doctest (one source
#                                                               defines DOCTEST_CONFIG_IMPLEMENT_WITH_MAIN)
#   boost    Boost.Test    -              -                     Boost::headers (the header-only
#                                                               'included' variant)
#   none     plain executables: a test passes when main() returns 0
set(PK_TEST_FRAMEWORKS catch2 gtest doctest boost none)
set(_PK_TEST_catch2_PACKAGE catch2)
set(_PK_TEST_catch2_MODULE Catch)
set(_PK_TEST_catch2_DISCOVER catch_discover_tests)
set(_PK_TEST_catch2_LINK Catch2::Catch2WithMain)
set(_PK_TEST_gtest_PACKAGE gtest)
set(_PK_TEST_gtest_MODULE GoogleTest)
set(_PK_TEST_gtest_DISCOVER gtest_discover_tests)
set(_PK_TEST_gtest_LINK GTest::gtest_main)
set(_PK_TEST_doctest_PACKAGE doctest)
set(_PK_TEST_doctest_MODULE doctest)
set(_PK_TEST_doctest_DISCOVER doctest_discover_tests)
set(_PK_TEST_doctest_LINK doctest::doctest)
set(_PK_TEST_boost_PACKAGE boost)
set(_PK_TEST_boost_MODULE "")
set(_PK_TEST_boost_DISCOVER "")
set(_PK_TEST_boost_LINK Boost::headers)
set(_PK_TEST_none_PACKAGE "")
set(_PK_TEST_none_MODULE "")
set(_PK_TEST_none_DISCOVER "")
set(_PK_TEST_none_LINK "")
