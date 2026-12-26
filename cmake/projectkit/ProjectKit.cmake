include("${CMAKE_CURRENT_LIST_DIR}/Constants.cmake")
# Older CMakes' functions read what these set here, like Constants.cmake
include(GNUInstallDirs)
include(GenerateExportHeader)
include_guard(GLOBAL)

set(PK_MODULE_DIR "${CMAKE_CURRENT_LIST_DIR}" CACHE INTERNAL
  "Directory holding the ProjectKit modules and templates.")

include(CMakePackageConfigHelpers)

include("${CMAKE_CURRENT_LIST_DIR}/Layout.cmake")
include("${CMAKE_CURRENT_LIST_DIR}/ProjectSetup.cmake")
include("${CMAKE_CURRENT_LIST_DIR}/Dependencies.cmake")
include("${CMAKE_CURRENT_LIST_DIR}/CompilerWarnings.cmake")
include("${CMAKE_CURRENT_LIST_DIR}/ProjectOptions.cmake")
include("${CMAKE_CURRENT_LIST_DIR}/StaticAnalysis.cmake")
include("${CMAKE_CURRENT_LIST_DIR}/Tooling.cmake")
include("${CMAKE_CURRENT_LIST_DIR}/HostTools.cmake")
include("${CMAKE_CURRENT_LIST_DIR}/FileCollection.cmake")
include("${CMAKE_CURRENT_LIST_DIR}/Modules.cmake")
include("${CMAKE_CURRENT_LIST_DIR}/LibraryCreator.cmake")
include("${CMAKE_CURRENT_LIST_DIR}/AppPaths.cmake")
include("${CMAKE_CURRENT_LIST_DIR}/ApplicationCreator.cmake")
include("${CMAKE_CURRENT_LIST_DIR}/TestCreator.cmake")
include("${CMAKE_CURRENT_LIST_DIR}/ToolCreator.cmake")
include("${CMAKE_CURRENT_LIST_DIR}/Packaging.cmake")

_pk_install_licenses()
