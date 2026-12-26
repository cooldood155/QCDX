include_guard(GLOBAL)

# A folder's path for the start of a file(GLOB) pattern, where '[', '*' and '?'
# mean something else than the folder's name does.
function(pk_glob_path OUT_VAR DIR)
  string(REGEX REPLACE "([[*?])" "[\\1]" escaped "${DIR}")
  set(${OUT_VAR} "${escaped}" PARENT_SCOPE)
endfunction()

# Every file below a folder with one of these extensions. The project's own
# folder has the build trees and everything else below it, so only the files
# right in it count there.
function(_pk_glob_code OUT_VAR DIR)
  pk_glob_path(in "${DIR}")
  set(patterns "")
  foreach(extension IN LISTS ARGN)
    list(APPEND patterns "${in}/*.${extension}")
  endforeach()
  if(DIR STREQUAL PROJECT_SOURCE_DIR)
    file(GLOB found CONFIGURE_DEPENDS ${patterns})
  else()
    file(GLOB_RECURSE found CONFIGURE_DEPENDS ${patterns})
  endif()
  set(${OUT_VAR} "${found}" PARENT_SCOPE)
endfunction()

# SOURCE_PART and INCLUDE_PART say that a folder is the one the project's tree
# gives NAME for that part (sources, headers, apps, tests): the files of other
# parts in it are left out.
function(pk_collect_components NAME)
  set(options
    REQUIRE_SOURCES
    REQUIRE_PUBLIC_HEADERS
    REQUIRE_PRIVATE_HEADERS)
  set(one_value_args
    SOURCE_DIR
    SOURCE_PART
    INCLUDE_DIR
    INCLUDE_PART
    OUT_SOURCES
    OUT_PUBLIC_HEADERS
    OUT_PRIVATE_HEADERS
    OUT_MODULES)

  cmake_parse_arguments(ARG
    "${options}" "${one_value_args}" "" ${ARGN})

  set(sources "")
  set(private_headers "")
  set(public_headers "")
  set(modules "")

  if(ARG_SOURCE_DIR)
    _pk_glob_code(sources "${ARG_SOURCE_DIR}" ${PK_SOURCE_EXTENSIONS})
    _pk_glob_code(private_headers "${ARG_SOURCE_DIR}" ${PK_HEADER_EXTENSIONS})
    _pk_glob_code(modules "${ARG_SOURCE_DIR}" ${PK_MODULE_EXTENSIONS})
    if(ARG_SOURCE_PART)
      _pk_tree_own_files(sources ${ARG_SOURCE_PART})
      _pk_tree_own_files(private_headers ${ARG_SOURCE_PART})
      _pk_tree_own_files(modules ${ARG_SOURCE_PART})
    endif()
  endif()

  if(ARG_INCLUDE_DIR)
    _pk_glob_code(public_headers "${ARG_INCLUDE_DIR}" ${PK_HEADER_EXTENSIONS})
    _pk_glob_code(public_modules "${ARG_INCLUDE_DIR}" ${PK_MODULE_EXTENSIONS})
    if(ARG_INCLUDE_PART)
      _pk_tree_own_files(public_headers ${ARG_INCLUDE_PART})
      _pk_tree_own_files(public_modules ${ARG_INCLUDE_PART})
    endif()
    list(APPEND modules ${public_modules})
    list(REMOVE_DUPLICATES modules)
  endif()

  # Headers next to their sources are public, except in a folder called private
  if(public_headers AND "${ARG_INCLUDE_DIR}" STREQUAL "${ARG_SOURCE_DIR}")
    _pk_regex_escape(folder "${ARG_SOURCE_DIR}")
    list(FILTER private_headers INCLUDE REGEX "^${folder}/(.*/)?private/")
    if(private_headers)
      list(REMOVE_ITEM public_headers ${private_headers})
    endif()
  endif()

  if(NOT sources AND ARG_REQUIRE_SOURCES)
    message(FATAL_ERROR
      "pk_collect_components (func): no sources found for '${NAME}' in "
      "'${ARG_SOURCE_DIR}'. Expected files following the format "
      "'*.<cpp|cxx|cc|c|c++>'.")
  endif()
  if(NOT public_headers AND ARG_REQUIRE_PUBLIC_HEADERS)
    message(FATAL_ERROR
      "pk_collect_components (func): no public headers found for '${NAME}' "
      "in '${ARG_INCLUDE_DIR}'. Expected files following the format "
      "'*.<hpp|hxx|hh|h|h++|ipp|tpp|txx|inl>'.")
  endif()
  if(NOT private_headers AND ARG_REQUIRE_PRIVATE_HEADERS)
    message(FATAL_ERROR
      "pk_collect_components (func): no private headers found for "
      "'${NAME}' in '${ARG_SOURCE_DIR}'. Expected files following the format "
      "'*.<hpp|hxx|hh|h|h++|ipp|tpp|txx|inl>'.")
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
  if(ARG_OUT_MODULES)
    set(${ARG_OUT_MODULES} "${modules}" PARENT_SCOPE)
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
    if(path MATCHES "\\.(cc|cpp|cxx|c\\+\\+)$" OR path MATCHES "${PK_MODULE_REGEX}")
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
