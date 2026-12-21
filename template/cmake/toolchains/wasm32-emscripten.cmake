set(QCDX_TARGET_TRIPLE wasm32-emscripten)

# Emscripten's own toolchain file, found from emcc (on PATH once emsdk is
# active) or EMSDK; it sets the system (Emscripten), the compilers and the
# find paths.
find_program(QCDX_EMCC emcc HINTS "$ENV{EMSDK}/upstream/emscripten")
if(NOT QCDX_EMCC)
  message(FATAL_ERROR
    "Cannot cross-compile for wasm32-emscripten: emcc is not on PATH.\n"
    "Install the Emscripten SDK (https://emscripten.org/docs/getting_started/downloads.html) and activate it: "
    "source <emsdk>/emsdk_env.sh (emsdk_env.bat on Windows).")
endif()
get_filename_component(_qcdx_emcc "${QCDX_EMCC}" REALPATH)
get_filename_component(_qcdx_emscripten "${_qcdx_emcc}" DIRECTORY)
set(_qcdx_platform "${_qcdx_emscripten}/cmake/Modules/Platform/Emscripten.cmake")
if(NOT EXISTS "${_qcdx_platform}")
  message(FATAL_ERROR "emcc is ${QCDX_EMCC}, and there is no ${_qcdx_platform} next to it.")
endif()
include("${_qcdx_platform}")
