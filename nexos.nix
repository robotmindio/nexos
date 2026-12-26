{ config, lib, pkgs, ... }:

{
  options.nexos = {
    initialTimeZone = lib.mkOption {
      type = lib.types.nullOr (lib.types.strMatching "[A-Za-z0-9_+-]+(/[A-Za-z0-9_+-]+)*");
      default = null;
      description = "Initial timezone selected at installation; an explicit time.timeZone remains authoritative.";
    };
    flavor = lib.mkOption {
      type = lib.types.enum [ "server" "desktop" "server-nes" "desktop-nes" ];
      default = "server";
      description = "The installed NexOS flavor.";
    };
    flavorName = lib.mkOption {
      type = lib.types.str;
      readOnly = true;
      default = {
        server = "NexOS Server";
        desktop = "NexOS Desktop";
        server-nes = "NexOS Server Nes Flavor";
        desktop-nes = "NexOS Desktop Nes Flavor";
      }.${config.nexos.flavor};
      description = "The display name of the installed NexOS flavor.";
    };
  };

  config = {
    networking.hostName = lib.mkDefault "nexos";

    # Nixpkgs #607229: CPython 3.14.11's Sphinx search scorer is relative to
    # Doc/, but the pinned build hook runs from the source root. Backport the
    # exact upstream doc-only workaround (#607275) without rebuilding Python.
    # A fixed or different upstream version is left completely untouched.
    nixpkgs.overlays = [
      (_: previous:
        let
          fixDocs = python:
            if python.version == "3.14.11" && (python.doc.preBuildSphinx or null) == null then
              python.overrideAttrs (old: {
                passthru = old.passthru // {
                  doc = python.doc.overrideAttrs { preBuildSphinx = "ln -s Doc/tools tools"; };
                };
              })
            else python;
        in {
          python314 = fixDocs previous.python314;
          python3Minimal = fixDocs previous.python3Minimal;
          python314FreeThreading = fixDocs previous.python314FreeThreading;
        })
    ];

    environment.systemPackages = [
      pkgs.git
      pkgs.pciutils
    ];

    boot.zfs.forceImportRoot = false;
    programs.appimage.enable = true;
    programs.zsh.enable = lib.mkDefault true;
    # Stock Zsh reads /etc/zshenv before loading zsh/newuser. Supply only a
    # missing startup file, as the user, without overwriting any personal file.
    # Keep the packaged newuser wizard available for explicit invocations.
    programs.zsh.shellInit = lib.mkBefore ''
      # Zsh checks these four startup files before invoking zsh/newuser.
      # The global zshenv runs before that check. Limit creation to interactive,
      # unprivileged shells and respect the effective ZDOTDIR.
      if [[ -o interactive && ! -o privileged && EUID -ne 0 ]]; then
          () {
              local dir="''${ZDOTDIR-$HOME}" file
              [[ -n $dir && -d $dir && -w $dir ]] || return 0
              for file in .zshenv .zprofile .zshrc .zlogin; do
                  [[ -e "$dir/$file" || -L "$dir/$file" ]] && return 0
              done
              # Never truncate an existing file, even if another shell starts now.
              (setopt noclobber; umask 077
               print -r -- '# NexOS: global Zsh defaults are already configured.' > "$dir/.zshrc"
              ) 2>/dev/null || true
          }
      fi
    '';
    # Use the same package for login shells and the global Zsh configuration.
    users.defaultUserShell = lib.mkIf config.programs.zsh.enable
      (lib.mkOverride 900 config.programs.zsh.package);

    system.activationScripts.nexosInitialTimeZone = lib.mkIf
      (config.nexos.initialTimeZone != null && config.time.timeZone == null) {
        deps = [ "etc" ];
        text = ''
          # Let etc cleanup retire a previous declarative symlink first.
          # Never overwrite a zone selected subsequently through timedated.
          if [ ! -e /etc/localtime ] && [ ! -L /etc/localtime ]; then
            zone=${lib.escapeShellArg "/etc/zoneinfo/${config.nexos.initialTimeZone}"}
            if [ -f "$zone" ] && [ "$(${lib.getExe' pkgs.coreutils "head"} -c 4 -- "$zone")" = TZif ]; then
              ${lib.getExe' pkgs.coreutils "ln"} -s -- "$zone" /etc/localtime
            else
              echo 'The initial NexOS timezone is not available.' >&2
              false
            fi
          fi
        '';
      };

    environment.etc."nexos-release".text = ''
      NAME=NexOS
      HOSTNAME=${config.networking.hostName}
      FLAVOR=${config.nexos.flavor}
      FLAVOR_NAME=${lib.escapeShellArg config.nexos.flavorName}
    '';
  };
}
