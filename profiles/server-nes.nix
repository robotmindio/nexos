{ config, lib, pkgs, ... }:

let
  inherit (config.services.xserver) xkb;
  dotfiles = pkgs.fetchFromGitHub {
    owner = "robotmindio";
    repo = "nes-dotfiles";
    rev = "fd7992b4ad6fe9474fda9796a870f9cb6f2a166f";
    hash = "sha256-f48ux/GSjZT96dhSouMNy/AgwtIHw072awG2kX9t/Qg=";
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
  systemd.user.tmpfiles.rules = [
    # Make the same immutable bundle available at its documented user path.
    # L (not L+) never replaces an existing file, directory or symlink.
    "L %h/.config/nes-dotfiles - - - - /etc/nexos/dotfiles"
    "L %h/.config/git/ignore - - - - /etc/nexos/dotfiles/git/ignore"
    "d %h/.codex :0700 - - -"
    "d %h/.config/opencode :0700 - - -"
    "L %h/.codex/AGENTS.md - - - - /etc/nexos/dotfiles/AGENTS.md"
    "L %h/.config/opencode/AGENTS.md - - - - /etc/nexos/dotfiles/AGENTS.md"
  ];
  environment.systemPackages = with pkgs; [
    bat
    codex
    delta
    direnv
    eza
    fd
    fzf
    lazygit
    nesEmacs
    opencode
    ripgrep
    starship
    zoxide
  ];
  programs.zsh = {
    interactiveShellInit = ''
      source ${dotfiles}/zsh/init.zsh

      autoload -Uz up-line-or-beginning-search down-line-or-beginning-search
      zle -N up-line-or-beginning-search
      zle -N down-line-or-beginning-search

      # Cover normal cursor keys and the terminal-specific keys from zinputrc.
      for _nes_keymap in emacs viins; do
        bindkey -M "$_nes_keymap" '\e[A' up-line-or-beginning-search
        bindkey -M "$_nes_keymap" '\e[B' down-line-or-beginning-search
        if [[ -n "''${key[Up]}" ]]; then
          bindkey -M "$_nes_keymap" "''${key[Up]}" up-line-or-beginning-search
        fi
        if [[ -n "''${key[Down]}" ]]; then
          bindkey -M "$_nes_keymap" "''${key[Down]}" down-line-or-beginning-search
        fi
      done
      unset _nes_keymap
    '';
    promptInit = lib.mkDefault "";
  };
  programs.git = {
    enable = true;
    config = lib.mkBefore [ { include.path = "${dotfiles}/git/config"; } ];
  };
  services.openssh.enable = lib.mkDefault true;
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
