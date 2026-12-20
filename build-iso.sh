#!/usr/bin/env bash
set -euo pipefail

edition=${1-console}
case "$edition" in
    console) result=result ;;
    plasma) result=result-plasma ;;
    installer|server|desktop|server-nes|desktop-nes|personal-server|personal-workstation) result="result-$edition" ;;
    *) result= ;;
esac

if [[ $# -gt 1 || -z $result ]]; then
    printf 'Usage: %s [installer|server|desktop|server-nes|desktop-nes]\n' "$0" >&2
    exit 2
fi

cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
exec nix --extra-experimental-features 'nix-command flakes' build --no-update-lock-file \
    --out-link "$result" ".#iso-$edition"
