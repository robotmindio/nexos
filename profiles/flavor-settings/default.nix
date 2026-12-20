{ lib, stdenv, cmake, extra-cmake-modules, qtbase, qtdeclarative
, kcmutils, kcoreaddons, kirigami, nexosFlavor, startUpdate
, nexosSystemBackup, nexosRecovery }:

stdenv.mkDerivation {
  pname = "nexos-flavor-settings";
  version = "1";
  src = ./.;
  nativeBuildInputs = [ cmake extra-cmake-modules ];
  buildInputs = [ qtbase qtdeclarative kcmutils kcoreaddons kirigami ];
  dontWrapQtApps = true;
  cmakeFlags = [
    (lib.cmakeFeature "NEXOS_FLAVOR" (lib.getExe nexosFlavor))
    (lib.cmakeFeature "NEXOS_START_UPDATE" (lib.getExe startUpdate))
    (lib.cmakeFeature "NEXOS_SYSTEM_BACKUP" (lib.getExe nexosSystemBackup))
    (lib.cmakeFeature "NEXOS_PERSONAL_BACKUP" (lib.getExe' nexosRecovery "nexos-personal-backup"))
    (lib.cmakeFeature "NEXOS_RECOVERY" (lib.getExe' nexosRecovery "nexos-recovery"))
  ];
}
