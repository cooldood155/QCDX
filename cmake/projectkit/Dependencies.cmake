include_guard(GLOBAL)

# deps.json is the source for third-party packages. Its "manager" says where
# they come from, and a package's own "manager" overrides it for that package:
#
#   conan   (default) Conan installs them first, conanfile.py reads deps.json
#   vcpkg   vcpkg's toolchain installs them (vcpkg.json, which pk writes)
#   fetch   this module downloads each one's source while configuring
#           (FetchContent), from the package's "fetch" entry
#   cpm     CPM.cmake downloads each one's source, from its "cpm" entry
#   xrepo   xrepo.cmake installs each one with xmake's xrepo
#   system  find_package() finds what the system has; nothing is downloaded
#   conda   find_package() finds them in the conda environment pk made
#           (build/conda), PK_CONDA_PREFIX or the active one (CONDA_PREFIX)
#   spack   find_package() finds them in the Spack view pk made
#           (build/spack/view) or PK_SPACK_VIEW
#
# This module reads it (what to find and link), and 'pk dep' edits it.
#
#   pk_deps_find(<name>...)       # find_package() exactly following deps.json
#   pk_deps_link(TARGETS <t>... ROLE <r> [PUBLIC <n>...] [PRIVATE <n>...]
#                [INTERFACE <n>...])   # find + link + check, used by DEPS_*
#   pk_deps_export_find_calls(<out> <targets>...)
#                                      # find_dependency() lines for installs
#
# Every configuration generates <build>/pk-deps-usage.json: which target uses
# which package, directly and through other targets. 'pk dep ls|why|tree' read
# from the pk-deps-usage.json file, and 'pk sbom' what is behind what ships.
#
# Schema and rules documented at: cmake/projectkit/docs/PK_DEP.md.

function(_pk_json_quote OUT_VAR value)
  string(REPLACE "\\" "\\\\" value "${value}")
  string(REPLACE "\"" "\\\"" value "${value}")
  # JSON has no tab or other control character in a string, and a CMake with a
  # newer jsoncpp (Arch's, openSUSE's) refuses one: a folder can be called that
  string(ASCII 1 first)
  string(ASCII 31 last)
  if(value MATCHES "[${first}-${last}]")
    foreach(code RANGE 1 31)
      string(ASCII ${code} character)
      math(EXPR hex "${code} + 256" OUTPUT_FORMAT HEXADECIMAL)
      string(REPLACE "0x1" "\\u00" hex "${hex}")
      string(REPLACE "${character}" "${hex}" value "${value}")
    endforeach()
  endif()
  set(${OUT_VAR} "\"${value}\"" PARENT_SCOPE)
endfunction()

# Reads one optional member; missing members give 'default'.
function(_pk_json_get OUT_VAR json default)
  string(JSON value ERROR_VARIABLE err GET "${json}" ${ARGN})
  if(err)
    set(value "${default}")
  endif()
  set(${OUT_VAR} "${value}" PARENT_SCOPE)
endfunction()

function(_pk_json_array OUT_VAR json)
  set(items "")
  string(JSON type ERROR_VARIABLE err TYPE "${json}" ${ARGN})
  if(NOT err)
    if(NOT type STREQUAL "ARRAY")
      string(JOIN "." where ${ARGN})
      message(FATAL_ERROR "deps.json: '${where}' must be an array of strings.")
    endif()

    string(JSON count LENGTH "${json}" ${ARGN})
    if(count GREATER 0)
      math(EXPR last "${count} - 1")
      foreach(i RANGE ${last})
        string(JSON item GET "${json}" ${ARGN} ${i})
        list(APPEND items "${item}")
      endforeach()
    endif()
  endif()

  set(${OUT_VAR} "${items}" PARENT_SCOPE)
endfunction()

function(_pk_deps_fail name message_text)
  pk_get_state(DEPS_MANIFEST manifest)
  message(FATAL_ERROR "${manifest}: package '${name}': ${message_text}")
endfunction()

# Loads and validates deps.json once per project. Called from pk_project_setup;
# a malformed manifest stops configuration.
function(_pk_deps_load)
  pk_get_state(DEPS_LOADED loaded)
  if(loaded)
    return()
  endif()
  pk_set_state(DEPS_LOADED TRUE)

  if(DEFINED PK_DEPS_MANIFEST)
    set(manifest "${PK_DEPS_MANIFEST}")
  else()
    pk_tree_dir(manifest deps)
  endif()
  pk_set_state(DEPS_MANIFEST "${manifest}")
  pk_set_state(DEPS_NAMES "")
  pk_set_state(DEPS_MANAGER conan)

  cmake_language(DEFER DIRECTORY "${PROJECT_SOURCE_DIR}"
    CALL _pk_deps_write_report "${PROJECT_NAME}")

  if(NOT EXISTS "${manifest}")
    pk_set_state(DEPS_HAVE_MANIFEST FALSE)
    return()
  endif()
  pk_set_state(DEPS_HAVE_MANIFEST TRUE)
  set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS "${manifest}")

  file(READ "${manifest}" json)
  string(JSON schema ERROR_VARIABLE err GET "${json}" schema)
  if(err)
    message(FATAL_ERROR "${manifest}: not valid JSON or no 'schema': ${err}")
  endif()
  if(NOT schema EQUAL 1)
    message(FATAL_ERROR "${manifest}: unsupported schema '${schema}', expected 1.")
  endif()

  _pk_json_get(manager "${json}" "conan" manager)
  if(NOT manager IN_LIST PK_DEPS_MANAGERS)
    string(JOIN ", " managers ${PK_DEPS_MANAGERS})
    message(FATAL_ERROR "${manifest}: 'manager' is '${manager}', expected one of: ${managers}.")
  endif()
  pk_set_state(DEPS_MANAGER "${manager}")

  string(JSON count ERROR_VARIABLE err LENGTH "${json}" packages)
  if(err)
    message(FATAL_ERROR "${manifest}: needs a 'packages' object: ${err}")
  endif()

  set(names "")
  set(all_targets "")
  if(count GREATER 0)
    math(EXPR last "${count} - 1")
    foreach(i RANGE ${last})
      string(JSON name MEMBER "${json}" packages ${i})
      if(NOT name MATCHES "^[a-z0-9_][a-z0-9_.+-]*$")
        _pk_deps_fail("${name}" "names are lowercase Conan package names.")
      endif()

      _pk_json_get(ref "${json}" "" packages "${name}" ref)
      string(FIND "${ref}" "${name}/" at)
      if(NOT at EQUAL 0)
        _pk_deps_fail("${name}" "'ref' must start with '${name}/', got '${ref}'.")
      endif()

      _pk_json_get(kind "${json}" "requires" packages "${name}" kind)
      if(NOT kind IN_LIST PK_DEPS_KINDS)
        string(JOIN ", " kinds ${PK_DEPS_KINDS})
        _pk_deps_fail("${name}" "'kind' is '${kind}', expected one of: ${kinds}.")
      endif()

      _pk_json_get(pkg_manager "${json}" "${manager}" packages "${name}" manager)
      if(NOT pkg_manager IN_LIST PK_DEPS_MANAGERS)
        string(JOIN ", " managers ${PK_DEPS_MANAGERS})
        _pk_deps_fail("${name}" "'manager' is '${pkg_manager}', expected one of: ${managers}.")
      endif()

      string(JSON cmake_type ERROR_VARIABLE err TYPE "${json}" packages "${name}" cmake)
      if(err)
        set(cmake_type "NULL")
      endif()

      set(pkg "")
      set(version "")
      set(components "")
      set(targets "")
      if(cmake_type STREQUAL "OBJECT")
        if(kind STREQUAL "tool")
          _pk_deps_fail("${name}" "tool packages run at build time and have no 'cmake' section.")
        endif()
        _pk_json_get(pkg "${json}" "" packages "${name}" cmake package)
        _pk_json_get(version "${json}" "" packages "${name}" cmake version)
        _pk_json_array(components "${json}" packages "${name}" cmake components)
        _pk_json_array(targets "${json}" packages "${name}" cmake targets)
        _pk_json_array(extra_targets "${json}" packages "${name}" cmake extra_targets)
        if(pkg STREQUAL "" OR NOT targets)
          _pk_deps_fail("${name}" "'cmake' needs 'package' and a non-empty 'targets' list "
            "(run 'pk dep set ${name} --discover' to fill them from Conan).")
        endif()
        foreach(t IN LISTS targets extra_targets)
          if(t IN_LIST all_targets)
            _pk_deps_fail("${name}" "CMake target '${t}' is claimed by two packages.")
          endif()
          list(APPEND all_targets "${t}")
          pk_set_state(DEPS_TARGET_OWNER_${t} "${name}")
        endforeach()
      elseif(cmake_type STREQUAL "BOOLEAN" OR cmake_type STREQUAL "NULL")
        if(NOT kind STREQUAL "tool")
          _pk_json_get(flag "${json}" "missing" packages "${name}" cmake)
          if(flag STREQUAL "missing")
            _pk_deps_fail("${name}" "needs a 'cmake' section, or \"cmake\": false for a "
              "package that is not used through find_package().")
          endif()
        endif()
      else()
        _pk_deps_fail("${name}" "'cmake' must be an object or false.")
      endif()

      _pk_json_get(transitive_headers "${json}" "OFF"
        packages "${name}" traits transitive_headers)

      _pk_json_get(fetch_git "${json}" "" packages "${name}" fetch git)
      _pk_json_get(fetch_tag "${json}" "" packages "${name}" fetch tag)
      _pk_json_get(fetch_url "${json}" "" packages "${name}" fetch url)
      _pk_json_get(fetch_sha256 "${json}" "" packages "${name}" fetch sha256)
      _pk_json_get(fetch_module_path "${json}" "" packages "${name}" fetch module_path)
      if(pkg_manager STREQUAL "fetch" AND NOT kind STREQUAL "tool" AND NOT pkg STREQUAL "")
        if(fetch_git STREQUAL "" AND fetch_url STREQUAL "")
          _pk_deps_fail("${name}" "the fetch manager needs a 'fetch' entry: "
            "{\"git\": URL, \"tag\": TAG} or {\"url\": URL, \"sha256\": HASH} "
            "('pk dep switch fetch' fills in the ones QCDX knows).")
        endif()
        if(NOT fetch_git STREQUAL "" AND fetch_tag STREQUAL "")
          _pk_deps_fail("${name}" "'fetch' with 'git' needs a 'tag' (or a commit) to pin it.")
        endif()
        if(NOT fetch_url STREQUAL "" AND NOT fetch_sha256 MATCHES "^[0-9a-fA-F]+$")
          _pk_deps_fail("${name}" "'fetch' with 'url' needs its 'sha256' to pin it.")
        endif()
      endif()
      pk_set_state(DEPS_${name}_FETCH_GIT "${fetch_git}")
      pk_set_state(DEPS_${name}_FETCH_TAG "${fetch_tag}")
      pk_set_state(DEPS_${name}_FETCH_URL "${fetch_url}")
      pk_set_state(DEPS_${name}_FETCH_SHA256 "${fetch_sha256}")
      pk_set_state(DEPS_${name}_FETCH_MODULE_PATH "${fetch_module_path}")

      set(cpm_fields source git tag url sha256 version source_subdir module_path)
      foreach(field IN LISTS cpm_fields)
        _pk_json_get(cpm_${field} "${json}" "" packages "${name}" cpm ${field})
      endforeach()
      _pk_json_array(cpm_options "${json}" packages "${name}" cpm options)
      if(pkg_manager STREQUAL "cpm" AND NOT kind STREQUAL "tool" AND NOT pkg STREQUAL "")
        if(cpm_source STREQUAL "" AND cpm_git STREQUAL "" AND cpm_url STREQUAL "")
          _pk_deps_fail("${name}" "the cpm manager needs a 'cpm' entry: "
            "{\"source\": \"gh:OWNER/REPO@VERSION\"}, {\"git\": URL, \"tag\": TAG} or "
            "{\"url\": URL, \"sha256\": HASH} ('pk dep switch cpm' fills in the ones QCDX knows).")
        endif()
        if(NOT cpm_source STREQUAL "" AND NOT cpm_source MATCHES "[@#]")
          _pk_deps_fail("${name}" "'cpm' 'source' needs a version or a tag to pin it: "
            "gh:OWNER/REPO@VERSION or gh:OWNER/REPO#TAG (an archive is {\"url\": URL, \"sha256\": HASH}).")
        endif()
        if(NOT cpm_git STREQUAL "" AND cpm_tag STREQUAL "")
          _pk_deps_fail("${name}" "'cpm' with 'git' needs a 'tag' (or a commit) to pin it.")
        endif()
        if(NOT cpm_url STREQUAL "" AND NOT cpm_sha256 MATCHES "^[0-9a-fA-F]+$")
          _pk_deps_fail("${name}" "'cpm' with 'url' needs its 'sha256' to pin it.")
        endif()
      endif()
      foreach(field IN LISTS cpm_fields)
        string(TOUPPER "${field}" upper)
        pk_set_state(DEPS_${name}_CPM_${upper} "${cpm_${field}}")
      endforeach()
      pk_set_state(DEPS_${name}_CPM_OPTIONS "${cpm_options}")

      _pk_json_get(xrepo_package "${json}" "${name}" packages "${name}" xrepo package)
      _pk_json_get(xrepo_version "${json}" "" packages "${name}" xrepo version)
      _pk_json_get(xrepo_configs "${json}" "" packages "${name}" xrepo configs)
      if(xrepo_version STREQUAL "")
        string(LENGTH "${name}/" skip)
        string(SUBSTRING "${ref}" ${skip} -1 xrepo_version)
        if(xrepo_version MATCHES "^\\[(.*)\\]$")
          string(STRIP "${CMAKE_MATCH_1}" xrepo_version)
        endif()
        if(xrepo_version STREQUAL "*")
          set(xrepo_version "")
        endif()
      endif()
      set(xrepo_spec "${xrepo_package}")
      if(NOT xrepo_version STREQUAL "")
        string(APPEND xrepo_spec " ${xrepo_version}")
      endif()
      pk_set_state(DEPS_${name}_XREPO_SPEC "${xrepo_spec}")
      pk_set_state(DEPS_${name}_XREPO_CONFIGS "${xrepo_configs}")
      pk_set_state(DEPS_${name}_MANAGER "${pkg_manager}")

      pk_set_state(DEPS_${name}_REF "${ref}")
      pk_set_state(DEPS_${name}_KIND "${kind}")
      pk_set_state(DEPS_${name}_PACKAGE "${pkg}")
      pk_set_state(DEPS_${name}_VERSION "${version}")
      pk_set_state(DEPS_${name}_COMPONENTS "${components}")
      pk_set_state(DEPS_${name}_TARGETS "${targets}")
      pk_set_state(DEPS_${name}_TRANSITIVE_HEADERS "${transitive_headers}")
      list(APPEND names "${name}")
    endforeach()
  endif()

  pk_set_state(DEPS_NAMES "${names}")
endfunction()

function(_pk_deps_require name)
  _pk_deps_load()
  pk_get_state(DEPS_NAMES names)

  if(NOT name IN_LIST names)
    pk_get_state(DEPS_HAVE_MANIFEST have)
    pk_get_state(DEPS_MANIFEST manifest)
    if(NOT have)
      message(FATAL_ERROR
        "'${name}' is used as a dependency but there is no ${manifest}; "
        "create it with 'pk dep add <ref>'.")
    endif()

    string(REPLACE ";" ", " known "${names}")
    message(FATAL_ERROR
      "'${name}' is not in ${manifest} (known: ${known}). Add it with "
      "'pk dep add ${name}/<version-or-range>'.")
  endif()
endfunction()

# Where the fetch manager keeps sources, shared by every build tree and
# project: PK_FETCH_CACHE (cache variable or environment), else
# $PK_HOME/fetch, else ~/.pk/fetch. OFF keeps them in each build tree.
function(_pk_fetch_cache OUT_VAR)
  if(DEFINED PK_FETCH_CACHE)
    set(root "${PK_FETCH_CACHE}")
  elseif(DEFINED ENV{PK_FETCH_CACHE})
    set(root "$ENV{PK_FETCH_CACHE}")
  elseif(DEFINED ENV{PK_HOME})
    set(root "$ENV{PK_HOME}/fetch")
  elseif(DEFINED ENV{USERPROFILE} AND CMAKE_HOST_WIN32)
    set(root "$ENV{USERPROFILE}/.pk/fetch")
  else()
    set(root "$ENV{HOME}/.pk/fetch")
  endif()
  if(root MATCHES "^(OFF|off|0|FALSE|false|NO|no)$")
    set(root "")
  endif()
  file(TO_CMAKE_PATH "${root}" root)
  set(${OUT_VAR} "${root}" PARENT_SCOPE)
endfunction()

# The fetch manager: downloads the package's source and adds it to the build.
# The source is downloaded once per pin (git tag or sha256) into the fetch
# cache and reused by every tree and project after that; a lock keeps two
# configures from filling the same folder at once, and a folder is only used
# once it was filled completely. OVERRIDE_FIND_PACKAGE makes the
# find_package() after it find these targets; SYSTEM keeps the package's own
# headers out of the project's warnings, EXCLUDE_FROM_ALL builds only what
# the project links. They come first: CMake 3.25.1 (Debian 12) takes a SYSTEM
# after the source for one more value of what is before it.
# FETCHCONTENT_SOURCE_DIR_<PKG> is a folder of yours instead (pk gives it for a
# package of the same workspace).
function(_pk_deps_fetch name pkg)
  pk_get_state(DEPS_${name}_FETCH_GIT git)
  pk_get_state(DEPS_${name}_FETCH_TAG tag)
  pk_get_state(DEPS_${name}_FETCH_URL url)
  pk_get_state(DEPS_${name}_FETCH_SHA256 sha256)
  pk_get_state(DEPS_${name}_FETCH_MODULE_PATH module_path)

  string(TOLOWER "${pkg}" content)
  include(FetchContent)
  set(source SYSTEM EXCLUDE_FROM_ALL OVERRIDE_FIND_PACKAGE)
  if(NOT git STREQUAL "")
    list(APPEND source GIT_REPOSITORY "${git}" GIT_TAG "${tag}" GIT_SHALLOW TRUE GIT_PROGRESS FALSE
      GIT_CONFIG advice.detachedHead=false)
  else()
    list(APPEND source URL "${url}" URL_HASH "SHA256=${sha256}" DOWNLOAD_EXTRACT_TIMESTAMP TRUE)
  endif()
  _pk_deps_export("${pkg}")
  _pk_fetch_cache(cache_root)
  string(TOUPPER "${content}" content_upper)
  if(cache_root STREQUAL "" OR NOT "${FETCHCONTENT_SOURCE_DIR_${content_upper}}" STREQUAL "")
    FetchContent_Declare(${content} ${source})
    FetchContent_MakeAvailable(${content})
  else()
    if(NOT git STREQUAL "")
      set(pin "${tag}")
    else()
      string(SUBSTRING "${sha256}" 0 16 pin)
    endif()
    string(MAKE_C_IDENTIFIER "${content}-${pin}" key)
    set(cache "${cache_root}/${key}")
    file(MAKE_DIRECTORY "${cache_root}")
    file(LOCK "${cache_root}/${key}.lock" GUARD FUNCTION TIMEOUT 900)
    if(EXISTS "${cache}/.pk-fetched")
      set(FETCHCONTENT_SOURCE_DIR_${content_upper} "${cache}")
      FetchContent_Declare(${content} ${source})
    else()
      file(REMOVE_RECURSE "${cache}")
      FetchContent_Declare(${content} ${source} SOURCE_DIR "${cache}")
    endif()
    FetchContent_MakeAvailable(${content})
    file(TOUCH "${cache}/.pk-fetched")
  endif()
  # FetchContent takes EXCLUDE_FROM_ALL since CMake 3.28; the property does the same
  if(CMAKE_VERSION VERSION_LESS 3.28 AND EXISTS "${${content}_SOURCE_DIR}/CMakeLists.txt")
    set_property(DIRECTORY "${${content}_SOURCE_DIR}" PROPERTY EXCLUDE_FROM_ALL TRUE)
  endif()

  pk_set_state(DEPS_${name}_FOLDER "${${content}_SOURCE_DIR}")
  if(NOT module_path STREQUAL "")
    list(APPEND CMAKE_MODULE_PATH "${${content}_SOURCE_DIR}/${module_path}")
    set(CMAKE_MODULE_PATH "${CMAKE_MODULE_PATH}" PARENT_SCOPE)
  endif()
endfunction()

# CMake exports a library only when what it links is exported too, or comes from
# find_package(). A package built along with the project has an export of its own
# with <PKG>_INSTALL, a common name for that option. None of it gets installed.
macro(_pk_deps_export pkg)
  pk_project_prefix(_pk_prefix)
  pk_identifier(_pk_word "${pkg}")
  string(TOUPPER "${_pk_word}" _pk_word)
  if(${_pk_prefix}_INSTALL AND NOT DEFINED ${_pk_word}_INSTALL)
    set(${_pk_word}_INSTALL ON)
  endif()
endmacro()

# Clones a pinned git ref once into the fetch cache (a lock keeps two
# configures from filling it at once); OUT_VAR is the folder.
function(_pk_git_cached OUT_VAR key url ref)
  _pk_fetch_cache(cache_root)
  if(cache_root STREQUAL "")
    set(cache_root "${CMAKE_BINARY_DIR}/_pk")
  endif()
  string(MAKE_C_IDENTIFIER "${key}" key)
  set(folder "${cache_root}/${key}")
  file(MAKE_DIRECTORY "${cache_root}")
  file(LOCK "${cache_root}/${key}.lock" GUARD FUNCTION TIMEOUT 900)
  if(NOT EXISTS "${folder}/.pk-fetched")
    find_package(Git QUIET)
    if(NOT GIT_EXECUTABLE)
      message(FATAL_ERROR "${url} is fetched with git, and git is not on PATH: install git.")
    endif()
    file(REMOVE_RECURSE "${folder}")
    file(MAKE_DIRECTORY "${folder}")
    foreach(step IN ITEMS "init;--quiet" "remote;add;origin;${url}" "fetch;--quiet;--depth=1;origin;${ref}"
                          "-c;advice.detachedHead=false;checkout;--quiet;FETCH_HEAD")
      execute_process(COMMAND "${GIT_EXECUTABLE}" ${step} WORKING_DIRECTORY "${folder}"
        RESULT_VARIABLE failed OUTPUT_VARIABLE said ERROR_VARIABLE said)
      if(failed)
        file(REMOVE_RECURSE "${folder}")
        message(FATAL_ERROR "could not fetch ${url} at ${ref} (git ${step}):\n${said}")
      endif()
    endforeach()
    file(TOUCH "${folder}/.pk-fetched")
  endif()
  set(${OUT_VAR} "${folder}" PARENT_SCOPE)
endfunction()

# The file a cache variable or environment variable names, '' when neither does.
function(_pk_file_override OUT_VAR variable)
  if(DEFINED ${variable} AND NOT "${${variable}}" STREQUAL "")
    set(file "${${variable}}")
  elseif(DEFINED ENV{${variable}} AND NOT "$ENV{${variable}}" STREQUAL "")
    set(file "$ENV{${variable}}")
  else()
    set(${OUT_VAR} "" PARENT_SCOPE)
    return()
  endif()
  if(NOT EXISTS "${file}")
    message(FATAL_ERROR "${variable} is '${file}', and there is no such file.")
  endif()
  set(${OUT_VAR} "${file}" PARENT_SCOPE)
endfunction()

# CPM.cmake, once: PK_CPM_FILE, else PK_CPM_TAG of CPM.cmake from the fetch
# cache. Its sources go to the fetch cache too (CPM_SOURCE_CACHE), unless
# CPM_SOURCE_CACHE says otherwise.
function(_pk_cpm_include)
  if(COMMAND CPMAddPackage)
    return()
  endif()
  _pk_file_override(file PK_CPM_FILE)
  if(file STREQUAL "")
    _pk_git_cached(folder "cpm-cmake-${PK_CPM_TAG}" "https://github.com/cpm-cmake/CPM.cmake.git" "${PK_CPM_TAG}")
    set(file "${folder}/cmake/CPM.cmake")
    string(REGEX REPLACE "^v" "" EXTRACTED_CPM_VERSION "${PK_CPM_TAG}")
  endif()
  _pk_fetch_cache(cache_root)
  if(NOT DEFINED CPM_SOURCE_CACHE AND NOT DEFINED ENV{CPM_SOURCE_CACHE} AND NOT cache_root STREQUAL "")
    set(CPM_SOURCE_CACHE "${cache_root}/cpm" CACHE PATH "Where CPM.cmake keeps the sources it downloads")
  endif()
  include("${file}")
endfunction()

# The cpm manager: CPMAddPackage() with the package's "cpm" entry, named after
# its CMake package, so the find_package() after it finds what CPM added.
# CPM_<PKG>_SOURCE is a folder of yours instead.
function(_pk_deps_cpm name pkg)
  _pk_cpm_include()
  foreach(field IN ITEMS SOURCE GIT TAG URL SHA256 VERSION SOURCE_SUBDIR MODULE_PATH OPTIONS)
    pk_get_state(DEPS_${name}_CPM_${field} ${field})
  endforeach()
  if(NOT "${CPM_${pkg}_SOURCE}" STREQUAL "")  # what CPM makes of it, without its warning
    set(args NAME "${pkg}" SOURCE_DIR "${CPM_${pkg}_SOURCE}" EXCLUDE_FROM_ALL YES SYSTEM YES)
    set(CPM_${pkg}_SOURCE "")
    set(VERSION "")
  elseif(NOT SOURCE STREQUAL "")
    set(args URI "${SOURCE}" NAME "${pkg}")
  else()
    set(args NAME "${pkg}" EXCLUDE_FROM_ALL YES SYSTEM YES)
    if(NOT GIT STREQUAL "")
      list(APPEND args GIT_REPOSITORY "${GIT}" GIT_TAG "${TAG}")
    else()
      list(APPEND args URL "${URL}" URL_HASH "SHA256=${SHA256}")
    endif()
  endif()
  if(NOT VERSION STREQUAL "")
    list(APPEND args VERSION "${VERSION}")
  endif()
  if(NOT SOURCE_SUBDIR STREQUAL "")
    list(APPEND args SOURCE_SUBDIR "${SOURCE_SUBDIR}")
  endif()
  if(OPTIONS)
    list(APPEND args OPTIONS ${OPTIONS})
  endif()
  _pk_deps_export("${pkg}")
  CPMAddPackage(${args})
  pk_set_state(DEPS_${name}_FOLDER "${${pkg}_SOURCE_DIR}")
  if(NOT MODULE_PATH STREQUAL "")
    list(APPEND CMAKE_MODULE_PATH "${${pkg}_SOURCE_DIR}/${MODULE_PATH}")
    set(CMAKE_MODULE_PATH "${CMAKE_MODULE_PATH}" PARENT_SCOPE)
  endif()
endfunction()

# xrepo.cmake, once: PK_XREPO_CMAKE_FILE, else PK_XREPO_CMAKE_COMMIT of it from
# the fetch cache. xmake is never downloaded behind your back
# (XREPO_BOOTSTRAP_XMAKE is OFF unless you turn it on). The variables
# xrepo_package() reads from its caller are kept and handed to every caller.
function(_pk_xrepo_include)
  if(NOT COMMAND xrepo_package)
    find_program(XMAKE_CMD xmake)
    if(NOT XMAKE_CMD AND NOT XREPO_BOOTSTRAP_XMAKE)
      message(FATAL_ERROR "packages on xrepo need xmake, and it is not on PATH: install it "
        "(https://xmake.io), or give it with -DXMAKE_CMD=/path/to/xmake.")
    endif()
    if(NOT DEFINED CACHE{XREPO_BOOTSTRAP_XMAKE})
      set(XREPO_BOOTSTRAP_XMAKE OFF CACHE BOOL "Bootstrap Xmake automatically")
    endif()
    _pk_file_override(file PK_XREPO_CMAKE_FILE)
    if(file STREQUAL "")
      string(SUBSTRING "${PK_XREPO_CMAKE_COMMIT}" 0 12 short)
      _pk_git_cached(folder "xrepo-cmake-${short}" "https://github.com/xmake-io/xrepo-cmake.git"
        "${PK_XREPO_CMAKE_COMMIT}")
      set(file "${folder}/xrepo.cmake")
    endif()
    include("${file}")
    pk_set_state(DEPS_XREPO_CMD "${XREPO_CMD}")
    pk_set_state(DEPS_XREPO_TOOLCHAIN "${XREPO_TOOLCHAIN}")
  endif()
  pk_get_state(DEPS_XREPO_CMD cmd)
  pk_get_state(DEPS_XREPO_TOOLCHAIN toolchain)
  set(XREPO_CMD "${cmd}" PARENT_SCOPE)
  set(XREPO_TOOLCHAIN "${toolchain}" PARENT_SCOPE)
endfunction()

# The xrepo manager: xrepo_package() installs the package (and what it needs),
# in the build type's mode, and puts it on CMAKE_PREFIX_PATH.
function(_pk_deps_xrepo name)
  _pk_xrepo_include()
  pk_get_state(DEPS_${name}_XREPO_SPEC spec)
  pk_get_state(DEPS_${name}_XREPO_CONFIGS configs)
  set(args "${spec}" DEPS)
  if(NOT configs STREQUAL "")
    list(APPEND args CONFIGS "${configs}")
  endif()
  if(CMAKE_BUILD_TYPE STREQUAL "Debug")
    list(APPEND args MODE debug)
  else()
    list(APPEND args MODE release)
  endif()
  xrepo_package(${args})
  set(CMAKE_PREFIX_PATH "${CMAKE_PREFIX_PATH}" PARENT_SCOPE)
endfunction()

# The vcpkg manager: the toolchain installed the packages before project();
# this only says what is missing when it didn't.
function(_pk_deps_vcpkg_check name)
  if(NOT VCPKG_TOOLCHAIN)
    message(FATAL_ERROR "'${name}' is on vcpkg, and CMake was configured without vcpkg's toolchain: "
      "configure with -DCMAKE_TOOLCHAIN_FILE=<vcpkg root>/scripts/buildsystems/vcpkg.cmake ('pk build' "
      "does, and so do the presets when VCPKG_ROOT is set).")
  endif()
  pk_get_state(DEPS_${name}_KIND kind)
  if(kind STREQUAL "test" AND NOT "tests" IN_LIST VCPKG_MANIFEST_FEATURES)
    message(FATAL_ERROR "'${name}' is a test package on vcpkg, in vcpkg.json's \"tests\" feature, and this "
      "configure didn't ask for it: configure with -DVCPKG_MANIFEST_FEATURES=tests ('pk build' does when "
      "the tests are on).")
  endif()
endfunction()

# The conda and spack managers: the prefixes find_package() searches, from the
# environment pk made under build/, or the one the variables name.
function(_pk_deps_prefix name manager OUT_VAR)
  pk_get_state(DEPS_MANIFEST manifest)
  get_filename_component(root "${manifest}" DIRECTORY)
  if(manager STREQUAL "conda")
    if(DEFINED PK_CONDA_PREFIX AND NOT PK_CONDA_PREFIX STREQUAL "")
      set(prefix "${PK_CONDA_PREFIX}")
    elseif(EXISTS "${root}/build/conda/conda-meta")
      set(prefix "${root}/build/conda")
    elseif(DEFINED ENV{CONDA_PREFIX} AND NOT "$ENV{CONDA_PREFIX}" STREQUAL "")
      set(prefix "$ENV{CONDA_PREFIX}")
    else()
      message(FATAL_ERROR "'${name}' is on conda, and there is no conda environment: 'pk build' creates "
        "build/conda; with CMake alone, activate an environment that has it (CONDA_PREFIX) or pass "
        "-DPK_CONDA_PREFIX=<environment>.")
    endif()
    file(TO_CMAKE_PATH "${prefix}" prefix)
    if(CMAKE_HOST_WIN32)
      set(dirs "${prefix}/Library" "${prefix}")
    else()
      set(dirs "${prefix}")
    endif()
  else()
    if(DEFINED PK_SPACK_VIEW AND NOT PK_SPACK_VIEW STREQUAL "")
      set(prefix "${PK_SPACK_VIEW}")
    elseif(EXISTS "${root}/build/spack/view")
      set(prefix "${root}/build/spack/view")
    else()
      message(FATAL_ERROR "'${name}' is on spack, and there is no Spack view: 'pk build' installs the "
        "packages into build/spack; with CMake alone, pass -DPK_SPACK_VIEW=<the environment's view>.")
    endif()
    file(TO_CMAKE_PATH "${prefix}" prefix)
    set(dirs "${prefix}")
  endif()
  if(NOT EXISTS "${prefix}")
    message(FATAL_ERROR "'${name}' is on ${manager}, and its environment '${prefix}' is not there.")
  endif()
  set(${OUT_VAR} "${dirs}" PARENT_SCOPE)
endfunction()

# Which version find_package() found, and where: for 'pk sbom'
function(_pk_deps_found name pkg pkg_upper)
  foreach(word IN ITEMS "${pkg}" "${pkg_upper}")
    if(NOT "${${word}_VERSION}" STREQUAL "")
      pk_set_state(DEPS_${name}_FOUND_VERSION "${${word}_VERSION}")
      break()
    endif()
  endforeach()
  pk_get_state(DEPS_${name}_FOLDER folder)
  foreach(word IN ITEMS "${pkg}_DIR" "${pkg}_INCLUDE_DIR" "${pkg_upper}_INCLUDE_DIR" "${pkg}_INCLUDE_DIRS")
    if(folder STREQUAL "" AND ${word})
      list(GET ${word} 0 folder)
      pk_set_state(DEPS_${name}_FOLDER "${folder}")
    endif()
  endforeach()
endfunction()

# find_package() for manifest packages within the calling dir. Imported targets
# are directory scoped.
function(pk_deps_find)
  foreach(name IN LISTS ARGN)
    _pk_deps_require("${name}")
    pk_get_state(DEPS_${name}_KIND kind)
    pk_get_state(DEPS_${name}_PACKAGE pkg)
    pk_get_state(DEPS_${name}_VERSION version)
    pk_get_state(DEPS_${name}_COMPONENTS components)
    pk_get_state(DEPS_${name}_TARGETS targets)

    if(kind STREQUAL "tool")
      message(FATAL_ERROR
        "'${name}' is a tool dependency: it runs during the build and cannot "
        "be found or linked from CMake.")
    endif()
    if(pkg STREQUAL "")
      message(FATAL_ERROR
        "'${name}' has \"cmake\": false in deps.json, so CMake cannot find it.")
    endif()

    set(missing FALSE)
    foreach(t IN LISTS targets)
      if(NOT TARGET ${t})
        set(missing TRUE)
      endif()
    endforeach()
    if(NOT missing)
      continue()
    endif()

    pk_get_state(DEPS_${name}_MANAGER manager)
    if(manager STREQUAL "fetch")
      _pk_deps_fetch("${name}" "${pkg}")
    elseif(manager STREQUAL "cpm")
      _pk_deps_cpm("${name}" "${pkg}")
    elseif(manager STREQUAL "xrepo")
      _pk_deps_xrepo("${name}")
    elseif(manager STREQUAL "vcpkg")
      _pk_deps_vcpkg_check("${name}")
    elseif(manager STREQUAL "conda" OR manager STREQUAL "spack")
      _pk_deps_prefix("${name}" "${manager}" prefix_dirs)
      list(PREPEND CMAKE_PREFIX_PATH ${prefix_dirs})
    endif()

    set(find_args ${pkg})
    if(NOT version STREQUAL "")
      list(APPEND find_args ${version})
    endif()
    list(APPEND find_args REQUIRED)
    if(components)
      list(APPEND find_args COMPONENTS ${components})
    endif()
    find_package(${find_args})

    # Behaves like the caller ran find_package() themselves.
    set(CMAKE_MODULE_PATH "${CMAKE_MODULE_PATH}" PARENT_SCOPE)
    set(CMAKE_PREFIX_PATH "${CMAKE_PREFIX_PATH}" PARENT_SCOPE)
    string(TOUPPER "${pkg}" pkg_upper)
    string(TOLOWER "${pkg}" pkg_lower)
    _pk_deps_found("${name}" "${pkg}" "${pkg_upper}")
    string(REGEX REPLACE "([][+*?^$().|\\-])" "\\\\\\1" pkg_re "${pkg}")
    string(REGEX REPLACE "([][+*?^$().|\\-])" "\\\\\\1" pkg_upper_re "${pkg_upper}")
    string(REGEX REPLACE "([][+*?^$().|\\-])" "\\\\\\1" pkg_lower_re "${pkg_lower}")
    get_cmake_property(vars_after VARIABLES)
    foreach(var IN LISTS vars_after)
      if(var MATCHES "^(${pkg_re}|${pkg_upper_re}|${pkg_lower_re})_")
        set(${var} "${${var}}" PARENT_SCOPE)
      endif()
    endforeach()

    foreach(t IN LISTS targets)
      if(NOT TARGET ${t})
        get_directory_property(seen IMPORTED_TARGETS)
        list(FILTER seen EXCLUDE REGEX "(^CONAN_LIB::|_DEPS_TARGET$)")
        string(REPLACE ";" ", " seen "${seen}")
        message(FATAL_ERROR
          "deps.json says '${name}' provides '${t}', but find_package(${pkg}) "
          "did not create it. Imported targets here: ${seen}. Fix 'cmake.targets' "
          "or run 'pk dep set ${name} --discover'.")
      endif()
    endforeach()
  endforeach()
endfunction()

# Finds and links manifest packages.
function(pk_deps_link)
  cmake_parse_arguments(ARG "" "ROLE" "TARGETS;PUBLIC;PRIVATE;INTERFACE" ${ARGN})
  if(ARG_UNPARSED_ARGUMENTS)
    message(FATAL_ERROR "pk_deps_link: unrecognized arguments: ${ARG_UNPARSED_ARGUMENTS}")
  endif()
  if(NOT ARG_ROLE MATCHES "^(LIBRARY|APPLICATION|TEST)$")
    message(FATAL_ERROR "pk_deps_link: ROLE must be LIBRARY, APPLICATION or TEST.")
  endif()

  set(all ${ARG_PUBLIC} ${ARG_PRIVATE} ${ARG_INTERFACE})
  if(NOT all)
    return()
  endif()
  list(REMOVE_DUPLICATES all)

  foreach(name IN LISTS all)
    _pk_deps_require("${name}")
    pk_get_state(DEPS_${name}_KIND kind)
    if(kind STREQUAL "test" AND NOT ARG_ROLE STREQUAL "TEST")
      string(JOIN ", " where ${ARG_TARGETS})
      message(FATAL_ERROR
        "'${name}' is a test dependency (kind \"test\") and cannot be linked "
        "by ${where}. Change its kind with 'pk dep set ${name} --kind requires' "
        "if it is really needed outside the tests.")
    endif()
  endforeach()

  pk_deps_find(${all})

  foreach(t IN LISTS ARG_TARGETS)
    get_target_property(type ${t} TYPE)
    foreach(scope IN ITEMS PUBLIC PRIVATE INTERFACE)
      foreach(name IN LISTS ARG_${scope})
        pk_get_state(DEPS_${name}_TARGETS dep_targets)
        set(keyword ${scope})
        if(type STREQUAL "INTERFACE_LIBRARY")
          set(keyword INTERFACE)
        endif()
        target_link_libraries(${t} ${keyword} ${dep_targets})
        _pk_scan_linked(${t} ${dep_targets})

        pk_get_state(DEPS_${name}_TRANSITIVE_HEADERS th)
        if(ARG_ROLE STREQUAL "LIBRARY" AND keyword MATCHES "PUBLIC|INTERFACE" AND NOT th)
          message(WARNING
            "${t} uses '${name}' as ${keyword}, so its headers are part of your "
            "API, but deps.json does not give '${name}' the Conan trait "
            "transitive_headers. Consumers of the Conan package would not see "
            "them. Run: pk dep set ${name} --trait transitive_headers=true")
        endif()
      endforeach()
    endforeach()
  endforeach()
endfunction()

# -----------------------------------------------------------------------------
# Link graph walking: Imported targets are directory scoped, not available from
# this script. Link items are classified by name as a result: project targets
# walked, names deps.json defines are packages, other 'X::Y' names are imported
# targets deps.json does not know about.
# -----------------------------------------------------------------------------

function(_pk_deps_clean_items OUT_VAR)
  set(out "")
  foreach(item IN LISTS ARGN)
    if(item MATCHES "^::@")
      continue()
    endif()

    string(REGEX REPLACE "^\\$<LINK_ONLY:(.*)>$" "\\1" item "${item}")
    string(REGEX REPLACE "^\\$<BUILD_INTERFACE:(.*)>$" "\\1" item "${item}")
    string(REGEX REPLACE "^\\$<LINK_ONLY:(.*)>$" "\\1" item "${item}")

    if(item MATCHES "^\\$<" OR item STREQUAL "")
      continue()
    endif()

    list(APPEND out "${item}")
  endforeach()

  set(${OUT_VAR} "${out}" PARENT_SCOPE)
endfunction()

# Resolves ALIAS targets; sets OUT_VAR to "" if not a project target.
function(_pk_deps_project_target OUT_VAR item)
  set(result "")
  if(TARGET "${item}")
    get_target_property(aliased "${item}" ALIASED_TARGET)
    if(aliased)
      set(item "${aliased}")
    endif()

    get_target_property(imported "${item}" IMPORTED)
    if(NOT imported)
      set(result "${item}")
    endif()
  endif()

  set(${OUT_VAR} "${result}" PARENT_SCOPE)
endfunction()

function(_pk_deps_link_items OUT_VAR target property)
  set(items "")
  get_target_property(type ${target} TYPE)
  if(property STREQUAL "LINK_LIBRARIES" AND type STREQUAL "INTERFACE_LIBRARY")
    set(${OUT_VAR} "" PARENT_SCOPE)
    return()
  endif()

  get_target_property(raw ${target} ${property})
  if(raw)
    _pk_deps_clean_items(items ${raw})
  endif()
  set(${OUT_VAR} "${items}" PARENT_SCOPE)
endfunction()

# Manifest packages the given (exported) targets pass on to consumers through
# their INTERFACE_LINK_LIBRARIES, including $<LINK_ONLY:...> from static libs.
function(pk_deps_export_find_calls OUT_VAR)
  _pk_deps_load()
  set(queue ${ARGN})
  set(seen "")
  set(packages "")

  while(queue)
    list(POP_FRONT queue target)
    if(target IN_LIST seen)
      continue()
    endif()
    list(APPEND seen ${target})

    _pk_deps_link_items(items ${target} INTERFACE_LINK_LIBRARIES)
    foreach(item IN LISTS items)
      pk_get_state(DEPS_TARGET_OWNER_${item} owner)
      if(owner)
        list(APPEND packages ${owner})
        continue()
      endif()

      _pk_deps_project_target(project_target "${item}")
      if(project_target)
        list(APPEND queue ${project_target})
      endif()
    endforeach()
  endwhile()

  set(lines "")
  if(packages)
    list(REMOVE_DUPLICATES packages)
    list(SORT packages)
  endif()

  foreach(name IN LISTS packages)
    pk_get_state(DEPS_${name}_KIND kind)
    if(NOT kind STREQUAL "requires")
      message(FATAL_ERROR
        "'${name}' (kind \"${kind}\") reaches the installed package's interface; "
        "only kind \"requires\" packages can be exported to consumers.")
    endif()

    pk_get_state(DEPS_${name}_PACKAGE pkg)
    pk_get_state(DEPS_${name}_VERSION version)
    pk_get_state(DEPS_${name}_COMPONENTS components)
    set(line "find_dependency(${pkg}")

    if(NOT version STREQUAL "")
      string(APPEND line " ${version}")
    endif()
    if(components)
      list(JOIN components " " joined)
      string(APPEND line " COMPONENTS ${joined}")
    endif()
    string(APPEND line ")  # deps.json: ${name}")
    list(APPEND lines "${line}")
  endforeach()

  set(${OUT_VAR} "${lines}" PARENT_SCOPE)
endfunction()

# -----------------------------------------------------------------------------
# What ships, for the licenses 'pk sbom' lists: the packages behind the
# project's libraries and apps, the sources in the build that aren't the
# project's own (fetched, a submodule, a copy), and the folders its own code
# compiles from and includes
# -----------------------------------------------------------------------------

# The project's targets but its tests and the tools the build runs, also those
# that plain add_library() and add_executable() made
function(_pk_deps_shipped_targets OUT_VAR)
  pk_get_targets(LIBRARY shipped)
  pk_get_targets(APPLICATION applications)
  pk_get_targets(TEST tests)
  pk_get_targets(TOOL tools)
  pk_tree_dir(tests_dir tests)
  list(APPEND shipped ${applications})

  set(queue "${PROJECT_SOURCE_DIR}")
  while(queue)
    list(POP_FRONT queue folder)
    get_property(targets DIRECTORY "${folder}" PROPERTY BUILDSYSTEM_TARGETS)
    foreach(target IN LISTS targets)
      get_target_property(type ${target} TYPE)
      if(NOT type STREQUAL "UTILITY" AND NOT target IN_LIST tests AND NOT target IN_LIST tools)
        list(APPEND shipped ${target})
      endif()
    endforeach()
    get_property(folders DIRECTORY "${folder}" PROPERTY SUBDIRECTORIES)
    foreach(folder IN LISTS folders)
      get_directory_property(root DIRECTORY "${folder}" DEFINITION PROJECT_SOURCE_DIR)
      if(root STREQUAL PROJECT_SOURCE_DIR AND NOT folder STREQUAL tests_dir)
        list(APPEND queue "${folder}")
      endif()
    endforeach()
  endwhile()
  set(${OUT_VAR} "${shipped}" PARENT_SCOPE)
endfunction()

function(_pk_deps_shipped PACKAGES_VAR SOURCES_VAR FOLDERS_VAR)
  _pk_deps_shipped_targets(queue)
  set(visited "")
  set(packages "")
  set(sources "")
  set(folders "")

  while(queue)
    list(POP_FRONT queue target)
    if(target IN_LIST visited)
      continue()
    endif()
    list(APPEND visited ${target})

    get_target_property(folder ${target} SOURCE_DIR)
    get_directory_property(root DIRECTORY "${folder}" DEFINITION PROJECT_SOURCE_DIR)
    if(NOT root STREQUAL PROJECT_SOURCE_DIR)
      get_directory_property(project DIRECTORY "${folder}" DEFINITION PROJECT_NAME)
      get_directory_property(version DIRECTORY "${folder}" DEFINITION PROJECT_VERSION)
      list(APPEND sources "${project}|${version}|${root}")
    else()
      foreach(property IN ITEMS INCLUDE_DIRECTORIES INTERFACE_INCLUDE_DIRECTORIES)
        get_target_property(found ${target} ${property})
        if(found)
          list(APPEND folders ${found})
        endif()
      endforeach()
      get_target_property(files ${target} SOURCES)
      if(files)
        list(FILTER files EXCLUDE REGEX "^\\$<")
        foreach(file IN LISTS files)
          cmake_path(GET file PARENT_PATH file)
          cmake_path(ABSOLUTE_PATH file BASE_DIRECTORY "${folder}")
          list(APPEND folders "${file}")
        endforeach()
      endif()
    endif()

    _pk_deps_link_items(private_items ${target} LINK_LIBRARIES)
    _pk_deps_link_items(interface_items ${target} INTERFACE_LINK_LIBRARIES)
    foreach(item IN LISTS private_items interface_items)
      pk_get_state(DEPS_TARGET_OWNER_${item} owner)
      if(owner)
        list(APPEND packages ${owner})
      endif()
      _pk_deps_project_target(target "${item}")
      if(target)
        list(APPEND queue ${target})
      endif()
    endforeach()
  endwhile()

  list(TRANSFORM folders REPLACE "^\\$<BUILD_INTERFACE:([^>]*)>?$" "\\1")
  list(FILTER folders EXCLUDE REGEX "\\$<")
  foreach(list IN ITEMS packages sources folders)
    list(REMOVE_DUPLICATES ${list})
    list(SORT ${list})
  endforeach()
  set(${PACKAGES_VAR} "${packages}" PARENT_SCOPE)
  set(${SOURCES_VAR} "${sources}" PARENT_SCOPE)
  set(${FOLDERS_VAR} "${folders}" PARENT_SCOPE)
endfunction()

function(_pk_json_strings OUT_VAR)
  set(items "")
  foreach(item IN LISTS ARGN)
    _pk_json_quote(item "${item}")
    string(APPEND items ",${item}")
  endforeach()
  string(REGEX REPLACE "^," "" items "${items}")
  set(${OUT_VAR} "[${items}]" PARENT_SCOPE)
endfunction()

# -----------------------------------------------------------------------------
# pk-deps-usage.json, written once during the project's first configuration
# -----------------------------------------------------------------------------

function(_pk_deps_write_report project)
  set(PROJECT_NAME "${project}")
  pk_get_state(DEPS_NAMES names)
  pk_get_state(DEPS_MANIFEST manifest)
  set(json "{}")

  string(JSON json SET "${json}" schema 1)
  _pk_json_quote(q "${PROJECT_NAME}")
  string(JSON json SET "${json}" project "${q}")
  _pk_json_quote(q "${CMAKE_BUILD_TYPE}")
  string(JSON json SET "${json}" build_type "${q}")
  _pk_json_quote(q "${manifest}")
  string(JSON json SET "${json}" manifest "${q}")
  string(JSON json SET "${json}" targets "{}")
  string(JSON json SET "${json}" packages "{}")

  foreach(name IN LISTS names)
    set(pkg_json "{}")
    foreach(field IN ITEMS REF KIND PACKAGE MANAGER)
      pk_get_state(DEPS_${name}_${field} value)
      string(TOLOWER "${field}" key)
      _pk_json_quote(q "${value}")
      string(JSON pkg_json SET "${pkg_json}" ${key} "${q}")
    endforeach()
    foreach(field IN ITEMS FOUND_VERSION FOLDER)
      pk_get_state(DEPS_${name}_${field} value)
      if(NOT value STREQUAL "")
        string(TOLOWER "${field}" key)
        _pk_json_quote(q "${value}")
        string(JSON pkg_json SET "${pkg_json}" ${key} "${q}")
      endif()
    endforeach()

    string(JSON json SET "${json}" packages "${name}" "${pkg_json}")
  endforeach()

  set(used "")
  foreach(role IN ITEMS LIBRARY APPLICATION TEST TOOL)
    pk_get_targets(${role} role_targets)
    foreach(root IN LISTS role_targets)
      get_target_property(type ${root} TYPE)
      set(t_json "{}")
      _pk_json_quote(q "${role}")
      string(JSON t_json SET "${t_json}" role "${q}")
      _pk_json_quote(q "${type}")
      string(JSON t_json SET "${t_json}" type "${q}")
      string(JSON t_json SET "${t_json}" direct "{}")
      string(JSON t_json SET "${t_json}" effective "{}")
      string(JSON t_json SET "${t_json}" unmanaged "[]")

      # Direct: the root's own link items. Visibility depends on the lists
      # holding them; $<LINK_ONLY:x> in the interface is how a static library
      # passes on a PRIVATE dependency, it does not make x public.
      _pk_deps_link_items(private_items ${root} LINK_LIBRARIES)
      set(interface_items "")
      get_target_property(raw_interface ${root} INTERFACE_LINK_LIBRARIES)
      if(raw_interface)
        foreach(raw IN LISTS raw_interface)
          if(NOT raw MATCHES "^\\$<LINK_ONLY:")
            _pk_deps_clean_items(cleaned "${raw}")
            list(APPEND interface_items ${cleaned})
          endif()
        endforeach()
      endif()
      set(direct_seen "")
      set(unmanaged "")
      foreach(item IN LISTS private_items interface_items)
        pk_get_state(DEPS_TARGET_OWNER_${item} owner)
        if(owner)
          if(owner IN_LIST direct_seen)
            continue()
          endif()
          list(APPEND direct_seen ${owner})
          if(item IN_LIST private_items AND item IN_LIST interface_items)
            set(vis PUBLIC)
          elseif(item IN_LIST interface_items)
            set(vis INTERFACE)
          else()
            set(vis PRIVATE)
          endif()
          _pk_json_quote(q "${vis}")
          string(JSON t_json SET "${t_json}" direct "${owner}" "${q}")
        elseif(item MATCHES "::")
          _pk_deps_project_target(project_target "${item}")
          if(NOT project_target AND NOT item IN_LIST unmanaged)
            list(APPEND unmanaged "${item}")
          endif()
        endif()
      endforeach()

      set(index 0)
      foreach(item IN LISTS unmanaged)
        _pk_json_quote(q "${item}")
        string(JSON t_json SET "${t_json}" unmanaged ${index} "${q}")
        math(EXPR index "${index} + 1")
      endforeach()

      # Every link list counts: a package a dependency links privately is
      # still something this target relies on!
      #
      # breadth first over project targets, 'via' is the shortest chain (kept
      # '|'-joined so it stays as a one list element).
      set(queue "${root}")
      set(chains "${root}")
      set(visited "")
      while(queue)
        list(POP_FRONT queue current)
        list(POP_FRONT chains chain)
        if(current IN_LIST visited)
          continue()
        endif()
        list(APPEND visited ${current})
        _pk_deps_link_items(a ${current} LINK_LIBRARIES)
        _pk_deps_link_items(b ${current} INTERFACE_LINK_LIBRARIES)
        foreach(item IN LISTS a b)
          pk_get_state(DEPS_TARGET_OWNER_${item} owner)
          if(owner)
            string(JSON existing ERROR_VARIABLE err GET "${t_json}" effective "${owner}")
            if(err)
              string(REPLACE "|" " -> " via "${chain}")
              _pk_json_quote(q "${via}")
              string(JSON t_json SET "${t_json}" effective "${owner}" "${q}")
              list(APPEND used ${owner})
            endif()
            continue()
          endif()
          _pk_deps_project_target(project_target "${item}")
          if(project_target AND NOT project_target IN_LIST visited)
            list(APPEND queue ${project_target})
            list(APPEND chains "${chain}|${project_target}")
          endif()
        endforeach()
      endwhile()

      string(JSON json SET "${json}" targets "${root}" "${t_json}")
    endforeach()
  endforeach()

  _pk_deps_shipped(packages sources folders)
  foreach(list IN ITEMS packages sources folders)
    _pk_json_strings(items ${${list}})
    string(JSON json SET "${json}" shipped_${list} "${items}")
  endforeach()

  file(WRITE "${CMAKE_BINARY_DIR}/pk-deps-usage.json.tmp" "${json}\n")
  file(COPY_FILE "${CMAKE_BINARY_DIR}/pk-deps-usage.json.tmp"
    "${CMAKE_BINARY_DIR}/pk-deps-usage.json" ONLY_IF_DIFFERENT)
  file(REMOVE "${CMAKE_BINARY_DIR}/pk-deps-usage.json.tmp")

  foreach(name IN LISTS names)
    pk_get_state(DEPS_${name}_KIND kind)
    if(kind STREQUAL "requires" AND NOT name IN_LIST used)
      message(STATUS
        "${PROJECT_NAME}: deps.json package '${name}' is not linked by any "
        "target in this configuration.")
    endif()
  endforeach()
  message(STATUS "${PROJECT_NAME}: dependency usage written to "
    "${CMAKE_BINARY_DIR}/pk-deps-usage.json")
endfunction()
