set(QCDX_TARGET_TRIPLE arm64-apple-ios)

# Conan's toolchain sets CMAKE_SYSTEM_NAME iOS, CMAKE_OSX_SYSROOT and the
# deployment target; this only says what is missing off macOS.
if(NOT CMAKE_HOST_APPLE)
  message(FATAL_ERROR "Cannot cross-compile for arm64-apple-ios off macOS: it needs Xcode and its iOS SDK.")
endif()
# No signing identity in a build: a program for a device is signed by Xcode.
set(CMAKE_XCODE_ATTRIBUTE_CODE_SIGNING_ALLOWED NO)
