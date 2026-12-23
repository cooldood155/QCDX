include_guard(GLOBAL)

# A folder's path for the start of a file(GLOB) pattern, where '[', '*' and '?'
# mean something else than the folder's name does.
function(pk_glob_path OUT_VAR DIR)
  string(REGEX REPLACE "([[*?])" "[\\1]" escaped "${DIR}")
  set(${OUT_VAR} "${escaped}" PARENT_SCOPE)
endfunction()

function(pk_collect_components NAME)
  set(options
    REQUIRE_SOURCES
    REQUIRE_PUBLIC_HEADERS
    REQUIRE_PRIVATE_HEADERS)
  set(one_value_args
    SOURCE_DIR
    INCLUDE_DIR
    OUT_SOURCES
    OUT_PUBLIC_HEADERS
    OUT_PRIVATE_HEADERS)

  cmake_parse_arguments(ARG
    "${options}" "${one_value_args}" "" ${ARGN})

  set(sources "")
  set(private_headers "")
  set(public_headers "")

  if(ARG_SOURCE_DIR)
    pk_glob_path(in "${ARG_SOURCE_DIR}")
    file(GLOB_RECURSE sources CONFIGURE_DEPENDS
      "${in}/*.cpp" "${in}/*.cxx" "${in}/*.cc" "${in}/*.c")
    file(GLOB_RECURSE private_headers CONFIGURE_DEPENDS
      "${in}/*.hpp" "${in}/*.hxx" "${in}/*.hh" "${in}/*.h")
  endif()

  if(ARG_INCLUDE_DIR)
    pk_glob_path(in "${ARG_INCLUDE_DIR}")
    file(GLOB_RECURSE public_headers CONFIGURE_DEPENDS
      "${in}/*.hpp" "${in}/*.hxx" "${in}/*.hh" "${in}/*.h")
  endif()

  if(NOT sources AND ARG_REQUIRE_SOURCES)
    message(FATAL_ERROR
      "pk_collect_components (func): no sources found for '${NAME}' in "
      "'${ARG_SOURCE_DIR}'. Expected files following the format "
      "'*.<cpp|cxx|cc|c>'.")
  endif()
  if(NOT public_headers AND ARG_REQUIRE_PUBLIC_HEADERS)
    message(FATAL_ERROR
      "pk_collect_components (func): no public headers found for '${NAME}' "
      "in '${ARG_INCLUDE_DIR}'. Expected files following the format "
      "'*.<hpp|hxx|hh|h>'.")
  endif()
  if(NOT private_headers AND ARG_REQUIRE_PRIVATE_HEADERS)
    message(FATAL_ERROR
      "pk_collect_components (func): no private headers found for "
      "'${NAME}' in '${ARG_SOURCE_DIR}'. Expected files following the format "
      "'*.<hpp|hxx|hh|h>'.")
  endif()

  if(ARG_OUT_SOURCES)
    set(${ARG_OUT_SOURCES} "${sources}" PARENT_SCOPE)
  endif()
  if(ARG_OUT_PUBLIC_HEADERS)
    set(${ARG_OUT_PUBLIC_HEADERS} "${public_headers}" PARENT_SCOPE)
  endif()
  if(ARG_OUT_PRIVATE_HEADERS)
    set(${ARG_OUT_PRIVATE_HEADERS} "${private_headers}" PARENT_SCOPE)
  endif()
endfunction()

function(pk_resolve_files OUT_VAR LABEL PATTERN)
  set(resolved "")
  foreach(path IN LISTS ARGN)
    cmake_path(ABSOLUTE_PATH path
      BASE_DIRECTORY "${CMAKE_CURRENT_SOURCE_DIR}" NORMALIZE)
    string(TOLOWER "${path}" path_lower)
    if(NOT EXISTS "${path}" OR IS_DIRECTORY "${path}")
      message(FATAL_ERROR
        "pk_resolve_files (func): ${LABEL} file does not exist: '${path}'.")
    elseif(NOT path_lower MATCHES "${PATTERN}")
      message(FATAL_ERROR
        "pk_resolve_files (func): ${LABEL} file has the wrong extension: "
        "'${path}'.")
    endif()
    list(APPEND resolved "${path}")
  endforeach()
  list(REMOVE_DUPLICATES resolved)
  set(${OUT_VAR} "${resolved}" PARENT_SCOPE)
endfunction()

function(pk_resolve_language OUT_LANGUAGE OUT_SOURCE_LANGUAGES LABEL REQUESTED)
  set(source_languages "")
  foreach(path IN LISTS ARGN)
    if(path MATCHES "\\.(cc|cpp|cxx)$")
      list(APPEND source_languages "CXX")
    elseif(path MATCHES "\\.c$")
      list(APPEND source_languages "C")
    endif()
  endforeach()
  list(REMOVE_DUPLICATES source_languages)

  if(REQUESTED)
    if(NOT REQUESTED MATCHES "^(C|CXX)$")
      message(FATAL_ERROR
        "pk_resolve_language (func): ${LABEL} 'LANGUAGE' must be C or CXX, "
        "not '${REQUESTED}'.")
    endif()
    set(language "${REQUESTED}")
  elseif("CXX" IN_LIST source_languages)
    set(language "CXX")
  elseif("C" IN_LIST source_languages)
    set(language "C")
  else()
    set(language "CXX")
  endif()

  set(${OUT_LANGUAGE} "${language}" PARENT_SCOPE)
  set(${OUT_SOURCE_LANGUAGES} "${source_languages}" PARENT_SCOPE)
endfunction()
