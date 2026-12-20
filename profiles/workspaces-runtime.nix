{ lib, stdenvNoCC, makeWrapper, python3, bubblewrap, xdg-utils, nix }:

stdenvNoCC.mkDerivation {
  pname = "nexos-workspaces-runtime";
  version = "0.1.0";
  src = lib.fileset.toSource {
    root = ../workspace_runtime;
    fileset = lib.fileset.fileFilter (file: file.hasExt "py") ../workspace_runtime;
  };
  nativeBuildInputs = [ makeWrapper ];
  dontBuild = true;
  installPhase = ''
    runHook preInstall
    install -Dm644 -t "$out/lib/nexos/workspace_runtime" ./*.py
    makeWrapper ${lib.getExe python3} "$out/bin/nexosd" \
      --set PYTHONPATH "$out/lib/nexos" \
      --add-flags '-m workspace_runtime.daemon'
    makeWrapper ${lib.getExe python3} "$out/bin/nexos-workspaces" \
      --set PYTHONPATH "$out/lib/nexos" \
      --suffix PATH : ${lib.makeBinPath [ bubblewrap xdg-utils nix ]} \
      --add-flags '-m workspace_runtime.cli'
    runHook postInstall
  '';
  meta.mainProgram = "nexos-workspaces";
}
