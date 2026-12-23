include_guard(GLOBAL)

# MinGW's runtime DLLs (libstdc++, libgcc, winpthread) are next to the
# compiler. Windows looks for DLLs through PATH, an old copy listed first by
# the shell will fail to load with 0xc0000139. MSVC and non-Windows platforms
# skip this!
function(pk_toolchain_dll_dirs out_var)
  set(dirs "")

  if(CMAKE_HOST_WIN32 AND WIN32 AND NOT MSVC)
    if(CMAKE_CXX_COMPILER)
      set(compiler "${CMAKE_CXX_COMPILER}")
    else()
      set(compiler "${CMAKE_C_COMPILER}")
    endif()

    if(compiler)
      get_filename_component(compiler_dir "${compiler}" DIRECTORY)
      list(APPEND dirs "${compiler_dir}")
    endif()
  endif()

  set(${out_var} "${dirs}" PARENT_SCOPE)
endfunction()

# The test frameworks pk_create_test(FRAMEWORK ...) knows. For each: the
# deps.json package it comes from, the CMake module with its discovery
# command (none: one CTest test per executable), and what the test links.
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

# Finds the framework's package (deps.json) and includes its CMake module,
# unless the caller already did (pk_deps_find(catch2) + include(Catch)).
macro(_pk_test_framework_setup name framework)
  if(NOT "${framework}" IN_LIST PK_TEST_FRAMEWORKS)
    string(JOIN ", " _pk_frameworks ${PK_TEST_FRAMEWORKS})
    message(FATAL_ERROR
      "pk_create_test (func): FRAMEWORK of '${name}' is '${framework}', expected one "
      "of: ${_pk_frameworks}.")
  endif()
  set(_pk_test_discover "${_PK_TEST_${framework}_DISCOVER}")
  set(_pk_test_link "${_PK_TEST_${framework}_LINK}")
  if(_pk_test_link AND NOT TARGET ${_pk_test_link})
    pk_deps_find(${_PK_TEST_${framework}_PACKAGE})
  endif()
  if(_pk_test_discover AND NOT COMMAND ${_pk_test_discover})
    include(${_PK_TEST_${framework}_MODULE})
  endif()
endmacro()

# PRIVATE_INCLUDES: directories (or files, meaning the directory they're in)
# the test may include from besides the library's public headers, usually the
# library's own private headers. Relative paths are tried against the calling
# CMakeLists.txt's directory first, then the project root.
function(_pk_test_private_includes OUT_VAR name)
  set(dirs "")
  foreach(item IN LISTS ARGN)
    set(found "")
    if(IS_ABSOLUTE "${item}")
      set(candidates "${item}")
    else()
      set(candidates "${CMAKE_CURRENT_SOURCE_DIR}/${item}" "${PROJECT_SOURCE_DIR}/${item}")
    endif()
    foreach(candidate IN LISTS candidates)
      if(EXISTS "${candidate}")
        set(found "${candidate}")
        break()
      endif()
    endforeach()
    if(NOT found)
      message(FATAL_ERROR
        "pk_create_test (func): PRIVATE_INCLUDES of '${name}': '${item}' is not a "
        "directory or file (looked in '${CMAKE_CURRENT_SOURCE_DIR}' and "
        "'${PROJECT_SOURCE_DIR}').")
    endif()
    if(NOT IS_DIRECTORY "${found}")
      cmake_path(GET found PARENT_PATH found)
    endif()
    cmake_path(NORMAL_PATH found)
    list(APPEND dirs "${found}")
  endforeach()
  list(REMOVE_DUPLICATES dirs)
  set(${OUT_VAR} "${dirs}" PARENT_SCOPE)
endfunction()

# Registers a test executable with CTest the framework's way. The MinGW
# runtime DLL folders (dll_dirs) go first on PATH: Catch2's discovery takes
# DL_PATHS, every other test gets ENVIRONMENT_MODIFICATION; GoogleTest and
# doctest discover their cases by running the executable, which can't be
# given that PATH, so with MinGW they're one CTest test per executable.
function(_pk_test_register target framework label dll_dirs)
  set(path_fix "")
  foreach(dir IN LISTS dll_dirs)
    list(APPEND path_fix "PATH=path_list_prepend:${dir}")
  endforeach()

  if(framework STREQUAL "catch2")
    set(dl_paths "")
    if(dll_dirs)
      set(dl_paths DL_PATHS ${dll_dirs})
    endif()
    catch_discover_tests(${target}
      TEST_PREFIX "${target}: "
      PROPERTIES LABELS "${label}"
      DISCOVERY_MODE PRE_TEST
      ${dl_paths})
  elseif(framework STREQUAL "gtest" AND NOT dll_dirs)
    gtest_discover_tests(${target}
      TEST_PREFIX "${target}: "
      PROPERTIES LABELS "${label}"
      DISCOVERY_MODE PRE_TEST)
  elseif(framework STREQUAL "doctest" AND NOT dll_dirs)
    doctest_discover_tests(${target}
      TEST_PREFIX "${target}: "
      PROPERTIES LABELS "${label}")
  else()
    add_test(NAME ${target} COMMAND ${target})
    set_tests_properties(${target} PROPERTIES LABELS "${label}")
    if(path_fix)
      set_tests_properties(${target} PROPERTIES ENVIRONMENT_MODIFICATION "${path_fix}")
    endif()
  endif()
endfunction()

function(pk_create_test)
  set(options
    NO_DEFAULT_LINKS
    NO_VALGRIND)

  set(one_value_args
    NAME
    FRAMEWORK
    SOURCE_DIR
    LABEL
    BASE_DIR)

  set(multi_value_args
    SOURCES
    PRIVATE_INCLUDES
    LINK_PRIVATE
    DEPS)

  cmake_parse_arguments(ARG
    "${options}" "${one_value_args}" "${multi_value_args}" ${ARGN})

  pk_project_prefix(prefix)

  if(NOT ARG_NAME)
    message(FATAL_ERROR "pk_create_test requires a 'NAME' argument.")
  endif()
  if(ARG_UNPARSED_ARGUMENTS)
    message(FATAL_ERROR
      "pk_create_test (func): unrecognized arguments for '${ARG_NAME}': "
      "${ARG_UNPARSED_ARGUMENTS}")
  endif()
  # Without a FRAMEWORK: the one the project's first test named, else Catch2
  get_property(project_framework GLOBAL PROPERTY ${prefix}_TEST_FRAMEWORK)
  if(NOT ARG_FRAMEWORK)
    set(ARG_FRAMEWORK "${project_framework}")
  elseif(NOT project_framework)
    set_property(GLOBAL PROPERTY ${prefix}_TEST_FRAMEWORK "${ARG_FRAMEWORK}")
  endif()
  if(NOT ARG_FRAMEWORK)
    set(ARG_FRAMEWORK catch2)
  endif()
  _pk_test_framework_setup("${ARG_NAME}" "${ARG_FRAMEWORK}")

  if(NOT ARG_LABEL)
    set(ARG_LABEL "unit")
  endif()
  pk_tree_dir(tests_dir tests)
  if(NOT ARG_SOURCE_DIR)
    set(ARG_SOURCE_DIR "${tests_dir}/${ARG_NAME}")
  endif()
  if(NOT ARG_BASE_DIR)
    set(ARG_BASE_DIR "${tests_dir}")
  endif()

  pk_resolve_files(ARG_SOURCES "'${ARG_NAME}' SOURCES"
    "\\.(c|cc|cpp|cxx)$" ${ARG_SOURCES})

  pk_collect_components(${ARG_NAME}
    SOURCE_DIR "${ARG_SOURCE_DIR}"
    OUT_SOURCES globbed_sources
    OUT_PRIVATE_HEADERS globbed_private_headers)

  if(ARG_SOURCES AND globbed_sources)
    list(REMOVE_ITEM globbed_sources ${ARG_SOURCES})
  endif()
  list(APPEND ARG_SOURCES ${globbed_sources})

  if(NOT ARG_SOURCES)
    message(FATAL_ERROR
      "pk_create_test (func): no test sources found for '${ARG_NAME}' in "
      "'${ARG_SOURCE_DIR}' and none were given via 'SOURCES'.")
  endif()

  pk_get_targets(LIBRARY libraries)

  set(library_variants "")
  foreach(library IN LISTS libraries)
    if(library MATCHES "^${ARG_NAME}(_static|_shared)?$")
      list(APPEND library_variants ${library})
    endif()
  endforeach()

  if(NOT library_variants)
    message(FATAL_ERROR
      "pk_create_test (func): no library targets found for '${ARG_NAME}'. "
      "Was pk_create_library(NAME ${ARG_NAME} ...) called first?")
  endif()

  _pk_test_private_includes(private_includes "${ARG_NAME}" ${ARG_PRIVATE_INCLUDES})

  if(ARG_NO_DEFAULT_LINKS)
    set(default_links NO_DEFAULT_LINKS)
  else()
    set(default_links "")
  endif()

  pk_toolchain_dll_dirs(dll_dirs)

  foreach(library IN LISTS library_variants)
    if(library MATCHES "_static$")
      set(test_target "${ARG_NAME}_tests_static")
    elseif(library MATCHES "_shared$")
      set(test_target "${ARG_NAME}_tests_shared")
    else()
      set(test_target "${ARG_NAME}_tests")
    endif()

    add_executable(${test_target} ${ARG_SOURCES})

    if(globbed_private_headers)
      target_sources(${test_target}
        PRIVATE
          FILE_SET    ${test_target}_headers
          TYPE        HEADERS
          BASE_DIRS   "${ARG_BASE_DIR}"
          FILES       ${globbed_private_headers})
    endif()

    target_compile_features(${test_target} PRIVATE
      cxx_std_${${prefix}_CXX_STANDARD})

    if(private_includes)
      target_include_directories(${test_target} PRIVATE ${private_includes})
    endif()

    pk_link_targets(
      ${default_links}
      TARGETS ${test_target}
      LINK_PRIVATE
        ${library}
        ${ARG_LINK_PRIVATE}
        ${_pk_test_link})

    pk_deps_link(
      ROLE TEST
      TARGETS ${test_target}
      PRIVATE ${ARG_DEPS})

    pk_enable_static_analysis(${test_target})

    if(CMAKE_CROSSCOMPILING AND NOT CMAKE_CROSSCOMPILING_EMULATOR)
      add_test(NAME ${test_target} COMMAND ${test_target})
      set_tests_properties(${test_target} PROPERTIES DISABLED TRUE)
    else()
      _pk_test_register(${test_target} "${ARG_FRAMEWORK}" "${ARG_LABEL}" "${dll_dirs}")

      if(NOT ARG_NO_VALGRIND)
        pk_add_valgrind_test(${test_target})
      endif()
    endif()

    pk_register_targets(TEST TARGETS ${test_target})

    message(STATUS
      "${PROJECT_NAME}: library tests built for '${library}' with target name "
      "of '${test_target}'.")
  endforeach()
endfunction()
