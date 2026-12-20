if (( EUID == 0 )); then
    printf 'Sign in as the destination account and run recovery as that user.\n' >&2
    exit 1
fi
IFS=$'\t' read -r account point < /etc/nexos-recovery/pending
if [[ $(id -un) != "$account" ]]; then
    printf 'Sign in as %s to finish this recovery.\n' "$account" >&2
    exit 1
fi

umask 077
input=$(mktemp)
trap 'rm -f -- "$input"' EXIT
printf 'Continue recovery for point %s. Enter the backup connection again.\n' "$point"
recovery_connection "$input"
"$recoveryEngine" restore --yes "$point" < "$input"
printf '\nRecovery complete. The retry instructions are safe to remove.\n'
