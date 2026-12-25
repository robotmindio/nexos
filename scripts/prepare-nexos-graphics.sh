# shellcheck shell=bash

if (( $# != 1 )); then
    printf 'Usage: nexos-prepare-graphics CONFIG_DIRECTORY\n' >&2
    exit 2
fi

config=$(cd -- "$1" && pwd -P)
flake=$config/flake.nix
graphics=$config/graphics.nix
if [[ -e $graphics || -L $graphics || ! -f $flake || -L $flake ]]; then
    exit 0
fi

detected=$(detect_graphics --probe)
case "$detected" in
    yes) ;;
    '') exit 0 ;;
    *) printf 'Unexpected result from the NVIDIA hardware probe.\n' >&2; exit 1 ;;
esac

# Both guided installers write a standalone import. Older VM seeds use one
# inline module list. Keep custom module layouts under their owner's control.
standalone='^([[:blank:]]*)\./configuration\.nix[[:blank:]]*$'
inline='^([[:blank:]]*modules = \[ nexos\.nixosModules\.(base|plasma|server|desktop|server-nes|desktop-nes|personal-server|personal-workstation) nexos\.nixosModules\.updates \./configuration\.nix)( \];[[:blank:]]*)$'
imports=$(sed -En -e "\~$standalone~p" -e "\~$inline~p" "$flake")
if [[ -z $imports || $imports == *$'\n'* ]]; then
    exit 0
fi

settings=$(nix eval --json --no-update-lock-file "path:$config#nixosConfigurations.nexos" --apply '
  { config, options, ... }:
  let
    nvidia = options.hardware.nvidia;
    defaults = [
      options.services.xserver.videoDrivers
      nvidia.open
      nvidia.branch
      nvidia.package
      nvidia.modesetting.enable
      nvidia.prime.offload.enable
      nvidia.prime.sync.enable
      nvidia.prime.reverseSync.enable
      nvidia.prime.intelBusId
      nvidia.prime.amdgpuBusId
      nvidia.prime.nvidiaBusId
    ];
    eligible =
      builtins.elem config.nexos.flavor [ "desktop" "desktop-nes" "server-nes" ]
      && (config.nexos.flavor == "server-nes" || config.services.desktopManager.plasma6.enable)
      && config.services.xserver.videoDrivers == [ "modesetting" "fbdev" ]
      && !config.hardware.nvidia.datacenter.enable
      && builtins.all (option: option.highestPrio >= 1500) defaults
      && !(builtins.any (p: p == "nomodeset" || builtins.match ".*(nouveau|nvidia).*" p != null) config.boot.kernelParams)
      && !(builtins.any (m: builtins.match "(nouveau|nvidia.*)" m != null) config.boot.blacklistedKernelModules)
      && (config.nixpkgs.config.allowUnfree or null) != false;
    packages = config.boot.kernelPackages.nvidiaPackages;
  in if eligible then {
    modern = packages.stable.version;
    legacy = packages.legacy_580.version;
  } else null
')
if [[ $settings == null ]]; then
    exit 0
fi

modern=$(jq -er '.modern | strings' <<< "$settings")
legacy=$(jq -er '.legacy | strings' <<< "$settings")
temporary=$(mktemp -d "${config%/*}/.nexos-graphics.XXXXXXXX")
trap 'rm -rf -- "$temporary"' EXIT
detect_graphics --modern-version "$modern" --legacy-version "$legacy" > "$temporary/graphics.nix"
if [[ ! -s $temporary/graphics.nix ]]; then
    exit 0
fi

sed -E \
    -e "s~$standalone~&\n\\1./graphics.nix~" \
    -e "s~$inline~\\1 ./graphics.nix\\3~" \
    "$flake" > "$temporary/flake.nix"
chown --reference="$flake" "$temporary/flake.nix"
chmod --reference="$flake" "$temporary/flake.nix"
chmod 0644 "$temporary/graphics.nix"
ln -- "$temporary/graphics.nix" "$graphics"
if ! mv -T -- "$temporary/flake.nix" "$flake"; then
    rm -- "$graphics"
    exit 1
fi
printf 'configured\n'
