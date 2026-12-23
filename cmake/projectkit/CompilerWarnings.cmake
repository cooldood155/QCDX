include_guard(GLOBAL)

function(pk_add_warnings_target)
  pk_project_prefix(prefix)
  set(target "${PROJECT_NAME}_warnings")

  add_library(${target} INTERFACE)
  add_library(${PROJECT_NAME}::warnings ALIAS ${target})
  set_target_properties(${target} PROPERTIES EXPORT_NAME warnings)

  pk_compiler_ids(C gnu_c_ids msvc_c_ids)
  pk_compiler_ids(CXX gnu_cxx_ids msvc_cxx_ids)

  set(gnu_common
    -Wall
    -Wextra
    -Wpedantic
    -Wshadow
    -Wcast-align
    -Wsign-conversion
    -Wnull-dereference
    -Wdouble-promotion
    -Wformat=2
    -Wimplicit-fallthrough)

  set(gnu_c ${gnu_common}
    -Wstrict-prototypes
    -Wmissing-prototypes)

  set(gnu_cxx ${gnu_common}
    -Wnon-virtual-dtor
    -Wold-style-cast)

  set(msvc_c
    /W4
    /w14826)

  set(msvc_cxx ${msvc_c}
    /permissive-
    /w14640)

  target_compile_options(${target} INTERFACE
    "$<$<COMPILE_LANG_AND_ID:C,${gnu_c_ids}>:${gnu_c}>"
    "$<$<COMPILE_LANG_AND_ID:CXX,${gnu_cxx_ids}>:${gnu_cxx}>"
    "$<$<COMPILE_LANG_AND_ID:C,${msvc_c_ids}>:${msvc_c}>"
    "$<$<COMPILE_LANG_AND_ID:CXX,${msvc_cxx_ids}>:${msvc_cxx}>")

  if(${prefix}_WERROR)
    target_compile_options(${target} INTERFACE
      "$<$<COMPILE_LANG_AND_ID:C,${gnu_c_ids}>:-Werror>"
      "$<$<COMPILE_LANG_AND_ID:CXX,${gnu_cxx_ids}>:-Werror>"
      "$<$<COMPILE_LANG_AND_ID:C,${msvc_c_ids}>:/WX>"
      "$<$<COMPILE_LANG_AND_ID:CXX,${msvc_cxx_ids}>:/WX>")

    set(gnu_noisy
      -Wno-error=maybe-uninitialized
      -Wno-error=null-dereference
      -Wno-error=array-bounds
      -Wno-error=stringop-overflow)
    set(gnu_noisy_cxx ${gnu_noisy})
    # A GCC without the warning takes this for an error: it came with 13
    if(CMAKE_CXX_COMPILER_VERSION VERSION_GREATER_EQUAL 13)
      list(APPEND gnu_noisy_cxx -Wno-error=dangling-reference)
    endif()

    target_compile_options(${target} INTERFACE
      "$<$<COMPILE_LANG_AND_ID:C,GNU>:${gnu_noisy}>"
      "$<$<COMPILE_LANG_AND_ID:CXX,GNU>:${gnu_noisy_cxx}>")
  endif()
endfunction()
