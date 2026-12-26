#!/usr/bin/env bash
set -euo pipefail

# The installed command is a small dispatcher, not the release transaction.
# The standalone flake package is the transaction and never dispatches itself.
if (( EUID != 0 )); then
    printf 'Run sudo update-nexos to apply a stable release.\n' >&2
    exit 1
fi
if (( $# != 0 )); then
    printf 'update-nexos does not accept arguments.\n' >&2
    exit 1
fi

local_updater=${NEXOS_LOCAL_UPDATER:?Missing installed updater}
installed_revision=${NEXOS_INSTALLED_RELEASE:-}
config=/etc/nixos
stable=github:robotmindio/nexos/stable
# Do not dispatch remote code for machines not enrolled in this channel.
if ! jq -e '.nodes[.nodes[.root].inputs.nexos].original |
    [.type, .owner, .repo, .ref] == ["github", "robotmindio", "nexos", "stable"]' \
    "$config/flake.lock" >/dev/null; then
    exec "$local_updater"
fi

printf '[update-nexos] Checking for the current stable updater.\n' >&2
if ! metadata=$(nix flake metadata --refresh --json "$stable"); then
    # Run the installed transaction to publish its ordinary recovery/network
    # progress, but prevent an unexpected newer release using old code.
    export NEXOS_EXPECTED_RELEASE=$installed_revision
    if [[ ! $NEXOS_EXPECTED_RELEASE =~ ^[0-9a-f]{40}$ ]]; then
        printf '[update-nexos] Could not resolve stable updater; retry when online.\n' >&2
        exit 1
    fi
    exec "$local_updater"
fi
revision=$(jq -er '.locked | select(.type == "github" and .owner == "robotmindio" and .repo == "nexos") | .rev | select(type == "string" and test("^[0-9a-f]{40}$"))' <<< "$metadata") || {
    printf '[update-nexos] Could not verify the stable updater revision.\n' >&2
    exit 1
}
export NEXOS_EXPECTED_RELEASE=$revision
if [[ $revision == "$installed_revision" ]]; then
    exec "$local_updater"
fi
printf '[update-nexos] Starting the verified stable updater (%s).\n' "$revision" >&2
exec nix run --no-update-lock-file "github:robotmindio/nexos/$revision#update-nexos"
