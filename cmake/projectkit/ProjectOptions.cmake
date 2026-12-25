include_guard(GLOBAL)

include(CheckCompilerFlag)
include(CheckLinkerFlag)
include(CheckIPOSupported)

function(pk_try_compile_option target condition flag)
  pk_main_language(language)
  string(MAKE_C_IDENTIFIER "${PROJECT_NAME}_has_c_${flag}" probe)

  pk_frontend_variant(${language} variant)
  if(variant STREQUAL "GNU")
    string(APPEND CMAKE_REQUIRED_FLAGS " -Werror")
  endif()

  check_compiler_flag(${language} "${flag}" ${probe})

  if(${probe})
    target_compile_options(${target} INTERFACE "$<${condition}:${flag}>")
  endif()
endfunction()

function(pk_try_link_option target condition flag)
  pk_main_language(language)
  string(MAKE_C_IDENTIFIER "${PROJECT_NAME}_has_l_${flag}" probe)
  check_linker_flag(${language} "${flag}" ${probe})

  if(${probe})
    target_link_options(${target} INTERFACE "$<${condition}:${flag}>")
  endif()
endfunction()

# Whether a compiler cache can compile here. One that can't write its folder (a
# container's user with no home, a used up quota) fails every compile, and one
# in front of the compiler already (CXX="ccache g++") needs no second one.
function(pk_compiler_cache_works PROGRAM OUT_VAR)
  pk_main_language(lang)
  set(compiler "${CMAKE_${lang}_COMPILER}")
  file(REAL_PATH "${compiler}" real)
  cmake_path(GET real STEM real_name)
  if(real_name MATCHES "^(ccache|sccache)$")
    set(${OUT_VAR} FALSE PARENT_SCOPE)
    return()
  endif()

  set(key "${PROGRAM}|${compiler}")
  if(NOT "$CACHE{PK_COMPILER_CACHE_CHECKED}" STREQUAL key)
    set(dir "${CMAKE_BINARY_DIR}/CMakeFiles/pk-compiler-cache")
    if(lang STREQUAL "CXX")
      set(source check.cpp)
    else()
      set(source check.c)
    endif()
    # Never the same file twice: one the cache has already is only read from it,
    # and a cache nobody may write (another user's) would pass
    string(RANDOM LENGTH 12 unique)
    file(WRITE "${dir}/${source}" "int pk_check_${unique}(void) { return 0; }\n")
    pk_frontend_variant(${lang} variant)
    if(variant STREQUAL "MSVC")
      set(args /nologo /c ${source} /Focheck.obj)
    else()
      set(args -c ${source} -o check.o)
    endif()
    execute_process(COMMAND "${PROGRAM}" "${compiler}" ${args}
      WORKING_DIRECTORY "${dir}"
      RESULT_VARIABLE status OUTPUT_VARIABLE said ERROR_VARIABLE said)
    if(status EQUAL 0)
      set(works TRUE)
    else()
      set(works FALSE)
      string(REGEX REPLACE "\n.*$" "" said "${said}")
      message(NOTICE
        "${PROJECT_NAME}: building without ${PROGRAM}, it can't compile here "
        "(${said})")
    endif()
    set(PK_COMPILER_CACHE_CHECKED "${key}" CACHE INTERNAL "")
    set(PK_COMPILER_CACHE_WORKS "${works}" CACHE INTERNAL "")
  endif()
  set(${OUT_VAR} "$CACHE{PK_COMPILER_CACHE_WORKS}" PARENT_SCOPE)
endfunction()

macro(pk_add_options_target)
  pk_project_prefix(PK_PREFIX)
  set(_pk_target "${PROJECT_NAME}_options")
  pk_main_language(_pk_main_lang)

  set(${PK_PREFIX}_SANITIZE "" CACHE STRING
    "Comma-separated sanitizers: address, thread, leak, memory, undefined")

  option(${PK_PREFIX}_HARDENING "Compile and link with hardening flags" ON)
  option(${PK_PREFIX}_COVERAGE "Instrument for coverage" OFF)
  option(${PK_PREFIX}_REPRODUCIBLE "Strip build paths out of binaries" OFF)
  option(${PK_PREFIX}_LTO "Enable interprocedural optimization" OFF)
  option(${PK_PREFIX}_CCACHE "Use ccache or sccache when one is installed" ON)
  option(${PK_PREFIX}_REDUCE_SIZE "Strip dead code" ON)

  add_library(${_pk_target} INTERFACE)
  add_library(${PROJECT_NAME}::options ALIAS ${_pk_target})
  set_target_properties(${_pk_target} PROPERTIES EXPORT_NAME options)

  pk_compiler_ids(C _pk_gnu_c_ids _pk_msvc_c_ids)
  pk_compiler_ids(CXX _pk_gnu_cxx_ids _pk_msvc_cxx_ids)
  string(CONCAT _pk_gnu_like
    "$<OR:$<COMPILE_LANG_AND_ID:C,${_pk_gnu_c_ids}>,"
    "$<COMPILE_LANG_AND_ID:CXX,${_pk_gnu_cxx_ids}>>")
  set(_pk_msvc
    "$<OR:$<COMPILE_LANG_AND_ID:C,${_pk_msvc_c_ids}>,$<COMPILE_LANG_AND_ID:CXX,${_pk_msvc_cxx_ids}>>")

  pk_frontend_variant(${_pk_main_lang} _pk_variant)
  if(_pk_variant STREQUAL "GNU")
    set(${PK_PREFIX}_COMPILER_LIKE_GNU ON CACHE INTERNAL "")
    set(${PK_PREFIX}_COMPILER_IS_MSVC OFF CACHE INTERNAL "")
    set(_pk_compiler "${_pk_gnu_like}")
  elseif(_pk_variant STREQUAL "MSVC")
    set(${PK_PREFIX}_COMPILER_LIKE_GNU OFF CACHE INTERNAL "")
    set(${PK_PREFIX}_COMPILER_IS_MSVC ON CACHE INTERNAL "")
    set(_pk_compiler "${_pk_msvc}")
  else()
    message(FATAL_ERROR
      "Unsupported compiler front-end: ${_pk_variant}")
  endif()

  if(${PK_PREFIX}_SANITIZE)
    string(REPLACE "," ";" _pk_sanitizer_list "${${PK_PREFIX}_SANITIZE}")

    foreach(_pk_sanitizer IN LISTS _pk_sanitizer_list)
      if(NOT _pk_sanitizer MATCHES "^(address|thread|leak|memory|undefined)$")
        message(FATAL_ERROR
          "${PK_PREFIX}_SANITIZE entries must be address, thread, leak, memory "
          "or undefined, NOT '${_pk_sanitizer}'")
      endif()

      if(${PK_PREFIX}_COMPILER_IS_MSVC AND NOT _pk_sanitizer STREQUAL "address")
        message(FATAL_ERROR
          "MSVC only natively supports the 'address' sanitizer. "
          "'${_pk_sanitizer}' is not supported")
      endif()
    endforeach()

    if("thread" IN_LIST _pk_sanitizer_list)
      foreach(_pk_conflict address leak memory)
        if("${_pk_conflict}" IN_LIST _pk_sanitizer_list)
          message(FATAL_ERROR
            "The thread sanitizer cannot be combined with ${_pk_conflict}")
        endif()
      endforeach()
    endif()

    if(${PK_PREFIX}_COMPILER_LIKE_GNU)
      set(_pk_sanitize_flag "-fsanitize=${${PK_PREFIX}_SANITIZE}")

      target_compile_options(${_pk_target} INTERFACE
        "$<${_pk_gnu_like}:${_pk_sanitize_flag}>"
        "$<${_pk_gnu_like}:-fno-omit-frame-pointer>"
        "$<${_pk_gnu_like}:-g>")
      target_link_options(${_pk_target} INTERFACE
        "$<${_pk_gnu_like}:${_pk_sanitize_flag}>")
    else()
      set(_pk_sanitize_flag "/fsanitize=address")

      # cl refuses it with the runtime checks that CMake asks for in Debug: in
      # the flags, or with a property since CMake 4
      foreach(_pk_lang IN ITEMS C CXX)
        string(REGEX REPLACE "(^| )[/-]RTC[1csu]+" ""
          CMAKE_${_pk_lang}_FLAGS_DEBUG "${CMAKE_${_pk_lang}_FLAGS_DEBUG}")
      endforeach()
      set(CMAKE_MSVC_RUNTIME_CHECKS "")

      # The linker takes the library from what the objects say. Packages are
      # built without the sanitizer, and don't link with a standard library
      # that watches its strings and vectors with it
      target_compile_options(${_pk_target} INTERFACE
        "$<${_pk_msvc}:${_pk_sanitize_flag}>"
        "$<${_pk_msvc}:/Zi>"
        "$<${_pk_msvc}:/Oy->")
      target_compile_definitions(${_pk_target} INTERFACE
        "$<${_pk_msvc}:_DISABLE_VECTOR_ANNOTATION=>"
        "$<${_pk_msvc}:_DISABLE_STRING_ANNOTATION=>")
      target_link_options(${_pk_target} INTERFACE "$<${_pk_msvc}:/INCREMENTAL:NO>")
    endif()

    string(MAKE_C_IDENTIFIER
      "${PK_PREFIX}_HAS_SANITIZE_${${PK_PREFIX}_SANITIZE}" _pk_sanitize_probe)

    if(${PK_PREFIX}_COMPILER_LIKE_GNU)
      set(CMAKE_REQUIRED_LINK_OPTIONS "${_pk_sanitize_flag}")
    endif()
    check_compiler_flag(${_pk_main_lang} "${_pk_sanitize_flag}"
      ${_pk_sanitize_probe})
    unset(CMAKE_REQUIRED_LINK_OPTIONS)

    if(NOT ${_pk_sanitize_probe})
      if(MINGW AND CMAKE_${_pk_main_lang}_COMPILER_ID STREQUAL "GNU")
        message(FATAL_ERROR
          "GCC has no sanitizers on Windows. Visual Studio's compiler has the "
          "address sanitizer, and Clang in MSYS2's CLANG64 environment has "
          "address and undefined")
      else()
        message(FATAL_ERROR
          "This toolchain cannot build with ${_pk_sanitize_flag}; the runtime "
          "library is probably not installed")
      endif()
    endif()

    if(${PK_PREFIX}_COMPILER_IS_MSVC)
      foreach(_pk_lang IN ITEMS C CXX)
        foreach(_pk_config RELEASE RELWITHDEBINFO MINSIZEREL)
          set(_pk_var CMAKE_${_pk_lang}_FLAGS_${_pk_config})
          string(REPLACE "/O2" "/O2 /Oy-" ${_pk_var} "${${_pk_var}}")
          string(REPLACE "/O1" "/O1 /Oy-" ${_pk_var} "${${_pk_var}}")
          string(REPLACE "/Oy- /Oy-" "/Oy-" ${_pk_var} "${${_pk_var}}")
        endforeach()
      endforeach()
    endif()

    message(STATUS "${PROJECT_NAME}: sanitizers ${${PK_PREFIX}_SANITIZE}")
  endif()

  if(${PK_PREFIX}_HARDENING)
    if(${PK_PREFIX}_COMPILER_LIKE_GNU)
      foreach(_pk_flag IN ITEMS
          -fstack-protector-strong
          -fstack-clash-protection
          -fcf-protection=full
          -ftrivial-auto-var-init=zero)
        pk_try_compile_option(${_pk_target} "${_pk_compiler}" ${_pk_flag})
      endforeach()

      target_compile_definitions(${_pk_target} INTERFACE
        "$<$<COMPILE_LANG_AND_ID:CXX,${_pk_gnu_cxx_ids}>:_GLIBCXX_ASSERTIONS>")

      pk_try_link_option(${_pk_target} "${_pk_compiler}" LINKER:-z,relro)
      pk_try_link_option(${_pk_target} "${_pk_compiler}" LINKER:-z,now)
      pk_try_link_option(${_pk_target} "${_pk_compiler}" LINKER:-z,noexecstack)
    else()
      pk_try_compile_option(${_pk_target} "${_pk_compiler}" /GS)
      pk_try_compile_option(${_pk_target} "${_pk_compiler}" /guard:cf)
      pk_try_link_option(${_pk_target} "${_pk_compiler}" /guard:cf)
      pk_try_link_option(${_pk_target} "${_pk_compiler}" /NXCOMPAT)
      pk_try_link_option(${_pk_target} "${_pk_compiler}" /DYNAMICBASE)
      pk_try_compile_option(${_pk_target} "${_pk_compiler}" /initall)
      pk_try_link_option(${_pk_target} "${_pk_compiler}" /HIGHENTROPYVA)
    endif()

    # Both need an optimized build, which coverage (-O0) isn't. Whatever warns
    # stops --werror: a second definition where the GCC has one of its own
    # (Alpine, Gentoo), and level 3 with a GCC before 12, which only has 2.
    if(NOT ${PK_PREFIX}_SANITIZE AND NOT ${PK_PREFIX}_COVERAGE)
      set(_pk_fortify 3)
      if(CMAKE_${_pk_main_lang}_COMPILER_ID STREQUAL "GNU"
          AND CMAKE_${_pk_main_lang}_COMPILER_VERSION VERSION_LESS 12)
        set(_pk_fortify 2)
      endif()
      set(_pk_release "$<NOT:$<CONFIG:Debug>>")
      set(_pk_msvc_cxx "$<COMPILE_LANG_AND_ID:CXX,${_pk_msvc_cxx_ids}>")
      target_compile_options(${_pk_target} INTERFACE
        "$<$<AND:${_pk_gnu_like},${_pk_release}>:-U_FORTIFY_SOURCE>"
        "$<$<AND:${_pk_gnu_like},${_pk_release}>:-D_FORTIFY_SOURCE=${_pk_fortify}>")
      target_compile_definitions(${_pk_target} INTERFACE
        "$<$<AND:${_pk_msvc_cxx},${_pk_release}>:_SECURE_SCL=1>")
    endif()

    message(STATUS "${PROJECT_NAME}: hardening enabled")
  endif()

  if(${PK_PREFIX}_COVERAGE)
    if(${PK_PREFIX}_COMPILER_LIKE_GNU)
      set(CMAKE_REQUIRED_LINK_OPTIONS --coverage)
      check_compiler_flag(${_pk_main_lang} --coverage ${PK_PREFIX}_HAS_COVERAGE)
      unset(CMAKE_REQUIRED_LINK_OPTIONS)
      if(NOT ${PK_PREFIX}_HAS_COVERAGE)
        message(FATAL_ERROR
          "This toolchain cannot build with --coverage; the runtime library is "
          "probably not installed")
      endif()
      target_compile_options(${_pk_target} INTERFACE
        "$<${_pk_gnu_like}:--coverage>"
        "$<${_pk_gnu_like}:-g>"
        "$<${_pk_gnu_like}:-O0>")
      target_link_options(${_pk_target} INTERFACE
        "$<${_pk_gnu_like}:--coverage>")
    else()
      target_compile_options(${_pk_target} INTERFACE
        "$<${_pk_msvc}:/Zi>"
        "$<${_pk_msvc}:/Od>")
      target_link_options(${_pk_target} INTERFACE
        "$<${_pk_msvc}:/DEBUG>")
    endif()

    message(STATUS "${PROJECT_NAME}: coverage instrumentation enabled")
  endif()

  if(${PK_PREFIX}_REPRODUCIBLE)
    if(${PK_PREFIX}_COMPILER_LIKE_GNU)
      pk_try_compile_option(${_pk_target} "${_pk_compiler}"
        "-ffile-prefix-map=${PROJECT_SOURCE_DIR}=.")
      pk_try_compile_option(${_pk_target} "${_pk_compiler}" -fno-ident)
    else()
      pk_try_compile_option(${_pk_target} "${_pk_compiler}"
        "/pathmap:${PROJECT_SOURCE_DIR}=.")
      pk_try_compile_option(${_pk_target} "${_pk_compiler}"
        "/experimental:deterministic")
      pk_try_link_option(${_pk_target} "${_pk_compiler}" "/PDBALTPATH:%_PDB%")
    endif()

    message(STATUS "${PROJECT_NAME}: build paths mapped out of binaries")
  endif()

  if(${PK_PREFIX}_LTO)
    check_ipo_supported(RESULT _pk_ipo_supported OUTPUT _pk_ipo_error)

    if(_pk_ipo_supported)
      set(CMAKE_INTERPROCEDURAL_OPTIMIZATION TRUE)
      message(STATUS
        "${PROJECT_NAME}: interprocedural optimization enabled")
    else()
      message(FATAL_ERROR
        "${PK_PREFIX}_LTO is on but this toolchain cannot do it: "
        "${_pk_ipo_error}")
    endif()
  endif()

  if(${PK_PREFIX}_CCACHE)
    find_program(${PK_PREFIX}_COMPILER_CACHE NAMES ccache sccache)

    if(${PK_PREFIX}_COMPILER_CACHE)
      pk_compiler_cache_works("${${PK_PREFIX}_COMPILER_CACHE}" _pk_cache_works)
    endif()
    if(${PK_PREFIX}_COMPILER_CACHE AND _pk_cache_works)
      foreach(_pk_lang IN ITEMS C CXX)
        if(NOT CMAKE_${_pk_lang}_COMPILER_LAUNCHER)
          set(CMAKE_${_pk_lang}_COMPILER_LAUNCHER
            "${${PK_PREFIX}_COMPILER_CACHE}")
        endif()
      endforeach()
      message(STATUS
        "${PROJECT_NAME}: compiler cache ${${PK_PREFIX}_COMPILER_CACHE}")
    endif()
  endif()

  if(${PK_PREFIX}_REDUCE_SIZE)
    if(${PK_PREFIX}_COMPILER_LIKE_GNU)
      pk_try_link_option(${_pk_target} "${_pk_compiler}" "LINKER:--gc-sections")
      pk_try_compile_option(${_pk_target} "${_pk_compiler}" -ffunction-sections)
      pk_try_compile_option(${_pk_target} "${_pk_compiler}" -fdata-sections)
    else()
      pk_try_compile_option(${_pk_target} "${_pk_compiler}" /Gy)
      pk_try_link_option(${_pk_target} "${_pk_compiler}" /OPT:REF)
      pk_try_link_option(${_pk_target} "${_pk_compiler}" /OPT:ICF)
    endif()
  endif()
endmacro()
