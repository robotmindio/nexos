{ lib, stdenv, cmake, qt6, workspacesRuntime ? null }:

stdenv.mkDerivation {
  pname = "nexos-workspaces-ui";
  version = "0.1.0";
  src = ./.;
  nativeBuildInputs = [ cmake qt6.wrapQtAppsHook ];
  buildInputs = [ qt6.qtbase ];
  qtWrapperArgs = lib.optionals (workspacesRuntime != null) [
    "--set" "NEXOS_WORKSPACES_CLI" (lib.getExe' workspacesRuntime "nexos-workspaces")
  ];
}
