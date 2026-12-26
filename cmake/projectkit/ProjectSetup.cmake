include_guard(GLOBAL)

# A name as C++ and CMake's variables can have it: my-lib is my_lib, notepad++
# is notepadpp, and 3d is n3d. pklib/names.py has the same two for pk.
function(pk_identifier OUT_VAR NAME)
  string(REPLACE "++" "pp" word "${NAME}")
  string(REGEX REPLACE "[^A-Za-z0-9_]" "_" word "${word}")
  if(word MATCHES "^[0-9]")
    string(PREPEND word "n")
  endif()
  set(${OUT_VAR} "${word}" PARENT_SCOPE)
endfunction()

# The C++ namespace of a name: time is time_, C has a time() already
function(pk_namespace OUT_VAR NAME)
  pk_identifier(word "${NAME}")
  file(STRINGS "${CMAKE_CURRENT_FUNCTION_LIST_DIR}/names.txt" lines REGEX "^[^#]")
  string(REPLACE " " ";" words "${lines}")
  string(REGEX REPLACE "(f|l|b?f(16|32|64|128)x?)$" "" stem "${word}")
  if(word IN_LIST words OR "${word}*" IN_LIST words OR "${stem}*" IN_LIST words
      OR word MATCHES "^pthread_|_t$|^std[0-9]+$")
    string(APPEND word "_")
  endif()
  set(${OUT_VAR} "${word}" PARENT_SCOPE)
endfunction()

# The targets of a library: NAME, or NAME_static and NAME_shared
function(pk_library_targets OUT_VAR NAME)
  pk_get_targets(LIBRARY libraries)
  set(found "")
  foreach(library IN LISTS libraries)
    if(library STREQUAL NAME OR library STREQUAL "${NAME}_static"
        OR library STREQUAL "${NAME}_shared")
      list(APPEND found "${library}")
    endif()
  endforeach()
  set(${OUT_VAR} "${found}" PARENT_SCOPE)
endfunction()

function(pk_project_prefix OUT_VAR)
  pk_identifier(prefix "${PROJECT_NAME}")
  string(TOUPPER "${prefix}" prefix)
  set(${OUT_VAR} "${prefix}" PARENT_SCOPE)
endfunction()

function(pk_main_language OUT_VAR)
  get_property(languages GLOBAL PROPERTY ENABLED_LANGUAGES)
  if("CXX" IN_LIST languages)
    set(${OUT_VAR} CXX PARENT_SCOPE)
  else()
    set(${OUT_VAR} C PARENT_SCOPE)
  endif()
endfunction()

# How a language's compiler takes its options, GNU or MSVC. CMake before 3.26
# only says so for the compilers that can be either (Clang, IntelLLVM).
function(pk_frontend_variant LANG OUT_VAR)
  set(variant "${CMAKE_${LANG}_COMPILER_FRONTEND_VARIANT}")
  if(variant STREQUAL "" AND CMAKE_${LANG}_COMPILER_ID STREQUAL "MSVC")
    set(variant MSVC)
  elseif(variant STREQUAL "" AND CMAKE_${LANG}_COMPILER_ID)
    set(variant GNU)
  endif()
  set(${OUT_VAR} "${variant}" PARENT_SCOPE)
endfunction()

function(pk_register_targets KIND)
  cmake_parse_arguments(ARG "" "" "TARGETS" ${ARGN})

  if(NOT ARG_TARGETS)
    message(FATAL_ERROR "pk_register_targets (func): no 'TARGETS' given.")
  endif()

  set_property(GLOBAL APPEND
    PROPERTY PK_${PROJECT_NAME}_${KIND}_TARGETS ${ARG_TARGETS})
endfunction()

function(pk_get_targets KIND OUT_VAR)
  get_property(found GLOBAL PROPERTY PK_${PROJECT_NAME}_${KIND}_TARGETS)
  set(${OUT_VAR} "${found}" PARENT_SCOPE)
endfunction()

function(pk_set_state KEY)
  set_property(GLOBAL PROPERTY PK_${PROJECT_NAME}_${KEY} "${ARGN}")
endfunction()

function(pk_get_state KEY OUT_VAR)
  get_property(found GLOBAL PROPERTY PK_${PROJECT_NAME}_${KEY})
  set(${OUT_VAR} "${found}" PARENT_SCOPE)
endfunction()

# The compiler ids, for $<COMPILE_LANG_AND_ID:LANG,ids>, that take GCC's
# options and MSVC's for LANG: clang-cl and icx on Windows are Clang and
# IntelLLVM with MSVC's options (their frontend variant is MSVC).
function(pk_compiler_ids lang GNU_OUT MSVC_OUT)
  set(gnu GNU Clang AppleClang IntelLLVM)
  set(msvc MSVC)
  set(id "${CMAKE_${lang}_COMPILER_ID}")
  if(CMAKE_${lang}_COMPILER_FRONTEND_VARIANT STREQUAL "MSVC" AND NOT id STREQUAL "MSVC" AND NOT id STREQUAL "")
    list(REMOVE_ITEM gnu "${id}")
    list(APPEND msvc "${id}")
  endif()
  list(JOIN gnu "," gnu)
  list(JOIN msvc "," msvc)
  set(${GNU_OUT} "${gnu}" PARENT_SCOPE)
  set(${MSVC_OUT} "${msvc}" PARENT_SCOPE)
endfunction()

function(pk_link_targets)
  set(options NO_DEFAULT_LINKS)
  set(multi_value_args
    LINK_PUBLIC
    LINK_PRIVATE
    LINK_INTERFACE
    TARGETS)
  cmake_parse_arguments(ARG "${options}" "" "${multi_value_args}" ${ARGN})

  pk_get_state(DEFAULT_LINKS default_links)

  foreach(t IN LISTS ARG_TARGETS)
    get_target_property(target_type ${t} TYPE)

    if(target_type STREQUAL "INTERFACE_LIBRARY")
      set(pub INTERFACE)
      set(priv INTERFACE)
    else()
      set(pub PUBLIC)
      set(priv PRIVATE)
    endif()

    if(NOT ARG_NO_DEFAULT_LINKS AND default_links)
      target_link_libraries(${t} ${priv} ${default_links})
    endif()

    if(ARG_LINK_PUBLIC)
      target_link_libraries(${t} ${pub} ${ARG_LINK_PUBLIC})
    endif()
    if(ARG_LINK_PRIVATE)
      target_link_libraries(${t} ${priv} ${ARG_LINK_PRIVATE})
    endif()
    if(ARG_LINK_INTERFACE)
      target_link_libraries(${t} INTERFACE ${ARG_LINK_INTERFACE})
    endif()
    _pk_scan_linked(${t} ${ARG_LINK_PUBLIC} ${ARG_LINK_PRIVATE})
  endforeach()
endfunction()

# A setting of pk_project_setup() as a cache variable. CMake keeps the first
# value for good, so a tree would never notice that CMakeLists.txt says
# something else now ('pk std 20'): as long as the cached value is only the
# earlier default (EARLIER in a tree of an older kit), it follows the new one.
# A value of your own (-D) stays.
function(pk_cached_setting NAME DEFAULT EARLIER HELP)
  set(before "${EARLIER}")
  set(given FALSE)
  if(DEFINED CACHE{${NAME}_DEFAULT})
    set(before "$CACHE{${NAME}_DEFAULT}")
  elseif(DEFINED CACHE{${NAME}})
    get_property(help CACHE ${NAME} PROPERTY HELPSTRING)
    if(help MATCHES "specified on the command line")
      set(given TRUE)  # a -D of this first configure, not an older kit's default
    endif()
  endif()
  if(NOT given AND DEFINED CACHE{${NAME}} AND "$CACHE{${NAME}}" STREQUAL "${before}")
    set(${NAME} "${DEFAULT}" CACHE STRING "${HELP}" FORCE)
  else()
    set(${NAME} "${DEFAULT}" CACHE STRING "${HELP}")
  endif()
  set(${NAME}_DEFAULT "${DEFAULT}" CACHE INTERNAL "")
endfunction()

# A macro's variables are those of the folder that called it: the last command
# of one takes its own (_pk_..., _PK_...) out again.
function(_pk_forget)
  get_directory_property(names VARIABLES)
  list(FILTER names INCLUDE REGEX "^_(pk|PK)_")
  list(FILTER names EXCLUDE REGEX "^_PK_TEST_")  # Constants.cmake's
  foreach(name IN LISTS names)
    unset(${name} PARENT_SCOPE)
  endforeach()
endfunction()

# The flags of a target while the project itself is built: an installed library
# asks what uses it for none of its warnings and hardening. A program compiles
# the modules of a package with what the package says, and Clang refuses one that
# was compiled with other flags than the program.
function(_pk_only_here TARGET)
  foreach(property IN ITEMS INTERFACE_COMPILE_OPTIONS INTERFACE_COMPILE_DEFINITIONS)
    get_target_property(flags ${TARGET} ${property})
    if(flags)
      set_property(TARGET ${TARGET} PROPERTY ${property} "$<BUILD_INTERFACE:${flags}>")
    endif()
  endforeach()
endfunction()

# Visual Studio's and Intel's compilers get a new standard late, CMake learns
# its flag later still, and Conan has no setting for it at all: it is given the
# standard before (pk does that). What the project asked for counts when there is
# a flag for it, and the one before when there is none.
function(_pk_late_standard LANGUAGE NEW BEFORE)
  set(variable CMAKE_${LANGUAGE}_STANDARD)
  if(NOT CMAKE_${LANGUAGE}_COMPILER_ID MATCHES "^(MSVC|IntelLLVM)$"
      OR NOT ${PK_PREFIX}_${LANGUAGE}_STANDARD STREQUAL "${NEW}"
      OR NOT "${${variable}}" MATCHES "^(${NEW}|${BEFORE})?$"
      OR DEFINED CACHE{${variable}})
    return()
  endif()

  if(CMAKE_${LANGUAGE}${NEW}_STANDARD_COMPILE_OPTION)
    set(${variable} "${NEW}" PARENT_SCOPE)
    return()
  endif()

  set(${variable} "${BEFORE}" PARENT_SCOPE)
  string(REPLACE "CXX" "C++" name "${LANGUAGE}")
  set(compiler "${CMAKE_${LANGUAGE}_COMPILER_ID} ${CMAKE_${LANGUAGE}_COMPILER_VERSION}")
  set(note "${name}${NEW} is built as ${name}${BEFORE}: CMake ${CMAKE_VERSION} has no flag for it with ${compiler}")
  message(STATUS "ProjectKit: ${note}")
  set_property(CACHE PK_STANDARDS_NOTE APPEND PROPERTY VALUE "${note}")
endfunction()

macro(pk_project_setup)
  set(_pk_one_value_args CXX_STANDARD C_STANDARD LIBRARY_TYPE)
  cmake_parse_arguments(_PK "" "${_pk_one_value_args}" "" ${ARGN})

  pk_project_prefix(PK_PREFIX)

  # Set by 'pk build --toolchain=NAME' so the tree remembers it; read here
  # so CMake doesn't call it an unused variable.
  if(DEFINED PK_TOOLCHAIN AND NOT PK_TOOLCHAIN STREQUAL "auto")
    message(STATUS "ProjectKit: toolchain '${PK_TOOLCHAIN}'")
  endif()

  if(PROJECT_SOURCE_DIR STREQUAL PROJECT_BINARY_DIR)
    message(FATAL_ERROR
      "In-source builds are not supported, please use a build directory")
  endif()

  pk_main_language(_pk_main_lang)
  set(_pk_compiler_id "${CMAKE_${_pk_main_lang}_COMPILER_ID}")
  if(NOT _pk_compiler_id MATCHES "^(GNU|Clang|AppleClang|IntelLLVM|MSVC)$")
    message(FATAL_ERROR
      "This project requires a mainstream compiler; found: "
      "'${_pk_compiler_id}'")
  endif()

  option(${PK_PREFIX}_BUILD_APPS "Build ${PROJECT_NAME} applications"
    ${PROJECT_IS_TOP_LEVEL})
  option(${PK_PREFIX}_BUILD_TESTS "Build ${PROJECT_NAME} tests"
    ${PROJECT_IS_TOP_LEVEL})
  option(${PK_PREFIX}_BUILD_BENCHMARKS "Build the benchmarks among ${PROJECT_NAME}'s tests" OFF)
  option(${PK_PREFIX}_INSTALL "Generate ${PROJECT_NAME} install rules"
    ${PROJECT_IS_TOP_LEVEL})
  option(${PK_PREFIX}_WERROR "Treat warnings as errors" OFF)

  set(_pk_library_types STATIC SHARED "STATIC+SHARED" NONE)
  pk_cached_setting(${PK_PREFIX}_LIBRARY_TYPE "${_PK_LIBRARY_TYPE}" ""
    "STATIC, SHARED, STATIC+SHARED or NONE; empty follows BUILD_SHARED_LIBS")
  set_property(CACHE ${PK_PREFIX}_LIBRARY_TYPE
    PROPERTY STRINGS "" ${_pk_library_types})

  if(NOT ${PK_PREFIX}_LIBRARY_TYPE)
    if(BUILD_SHARED_LIBS)
      set(${PK_PREFIX}_LIBRARY_TYPE SHARED)
    else()
      set(${PK_PREFIX}_LIBRARY_TYPE STATIC)
    endif()
    set(${PK_PREFIX}_LIBRARY_TYPE_FOLLOWS_BUILD_SHARED_LIBS TRUE)
  endif()

  if(NOT ${PK_PREFIX}_LIBRARY_TYPE IN_LIST _pk_library_types)
    message(FATAL_ERROR
      "${PK_PREFIX}_LIBRARY_TYPE must be STATIC, SHARED, STATIC+SHARED or "
      "NONE, not '${${PK_PREFIX}_LIBRARY_TYPE}'")
  endif()

  if(NOT _PK_CXX_STANDARD)
    set(_PK_CXX_STANDARD 23)
  endif()
  if(NOT _PK_C_STANDARD)
    set(_PK_C_STANDARD 23)
  endif()

  pk_cached_setting(${PK_PREFIX}_CXX_STANDARD "${_PK_CXX_STANDARD}" 23
    "C++ standard the project requires")
  set_property(CACHE ${PK_PREFIX}_CXX_STANDARD PROPERTY STRINGS 17 20 23 26)
  pk_cached_setting(${PK_PREFIX}_C_STANDARD "${_PK_C_STANDARD}" 23
    "C standard the project requires")
  set_property(CACHE ${PK_PREFIX}_C_STANDARD PROPERTY STRINGS 99 11 17 23)

  set(PK_STANDARDS_NOTE "" CACHE INTERNAL "")  # pk shows it
  _pk_late_standard(CXX 26 23)
  _pk_late_standard(C 23 17)

  if(CMAKE_CXX_STANDARD)
    set(${PK_PREFIX}_CXX_STANDARD ${CMAKE_CXX_STANDARD})
  else()
    set(CMAKE_CXX_STANDARD ${${PK_PREFIX}_CXX_STANDARD})
  endif()
  if(CMAKE_C_STANDARD)
    set(${PK_PREFIX}_C_STANDARD ${CMAKE_C_STANDARD})
  else()
    set(CMAKE_C_STANDARD ${${PK_PREFIX}_C_STANDARD})
  endif()

  if(NOT ${PK_PREFIX}_CXX_STANDARD MATCHES "^(17|20|23|26)$")
    message(FATAL_ERROR
      "${PK_PREFIX}_CXX_STANDARD must be 17, 20, 23 or 26, not "
      "'${${PK_PREFIX}_CXX_STANDARD}'")
  endif()
  if(NOT ${PK_PREFIX}_C_STANDARD MATCHES "^(99|11|17|23)$")
    message(FATAL_ERROR
      "${PK_PREFIX}_C_STANDARD must be 99, 11, 17 or 23, not "
      "'${${PK_PREFIX}_C_STANDARD}'")
  endif()

  set(CMAKE_CXX_STANDARD_REQUIRED ON)
  set(CMAKE_CXX_EXTENSIONS OFF)
  set(CMAKE_CXX_SCAN_FOR_MODULES OFF)
  set(CMAKE_C_STANDARD_REQUIRED ON)
  set(CMAKE_C_EXTENSIONS OFF)

  # A multi-config generator with one configuration (pk's trees: one build
  # type each) builds into bin/ and lib/ like the others: a generator
  # expression in the path stops it from adding <config>/.
  get_property(_pk_multi_config GLOBAL PROPERTY GENERATOR_IS_MULTI_CONFIG)
  list(LENGTH CMAKE_CONFIGURATION_TYPES _pk_config_count)
  set(_pk_one_config "")
  if(_pk_multi_config AND _pk_config_count EQUAL 1)
    set(_pk_one_config "$<0:>")
  endif()
  set(CMAKE_RUNTIME_OUTPUT_DIRECTORY "${PROJECT_BINARY_DIR}/bin${_pk_one_config}")
  set(CMAKE_LIBRARY_OUTPUT_DIRECTORY "${PROJECT_BINARY_DIR}/lib${_pk_one_config}")
  set(CMAKE_ARCHIVE_OUTPUT_DIRECTORY "${PROJECT_BINARY_DIR}/lib${_pk_one_config}")

  if(CMAKE_CROSSCOMPILING)
    set(CMAKE_INSTALL_RPATH_USE_LINK_PATH FALSE)
    set(CMAKE_BUILD_WITH_INSTALL_RPATH TRUE)
    set(CMAKE_INSTALL_RPATH "$ORIGIN/../${CMAKE_INSTALL_LIBDIR}")
  else()
    set(CMAKE_INSTALL_RPATH_USE_LINK_PATH TRUE)
    if(APPLE)
      set(CMAKE_INSTALL_RPATH "@loader_path/../${CMAKE_INSTALL_LIBDIR}")
    else()
      set(CMAKE_INSTALL_RPATH "$ORIGIN/../${CMAKE_INSTALL_LIBDIR}")
    endif()
  endif()

  pk_add_warnings_target()
  pk_add_options_target()
  _pk_only_here(${PROJECT_NAME}_warnings)
  _pk_only_here(${PROJECT_NAME}_options)
  pk_setup_static_analysis()
  pk_setup_tooling()

  pk_set_state(DEFAULT_LINKS
    "${PROJECT_NAME}::warnings" "${PROJECT_NAME}::options")

  _pk_deps_load()
  _pk_forget()
endmacro()

function(pk_check_shared_intent)
  pk_project_prefix(prefix)

  if(NOT CMAKE_TOOLCHAIN_FILE
      OR NOT ${prefix}_LIBRARY_TYPE_FOLLOWS_BUILD_SHARED_LIBS)
    return()
  endif()

  cmake_path(GET CMAKE_TOOLCHAIN_FILE PARENT_PATH generators_dir)
  set(intent "${generators_dir}/${PROJECT_NAME}_intent.cmake")

  if(NOT EXISTS "${intent}")
    return()
  endif()

  include("${intent}")

  if(BUILD_SHARED_LIBS)
    set(cached_shared ON)
  else()
    set(cached_shared OFF)
  endif()

  if(NOT cached_shared STREQUAL ${prefix}_TOOLCHAIN_SHARED)
    message(FATAL_ERROR
      "Conan was last run with shared=${${prefix}_TOOLCHAIN_SHARED}, but this "
      "build tree is already configured with BUILD_SHARED_LIBS="
      "${cached_shared}. CMake never overwrites a cached BUILD_SHARED_LIBS "
      "causing wrong library binaries. Delete ${PROJECT_BINARY_DIR} and "
      "configure again.")
  endif()
endfunction()
