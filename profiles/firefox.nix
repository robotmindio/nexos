{ lib, pkgs, ... }:

let
  ublockOrigin = pkgs.fetchurl {
    url = "https://addons.mozilla.org/firefox/downloads/file/5456990/ublock_origin-1.78.2.xpi";
    hash = "sha256-jiq3pTJQs1QzGP5b+YxQFzMylrXSTWBwrdZxQoGNEP4=";
  };
in
{
  programs.firefox = {
    # Nixpkgs' pkgs.firefox is a local wrapper around the cached
    # firefox-unwrapped, not a Firefox source build. Retain distribution add-on
    # semantics: offline initial installation and user removal/disablement.
    # An enterprise Install policy would reinstall into some existing profiles
    # that previously removed it. No heavy package recompilation to eliminate here.
    package = lib.mkDefault (pkgs.firefox.overrideAttrs (old: {
      buildCommand = old.buildCommand + ''
        install -Dm444 ${ublockOrigin} \
          "$out/lib/firefox/distribution/extensions/uBlock0@raymondhill.net.xpi"
      '';
    }));

    policies = {
      FirefoxHome = {
        SponsoredTopSites = false;
        SponsoredStories = false;
      };
      FirefoxSuggest.SponsoredSuggestions = false;
    };
  };
}
