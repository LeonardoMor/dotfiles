#!/usr/bin/env bash
set +x

fail() { printf '1Password: %s\n' "$1" >&2; exit 1; }

account=$1
reference=$2
if ! op whoami --account "$account" >/dev/null 2>&1; then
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
            auth=(signin --account "$account")
        fi
        printf '1Password: sign-in attempt %d of %d\n' "$attempt" "$tries" >&2
        OP_SESSION=$(op "${auth[@]}" --raw </dev/tty) && break
        status=$?
        ((status < 128)) || exit "$status"
        ((attempt < tries)) || fail 'account sign-in failed'
    done
    # The desktop app may authenticate without issuing a manual token.
    [[ -z $OP_SESSION ]] || export OP_SESSION
    op whoami --account "$account" >/dev/null || fail 'account verification failed'
fi

value=$(op read --account "$account" "$reference") || fail 'field lookup failed'
[[ -n $value && $value != *$'\n'* && $value != *$'\r'* ]] || fail 'expected a single nonempty identity field'
printf %s "$value"