set(QCDX_TARGET_TRIPLE aarch64-linux-android)

# Conan's toolchain includes the NDK's android.toolchain.cmake (from the
# profile's tools.android:ndk_path), which sets everything else; this only
# says what is missing when there is no NDK.
if(NOT DEFINED ENV{ANDROID_NDK_HOME} AND NOT DEFINED ENV{ANDROID_NDK_ROOT}
   AND NOT DEFINED ENV{ANDROID_NDK_LATEST_HOME} AND NOT ANDROID_NDK)
  message(FATAL_ERROR
    "Cannot cross-compile for aarch64-linux-android: no Android NDK.\n"
    "Install one (Android Studio's SDK Manager, or https://developer.android.com/ndk/downloads) and set "
    "ANDROID_NDK_HOME to its folder.")
endif()
