#!/usr/bin/env bash
set +x

# Trace only CLI arguments; tracing the caller would print raw session assignments.
if [[ ${CACHYOS_TRACE_OP_COMMANDS:-} == 1 ]]; then
    op() ( PS4='+ '; set -x; command op "$@" )
fi

fail() { printf '1Password: %s\n' "$1" >&2; exit 1; }

account=$1
reference=$2
selector=$account
[[ $account == my ]] && selector=my.1password.com
if ! op whoami --account "$selector" >/dev/null 2>&1; then
    tries=1
    [[ $account == my ]] && tries=3
    for ((attempt = 1; attempt <= tries; attempt++)); do
        accounts=
        if [[ ${3:-} == enroll ]]; then
            accounts=$(op account list --format=json) || fail 'cannot list configured accounts'
        fi
        if [[ ${accounts//[[:space:]]/} == '[]' ]]; then
            printf 'Adding the 1Password account for shorthand %s\n' "$account" >&2
            auth=(account add --shorthand "$account" "${@:4}" --signin)
        else
            auth=(signin --account "$selector")
        fi
        printf '1Password: sign-in attempt %d of %d\n' "$attempt" "$tries" >&2
        unset OP_SESSION
        if OP_SESSION=$(op "${auth[@]}" --raw </dev/tty); then
            # Desktop app sign-in may succeed without issuing a manual token.
            [[ -z $OP_SESSION ]] || export OP_SESSION
            op whoami --account "$selector" >/dev/null && break
            status=$?
            reason='account verification failed'
            unset OP_SESSION
        else
            status=$?
            reason='account sign-in failed'
        fi
        ((status < 128)) || exit "$status"
        ((attempt < tries)) || fail "$reason"
        printf '1Password: %s (exit %d); retrying\n' "$reason" "$status" >&2
    done
fi

value=$(op read --account "$selector" "$reference") || fail 'field lookup failed'
[[ -n $value && $value != *$'\n'* && $value != *$'\r'* ]] || fail 'expected a single nonempty identity field'
printf %s "$value"