{ config, lib, pkgs, ... }:

{
  imports = [ ./live-install.nix ];

  environment.systemPackages = [
    (pkgs.writeShellApplication {
      name = "install-nexos";
      runtimeInputs = with pkgs; [ dosfstools e2fsprogs jq openssl util-linux ];
      text = ''
        edition=${lib.escapeShellArg config.nexos.flavorName}
      '' + builtins.readFile ../scripts/install-console.sh;
    })
  ];

  services.getty.helpLine = lib.mkAfter ''
    Run sudo install-nexos to start guided installation.
  '';
}
