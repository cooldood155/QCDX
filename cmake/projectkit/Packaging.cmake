include_guard(GLOBAL)

include(GNUInstallDirs)
include(CMakePackageConfigHelpers)

function(pk_pkgconfig_target OUT_VAR PACKAGE)
  pk_library_targets(libraries "${PACKAGE}")

  set(chosen "")
  foreach(library IN LISTS libraries)
    get_target_property(library_type ${library} TYPE)
    if(library_type STREQUAL "SHARED_LIBRARY")
      set(chosen ${library})
      break()
    endif()
    if(NOT chosen)
      set(chosen ${library})
    endif()
  endforeach()

  set(${OUT_VAR} "${chosen}" PARENT_SCOPE)
endfunction()

function(pk_write_pkgconfig)
  set(one_value_args PACKAGE DESCRIPTION TARGET TEMPLATE)
  set(multi_value_args REQUIRES)
  cmake_parse_arguments(ARG "" "${one_value_args}" "${multi_value_args}" ${ARGN})

  if(NOT ARG_PACKAGE)
    set(ARG_PACKAGE "${PROJECT_NAME}")
  endif()
  if(NOT ARG_DESCRIPTION)
    set(ARG_DESCRIPTION "${PROJECT_DESCRIPTION}")
  endif()
  if(NOT ARG_TEMPLATE)
    pk_tree_dir(cmake_dir cmake)
    if(EXISTS "${cmake_dir}/${ARG_PACKAGE}.pc.in")
      set(ARG_TEMPLATE "${cmake_dir}/${ARG_PACKAGE}.pc.in")
    else()
      set(ARG_TEMPLATE "${CMAKE_CURRENT_FUNCTION_LIST_DIR}/templates/pkgconfig.pc.in")
    endif()
  endif()
  if(NOT ARG_TARGET)
    pk_pkgconfig_target(ARG_TARGET "${ARG_PACKAGE}")
  endif()

  if(NOT ARG_TARGET)
    message(STATUS
      "${PROJECT_NAME}: no '${ARG_PACKAGE}' library target registered, "
      "skipping ${ARG_PACKAGE}.pc")
    return()
  endif()

  pk_identifier(package_upper "${ARG_PACKAGE}")
  string(TOUPPER "${package_upper}" package_upper)

  get_target_property(PK_PC_LIBRARY_NAME ${ARG_TARGET} OUTPUT_NAME)
  get_target_property(target_type ${ARG_TARGET} TYPE)

  if(NOT PK_PC_LIBRARY_NAME)
    set(PK_PC_LIBRARY_NAME "${ARG_PACKAGE}")
  endif()
  set(PK_PC_LIBS " -L\${libdir} -l${PK_PC_LIBRARY_NAME}")
  if(target_type STREQUAL "INTERFACE_LIBRARY")  # only headers
    set(PK_PC_LIBS "")
  endif()

  set(PK_PC_CFLAGS "")
  if(target_type STREQUAL "STATIC_LIBRARY")
    set(PK_PC_CFLAGS " -D${package_upper}_STATIC_DEFINE")
  endif()

  set(PK_PC_NAME "${ARG_PACKAGE}")
  set(PK_PC_DESCRIPTION "${ARG_DESCRIPTION}")
  set(PK_PC_VERSION "${PROJECT_VERSION}")
  set(PK_PC_REQUIRES "")
  if(ARG_REQUIRES)
    string(JOIN ", " PK_PC_REQUIRES ${ARG_REQUIRES})
    set(PK_PC_REQUIRES " ${PK_PC_REQUIRES}")
  endif()

  set(PK_PC_EXEC_PREFIX "\${prefix}")

  if(IS_ABSOLUTE "${CMAKE_INSTALL_LIBDIR}")
    set(PK_PC_PREFIX "${CMAKE_INSTALL_PREFIX}")
    set(PK_PC_LIBDIR "${CMAKE_INSTALL_LIBDIR}")
  else()
    file(RELATIVE_PATH PK_PC_PREFIX
      "${CMAKE_INSTALL_PREFIX}/${CMAKE_INSTALL_LIBDIR}/pkgconfig"
      "${CMAKE_INSTALL_PREFIX}")
    string(REGEX REPLACE "/+$" "" PK_PC_PREFIX "${PK_PC_PREFIX}")
    set(PK_PC_PREFIX "\${pcfiledir}/${PK_PC_PREFIX}")
    set(PK_PC_LIBDIR "\${prefix}/${CMAKE_INSTALL_LIBDIR}")
  endif()

  if(IS_ABSOLUTE "${CMAKE_INSTALL_INCLUDEDIR}")
    set(PK_PC_INCLUDEDIR "${CMAKE_INSTALL_INCLUDEDIR}")
  else()
    set(PK_PC_INCLUDEDIR "\${prefix}/${CMAKE_INSTALL_INCLUDEDIR}")
  endif()

  configure_file("${ARG_TEMPLATE}"
    "${PROJECT_BINARY_DIR}/${ARG_PACKAGE}.pc" @ONLY)

  install(FILES "${PROJECT_BINARY_DIR}/${ARG_PACKAGE}.pc"
    DESTINATION "${CMAKE_INSTALL_LIBDIR}/pkgconfig")
endfunction()

function(pk_install_package)
  set(options NO_PKGCONFIG)
  set(one_value_args
    PACKAGE
    NAMESPACE
    EXPORT_SET
    COMPATIBILITY
    CONFIG_TEMPLATE
    PKGCONFIG_TEMPLATE
    PKGCONFIG_TARGET
    DESCRIPTION)
  set(multi_value_args INTERFACE_TARGETS DEPENDENCIES PKGCONFIG_REQUIRES)
  cmake_parse_arguments(ARG
    "${options}" "${one_value_args}" "${multi_value_args}" ${ARGN})

  if(ARG_UNPARSED_ARGUMENTS)
    message(FATAL_ERROR
      "pk_install_package (func): unrecognized arguments: "
      "${ARG_UNPARSED_ARGUMENTS}")
  endif()

  if(NOT ARG_PACKAGE)
    set(ARG_PACKAGE "${PROJECT_NAME}")
  endif()
  if(NOT ARG_NAMESPACE)
    set(ARG_NAMESPACE "${ARG_PACKAGE}::")
  endif()
  if(NOT ARG_EXPORT_SET)
    set(ARG_EXPORT_SET "${ARG_PACKAGE}Targets")
  endif()
  if(NOT ARG_COMPATIBILITY)
    set(ARG_COMPATIBILITY SameMajorVersion)
  endif()
  if(NOT ARG_DESCRIPTION)
    set(ARG_DESCRIPTION "${PROJECT_DESCRIPTION}")
  endif()
  if(NOT ARG_CONFIG_TEMPLATE)
    pk_tree_dir(cmake_dir cmake)
    if(EXISTS "${cmake_dir}/${ARG_PACKAGE}Config.cmake.in")
      set(ARG_CONFIG_TEMPLATE
        "${cmake_dir}/${ARG_PACKAGE}Config.cmake.in")
    else()
      set(ARG_CONFIG_TEMPLATE
        "${CMAKE_CURRENT_FUNCTION_LIST_DIR}/templates/PackageConfig.cmake.in")
    endif()
  endif()

  set(cmake_dir "${CMAKE_INSTALL_LIBDIR}/cmake/${ARG_PACKAGE}")

  if(ARG_INTERFACE_TARGETS)
    install(TARGETS ${ARG_INTERFACE_TARGETS} EXPORT ${ARG_EXPORT_SET})
  endif()

  # What says how a consumer builds the modules is written next to the targets
  get_property(modules GLOBAL PROPERTY PK_${PROJECT_NAME}_PACKAGE_MODULES:${ARG_EXPORT_SET})
  set(modules_dir "")
  set(PK_PACKAGE_MODULES FALSE)
  if(modules)
    set(modules_dir CXX_MODULES_DIRECTORY cxx-modules)
    set(PK_PACKAGE_MODULES TRUE)
  endif()

  install(EXPORT ${ARG_EXPORT_SET}
    NAMESPACE   "${ARG_NAMESPACE}"
    FILE        "${ARG_EXPORT_SET}.cmake"
    DESTINATION "${cmake_dir}"
    ${modules_dir})

  set(PK_PACKAGE_NAME "${ARG_PACKAGE}")
  set(PK_EXPORT_FILE "${ARG_EXPORT_SET}.cmake")
  get_property(PK_PACKAGE_LIBRARIES GLOBAL
    PROPERTY PK_${PROJECT_NAME}_PACKAGE_LIBRARIES:${ARG_EXPORT_SET})
  string(REPLACE ";" " " PK_PACKAGE_LIBRARIES "${PK_PACKAGE_LIBRARIES}")

  # find_dependency() calls come from what the exported targets link and extra
  # manually supplied DEPENDENCIES.
  pk_get_targets(INSTALLED_LIBRARY exported_targets)
  pk_deps_export_find_calls(find_calls
    ${exported_targets} ${ARG_INTERFACE_TARGETS})
  foreach(dependency IN LISTS ARG_DEPENDENCIES)
    list(APPEND find_calls "find_dependency(${dependency})  # DEPENDENCIES")
  endforeach()

  set(dependencies_file "${ARG_PACKAGE}Dependencies.cmake")
  set(dependencies_text
    "# Generated by ProjectKit from deps.json and the link graph; do not edit.\n")
  string(APPEND dependencies_text "include(CMakeFindDependencyMacro)\n")
  foreach(call IN LISTS find_calls)
    string(APPEND dependencies_text "${call}\n")
  endforeach()
  file(CONFIGURE OUTPUT "${PROJECT_BINARY_DIR}/${dependencies_file}"
    CONTENT "${dependencies_text}" @ONLY)

  file(READ "${ARG_CONFIG_TEMPLATE}" config_template_text)
  string(FIND "${config_template_text}" "Dependencies.cmake" includes_dependencies)
  if(includes_dependencies EQUAL -1)
    list(LENGTH find_calls call_count)
    if(call_count GREATER 0)
      message(FATAL_ERROR
        "${ARG_CONFIG_TEMPLATE} does not include ${dependencies_file}, so the "
        "installed package would not find its ${call_count} dependencies. Add "
        "this line before the targets file is included:\n"
        "  include(\"\${CMAKE_CURRENT_LIST_DIR}/${dependencies_file}\")")
    endif()
  endif()
  if(modules AND NOT config_template_text MATCHES "PK_PACKAGE_MODULES")
    message(NOTICE
      "${ARG_CONFIG_TEMPLATE} is from before QCDX 0.8.0: a program that uses a "
      "package with both the static and the shared library can't import their "
      "modules through ${ARG_PACKAGE}::NAME. Take the if(@PK_PACKAGE_MODULES@) "
      "of the kit's templates/PackageConfig.cmake.in over.")
  endif()

  configure_package_config_file(
    "${ARG_CONFIG_TEMPLATE}"
    "${PROJECT_BINARY_DIR}/${ARG_PACKAGE}Config.cmake"
    INSTALL_DESTINATION "${cmake_dir}")

  # Headers alone are for every architecture
  set(any_architecture ARCH_INDEPENDENT)
  pk_get_targets(INSTALLED_LIBRARY libraries)
  foreach(library IN LISTS libraries)
    get_target_property(library_type ${library} TYPE)
    if(NOT library_type STREQUAL "INTERFACE_LIBRARY")
      set(any_architecture "")
    endif()
  endforeach()
  write_basic_package_version_file(
    "${PROJECT_BINARY_DIR}/${ARG_PACKAGE}ConfigVersion.cmake"
    COMPATIBILITY ${ARG_COMPATIBILITY}
    ${any_architecture})

  install(FILES
    "${PROJECT_BINARY_DIR}/${ARG_PACKAGE}Config.cmake"
    "${PROJECT_BINARY_DIR}/${ARG_PACKAGE}ConfigVersion.cmake"
    "${PROJECT_BINARY_DIR}/${dependencies_file}"
    DESTINATION "${cmake_dir}")

  if(NOT ARG_NO_PKGCONFIG)
    pk_write_pkgconfig(
      PACKAGE     "${ARG_PACKAGE}"
      DESCRIPTION "${ARG_DESCRIPTION}"
      TARGET      "${ARG_PKGCONFIG_TARGET}"
      TEMPLATE    "${ARG_PKGCONFIG_TEMPLATE}"
      REQUIRES    ${ARG_PKGCONFIG_REQUIRES})
  endif()
endfunction()

# A Conan package has the licenses of what is in it in its licenses/ folder.
# 'pk package' says in PK_INSTALL_LICENSES which command writes them, for a build
# tree, and an install without that does nothing here
function(_pk_install_licenses)
  if(NOT PROJECT_IS_TOP_LEVEL)
    return()
  endif()
  install(CODE "
  set(write_licenses \"\$ENV{PK_INSTALL_LICENSES}\")
  if(NOT write_licenses STREQUAL \"\")
    file(MAKE_DIRECTORY \"${CMAKE_BINARY_DIR}/pk-licenses\")
    execute_process(COMMAND \${write_licenses} \"${CMAKE_BINARY_DIR}\")
    file(INSTALL \"${CMAKE_BINARY_DIR}/pk-licenses/\" DESTINATION \"\${CMAKE_INSTALL_PREFIX}/licenses\")
  endif()")
endfunction()

function(pk_link_compile_commands)
  if(NOT PROJECT_IS_TOP_LEVEL OR NOT CMAKE_EXPORT_COMPILE_COMMANDS)
    return()
  endif()

  file(CREATE_LINK
    "${CMAKE_BINARY_DIR}/compile_commands.json"
    "${PROJECT_SOURCE_DIR}/compile_commands.json"
    RESULT link_result
    COPY_ON_ERROR SYMBOLIC)

  if(NOT link_result EQUAL 0)
    message(WARNING
      "Failed to link ${CMAKE_BINARY_DIR}/compile_commands.json to "
      "${PROJECT_SOURCE_DIR}/compile_commands.json, direct copy also failed: "
      "${link_result}")
  endif()
endfunction()

# What the installer generators need that a project rarely says: DEB's
# maintainer and architecture, RPM's architecture and license, WiX's upgrade
# GUID (the same for every version of a project, so an install upgrades the
# one before) and a license file it can read, the DMG's volume name. Only
# what the project didn't set itself (before pk_enable_cpack) is set here.
macro(_pk_cpack_installer_defaults)
  if(NOT DEFINED CPACK_PACKAGE_CONTACT)
    if(CPACK_PACKAGE_VENDOR)
      set(CPACK_PACKAGE_CONTACT "${CPACK_PACKAGE_VENDOR}")
    else()
      set(CPACK_PACKAGE_CONTACT "${PROJECT_NAME} maintainers")
    endif()
  endif()
  if(NOT DEFINED CPACK_PACKAGE_HOMEPAGE_URL AND PROJECT_HOMEPAGE_URL)
    set(CPACK_PACKAGE_HOMEPAGE_URL "${PROJECT_HOMEPAGE_URL}")
  endif()
  if(NOT DEFINED CPACK_PACKAGE_INSTALL_DIRECTORY)
    set(CPACK_PACKAGE_INSTALL_DIRECTORY "${PROJECT_NAME}")
  endif()
  string(TOLOWER "${CMAKE_SYSTEM_PROCESSOR}" _pk_cpu)
  if(_pk_cpu MATCHES "^(x86_64|amd64)$")
    set(_pk_deb_arch amd64)
    set(_pk_rpm_arch x86_64)
  elseif(_pk_cpu MATCHES "^(aarch64|arm64|armv8)")
    set(_pk_deb_arch arm64)
    set(_pk_rpm_arch aarch64)
  else()
    set(_pk_deb_arch "")
    set(_pk_rpm_arch "")
  endif()
  # dpkg installs no package with a capital or a _ in its name
  if(NOT DEFINED CPACK_DEBIAN_PACKAGE_NAME)
    string(TOLOWER "${CPACK_PACKAGE_NAME}" _pk_deb_name)
    string(REGEX REPLACE "[^a-z0-9.+]+" "-" _pk_deb_name "${_pk_deb_name}")
    string(REGEX REPLACE "-$" "" CPACK_DEBIAN_PACKAGE_NAME "${_pk_deb_name}")
  endif()
  # The target's architecture, not the build machine's (cross builds)
  if(NOT DEFINED CPACK_DEBIAN_PACKAGE_ARCHITECTURE AND _pk_deb_arch)
    set(CPACK_DEBIAN_PACKAGE_ARCHITECTURE "${_pk_deb_arch}")
  endif()
  if(NOT DEFINED CPACK_RPM_PACKAGE_ARCHITECTURE AND _pk_rpm_arch)
    set(CPACK_RPM_PACKAGE_ARCHITECTURE "${_pk_rpm_arch}")
  endif()
  if(NOT DEFINED CPACK_DEBIAN_FILE_NAME)
    set(CPACK_DEBIAN_FILE_NAME DEB-DEFAULT)
  endif()
  if(NOT DEFINED CPACK_RPM_FILE_NAME)
    set(CPACK_RPM_FILE_NAME RPM-DEFAULT)
  endif()
  if(NOT DEFINED CPACK_DEBIAN_PACKAGE_SHLIBDEPS AND NOT CMAKE_CROSSCOMPILING)
    find_program(_PK_DPKG_SHLIBDEPS dpkg-shlibdeps)
    if(_PK_DPKG_SHLIBDEPS)
      set(CPACK_DEBIAN_PACKAGE_SHLIBDEPS ON)
    endif()
  endif()
  if(NOT DEFINED CPACK_WIX_UPGRADE_GUID)
    string(UUID CPACK_WIX_UPGRADE_GUID NAMESPACE 6ba7b810-9dad-11d1-80b4-00c04fd430c8
      NAME "qcdx:${PROJECT_NAME}" TYPE SHA1 UPPER)
  endif()
  if(NOT DEFINED CPACK_RESOURCE_FILE_LICENSE)
    foreach(_pk_license IN ITEMS LICENSE LICENSE.txt LICENSE.md COPYING)
      if(EXISTS "${PROJECT_SOURCE_DIR}/${_pk_license}")
        # WiX and the DMG take .txt (or .rtf), not a bare LICENSE
        configure_file("${PROJECT_SOURCE_DIR}/${_pk_license}" "${PROJECT_BINARY_DIR}/pk-cpack/LICENSE.txt" COPYONLY)
        set(CPACK_RESOURCE_FILE_LICENSE "${PROJECT_BINARY_DIR}/pk-cpack/LICENSE.txt")
        break()
      endif()
    endforeach()
  endif()
  if(NOT DEFINED CPACK_DMG_VOLUME_NAME)
    set(CPACK_DMG_VOLUME_NAME "${PROJECT_NAME} ${PROJECT_VERSION}")
  endif()
endmacro()

macro(pk_enable_cpack)
  set(_pk_one_value_args PACKAGE_FILE_NAME VENDOR)
  set(_pk_multi_value_args GENERATORS SOURCE_GENERATORS SOURCE_IGNORE_FILES)
  cmake_parse_arguments(_PK "" "${_pk_one_value_args}"
    "${_pk_multi_value_args}" ${ARGN})

  if(PROJECT_IS_TOP_LEVEL)
    set(CPACK_PACKAGE_NAME "${PROJECT_NAME}")
    set(CPACK_PACKAGE_VERSION "${PROJECT_VERSION}")
    set(CPACK_PACKAGE_DESCRIPTION_SUMMARY "${PROJECT_DESCRIPTION}")
    set(CPACK_VERBATIM_VARIABLES ON)

    if(_PK_VENDOR)
      set(CPACK_PACKAGE_VENDOR "${_PK_VENDOR}")
    endif()

    if(_PK_PACKAGE_FILE_NAME)
      set(CPACK_PACKAGE_FILE_NAME "${_PK_PACKAGE_FILE_NAME}")
    else()
      set(CPACK_PACKAGE_FILE_NAME
        "${PROJECT_NAME}-${PROJECT_VERSION}-${CMAKE_SYSTEM_NAME}-${CMAKE_SYSTEM_PROCESSOR}")
    endif()

    if(_PK_GENERATORS)
      set(CPACK_GENERATOR "${_PK_GENERATORS}")
    else()
      set(CPACK_GENERATOR "TGZ;ZIP")
    endif()

    if(_PK_SOURCE_GENERATORS)
      set(CPACK_SOURCE_GENERATOR "${_PK_SOURCE_GENERATORS}")
    else()
      set(CPACK_SOURCE_GENERATOR "TGZ")
    endif()

    _pk_cpack_installer_defaults()

    set(CPACK_SOURCE_IGNORE_FILES
      "/\\\\.git/"
      "/build/"
      "/stage/"
      "/_install/"
      "/\\\\.conan-cache/"
      "/\\\\.vscode/"
      ${_PK_SOURCE_IGNORE_FILES})

    include(CPack)
  endif()
  _pk_forget()
endmacro()
