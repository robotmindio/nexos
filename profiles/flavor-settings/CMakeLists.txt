cmake_minimum_required(VERSION 3.16)
project(nexos_flavor_settings LANGUAGES CXX)

find_package(ECM 6.0 REQUIRED NO_MODULE)
set(CMAKE_MODULE_PATH ${ECM_MODULE_PATH})
include(KDEInstallDirs)
include(KDECompilerSettings NO_POLICY_SCOPE)
include(KDECMakeSettings)

find_package(Qt6 REQUIRED COMPONENTS Core DBus Qml Quick)
find_package(KF6 REQUIRED COMPONENTS CoreAddons KCMUtils)

kcoreaddons_add_plugin(kcm_nexos INSTALL_NAMESPACE plasma/kcms/systemsettings
    SOURCES flavor.cpp update.cpp update.h backups.cpp backups.h recovery.cpp recovery.h)
kcmutils_generate_desktop_file(kcm_nexos)

set(qml_pages
    ui/main.qml
    ui/Backups.qml
    ui/BackupDetails.qml
    ui/BackupFeedback.qml
    ui/PortableBackupDialog.qml
    ui/BackupProtection.qml
    ui/RecoveryConnection.qml
    ui/RecoverySetup.qml
    ui/RecoveryHistory.qml
    ui/RecoveryDetails.qml)
foreach(page IN LISTS qml_pages)
    get_filename_component(page_name "${page}" NAME)
    set_source_files_properties("${page}" PROPERTIES QT_RESOURCE_ALIAS "${page_name}")
endforeach()

# Use the compiled QML in the plugin so loading a new generation bypasses
# earlier on-disk QML cache entries for these stable KCM resource paths.
qt_add_qml_module(kcm_nexos
    URI kcm_nexos
    RESOURCE_PREFIX "/kcm"
    NO_PLUGIN
    NO_GENERATE_QMLTYPES
    QML_FILES ${qml_pages})
target_compile_definitions(kcm_nexos PRIVATE
    NEXOS_FLAVOR="${NEXOS_FLAVOR}"
    NEXOS_START_UPDATE="${NEXOS_START_UPDATE}"
    NEXOS_SYSTEM_BACKUP="${NEXOS_SYSTEM_BACKUP}"
    NEXOS_PERSONAL_BACKUP="${NEXOS_PERSONAL_BACKUP}"
    NEXOS_RECOVERY="${NEXOS_RECOVERY}")
target_link_libraries(kcm_nexos PRIVATE Qt6::DBus Qt6::Quick KF6::CoreAddons KF6::KCMUtilsQuick)
