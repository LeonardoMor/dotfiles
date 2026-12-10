#!/usr/bin/env bash

DECLARCH_INSTALLER_SHA256=bce51b98ae7af63b5fa58669ae8f6b9d601e14114ec8bb002de2b9523c1c288a
DECLARCH_VERSION=0.8.2
INSTALLER=

emit() {
    local level=${1:-} message=${2:-} exit_code=${3:-}

    case $level in
        i) printf 'INFO: %s\n' "$message" >&2 ;;
        w) printf 'WARNING: %s\n' "$message" >&2 ;;
        e) printf 'ERROR: %s\n' "$message" >&2 ;;
        f) printf 'FATAL: %s\n' "$message" >&2 ;;
        *)
            printf 'ERROR: Invalid log level: %s\n' "$level" >&2
            return 2
            ;;
    esac

    [[ -z $exit_code ]] || exit "$exit_code"
}

change-dir() {
    cd "$1" || emit f "Failed to change directory to $1" 1
}

is-installed() {
    command -v "$1" >/dev/null 2>&1
}

import-op-session() {
    # The CLI prints one literal export plus optional comments, or nothing for app integration.
    local line name='' value pattern='^export (OP_SESSION(_[a-zA-Z0-9_]+)?)="([^"`$\\[:cntrl:]]+)"$'
    [[ -n $1 ]] || return 0
    while IFS= read -r line; do
        [[ -z $line || $line == '#'* ]] && continue
        [[ -z $name && $line =~ $pattern ]] || return 1
        name=${BASH_REMATCH[1]} value=${BASH_REMATCH[3]}
    done <<< "$1"
    [[ -n $name ]] && export "$name=$value"
}

cleanup() {
    [[ -z $INSTALLER ]] || rm -f "$INSTALLER" || emit w "Failed to remove $INSTALLER"
}

trap cleanup EXIT INT TERM HUP QUIT

[[ -r /etc/os-release ]] || emit f 'Cannot read /etc/os-release' 1
source /etc/os-release || emit f 'Failed to read /etc/os-release' 1
[[ ${ID:-} == cachyos ]] || emit f "Unsupported OS: ${ID:-unknown}; CachyOS is required" 1

# Install prerequisites without the caller's vault credentials.
unset OP_SESSION "${!OP_SESSION_@}" OP_CONNECT_TOKEN OP_SERVICE_ACCOUNT_TOKEN

if ! is-installed paru; then
    emit i 'Installing paru from the CachyOS repository'
    sudo pacman --sync --refresh --sysupgrade --needed --noconfirm paru || emit f 'Failed to install paru' 1
fi

emit i 'Installing bootstrap prerequisites'
paru --sync --refresh --sysupgrade --needed --noconfirm \
    1password \
    1password-cli \
    chezmoi \
    curl \
    nvm \
    python-pipx || emit f 'Failed to install bootstrap prerequisites' 1

if ! is-installed declarch; then
    emit i "Installing Declarch $DECLARCH_VERSION with its official release installer"
    INSTALLER=$(mktemp) || emit f 'Failed to create a temporary installer file' 1
    curl -fsSL "https://raw.githubusercontent.com/nixval/declarch/v$DECLARCH_VERSION/install.sh" -o "$INSTALLER" || \
        emit f 'Failed to download the Declarch installer' 1
    printf '%s  %s\n' "$DECLARCH_INSTALLER_SHA256" "$INSTALLER" | sha256sum -c - || \
        emit f 'Declarch installer checksum verification failed' 1
    DECLARCH_VERSION=$DECLARCH_VERSION bash "$INSTALLER" || emit f 'Failed to install Declarch' 1
    hash -r || emit f 'Failed to refresh the command lookup cache' 1
fi

for c in op chezmoi declarch; do
    is-installed "$c" || emit f "$c is unavailable after prerequisite installation" 1
done

host=$(uname -n) || emit f 'Cannot determine the bootstrap host' 1
if [[ ${host%%.*} != LMORACAS-M-D6L6 ]]; then
    # Never trace the CLI's shell export, including when invoked with bash -x.
    set +x
    source_dir=$(chezmoi execute-template '{{ .chezmoi.workingTree }}') || emit f 'Cannot locate Chezmoi working tree' 1
    [[ $source_dir == /* ]] || emit f 'Invalid Chezmoi working tree' 1
    if [[ -e $source_dir || -L $source_dir ]]; then
        [[ -e $source_dir/.git ]] || emit f 'Existing Chezmoi working tree is not a checkout' 1
        branch=$(git -C "$source_dir" symbolic-ref --quiet --short HEAD) && [[ $branch == "${BRANCH:-master}" ]] ||
            emit f 'Existing Chezmoi checkout is not on the requested branch' 1
        origin=$(git -C "$source_dir" remote get-url origin) || emit f 'Cannot verify existing Chezmoi origin' 1
        case ${origin%.git} in
            https://github.com/LeonardoMor/dotfiles|git@github.com:LeonardoMor/dotfiles) ;;
            *) emit f 'Existing Chezmoi checkout is not from LeonardoMor/dotfiles' 1 ;;
        esac
        changes=$(git -C "$source_dir" status --porcelain --untracked-files=all) && [[ -z $changes ]] ||
            emit f 'Existing Chezmoi checkout must be clean before sign-in' 1
    fi
    account=my.1password.com
    for attempt in 1 2 3; do
        accounts=$(command op account list --format=json) || emit f '1Password: cannot list accounts' 1
        if [[ ${accounts//[[:space:]]/} == '[]' ]]; then
            auth=(account add --shorthand my --address "$account" --email leomc145@gmail.com --signin)
        else
            auth=(signin --account "$account")
        fi
        emit i "1Password: sign-in attempt $attempt of 3"
        if session_setup=$(SHELL=/bin/bash command op "${auth[@]}" </dev/tty); then
            import-op-session "$session_setup" || emit f '1Password: cannot initialize the session' 1
            unset session_setup
            break
        else
            status=$?
            ((status < 128)) || exit "$status"
            ((attempt < 3)) || emit f '1Password: sign-in failed' "$status"
        fi
    done
    emit i '1Password: checking the personal public signing key'
    key=$(command op read --account "$account" 'op://Private/personal_id_ed25519/public key') || emit f '1Password: public signing key read failed' 1
    [[ -n $key && $key != *$'\n'* && $key != *$'\r'* ]] || emit f '1Password: expected a single nonempty public signing key' 1
    unset key
fi

chezmoi init --apply --branch "${BRANCH:-master}" LeonardoMor </dev/tty || emit f 'Chezmoi deployment failed' 1
