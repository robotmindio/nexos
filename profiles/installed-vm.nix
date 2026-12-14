{
  imports = [ ./hardware-configuration.nix ];

  boot.loader.grub.enable = true;
  boot.loader.grub.device = "/dev/vda";
  boot.kernelParams = [ "console=tty0" "console=ttyS0,115200n8" ];
  nix.settings.experimental-features = [ "nix-command" "flakes" ];

  users.users.nexos = {
    isNormalUser = true;
    extraGroups = [ "wheel" ];
  };

  system.stateVersion = "26.05";
}
