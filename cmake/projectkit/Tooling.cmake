include_guard(GLOBAL)

macro(pk_setup_tooling)
  pk_project_prefix(PK_PREFIX)

  option(${PK_PREFIX}_VALGRIND
    "Register a Valgrind run of every test executable" OFF)

  set(${PK_PREFIX}_VALGRIND_TOOL "memcheck" CACHE STRING
    "The Valgrind tool valgrind-labelled tests use")
  set_property(CACHE ${PK_PREFIX}_VALGRIND_TOOL
    PROPERTY STRINGS memcheck helgrind drd)

  set(${PK_PREFIX}_FUZZER "off" CACHE STRING
    "What runs the fuzz tests: off (the inputs that are there), libfuzzer or afl")
  set_property(CACHE ${PK_PREFIX}_FUZZER PROPERTY STRINGS off libfuzzer afl)

  set(${PK_PREFIX}_FUZZ_SECONDS "45" CACHE STRING
    "How long libFuzzer looks for inputs in each fuzz test")

  if(NOT ${PK_PREFIX}_VALGRIND_TOOL MATCHES "^(memcheck|helgrind|drd)$")
    message(FATAL_ERROR
      "${PK_PREFIX}_VALGRIND_TOOL must be memcheck, helgrind or drd, NOT "
      "'${${PK_PREFIX}_VALGRIND_TOOL}'")
  endif()

  if(NOT ${PK_PREFIX}_FUZZER MATCHES "^(off|libfuzzer|afl)$")
    message(FATAL_ERROR
      "${PK_PREFIX}_FUZZER must be off, libfuzzer or afl, NOT "
      "'${${PK_PREFIX}_FUZZER}'")
  endif()

  if(NOT ${PK_PREFIX}_FUZZ_SECONDS MATCHES "^[1-9][0-9]*$")
    message(FATAL_ERROR
      "${PK_PREFIX}_FUZZ_SECONDS must be a whole number of seconds, NOT "
      "'${${PK_PREFIX}_FUZZ_SECONDS}'")
  endif()

  set(_pk_tooling_labels "")
  set(_pk_valgrind_command "")

  if(${PK_PREFIX}_VALGRIND)
    if(CMAKE_CROSSCOMPILING)
      message(FATAL_ERROR
        "${PK_PREFIX}_VALGRIND cannot run target binaries from a cross build")
    endif()

    if(${PK_PREFIX}_COMPILER_IS_MSVC OR WIN32)
      message(FATAL_ERROR
        "Valgrind is not supported on Windows/MSVC environments")
    endif()

    find_program(${PK_PREFIX}_VALGRIND_PATH NAMES valgrind REQUIRED)

    list(APPEND _pk_valgrind_command
      "${${PK_PREFIX}_VALGRIND_PATH}"
      "--tool=${${PK_PREFIX}_VALGRIND_TOOL}"
      "--error-exitcode=1")

    if(${PK_PREFIX}_VALGRIND_TOOL STREQUAL "memcheck")
      list(APPEND _pk_valgrind_command
        "--leak-check=full"
        "--errors-for-leak-kinds=definite,possible"
        "--track-origins=yes")
    endif()

    pk_tree_dir(_pk_tests_dir tests)
    if(EXISTS "${_pk_tests_dir}/valgrind.supp")
      list(APPEND _pk_valgrind_command
        "--suppressions=${_pk_tests_dir}/valgrind.supp")
    endif()

    list(APPEND _pk_tooling_labels valgrind)
    message(STATUS
      "${PROJECT_NAME}: Valgrind ${${PK_PREFIX}_VALGRIND_TOOL} tests enabled "
      "(${${PK_PREFIX}_VALGRIND_PATH})")
  endif()

  if(NOT ${PK_PREFIX}_FUZZER STREQUAL "off")
    if(CMAKE_CROSSCOMPILING)
      message(FATAL_ERROR
        "${PK_PREFIX}_FUZZER cannot run target binaries from a cross build")
    endif()

    add_library(${PROJECT_NAME}_fuzzing INTERFACE)
    add_library(${PROJECT_NAME}::fuzzing ALIAS ${PROJECT_NAME}_fuzzing)

    if(${PK_PREFIX}_FUZZER STREQUAL "libfuzzer")
      include(CheckSourceCompiles)
      pk_main_language(_pk_fuzz_lang)

      # Every target of the project counts what of its code an input reaches,
      # which is how libFuzzer finds the next one; only a fuzz test links its
      # main(). MSVC's comes in with the compile option.
      if(${PK_PREFIX}_COMPILER_IS_MSVC)
        set(_pk_fuzz_flag "/fsanitize=fuzzer")
        target_compile_options(${PROJECT_NAME}_fuzzing INTERFACE "${_pk_fuzz_flag}")
        target_compile_options(${PROJECT_NAME}_options INTERFACE
          "/fsanitize-coverage=edge"
          "/fsanitize-coverage=inline-8bit-counters"
          "/fsanitize-coverage=trace-cmp"
          "/fsanitize-coverage=trace-div")
      else()
        set(_pk_fuzz_flag "-fsanitize=fuzzer")
        set(CMAKE_REQUIRED_LINK_OPTIONS "${_pk_fuzz_flag}")
        target_link_options(${PROJECT_NAME}_fuzzing INTERFACE "${_pk_fuzz_flag}")
        target_compile_options(${PROJECT_NAME}_options INTERFACE "-fsanitize=fuzzer-no-link")
        target_link_options(${PROJECT_NAME}_options INTERFACE "-fsanitize=fuzzer-no-link")
      endif()

      set(CMAKE_REQUIRED_FLAGS "${_pk_fuzz_flag}")
      check_source_compiles(${_pk_fuzz_lang}
        "#include <stddef.h>
#include <stdint.h>
#ifdef __cplusplus
extern \"C\"
#endif
int LLVMFuzzerTestOneInput(const uint8_t *data, size_t size) { return data && size ? 0 : 0; }
" ${PK_PREFIX}_HAS_LIBFUZZER)
      unset(CMAKE_REQUIRED_FLAGS)
      unset(CMAKE_REQUIRED_LINK_OPTIONS)

      if(NOT ${PK_PREFIX}_HAS_LIBFUZZER)
        message(FATAL_ERROR
          "The current compiler (${CMAKE_${_pk_fuzz_lang}_COMPILER_ID}) cannot link "
          "libFuzzer, which comes with Clang (in a package of its own on some "
          "systems: compiler-rt) and with Visual Studio's compiler")
      endif()
    else()
      if(${PK_PREFIX}_COMPILER_IS_MSVC)
        message(FATAL_ERROR "AFL++ is unsupported natively on Windows/MSVC")
      endif()

      pk_main_language(_pk_fuzz_lang)
      get_filename_component(_pk_compiler_name "${CMAKE_${_pk_fuzz_lang}_COMPILER}" NAME)
      if(NOT _pk_compiler_name MATCHES "^afl-")
        message(FATAL_ERROR
          "${PK_PREFIX}_FUZZER=afl needs an AFL++ compiler wrapper. Configure "
          "with CC=afl-clang-fast CXX=afl-clang-fast++ (or afl-gcc-fast and "
          "afl-g++-fast)")
      endif()
    endif()

    list(APPEND _pk_tooling_labels fuzz)
    message(STATUS
      "${PROJECT_NAME}: fuzzing enabled (${${PK_PREFIX}_FUZZER})")
  endif()

  pk_set_state(VALGRIND_COMMAND "${_pk_valgrind_command}")

  if(_pk_tooling_labels)
    list(JOIN _pk_tooling_labels ", " _pk_tooling_summary)
    message(STATUS
      "${PROJECT_NAME}: extra ctest labels: ${_pk_tooling_summary}")
  endif()
endmacro()

function(pk_add_valgrind_test target)
  pk_get_state(VALGRIND_COMMAND valgrind_command)

  if(NOT valgrind_command)
    return()
  endif()

  add_test(NAME "${target}: valgrind"
    COMMAND ${valgrind_command} "$<TARGET_FILE:${target}>")

  set_tests_properties("${target}: valgrind" PROPERTIES
    LABELS "valgrind"
    TIMEOUT 900)
endfunction()
