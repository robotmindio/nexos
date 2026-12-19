cmake_minimum_required(VERSION 3.16)
project(nexos_flavor_settings LANGUAGES CXX)

find_package(ECM 6.0 REQUIRED NO_MODULE)
set(CMAKE_MODULE_PATH ${ECM_MODULE_PATH})
include(KDEInstallDirs)
include(KDECompilerSettings NO_POLICY_SCOPE)
include(KDECMakeSettings)

find_package(Qt6 REQUIRED COMPONENTS Core Quick)
find_package(KF6 REQUIRED COMPONENTS CoreAddons KCMUtils)

kcmutils_add_qml_kcm(kcm_nexos SOURCES flavor.cpp)
target_compile_definitions(kcm_nexos PRIVATE NEXOS_FLAVOR="${NEXOS_FLAVOR}")
target_link_libraries(kcm_nexos PRIVATE Qt6::Quick KF6::CoreAddons KF6::KCMUtilsQuick)
