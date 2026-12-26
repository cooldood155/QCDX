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

# Finds the framework's package (deps.json) and includes its CMake module,
# unless the caller already did (pk_deps_find(catch2) + include(Catch)). A
# command another project of the build included the module for reads the
# variables that project has, so it is included again where it can be found.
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
  if(_pk_test_discover AND COMMAND ${_pk_test_discover})
    include(${_PK_TEST_${framework}_MODULE} OPTIONAL)
  elseif(_pk_test_discover)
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

# Takes the files that are a program of their own out of a list: named for it
# (fuzz_parse.cpp, parse_fuzz.cpp), with a line in them that makes them one. Any
# other file of such a name is part of the unit tests.
function(_pk_test_split LIST_VAR OUT_VAR word line)
  set(tests "")
  set(found "")
  foreach(path IN LISTS ${LIST_VAR})
    get_filename_component(stem "${path}" NAME_WLE)
    if(stem MATCHES "(^|[._-])${word}([._-]|$)")
      # CMake looks again when it changes, not only when a file comes or goes
      set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS "${path}")
      file(STRINGS "${path}" entry REGEX "${line}" LIMIT_COUNT 1)
      if(entry)
        list(APPEND found "${path}")
        continue()
      endif()
    endif()
    list(APPEND tests "${path}")
  endforeach()
  set(${LIST_VAR} "${tests}" PARENT_SCOPE)
  set(${OUT_VAR} "${found}" PARENT_SCOPE)
endfunction()

# The kit's main() for the fuzz test in a file, as objects: compiled once, and
# not with the project's own warnings and checks.
function(_pk_test_fuzz_main OUT_VAR source)
  set(target "${PROJECT_NAME}_fuzz_main")
  file(STRINGS "${source}" initialize REGEX "LLVMFuzzerInitialize" LIMIT_COUNT 1)
  if(initialize)
    string(APPEND target "_initialize")
  endif()
  if(NOT TARGET ${target})
    set(main "${CMAKE_CURRENT_FUNCTION_LIST_DIR}/templates/fuzz_main.c")
    get_property(languages GLOBAL PROPERTY ENABLED_LANGUAGES)
    if(NOT "C" IN_LIST languages)
      configure_file("${main}" "${CMAKE_CURRENT_BINARY_DIR}/fuzz/fuzz_main.cpp" COPYONLY)
      set(main "${CMAKE_CURRENT_BINARY_DIR}/fuzz/fuzz_main.cpp")
    endif()
    add_library(${target} OBJECT "${main}")
    if(initialize)
      target_compile_definitions(${target} PRIVATE PK_FUZZ_INITIALIZE)
    endif()
  endif()
  set(${OUT_VAR} "$<TARGET_OBJECTS:${target}>" PARENT_SCOPE)
endfunction()

# What each program of pk_create_test() gets, which has private_includes,
# default_links, ARG_LINK_PRIVATE and ARG_DEPS: the library, and more in ARGN.
function(_pk_test_links target library)
  pk_project_prefix(prefix)
  target_compile_features(${target} PRIVATE
    cxx_std_${${prefix}_CXX_STANDARD})
  _pk_scan_modules(${target})

  if(private_includes)
    target_include_directories(${target} PRIVATE ${private_includes})
  endif()

  pk_link_targets(
    ${default_links}
    TARGETS ${target}
    LINK_PRIVATE
      ${library}
      ${ARG_LINK_PRIVATE}
      ${ARGN})

  pk_deps_link(
    ROLE TEST
    TARGETS ${target}
    PRIVATE ${ARG_DEPS})

  pk_enable_static_analysis(${target})
  pk_register_targets(TEST TARGETS ${target})
endfunction()

# A program for each fuzz test of NAME, <NAME>_<its file's name>. libFuzzer
# looks for inputs that break it, <PREFIX>_FUZZ_SECONDS long; without one the
# kit's main() runs it on the inputs that are there, which any compiler can:
# those in corpus/<its file's name>/ next to the file are for both.
function(_pk_test_create_fuzz NAME library dll_dirs)
  pk_project_prefix(prefix)

  foreach(source IN LISTS ARGN)
    cmake_path(GET source STEM LAST_ONLY stem)
    cmake_path(GET source PARENT_PATH folder)
    set(target "${NAME}_${stem}")
    set(out_dir "${CMAKE_CURRENT_BINARY_DIR}/fuzz/${stem}")
    file(MAKE_DIRECTORY "${out_dir}")
    pk_glob_path(corpus "${folder}/corpus/${stem}")
    file(GLOB inputs LIST_DIRECTORIES FALSE RELATIVE "${folder}" CONFIGURE_DEPENDS "${corpus}/*")
    add_executable(${target} "${source}")

    if(${prefix}_FUZZER STREQUAL "libfuzzer")
      _pk_test_links(${target} ${library} ${PROJECT_NAME}::fuzzing)
      file(MAKE_DIRECTORY "${out_dir}/corpus")
      set(command ${target}
        -max_total_time=${${prefix}_FUZZ_SECONDS}
        -artifact_prefix=${out_dir}/
        -print_final_stats=1
        "${out_dir}/corpus")
      if(inputs)
        list(APPEND command "corpus/${stem}")
      endif()
      math(EXPR timeout "${${prefix}_FUZZ_SECONDS} + 600")
    else()
      _pk_test_fuzz_main(main "${source}")
      target_sources(${target} PRIVATE ${main})
      _pk_test_links(${target} ${library})
      set(command ${target})
      if(inputs AND NOT EMSCRIPTEN)  # whose programs see no files
        list(JOIN inputs "\n" lines)
        file(WRITE "${out_dir}/inputs.txt" "${lines}\n")
        list(APPEND command "@${out_dir}/inputs.txt")
      endif()
      set(timeout 900)
    endif()

    if(NOT TARGET ${PROJECT_NAME}_fuzz_tests)
      add_custom_target(${PROJECT_NAME}_fuzz_tests)
    endif()
    add_dependencies(${PROJECT_NAME}_fuzz_tests ${target})

    add_test(NAME ${target} COMMAND ${command} WORKING_DIRECTORY "${folder}")
    set_tests_properties(${target} PROPERTIES LABELS "fuzz" TIMEOUT ${timeout})
    foreach(dir IN LISTS dll_dirs)
      set_property(TEST ${target} APPEND PROPERTY
        ENVIRONMENT_MODIFICATION "PATH=path_list_prepend:${dir}")
    endforeach()
    if(CMAKE_CROSSCOMPILING AND NOT CMAKE_CROSSCOMPILING_EMULATOR)
      set_tests_properties(${target} PROPERTIES DISABLED TRUE)
    elseif(NOT ARG_NO_VALGRIND AND NOT ${prefix}_FUZZER STREQUAL "libfuzzer")
      pk_add_valgrind_test(${target})
    endif()

    message(STATUS
      "${PROJECT_NAME}: fuzz test '${stem}' of '${library}' built with target "
      "name of '${target}'.")
  endforeach()
endfunction()

# What measures the benchmark in a file: Google Benchmark, Catch2, or nothing
# but the time the program takes, when it has a main() of its own. One that
# doesn't say so has what the project has.
function(_pk_test_bench_kind OUT_VAR source framework google)
  file(STRINGS "${source}" lines REGEX "include[ \t]*[<\"](benchmark|catch2)/|(^|[^A-Za-z0-9_])main[ \t]*\\(")
  if(lines MATCHES "[<\"]benchmark/")
    set(kind benchmark)
  elseif(lines MATCHES "[<\"]catch2/")
    set(kind catch2)
  elseif(lines)
    set(kind none)
  elseif(NOT google AND framework STREQUAL "catch2")
    set(kind catch2)
  else()
    set(kind benchmark)
  endif()

  file(RELATIVE_PATH shown "${PROJECT_SOURCE_DIR}" "${source}")
  if(kind STREQUAL "benchmark" AND NOT google)
    message(FATAL_ERROR
      "'${shown}' is a benchmark, and the project has nothing to measure it with. "
      "'pk dep add benchmark' adds Google Benchmark.")
  elseif(source MATCHES "\\.c$" AND NOT kind STREQUAL "none")
    message(FATAL_ERROR
      "'${shown}' is C, and what it is measured with is C++. Call it "
      ".cpp, or give it a main() of its own.")
  endif()
  set(${OUT_VAR} "${kind}" PARENT_SCOPE)
endfunction()

# A program for each benchmark of NAME, <NAME>_<its file's name>. Only 'pk
# bench' turns them on (<PREFIX>_BUILD_BENCHMARKS), and runs them.
function(_pk_test_create_bench NAME library dll_dirs framework)
  # The package that has Google Benchmark, or the target when the project found it
  set(google "")
  foreach(name IN ITEMS benchmark::benchmark_main benchmark::benchmark)
    pk_get_state(DEPS_TARGET_OWNER_${name} owner)
    if(TARGET ${name})
      set(owner "${name}")
    endif()
    if(owner AND NOT google)
      set(google "${owner}")
    endif()
  endforeach()

  foreach(source IN LISTS ARGN)
    _pk_test_bench_kind(kind "${source}" "${framework}" "${google}")
    set(link "")
    if(kind STREQUAL "benchmark")
      if(NOT TARGET benchmark::benchmark)
        # From source it would build its own tests, and with -Werror
        set(BENCHMARK_ENABLE_TESTING OFF)
        set(BENCHMARK_ENABLE_WERROR OFF)
        set(BENCHMARK_ENABLE_INSTALL OFF)
        pk_deps_find(${google})
      endif()
      set(link benchmark::benchmark)
      if(TARGET benchmark::benchmark_main)
        list(PREPEND link benchmark::benchmark_main)
      endif()
    elseif(kind STREQUAL "catch2")
      _pk_test_framework_setup("${NAME}" catch2)
      set(link ${_pk_test_link})
    endif()

    cmake_path(GET source STEM LAST_ONLY stem)
    cmake_path(GET source PARENT_PATH folder)
    set(target "${NAME}_${stem}")
    add_executable(${target} "${source}")
    _pk_test_links(${target} ${library} ${link})

    if(NOT TARGET ${PROJECT_NAME}_benchmarks)
      add_custom_target(${PROJECT_NAME}_benchmarks)
    endif()
    add_dependencies(${PROJECT_NAME}_benchmarks ${target})

    add_test(NAME ${target} COMMAND ${target} WORKING_DIRECTORY "${folder}")
    set_tests_properties(${target} PROPERTIES
      LABELS "bench"
      RUN_SERIAL TRUE
      ENVIRONMENT "PK_BENCHMARK=${kind}")
    foreach(dir IN LISTS dll_dirs)
      set_property(TEST ${target} APPEND PROPERTY
        ENVIRONMENT_MODIFICATION "PATH=path_list_prepend:${dir}")
    endforeach()
    if(CMAKE_CROSSCOMPILING AND NOT CMAKE_CROSSCOMPILING_EMULATOR)
      set_tests_properties(${target} PROPERTIES DISABLED TRUE)
    endif()

    message(STATUS
      "${PROJECT_NAME}: benchmark '${stem}' of '${library}' built with target "
      "name of '${target}'.")
  endforeach()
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
  if(NOT ARG_LABEL)
    set(ARG_LABEL "unit")
  endif()
  set(source_part "")
  if(NOT ARG_SOURCE_DIR)
    pk_tree_dir(ARG_SOURCE_DIR tests NAME "${ARG_NAME}")
    _pk_tree_claim(tests "${ARG_NAME}" "${ARG_SOURCE_DIR}" SOURCE_DIR)
    set(source_part SOURCE_PART tests)
  endif()
  if(NOT ARG_BASE_DIR)
    pk_tree_base_dir(ARG_BASE_DIR tests "${ARG_SOURCE_DIR}" NAME "${ARG_NAME}")
  endif()

  pk_resolve_files(ARG_SOURCES "'${ARG_NAME}' SOURCES"
    "${PK_SOURCE_REGEX}" ${ARG_SOURCES})

  pk_collect_components(${ARG_NAME}
    SOURCE_DIR "${ARG_SOURCE_DIR}" ${source_part}
    OUT_SOURCES globbed_sources
    OUT_PRIVATE_HEADERS globbed_private_headers
    OUT_MODULES modules)
  foreach(module IN LISTS modules)
    _pk_modules_check("the tests of '${ARG_NAME}'" "${module}")
  endforeach()

  if(ARG_SOURCES AND globbed_sources)
    list(REMOVE_ITEM globbed_sources ${ARG_SOURCES})
  endif()
  list(APPEND ARG_SOURCES ${globbed_sources})
  _pk_test_split(ARG_SOURCES fuzz_sources "fuzz(er)?" "LLVMFuzzerTestOneInput")
  foreach(source IN LISTS fuzz_sources)  # what one is given can be code too
    cmake_path(GET source STEM LAST_ONLY stem)
    cmake_path(GET source PARENT_PATH folder)
    _pk_regex_escape(corpus "${folder}/corpus/${stem}/")
    list(FILTER ARG_SOURCES EXCLUDE REGEX "^${corpus}")
    list(FILTER fuzz_sources EXCLUDE REGEX "^${corpus}")
  endforeach()
  _pk_test_split(ARG_SOURCES bench_sources "bench(mark)?"
    "BENCHMARK|benchmark::|(^|[^A-Za-z0-9_])main[ \t]*\\(")

  if(NOT ARG_SOURCES AND NOT fuzz_sources AND NOT bench_sources)
    message(FATAL_ERROR
      "pk_create_test (func): no test sources found for '${ARG_NAME}' in "
      "'${ARG_SOURCE_DIR}' and none were given via 'SOURCES'.")
  endif()

  pk_library_targets(library_variants "${ARG_NAME}")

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

  list(GET library_variants 0 library)
  if("${ARG_NAME}_static" IN_LIST library_variants)
    set(library "${ARG_NAME}_static")
  endif()
  if(fuzz_sources)
    _pk_test_create_fuzz("${ARG_NAME}" "${library}" "${dll_dirs}" ${fuzz_sources})
  endif()
  if(bench_sources AND ${prefix}_BUILD_BENCHMARKS)
    _pk_test_create_bench("${ARG_NAME}" "${library}" "${dll_dirs}" "${ARG_FRAMEWORK}" ${bench_sources})
  endif()
  if(NOT ARG_SOURCES)
    return()
  endif()

  _pk_test_framework_setup("${ARG_NAME}" "${ARG_FRAMEWORK}")

  foreach(library IN LISTS library_variants)
    if(library STREQUAL "${ARG_NAME}_static")
      set(test_target "${ARG_NAME}_tests_static")
    elseif(library STREQUAL "${ARG_NAME}_shared")
      set(test_target "${ARG_NAME}_tests_shared")
    else()
      set(test_target "${ARG_NAME}_tests")
    endif()

    add_executable(${test_target} ${ARG_SOURCES})
    pk_identifier(file_set "${test_target}")
    string(TOLOWER "${file_set}" file_set)
    _pk_add_modules(${test_target} PRIVATE ${file_set}_modules "${ARG_BASE_DIR}" ${modules})

    if(globbed_private_headers)
      target_sources(${test_target}
        PRIVATE
          FILE_SET    ${file_set}_headers
          TYPE        HEADERS
          BASE_DIRS   "${ARG_BASE_DIR}"
          FILES       ${globbed_private_headers})
    endif()

    _pk_test_links(${test_target} ${library} ${_pk_test_link})

    if(CMAKE_CROSSCOMPILING AND NOT CMAKE_CROSSCOMPILING_EMULATOR)
      add_test(NAME ${test_target} COMMAND ${test_target})
      set_tests_properties(${test_target} PROPERTIES DISABLED TRUE)
    else()
      _pk_test_register(${test_target} "${ARG_FRAMEWORK}" "${ARG_LABEL}" "${dll_dirs}")

      if(NOT ARG_NO_VALGRIND)
        pk_add_valgrind_test(${test_target})
      endif()
    endif()

    message(STATUS
      "${PROJECT_NAME}: library tests built for '${library}' with target name "
      "of '${test_target}'.")
  endforeach()
endfunction()
