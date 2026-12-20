{ lib, stdenvNoCC, makeWrapper, python3, restic, nix, coreutils, cacert }:

stdenvNoCC.mkDerivation {
  pname = "nexos-recovery";
  version = "1";
  src = lib.fileset.toSource {
    root = ../scripts;
    fileset = lib.fileset.unions [
      ../scripts/nexos-personal-backup.py
      ../scripts/nexos-recovery.py
      ../scripts/nexos_recovery_github.py
      ../scripts/nexos_recovery_prompt.py
    ];
  };
  nativeBuildInputs = [ makeWrapper ];
  dontBuild = true;
  installPhase = ''
    runHook preInstall
    install -Dm644 nexos-personal-backup.py "$out/libexec/nexos-personal-backup.py"
    install -Dm644 nexos-recovery.py "$out/libexec/nexos-recovery.py"
    install -Dm644 nexos_recovery_github.py "$out/libexec/nexos_recovery_github.py"
    install -Dm644 nexos_recovery_prompt.py "$out/libexec/nexos_recovery_prompt.py"
    for command in nexos-recovery nexos-personal-backup; do
      makeWrapper ${lib.getExe python3} "$out/bin/$command" \
        --add-flags "$out/libexec/$command.py" \
        --prefix PATH : ${lib.makeBinPath [ restic nix coreutils ]} \
        --set-default SSL_CERT_FILE ${cacert}/etc/ssl/certs/ca-bundle.crt
    done
    runHook postInstall
  '';
  meta.mainProgram = "nexos-recovery";
}
