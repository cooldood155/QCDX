# Written by 'pk kit': finds the shared kit .pk/kit.conf names and sets
# PK_KIT_DIR to it, for CMAKE_MODULE_PATH in the root CMakeLists.txt. Kit files
# pulled into the project ('pk kit pull') are laid over it, in <build>/pk-kit/.
# 'pk kit vendor' puts the whole kit back in the project and removes this file.
#
# Where the kit is looked for, the first one found wins:
#   -DPK_KIT=<dir>               a kit anywhere: its cmake/projectkit/, or the
#                                folder holding cmake/projectkit/
#   $PK_KITS, $PK_HOME/kits      what 'pk kit install' fills
#   ~/.pk/kits                   (%USERPROFILE%\.pk\kits on Windows)

include_guard(GLOBAL)

get_filename_component(_pk_kit_root "${CMAKE_CURRENT_LIST_DIR}" DIRECTORY)

function(_pk_kit_setting FILE KEY OUT_VAR)
  set(value "")
  if(EXISTS "${FILE}")
    file(STRINGS "${FILE}" lines)
    foreach(line IN LISTS lines)
      if(line MATCHES "^[ \t]*([Pp][Kk]_[Tt][Rr][Ee][Ee]_)?${KEY}[ \t]*=[ \t]*([^ \t#]+)")
        set(value "${CMAKE_MATCH_2}")
      endif()
    endforeach()
  endif()
  string(REGEX REPLACE "^[\"']|[\"']$" "" value "${value}")
  set(${OUT_VAR} "${value}" PARENT_SCOPE)
endfunction()

_pk_kit_setting("${_pk_kit_root}/.pk/kit.conf" "[Kk][Ii][Tt]" _pk_kit_ref)
_pk_kit_setting("${_pk_kit_root}/.pk/tree.conf" "[Kk][Ii][Tt]" _pk_kit_part)
if(_pk_kit_part STREQUAL "")
  set(_pk_kit_part "cmake/projectkit")
endif()
set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS "${_pk_kit_root}/.pk/kit.conf")

set(_pk_kit_base "")
if(PK_KIT)
  foreach(candidate "${PK_KIT}" "${PK_KIT}/cmake/projectkit")
    if(_pk_kit_base STREQUAL "" AND EXISTS "${candidate}/ProjectKit.cmake")
      get_filename_component(_pk_kit_base "${candidate}" ABSOLUTE)
    endif()
  endforeach()
  if(_pk_kit_base STREQUAL "")
    message(FATAL_ERROR "error[PK206]: -DPK_KIT=${PK_KIT} has no ProjectKit.cmake (nor cmake/projectkit/ProjectKit.cmake)")
  endif()
elseif(_pk_kit_ref STREQUAL "")
  message(FATAL_ERROR
    "error[PK208]: ${_pk_kit_root}/.pk/kit.conf names no kit ('kit = VERSION' or 'kit = NAME').\n"
    "   fix  pk kit use VERSION|NAME\n"
    "  docs  pk explain PK208")
else()
  if(_pk_kit_ref MATCHES "^[0-9]+\\.[0-9]+\\.[0-9]+([-+][0-9A-Za-z.+-]+)?$")
    set(_pk_kit_kind stock)
  else()
    set(_pk_kit_kind saved)
  endif()
  set(_pk_kit_stores "")
  if(NOT "$ENV{PK_KITS}" STREQUAL "")
    list(APPEND _pk_kit_stores "$ENV{PK_KITS}")
  elseif(NOT "$ENV{PK_HOME}" STREQUAL "")
    list(APPEND _pk_kit_stores "$ENV{PK_HOME}/kits")
  else()
    if(CMAKE_HOST_WIN32 AND NOT "$ENV{USERPROFILE}" STREQUAL "")
      list(APPEND _pk_kit_stores "$ENV{USERPROFILE}/.pk/kits")
    endif()
    if(NOT "$ENV{HOME}" STREQUAL "")
      list(APPEND _pk_kit_stores "$ENV{HOME}/.pk/kits")
    endif()
  endif()
  foreach(store IN LISTS _pk_kit_stores)
    file(TO_CMAKE_PATH "${store}" store)
    set(candidate "${store}/${_pk_kit_kind}/${_pk_kit_ref}/cmake/projectkit")
    if(_pk_kit_base STREQUAL "" AND EXISTS "${candidate}/ProjectKit.cmake")
      set(_pk_kit_base "${candidate}")
    endif()
  endforeach()
  if(_pk_kit_base STREQUAL "")
    list(JOIN _pk_kit_stores ", " _pk_kit_where)
    if(_pk_kit_kind STREQUAL "stock")
      set(_pk_kit_fix "pk kit install ${_pk_kit_ref}\n    or  pip install qcdx==${_pk_kit_ref}, then python -m qcdx kit install ${_pk_kit_ref}")
    else()
      set(_pk_kit_fix "pk kit import FILE    (FILE from 'pk kit export ${_pk_kit_ref} FILE' where it is saved)")
    endif()
    message(FATAL_ERROR
      "error[PK206]: this project uses the shared kit '${_pk_kit_ref}', which is not installed here\n"
      "   why  .pk/kit.conf names it, and it is in none of: ${_pk_kit_where}\n"
      "   fix  ${_pk_kit_fix}\n"
      "    or  -DPK_KIT=<a folder with the kit>\n"
      "  docs  pk explain PK206")
  endif()
endif()

# Pulled files: the kit is composed again only when one of them, or the
# kit under them, changed.
set(_pk_kit_pulled "${_pk_kit_root}/${_pk_kit_part}")
# 'pk kit pull' and 'pk kit drop' touch .pk/kit.conf, which brings CMake back
# here; a changed pulled file does too. (No CONFIGURE_DEPENDS glob: it would
# cost a CMake start on every build.)
set(_pk_kit_files "")
file(GLOB_RECURSE _pk_kit_found LIST_DIRECTORIES false
  RELATIVE "${_pk_kit_pulled}" "${_pk_kit_pulled}/*")
foreach(name IN LISTS _pk_kit_found)
  if(NOT name MATCHES "(^|/)(__pycache__|\\.pytest_cache|\\.ruff_cache|build)/" AND NOT name MATCHES "\\.py[co]$")
    list(APPEND _pk_kit_files "${name}")
  endif()
endforeach()
list(SORT _pk_kit_files)

if(_pk_kit_files STREQUAL "")
  set(PK_KIT_DIR "${_pk_kit_base}")
else()
  set(PK_KIT_DIR "${CMAKE_BINARY_DIR}/pk-kit")
  set(_pk_kit_hash "")
  get_filename_component(_pk_kit_store_dir "${_pk_kit_base}/../.." ABSOLUTE)
  if(EXISTS "${_pk_kit_store_dir}/kit.json")
    file(READ "${_pk_kit_store_dir}/kit.json" _pk_kit_json)
    string(JSON _pk_kit_hash ERROR_VARIABLE _pk_kit_error GET "${_pk_kit_json}" hash)
  endif()
  set(_pk_kit_stamp "base=${_pk_kit_base}\nbase-hash=${_pk_kit_hash}\n")
  foreach(name IN LISTS _pk_kit_files)
    file(SHA256 "${_pk_kit_pulled}/${name}" sum)
    string(APPEND _pk_kit_stamp "file=${name} ${sum}\n")
  endforeach()
  set(_pk_kit_old "")
  if(EXISTS "${PK_KIT_DIR}/.pk-composed")
    file(READ "${PK_KIT_DIR}/.pk-composed" _pk_kit_old)
  endif()
  if(NOT _pk_kit_old STREQUAL _pk_kit_stamp)
    file(REMOVE_RECURSE "${PK_KIT_DIR}")
    file(COPY "${_pk_kit_base}/" DESTINATION "${PK_KIT_DIR}"
      PATTERN "__pycache__" EXCLUDE PATTERN "*.pyc" EXCLUDE PATTERN "build" EXCLUDE)
    foreach(name IN LISTS _pk_kit_files)
      get_filename_component(folder "${PK_KIT_DIR}/${name}" DIRECTORY)
      file(MAKE_DIRECTORY "${folder}")
      file(COPY_FILE "${_pk_kit_pulled}/${name}" "${PK_KIT_DIR}/${name}")
    endforeach()
    file(WRITE "${PK_KIT_DIR}/.pk-composed" "${_pk_kit_stamp}")
  endif()
  set(_pk_kit_depends "${_pk_kit_files}")
  list(TRANSFORM _pk_kit_depends PREPEND "${_pk_kit_pulled}/")
  set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS ${_pk_kit_depends})
endif()
