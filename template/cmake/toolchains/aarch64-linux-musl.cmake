set(CMAKE_SYSTEM_NAME      Linux)
set(CMAKE_SYSTEM_PROCESSOR aarch64)

set(QCDX_TARGET_TRIPLE aarch64-linux-musl)

# musl-cross-make's (and musl.cc's) names; on a musl system of this
# architecture (Alpine) its own gcc is the musl compiler already.
find_program(CMAKE_C_COMPILER   NAMES ${QCDX_TARGET_TRIPLE}-gcc aarch64-alpine-linux-musl-gcc)
find_program(CMAKE_CXX_COMPILER NAMES ${QCDX_TARGET_TRIPLE}-g++ aarch64-alpine-linux-musl-g++)

if(NOT CMAKE_C_COMPILER OR NOT CMAKE_CXX_COMPILER)
  message(FATAL_ERROR
    "Cannot cross-compile for ${QCDX_TARGET_TRIPLE}: no ${QCDX_TARGET_TRIPLE}-gcc and -g++ on PATH.\n"
    "Get a musl cross toolchain (https://github.com/richfelker/musl-cross-make, or musl.cc's), or "
    "build on Alpine Linux, where the system's gcc is musl's.")
endif()

get_filename_component(_qcdx_bin "${CMAKE_C_COMPILER}" DIRECTORY)
get_filename_component(_qcdx_cc "${CMAKE_C_COMPILER}" NAME)
string(REGEX REPLACE "gcc$" "" _qcdx_prefix "${_qcdx_cc}")
find_program(CMAKE_AR      ${_qcdx_prefix}gcc-ar     HINTS "${_qcdx_bin}")
find_program(CMAKE_RANLIB  ${_qcdx_prefix}gcc-ranlib HINTS "${_qcdx_bin}")
find_program(CMAKE_STRIP   ${_qcdx_prefix}strip      HINTS "${_qcdx_bin}")
find_program(CMAKE_OBJCOPY ${_qcdx_prefix}objcopy    HINTS "${_qcdx_bin}")

if(CMAKE_SYSROOT)
  list(APPEND CMAKE_FIND_ROOT_PATH "${CMAKE_SYSROOT}")
endif()

set(CMAKE_FIND_ROOT_PATH_MODE_PROGRAM NEVER)
set(CMAKE_FIND_ROOT_PATH_MODE_LIBRARY BOTH)
set(CMAKE_FIND_ROOT_PATH_MODE_INCLUDE BOTH)
set(CMAKE_FIND_ROOT_PATH_MODE_PACKAGE BOTH)
