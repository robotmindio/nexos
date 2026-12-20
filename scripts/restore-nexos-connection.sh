# Load a portable recovery connection into a private file. Keep the input on stdin.
recovery_connection() {
    local target=$1 repo password access='' secret='' token=''
    read -r -p 'Mounted backup directory or s3:https:// repository: ' repo
    if [[ $repo == /* ]]; then
        if ! repo=$(realpath -e -- "$repo") || [[ ! -d $repo ]]; then
            printf 'Choose an accessible mounted backup directory.\n' >&2
            return 1
        fi
    elif [[ $repo != s3:https://* ]]; then
        printf 'Enter an absolute directory or an HTTPS S3 repository.\n' >&2
        return 1
    fi
    IFS= read -rs -p 'Backup password: ' password
    printf '\n'
    if [[ $repo == s3:* ]]; then
        IFS= read -rs -p 'S3 access key (Enter for an existing credentials provider): ' access
        printf '\n'
        if [[ -n $access ]]; then
            IFS= read -rs -p 'S3 secret key: ' secret
            printf '\n'
            IFS= read -rs -p 'S3 session token (optional): ' token
            printf '\n'
        fi
    fi
    [[ -n $password ]] || { printf 'Enter the backup password.\n' >&2; return 1; }
    printf '%s\0' "$repo" "$password" "$access" "$secret" "$token" |
        jq -Rs 'split("\u0000") as $fields |
            { repository: $fields[0], password: $fields[1] } +
            (if $fields[2] == "" then {} else { accessKey: $fields[2], secretKey: $fields[3] } end) +
            (if $fields[4] == "" then {} else { sessionToken: $fields[4] } end)' > "$target"
}
