{ config, lib, pkgs, ... }:

let
  wallpaper = config.nexos.wallpaper;
  breezeDark = "org.kde.breezedark.desktop";
  wallpaperTheme = "io.robotmind.nexos.breezedark.desktop";
  theme = if wallpaper == null then breezeDark else wallpaperTheme;

  breezeWithWallpaper = pkgs.runCommand "nexos-breeze-dark-wallpaper" { nativeBuildInputs = [ pkgs.jq ]; } ''
    source=${pkgs.kdePackages.plasma-workspace}/share/plasma/look-and-feel/${breezeDark}
    themeDir="$out/share/plasma/look-and-feel/${wallpaperTheme}"
    mkdir -p "$themeDir"
    cp -rs "$source/contents" "$themeDir/"
    chmod u+w "$themeDir/contents"
    rm "$themeDir/contents/defaults"
    substitute "$source/contents/defaults" "$themeDir/contents/defaults" \
      --replace-fail 'Image=Next' 'Image=NexOS'
    jq --arg id ${wallpaperTheme} '.KPlugin.Id = $id | .KPlugin.Name = "NexOS Breeze Dark"' \
      "$source/metadata.json" > "$themeDir/metadata.json"

    package="$out/share/wallpapers/NexOS"
    install -Dm644 ${wallpaper} "$package/contents/images/5120x2880.png"
    cat > "$package/metadata.json" <<'EOF'
    {"KPlugin":{"Id":"NexOS","Name":"NexOS"}}
    EOF
  '';
in
{
  imports = [ ./firefox.nix ./plasma-appimages.nix ./workspaces.nix ];

  options.nexos.wallpaper = lib.mkOption {
    type = lib.types.nullOr lib.types.path;
    default = null;
    description = "PNG used for the default NexOS Plasma wallpaper.";
  };

  config = {
    nixpkgs.overlays = [
      (_: previous: {
        # The patch changes the Wayland compositor's default lookup without changing its ABI.
        # Keep the package scope used to build the other Plasma components.
        kdePackages = previous.kdePackages // {
          kwin = previous.kdePackages.kwin.overrideAttrs (old: {
            patches = (old.patches or [ ]) ++ [ ./kwin-pointer-default.patch ];
          });
        };
      })
    ];

    hardware.graphics.enable = true;
    services.desktopManager.plasma6.enable = true;
    services.displayManager.plasma-login-manager.enable = true;
    programs.firefox.enable = true;

    # The pinned upstream Plasma module has its time.timeZone test inverted:
    # timedated can actually change the zone only in the null case.
    security.polkit.extraConfig = lib.mkIf (config.time.timeZone == null) ''
      polkit.addRule(function(action, subject) {
        if (action.id == "org.freedesktop.timedate1.set-timezone" && subject.active && subject.local) {
          return polkit.Result.YES;
        }
      });
    '';

    environment.systemPackages = [ pkgs.klassy ] ++ lib.optional (wallpaper != null) breezeWithWallpaper;

    environment.etc = {
      "xdg/kdeglobals".text = ''
        [KDE]
        AnimationDurationFactor=0
        LookAndFeelPackage=${theme}
      '';
      "xdg/kcminputrc".text = ''
        [Libinput][Defaults][Pointer]
        PointerAcceleration=0.4
        NaturalScroll=true

        [Libinput][Defaults][Touchpad]
        PointerAcceleration=0.4
        NaturalScroll=true
      '';
    };
  };
}
