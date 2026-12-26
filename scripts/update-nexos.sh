#!/usr/bin/env bash
set -euo pipefail

if (( EUID != 0 )); then
    printf 'Run sudo update-nexos to apply a stable release.\n' >&2
    exit 1
fi

config=/etc/nixos
backup=${NEXOS_SYSTEM_BACKUP:-}
prepare_graphics=${NEXOS_PREPARE_GRAPHICS:-}
state_dir=/var/lib/nexos-updates
progress_dir=/run/nexos-updates
lock_path=/run/lock/update-nexos.lock
progress_file="$progress_dir/$$.json"
started_at=$(date -u +%Y-%m-%dT%H:%M:%SZ)
started_seconds=$SECONDS
stage=waiting-lock
stage_started_at=$started_at
stage_seconds=$SECONDS
message='Waiting for another NexOS update, system backup, or flavor change to finish.'
lock_acquired=false
blocker_pid=0
blocker=''
heartbeat_pid=''
result=check-failed
result_message=''
failed_stage=''
staged=''
next_lock=''

# The start time distinguishes this process from a later reuse of its PID.
# comm can contain spaces and parentheses, so split after its final ") ".
read -r process_stat < "/proc/$$/stat"
read -r -a process_fields <<< "${process_stat##*) }"
process_start_ticks=${process_fields[19]}

parent_is_current() {
    local stat
    local -a fields
    [[ -r /proc/$$/stat ]] || return 1
    read -r stat < "/proc/$$/stat" || return 1
    read -r -a fields <<< "${stat##*) }"
    [[ ${fields[0]:-Z} != Z && ${fields[0]:-X} != X && ${fields[0]:-x} != x &&
       ${fields[19]:-} == "$process_start_ticks" ]]
}

write_progress() (
    trap - EXIT
    entry=$(mktemp "$progress_dir/.progress.XXXXXXXX") || exit 1
    trap 'rm -f -- "$entry"' EXIT
    jq -n --argjson pid "$$" --arg processStartTicks "$process_start_ticks" \
        --arg startedAt "$started_at" --arg stageStartedAt "$stage_started_at" \
        --arg updatedAt "$(date -u +%Y-%m-%dT%H:%M:%SZ)" \
        --arg stage "$stage" --arg message "$message" --argjson lockAcquired "$lock_acquired" \
        --argjson blockerPid "$blocker_pid" --arg blocker "$blocker" \
        '{version: 1, pid: $pid, processStartTicks: $processStartTicks,
          startedAt: $startedAt, stageStartedAt: $stageStartedAt, updatedAt: $updatedAt,
          stage: $stage, message: $message, lockAcquired: $lockAcquired,
          blockerPid: $blockerPid, blocker: $blocker}' > "$entry" &&
        chmod 0644 "$entry" && mv -T -- "$entry" "$progress_file"
)

set_stage() {
    stage=$1
    message=$2
    stage_started_at=$(date -u +%Y-%m-%dT%H:%M:%SZ)
    stage_seconds=$SECONDS
    printf '[update-nexos] %s\n' "$message" >&2
    if ! write_progress; then
        printf '[update-nexos] Could not publish progress to System Settings.\n' >&2
    fi
}

heartbeat() {
    trap - EXIT
    # This observer must never keep the shared update lock alive.
    exec 9>&-
    sleeper=''
    trap 'if [[ -n $sleeper ]]; then
        kill "$sleeper" 2>/dev/null || true
        wait "$sleeper" 2>/dev/null || true
    fi
    exit 0' INT TERM
    while :; do
        sleep 10 &
        sleeper=$!
        wait "$sleeper" || exit 0
        sleeper=''
        parent_is_current || exit 0
        phase_elapsed=$((SECONDS - stage_seconds))
        total_elapsed=$((SECONDS - started_seconds))
        printf '[update-nexos] %s (%dm %02ds in this phase; %dm %02ds total)\n' \
            "$message" "$((phase_elapsed / 60))" "$((phase_elapsed % 60))" \
            "$((total_elapsed / 60))" "$((total_elapsed % 60))" >&2
    done
}

start_heartbeat() {
    heartbeat 9>&- &
    heartbeat_pid=$!
}

stop_heartbeat() {
    if [[ -n $heartbeat_pid ]]; then
        kill "$heartbeat_pid" 2>/dev/null || true
        wait "$heartbeat_pid" 2>/dev/null || true
        heartbeat_pid=''
    fi
}

run_step() {
    local code=0
    set_stage "$1" "$2"
    shift 2
    start_heartbeat
    "$@" || code=$?
    stop_heartbeat
    return "$code"
}

record_result() (
    trap - EXIT
    install -d -m 0755 "$state_dir" || exit 1
    entry=$(mktemp "$state_dir/.status.XXXXXXXX") || exit 1
    trap 'rm -f -- "$entry"' EXIT
    jq -n --arg result "$result" --arg checkedAt "$(date -u +%Y-%m-%dT%H:%M:%SZ)" \
        --arg startedAt "$started_at" --arg stage "${failed_stage:-$stage}" \
        --arg message "$result_message" --argjson exitCode "$1" \
        '{result: $result, checkedAt: $checkedAt, startedAt: $startedAt,
          stage: $stage, message: $message, exitCode: $exitCode}' > "$entry" &&
        chmod 0644 "$entry" &&
        mv -T -- "$entry" "$state_dir/status.json"
)

finish() {
    local code=$?
    trap - EXIT INT TERM
    set +e
    stop_heartbeat
    if [[ -z $result_message ]]; then
        case "$result" in
            current) result_message='NexOS is current.' ;;
            updated) result_message='The stable release was applied successfully.' ;;
            restart-required) result_message='Restart to apply the pending system configuration.' ;;
            held) result_message='This release is on hold. Open Backups to resume stable updates.' ;;
            recovery-required) result_message='System recovery needs attention. Open Backups to restore a verified backup.' ;;
            *) result_message="Stopped during: $message See the terminal output or the update service log for details." ;;
        esac
    fi
    # A queued/cancelled request must not overwrite the owner's completed result.
    if [[ $lock_acquired == true ]] && ! record_result "$code"; then
        printf 'Could not save NexOS update status.\n' >&2
    fi
    if (( code != 0 )); then
        printf '[update-nexos] %s (exit code %d)\n' "$result_message" "$code" >&2
    fi
    if [[ -n $staged ]]; then
        rm -rf -- "$staged"
    fi
    if [[ -n $next_lock ]]; then
        rm -f -- "$next_lock"
    fi
    rm -f -- "$progress_file"
    exit "$code"
}
trap finish EXIT
trap 'result_message="Update interrupted. See the terminal output or the update service log for details."; exit 130' INT
trap 'result_message="Update interrupted. See the terminal output or the update service log for details."; exit 143' TERM

install -d -m 0755 "$progress_dir"
exec 9>>"$lock_path"
lock_status=0
flock -n -E 75 9 || lock_status=$?
case "$lock_status" in
    0) ;;
    75)
        # Best effort only: inherited flock descriptors may not have an owner
        # that lslocks can identify. Missing metadata never means a stale lock.
        blocker_pid=$(lslocks --json --notruncate --output PID,MODE,PATH 9>&- 2>/dev/null |
            jq -r --arg path "$lock_path" --argjson self "$$" \
                '[.locks[]? | select(.path == $path and (.mode | endswith("*") | not)) |
                  .pid | select(type == "number" and . > 0 and . != $self)][0] // 0') || blocker_pid=0
        [[ $blocker_pid =~ ^[0-9]+$ ]] || blocker_pid=0
        if (( blocker_pid > 0 )); then
            blocker="NexOS operation (PID $blocker_pid when queued)"
            message="$message Lock holder when queued: PID $blocker_pid."
        fi
        run_step waiting-lock "$message" flock 9
        ;;
    *)
        result_message='Could not acquire the NexOS update lock.'
        exit "$lock_status"
        ;;
esac
lock_acquired=true
blocker_pid=0
blocker=''
set_stage checking-configuration 'Checking the system configuration.'

is_stable_lock() {
    jq -e '.nodes[.nodes[.root].inputs.nexos].original |
        [.type, .owner, .repo, .ref] == ["github", "robotmindio", "nexos", "stable"]' "$1" >/dev/null
}

apply_change() {
    local operation=$1 rebuild_action=$2 backup_status=0 rebuild_status=0
    result=apply-failed
    run_step preparing-backup 'Preparing a verified system backup before applying changes.' \
        "$backup" _begin "$operation" "$staged" || backup_status=$?
    case "$backup_status" in
        0) ;;
        75) result=restart-required; exit 0 ;;
        76) result=recovery-required; exit 1 ;;
        77) result=held; exit 0 ;;
        *) result='backup-failed'; exit "$backup_status" ;;
    esac
    run_step building-system 'Building and applying the system update. Downloads and builds may take several minutes.' \
        nixos-rebuild "$rebuild_action" --flake "path:$staged#nexos" --no-update-lock-file || rebuild_status=$?
    if (( rebuild_status != 0 )); then
        failed_stage=$stage
        result_message='The system rebuild failed. See the terminal output or the update service log for details.'
        if ! run_step recovering 'Checking recovery after the unsuccessful system update.' "$backup" _abort; then
            result=recovery-required
            result_message='The system rebuild failed and recovery needs attention. Open Backups to restore a verified backup.'
        fi
        exit "$rebuild_status"
    fi
    if ! run_step recording-result 'Verifying and recording the completed system update.' "$backup" _commit; then
        result=recovery-required
        exit 1
    fi
}

if ! is_stable_lock "$config/flake.lock"; then
    result=not-enrolled
    result_message='This system is not enrolled in the NexOS stable channel.'
    exit 1
fi

if [[ -n $backup ]]; then
    backup_status=0
    run_step checking-recovery 'Checking for pending recovery or a required restart.' "$backup" _guard || backup_status=$?
    case "$backup_status" in
        0) ;;
        75) result=restart-required; exit 0 ;;
        76) result=recovery-required; exit 1 ;;
        *) result='backup-failed'; exit "$backup_status" ;;
    esac
fi

if [[ -r /etc/nexos-release && -r /nix/var/nix/profiles/system/etc/nexos-release ]]; then
    running_flavor=$(sed -n 's/^FLAVOR=//p' /etc/nexos-release)
    boot_flavor=$(sed -n 's/^FLAVOR=//p' /nix/var/nix/profiles/system/etc/nexos-release)
    if [[ -n $running_flavor && -n $boot_flavor && $running_flavor != "$boot_flavor" ]]; then
        result=restart-required
        printf 'Restart into the selected NexOS flavor before applying updates.\n'
        exit 0
    fi
fi

staged=$(mktemp -d /etc/.nexos-update.XXXXXXXX)
run_step checking-configuration 'Preparing the installed configuration for a stable update.' cp -a -- "$config/." "$staged/"
run_step fetching-release 'Fetching the latest NexOS stable release.' nix flake update --refresh nexos --flake "path:$staged"
if ! is_stable_lock "$staged/flake.lock"; then
    result_message='The updated lock does not point to the NexOS stable channel.'
    exit 1
fi
# The dispatcher selected an immutable stable revision before running us.
# If stable advanced meanwhile, do not use an older updater for the new release.
expected_release=${NEXOS_EXPECTED_RELEASE:-${NEXOS_PACKAGE_RELEASE:-}}
if [[ -n $expected_release ]]; then
    staged_revision=$(jq -er '.nodes[.nodes[.root].inputs.nexos].locked.rev' "$staged/flake.lock")
    if [[ $staged_revision != "$expected_release" ]]; then
        result_message='Stable changed while preparing the updater. Run sudo update-nexos again.'
        exit 1
    fi
fi
if cmp -s "$config/flake.lock" "$staged/flake.lock"; then
    # A machine running an older updater installs this release first. Its next
    # check can prepare the NVIDIA boot separately from live activation.
    if [[ -n $backup && -n $prepare_graphics ]]; then
        result='graphics-check-failed'
        set_stage checking-graphics 'Checking whether NVIDIA graphics need configuration.'
        start_heartbeat
        graphics_status=0
        graphics=$("$prepare_graphics" "$staged") || graphics_status=$?
        stop_heartbeat
        (( graphics_status == 0 )) || exit "$graphics_status"
        case "$graphics" in
            configured)
                apply_change graphics boot
                result=restart-required
                printf 'Restart to use the selected NVIDIA graphics configuration.\n'
                exit 0
                ;;
            '') ;;
            *)
                result_message='Unexpected result while preparing NVIDIA graphics.'
                exit 1
                ;;
        esac
    fi
    result=current
    printf 'NexOS is current.\n'
    exit 0
fi

result=apply-failed
if [[ -n $backup ]]; then
    apply_change update switch
else
    # Standalone use retains the installer-compatible lockfile transaction.
    next_lock=$(mktemp "$config/.flake.lock.XXXXXXXX")
    install -m 0644 "$staged/flake.lock" "$next_lock"
    run_step building-system 'Building and applying the system update. Downloads and builds may take several minutes.' \
        nixos-rebuild switch --flake "path:$staged#nexos" --no-update-lock-file
    set_stage recording-result 'Recording the completed system update.'
    mv -T -- "$next_lock" "$config/flake.lock"
fi
result=updated
jq -r '.nodes[.nodes[.root].inputs.nexos].locked.rev | "NexOS activated " + .' "$config/flake.lock"
