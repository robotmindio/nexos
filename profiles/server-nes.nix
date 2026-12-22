{ config, lib, pkgs, ... }:

let
  inherit (config.services.xserver) xkb;
  dotfiles = pkgs.fetchFromGitHub {
    owner = "robotmindio";
    repo = "nes-dotfiles";
    rev = "ae00a17a2eb4cde0ec0412b2ac76dcc2a39d67c7";
    hash = "sha256-lRcpcMo9y0Z+CVsOqNf/StzxdtNCy80Qy7weyyQYU3o=";
  };
  nesEmacs = pkgs.symlinkJoin {
    name = "emacs-nox-with-nes-dotfiles";
    paths = [ pkgs.emacs-nox ];
    nativeBuildInputs = [ pkgs.makeWrapper ];
    postBuild = ''
      siteLisp="$out/share/nexos/emacs-site"
      mkdir -p "$siteLisp"
      cat > "$siteLisp/site-start.el" <<'EOF'
      (load "${pkgs.emacs-nox}/share/emacs/site-lisp/site-start.el" nil t)
      (load "${dotfiles}/emacs/defaults.el" nil t)
      EOF
      wrapProgram "$out/bin/emacs" \
        --run "export EMACSLOADPATH=\"$siteLisp:\''${EMACSLOADPATH-}\""
    '';
  };
in
{
  nexos.flavor = lib.mkDefault "server-nes";
  environment.etc."nexos/dotfiles".source = dotfiles;
  environment.systemPackages = with pkgs; [
    bat
    delta
    direnv
    eza
    fd
    fzf
    lazygit
    nesEmacs
    ripgrep
    starship
    zoxide
  ];
  programs.zsh = {
    enable = lib.mkDefault true;
    interactiveShellInit = "source ${dotfiles}/zsh/init.zsh";
    promptInit = lib.mkDefault "";
  };
  users.defaultUserShell =
    lib.mkIf config.programs.zsh.enable (lib.mkOverride 900 pkgs.zsh);
  programs.git = {
    enable = true;
    config = lib.mkBefore [ { include.path = "${dotfiles}/git/config"; } ];
  };
  services.tailscale.enable = lib.mkDefault true;

  services.xserver.xkb = {
    layout = lib.mkDefault "us";
    variant = lib.mkDefault (if xkb.layout == "us" then "dvorak" else "");
    options = lib.mkDefault "ctrl:nocaps";
  };

  # Use the NixOS XKB converter while allowing a host console keymap to override the default.
  console.keyMap = lib.mkDefault (pkgs.runCommand "nexos-nes-console-keymap" { } ''
    ${pkgs.buildPackages.ckbcomp}/bin/ckbcomp \
      -I${lib.escapeShellArg xkb.dir} \
      -model ${lib.escapeShellArg xkb.model} -layout ${lib.escapeShellArg xkb.layout} \
      -variant ${lib.escapeShellArg xkb.variant} -option ${lib.escapeShellArg xkb.options} > "$out"
  '');
}
