{ lib, stdenv, cmake, extra-cmake-modules, qtbase, qtdeclarative
, kcmutils, kcoreaddons, kirigami, nexosFlavor, startUpdate }:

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
  ];
}
