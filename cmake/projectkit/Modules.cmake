include_guard(GLOBAL)

# Named C++ modules. A file with one of PK_MODULE_EXTENSIONS is a module
# interface (export module NAME;). CMake builds those first, in the order their
# imports ask for, so they are in a file set of type CXX_MODULES and not among
# the sources. pk_create_library(), pk_create_app() and pk_create_test() find
# them in their folders.

# Stops with one message when this build can't have modules, for LABEL's file.
function(_pk_modules_check LABEL FILE)
  pk_get_state(MODULES checked)
  if(checked)
    return()
  endif()
  pk_project_prefix(prefix)
  set(needs "")

  if(CMAKE_VERSION VERSION_LESS 3.28)
    list(APPEND needs "CMake 3.28 (this is ${CMAKE_VERSION})")
  endif()
  if(${prefix}_CXX_STANDARD LESS 20)
    list(APPEND needs "C++20 (the project is C++${${prefix}_CXX_STANDARD}: pk std 20)")
  endif()
  if(CMAKE_GENERATOR MATCHES "Ninja")
    execute_process(COMMAND "${CMAKE_MAKE_PROGRAM}" --version
      OUTPUT_VARIABLE version OUTPUT_STRIP_TRAILING_WHITESPACE ERROR_QUIET)
    if(version AND version VERSION_LESS 1.11)
      list(APPEND needs "Ninja 1.11 (this is ${version})")
    endif()
  elseif(NOT CMAKE_GENERATOR MATCHES "^Visual Studio (1[7-9]|[2-9][0-9]) ")
    list(APPEND needs "Ninja or Visual Studio 2022 (this is ${CMAKE_GENERATOR}: pk generator Ninja)")
  endif()
  # CMake has this for every compiler that can say what a file imports
  if(NOT CMAKE_CXX_SCANDEP_SOURCE AND NOT CMAKE_VERSION VERSION_LESS 3.28)
    list(APPEND needs
      "GCC 14, Clang 16 with its clang-scan-deps, or Visual Studio 2022 17.4 (this is ${CMAKE_CXX_COMPILER_ID} ${CMAKE_CXX_COMPILER_VERSION})")
  endif()

  if(needs)
    cmake_path(RELATIVE_PATH FILE BASE_DIRECTORY "${PROJECT_SOURCE_DIR}" OUTPUT_VARIABLE shown)
    string(JOIN "\n  " lines ${needs})
    message(FATAL_ERROR
      "${LABEL} has a C++ module, ${shown}. That needs, or newer:\n  ${lines}")
  endif()
  pk_set_state(MODULES ON)
endfunction()

# Adds the module interfaces in ARGN to a target: PUBLIC ones can be imported by
# what links the target and are installed with it, PRIVATE ones only by itself.
function(_pk_add_modules TARGET SCOPE FILE_SET BASE_DIR)
  if(NOT ARGN)
    return()
  endif()
  target_sources(${TARGET}
    ${SCOPE}
      FILE_SET    ${FILE_SET}
      TYPE        CXX_MODULES
      BASE_DIRS   "${BASE_DIR}"
      FILES       ${ARGN})

  # What imports a module calls its initializer, a function that nobody can mark
  # for export: GCC hides it with everything else (its bug 105397), and a DLL of
  # MinGW has only what is marked.
  get_target_property(type ${TARGET} TYPE)
  if(type STREQUAL "SHARED_LIBRARY" AND SCOPE STREQUAL "PUBLIC")
    if(MINGW)
      target_link_options(${TARGET} PRIVATE "LINKER:--export-all-symbols")
    elseif(CMAKE_CXX_COMPILER_ID STREQUAL "GNU")
      set_property(SOURCE ${ARGN} APPEND PROPERTY COMPILE_OPTIONS
        "$<$<STREQUAL:$<TARGET_PROPERTY:TYPE>,SHARED_LIBRARY>:-fvisibility=default>")
    endif()
  endif()
endfunction()

# From the first module on, every target may import one
function(_pk_scan_modules)
  pk_get_state(MODULES modules)
  if(modules)
    set_target_properties(${ARGN} PROPERTIES CXX_SCAN_FOR_MODULES ON)
  endif()
endfunction()

# ... and what links a library with modules may import those: another project's
# too, of this build or from a package. A package's are compiled here, and Clang
# refuses them when that was with other flags than the program.
function(_pk_scan_linked TARGET)
  if(CMAKE_VERSION VERSION_LESS 3.28)
    return()
  endif()
  pk_project_prefix(prefix)
  foreach(item IN LISTS ARGN)
    if(NOT TARGET "${item}")
      continue()
    endif()
    get_target_property(modules "${item}" INTERFACE_CXX_MODULE_SETS)
    if(NOT modules)
      continue()
    endif()
    set_target_properties(${TARGET} PROPERTIES CXX_SCAN_FOR_MODULES ON)
    get_target_property(aliased "${item}" ALIASED_TARGET)
    if(aliased)
      set(item "${aliased}")
    endif()
    get_target_property(imported "${item}" IMPORTED)
    get_target_property(matched "${item}" PK_MODULES_MATCHED)
    if(imported AND NOT matched)
      # not IMPORTED_CXX_MODULES_LINK_LIBRARIES, which CMake reads since 3.28.4
      foreach(what IN ITEMS OPTIONS DEFINITIONS)
        set_property(TARGET "${item}" APPEND PROPERTY
          IMPORTED_CXX_MODULES_COMPILE_${what}
          "$<TARGET_PROPERTY:${PROJECT_NAME}::options,INTERFACE_COMPILE_${what}>")
      endforeach()
      set_property(TARGET "${item}" APPEND PROPERTY
        IMPORTED_CXX_MODULES_COMPILE_FEATURES "cxx_std_${${prefix}_CXX_STANDARD}")
      set_target_properties("${item}" PROPERTIES CXX_EXTENSIONS OFF PK_MODULES_MATCHED ON)
    endif()
  endforeach()
endfunction()

# The clang-tidy command for targets with modules, from the one for every other:
# tidy_modules.py says what it can and can't read. Its cache goes by what a source
# includes, not by what it imports, so it is left out.
function(_pk_modules_tidy COMMAND_VAR)
  pk_get_state(MODULES_TIDY command)
  if(NOT command)
    pk_project_prefix(prefix)
    set(command ${${COMMAND_VAR}})
    set(tidy "${${prefix}_CLANG_TIDY_PATH}")
    if(${prefix}_SA_CACHE_DIR)
      list(REMOVE_AT command 0 1 2)
    endif()

    string(REGEX MATCH "^[0-9]+" major "${CMAKE_CXX_COMPILER_VERSION}")
    set(how skip)
    if(CMAKE_CXX_COMPILER_ID STREQUAL "Clang")
      pk_analyser_version(version "${tidy}")
      if(NOT version MATCHES "^${major}\\.")
        find_program(${prefix}_CLANG_TIDY_FOR_MODULES NAMES clang-tidy-${major})
        if(${prefix}_CLANG_TIDY_FOR_MODULES)
          list(TRANSFORM command REPLACE "^${tidy}$" "${${prefix}_CLANG_TIDY_FOR_MODULES}")
          set(tidy "${${prefix}_CLANG_TIDY_FOR_MODULES}")
          set(version "${major}.")
        endif()
      endif()
      if(version MATCHES "^${major}\\.")
        set(how read)
      endif()
    endif()
    if(how STREQUAL "skip")
      message(NOTICE
        "${PROJECT_NAME}: clang-tidy only reads the C++ modules of a Clang of its "
        "own version, and this is ${CMAKE_CXX_COMPILER_ID} ${CMAKE_CXX_COMPILER_VERSION}: "
        "it leaves out the sources that have or import one")
    endif()

    pk_get_state(PYTHON python)
    list(FIND command "${tidy}" at)
    list(INSERT command ${at}
      "${python}" "${PK_MODULE_DIR}/scripts/tidy_modules.py" ${how})
    pk_set_state(MODULES_TIDY "${command}")
  endif()
  set(${COMMAND_VAR} "${command}" PARENT_SCOPE)
endfunction()
