{ lib, pkgs, ... }:

let
  ublockOrigin = pkgs.fetchurl {
    url = "https://addons.mozilla.org/firefox/downloads/file/5316374/ublock_origin-1.77.4.xpi";
    hash = "sha256-X/1SuGPVoCpjlCPpAlL3p/iGbFWZ42CXD00fad/Et0o=";
  };
in
{
  programs.firefox = {
    # Distribution add-ons install into the profile and can be disabled or removed.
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
