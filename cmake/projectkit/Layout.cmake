include("${CMAKE_CURRENT_LIST_DIR}/Constants.cmake")
include_guard(GLOBAL)

# The project tree: where each part of the project lives. A project without
# .pk/tree.conf has the classic tree (PK_TREE_DEFAULTS); one with it reads
# every part from it. The Python side (scripts/pklib/tree.py) writes and reads
# the same file, and keeps the same defaults and rules (tests check they agree).
#
# Headers, sources, apps and tests are a folder per library or app, and the
# path says where that is:
#
#   sources = src               src/NAME/ (a folder for each below it)
#   sources = libs/{name}/src   {name} is the library's, anywhere in the path
#   sources = src/.             right in src/, one library without its own folder

# Reads .pk/tree.conf of the project at ROOT once per configuration; parts
# are kept as global properties keyed by that root, so subprojects each keep
# their own tree.
function(_pk_tree_load ROOT)
  get_property(loaded GLOBAL PROPERTY "PK_TREE_LOADED:${ROOT}" SET)
  if(loaded)
    return()
  endif()
  set_property(GLOBAL PROPERTY "PK_TREE_LOADED:${ROOT}" TRUE)

  foreach(entry IN LISTS PK_TREE_DEFAULTS)
    string(REPLACE "=" ";" pair "${entry}")
    list(GET pair 0 part)
    list(GET pair 1 path)
    set_property(GLOBAL PROPERTY "PK_TREE:${ROOT}:${part}" "${path}")
  endforeach()
  set_property(GLOBAL PROPERTY "PK_TREE_OMIT:${ROOT}" "${PK_TREE_OMITTED}")

  set(file "${ROOT}/.pk/tree.conf")
  if(NOT EXISTS "${file}")
    return()
  endif()
  set_property(DIRECTORY "${ROOT}" APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS "${file}")

  file(STRINGS "${file}" lines ENCODING UTF-8)
  foreach(line IN LISTS lines)
    string(REGEX REPLACE "[ \t]#.*$" "" line "${line}")
    string(STRIP "${line}" line)
    if(line STREQUAL "" OR line MATCHES "^#")
      continue()
    endif()
    if(NOT line MATCHES "^(export[ \t]+)?(PK_TREE_)?([A-Za-z][A-Za-z0-9_-]*)[ \t]*=[ \t]*(.*)$")
      message(FATAL_ERROR
        "pk tree: ${file}: expected 'part = path', got '${line}'. Run "
        "'pk tree check' (or 'pk tree reset' to go back to the last tree that "
        "worked).")
    endif()
    string(TOLOWER "${CMAKE_MATCH_3}" part)
    string(REPLACE "_" "-" part "${part}")
    set(value "${CMAKE_MATCH_4}")
    string(REGEX REPLACE "^[\"']|[\"']$" "" value "${value}")
    string(STRIP "${value}" value)
    if(part STREQUAL "omit")
      string(REPLACE "," " " value "${value}")
      separate_arguments(value UNIX_COMMAND "${value}")
      set_property(GLOBAL PROPERTY "PK_TREE_OMIT:${ROOT}" "${value}")
    else()
      string(REGEX REPLACE "/+$" "" value "${value}")
      set_property(GLOBAL PROPERTY "PK_TREE:${ROOT}:${part}" "${value}")
    endif()
  endforeach()
endfunction()

# A part's path below ROOT, with {name} where a library's or app's name goes;
# '' is ROOT itself.
function(_pk_tree_pattern OUT_VAR PART ROOT)
  _pk_tree_load("${ROOT}")
  get_property(known GLOBAL PROPERTY "PK_TREE:${ROOT}:${PART}" SET)
  if(NOT known)
    message(FATAL_ERROR "pk_tree_dir (func): '${PART}' is not a part of the tree.")
  endif()
  get_property(path GLOBAL PROPERTY "PK_TREE:${ROOT}:${PART}")
  if(PART STREQUAL "deps" AND NOT path MATCHES "(^|/)deps\\.json$")
    cmake_path(APPEND path "deps.json")  # deps = conan is conan/deps.json
    cmake_path(NORMAL_PATH path)
  endif()
  if(PART MATCHES "^(headers|sources|apps|tests)$")
    if(path MATCHES "(^|/)\\.$")
      string(REGEX REPLACE "/?\\.$" "" path "${path}")
    elseif(NOT path MATCHES "{name}")
      string(APPEND path "/{name}")
    endif()
  endif()
  set(${OUT_VAR} "${path}" PARENT_SCOPE)
endfunction()

# pk_tree_dir(<out-var> <part> [NAME <library or app>] [ROOT <dir>])
#   The absolute folder of a part (kit, helpers, profiles, toolchains, cmake,
#   headers, sources, apps, tests, tools, or one of the project's own that
#   .pk/tree.conf names) of the current project. With NAME, the folder of that
#   library or app in headers, sources, apps or tests.
function(pk_tree_dir OUT_VAR PART)
  cmake_parse_arguments(ARG "" "NAME;ROOT" "" ${ARGN})
  if(NOT ARG_ROOT)
    set(ARG_ROOT "${PROJECT_SOURCE_DIR}")
  endif()
  _pk_tree_pattern(path "${PART}" "${ARG_ROOT}")
  if(ARG_NAME)
    string(REPLACE "{name}" "${ARG_NAME}" path "${path}")
  else()
    string(REGEX REPLACE "/?[^/]*{name}.*$" "" path "${path}")
  endif()
  if(path STREQUAL "")
    set(${OUT_VAR} "${ARG_ROOT}" PARENT_SCOPE)
  else()
    set(${OUT_VAR} "${ARG_ROOT}/${path}" PARENT_SCOPE)
  endif()
endfunction()

# pk_tree_has(<out-var> <part> [ROOT <dir>])
#   TRUE unless the tree leaves the part out ('omit = ...').
function(pk_tree_has OUT_VAR PART)
  cmake_parse_arguments(ARG "" "ROOT" "" ${ARGN})
  if(NOT ARG_ROOT)
    set(ARG_ROOT "${PROJECT_SOURCE_DIR}")
  endif()
  _pk_tree_load("${ARG_ROOT}")
  get_property(omit GLOBAL PROPERTY "PK_TREE_OMIT:${ARG_ROOT}")
  if(PART IN_LIST omit)
    set(${OUT_VAR} FALSE PARENT_SCOPE)
  else()
    set(${OUT_VAR} TRUE PARENT_SCOPE)
  endif()
endfunction()

# pk_tree_base_dir(<out-var> <part> <dir> [NAME <library or app>])
#   What headers in <dir> are included (and installed) relative to. For the
#   folder the tree gives NAME: the one above it when that is called NAME
#   (include/<name>/x.hpp is <name/x.hpp>), else the folder itself. For any
#   other: the part's folder when it is inside that, otherwise the parent of
#   <dir>, which keeps the last folder's name in installed paths.
function(pk_tree_base_dir OUT_VAR PART DIR)
  cmake_parse_arguments(ARG "" "NAME" "" ${ARGN})
  _pk_tree_pattern(pattern "${PART}" "${PROJECT_SOURCE_DIR}")
  cmake_path(GET DIR PARENT_PATH parent)
  if(ARG_NAME)
    pk_tree_dir(item_dir "${PART}" NAME "${ARG_NAME}")
    if("${item_dir}" STREQUAL "${DIR}")
      if(pattern MATCHES "(^|/){name}$")
        set(${OUT_VAR} "${parent}" PARENT_SCOPE)
      else()
        set(${OUT_VAR} "${DIR}" PARENT_SCOPE)
      endif()
      return()
    endif()
  endif()
  pk_tree_dir(part_dir "${PART}")
  cmake_path(IS_PREFIX part_dir "${DIR}" NORMALIZE inside)
  if(inside AND NOT pattern STREQUAL "" AND NOT pattern MATCHES "{name}.")
    set(${OUT_VAR} "${part_dir}" PARENT_SCOPE)
  else()
    set(${OUT_VAR} "${parent}" PARENT_SCOPE)
  endif()
endfunction()

# Takes other parts' files out of a list of what is in PART's folder: those
# in a deeper folder of another part (libs/{name}/tests in libs/{name}), and in
# a folder both have, those that are the other's by their name: core_test.cpp
# is the tests', main.cpp the app's. tree.py's place() has the same rules.
function(_pk_tree_own_files LIST_VAR PART)
  set(files ${${LIST_VAR}})
  if(NOT files)
    return()
  endif()
  # CMake before 3.26 has room for nine groups in a pattern
  set(fuzz "fuzz[_-][^/]*|fuzzer[_-][^/]*|[^/]*[._-]fuzz|[^/]*[._-]fuzzer")
  set(bench "bench[_-][^/]*|benchmark[_-][^/]*|[^/]*[._-]bench|[^/]*[._-]benchmark")
  set(tests "(^|/)(tests?([_-][^/]*)?|[^/]*[._-]tests?|[^/]*Tests?|${fuzz}|${bench})\\.(c|cc|cpp|cxx|c\\+\\+|h|hh|hpp|hxx|h\\+\\+)$")
  set(main "(^|/)([^/]*[_-])?main\\.(c|cc|cpp|cxx|c\\+\\+)$")

  _pk_tree_pattern(pattern "${PART}" "${PROJECT_SOURCE_DIR}")
  _pk_tree_depth(depth "${pattern}")
  _pk_regex_escape(root "${PROJECT_SOURCE_DIR}")
  # What a fuzz test is given, next to it
  string(APPEND tests "|^${root}/(.*/)?corpus/(${fuzz})/")
  set(beside "")
  foreach(other IN ITEMS headers sources apps tests tools)
    pk_tree_has(here ${other})
    if(other STREQUAL PART OR NOT here)
      continue()
    endif()
    _pk_tree_pattern(other_pattern ${other} "${PROJECT_SOURCE_DIR}")
    _pk_tree_depth(other_depth "${other_pattern}")
    if(other_pattern STREQUAL pattern)
      list(APPEND beside ${other})
    elseif(other_depth GREATER depth)
      _pk_regex_escape(folder "${other_pattern}")
      string(REPLACE "{name}" "[^/]+" folder "${folder}")
      list(FILTER files EXCLUDE REGEX "^${root}/${folder}/")
    endif()
  endforeach()

  if(PART STREQUAL "tests")
    if(beside)
      list(FILTER files INCLUDE REGEX "${tests}")
    endif()
  else()
    if("tests" IN_LIST beside)
      list(FILTER files EXCLUDE REGEX "${tests}")
    endif()
    if(PART STREQUAL "apps" AND ("sources" IN_LIST beside OR "headers" IN_LIST beside))
      list(FILTER files INCLUDE REGEX "${main}")
    elseif("apps" IN_LIST beside)
      list(FILTER files EXCLUDE REGEX "${main}")
    endif()
  endif()
  set(${LIST_VAR} "${files}" PARENT_SCOPE)
endfunction()

# How deep a folder is. Of two that are as deep the one without {name} is meant:
# src/app is the apps' beside the libraries' src/{name}.
function(_pk_tree_depth OUT_VAR PATTERN)
  set(depth 0)
  if(NOT PATTERN STREQUAL "")
    string(REGEX MATCHALL "/" slashes "${PATTERN}")
    list(LENGTH slashes depth)
    math(EXPR depth "2 * ${depth} + 2")
    if(NOT PATTERN MATCHES "{name}")
      math(EXPR depth "${depth} + 1")
    endif()
  endif()
  set(${OUT_VAR} ${depth} PARENT_SCOPE)
endfunction()

function(_pk_regex_escape OUT_VAR TEXT)
  string(REGEX REPLACE "([][+.*?^$()|\\\\-])" "\\\\\\1" TEXT "${TEXT}")
  set(${OUT_VAR} "${TEXT}" PARENT_SCOPE)
endfunction()

# A folder without a folder per library has room for one: a second one would
# be built from the first one's files.
function(_pk_tree_claim PART NAME DIR ARGUMENT)
  _pk_tree_pattern(pattern "${PART}" "${PROJECT_SOURCE_DIR}")
  if(pattern MATCHES "{name}")
    return()
  endif()
  set(property "PK_TREE_OWNER:${DIR}:${PART}")
  get_property(owner GLOBAL PROPERTY "${property}")
  if(owner AND NOT owner STREQUAL NAME)
    cmake_path(RELATIVE_PATH DIR BASE_DIRECTORY "${PROJECT_SOURCE_DIR}" OUTPUT_VARIABLE shown)
    message(FATAL_ERROR
      "'${NAME}' and '${owner}' would both be built from '${shown}/': the "
      "project's tree has no folder per library for its ${PART}. Give "
      "'${NAME}' a folder with '${ARGUMENT}', or every library its own: "
      "pk tree move ${PART} ${shown}/{name}")
  endif()
  set_property(GLOBAL PROPERTY "${property}" "${NAME}")
endfunction()
