#!/usr/bin/env bash
set +x

fail() { printf '1Password: %s\n' "$1" >&2; exit 1; }

account=$1
reference=$2
if ! op whoami --account "$account" >/dev/null 2>&1; then
    accounts=
    if [[ ${3:-} == enroll ]]; then
        accounts=$(op account list --format=json) || fail 'cannot list configured accounts'
    fi
    if [[ ${accounts//[[:space:]]/} == '[]' ]]; then
        printf 'Adding the 1Password account for shorthand %s\n' "$account" >&2
        OP_SESSION=$(op account add --shorthand "$account" "${@:4}" --signin --raw </dev/tty) || fail 'account sign-in failed'
    else
        OP_SESSION=$(op signin --account "$account" --raw </dev/tty) || fail "sign in to or configure the '$account' account"
    fi
    # The desktop app may authenticate without issuing a manual token.
    [[ -z $OP_SESSION ]] || export OP_SESSION
    op whoami --account "$account" >/dev/null || fail 'account verification failed'
fi

value=$(op read --account "$account" "$reference") || fail 'field lookup failed'
[[ -n $value && $value != *$'\n'* && $value != *$'\r'* ]] || fail 'expected a single nonempty identity field'
printf %s "$value"