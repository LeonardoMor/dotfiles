# CachyOS dotfiles

This repository reproduces the intended Infinity workstation experience from a minimal CachyOS installation with no desktop environment.

## Bootstrap

On personal CachyOS, Git uses `Leonardo Mora Castro <leomc145@gmail.com>`. After installing prerequisites, bootstrap signs in to `my.1password.com` once. First enrollment supplies the address and email; enter the Secret Key, password or verification code only at 1Password's prompt. A failed sign-in allows up to three attempts total. Once sign-in succeeds, bootstrap checks the public signing key; a failed read stops deployment without asking for the password again.

`chezmoi init --apply` and its child processes (including apply hooks) inherit the authenticated environment so templates can read other required fields. Run only a trusted branch. Nothing is added to `.bashrc` or exported back to the calling shell. Work-host enrollment and identity are unchanged.

Run as the intended user with sudo access. Bootstrap reads `BRANCH` from the environment and defaults to `master`. A personal rerun reuses the existing checkout only if its branch and origin match and the tree is clean; it does not fetch a newer revision. For a VM test, set `BRANCH` to the reviewed candidate branch before fetching the script and verify the candidate commit.

```bash
BRANCH=${BRANCH:-master}
curl -fsSL "https://raw.githubusercontent.com/LeonardoMor/dotfiles/$BRANCH/.bootstrap/bootstrap.sh" -o bootstrap.sh && BRANCH="$BRANCH" bash bootstrap.sh
```

The bootstrap accepts only CachyOS, installs its minimal prerequisites, and performs exactly one `chezmoi init --apply`. It installs pinned Declarch 0.8.2 through Declarch's official release installer after verifying the installer SHA-256; that installer verifies the release archive checksum. A second apply is not part of the bootstrap workflow.

## Package state

The complete CachyOS package declaration is split by reuse scope:

- `home/.externally_modified/declarch/modules/all.kdl`
- `home/dot_config/declarch/exact_modules/cachyos.kdl`

Paru owns the 505 Arch/AUR declarations, npm owns six global Node packages, pipx owns `vdf2json`, and uv owns `libtmux-mcp`. The fresh package sync runs without Git commit/push hooks. Chezmoi renders the frequently edited `~/.config/declarch/modules/all.kdl` as a symlink to its tracked source file, so Declarch edits immediately appear as unstaged dotfiles changes. The stable CachyOS baseline remains a normal Chezmoi-managed file. `dux-search-bin`, `dux-shell`, `greetd`, and `dux-greeter-git` are declared in `all.kdl`; the desktop setup does not install them a second time.

Backend definitions are deployed from `exact_backends/` and explicitly imported by `declarch.kdl`. Declarch 0.8.2 does not load built-in backends: plain `init` leaves an empty backend list, while `init --backend NAME` downloads a definition from its registry. This configuration supplies `paru` directly rather than the registry's `aur` backend, which selects Paru or Yay. No runtime backend download is needed.

Before changing the live package state:

```bash
for module in all cachyos; do
    module_file=$XDG_CONFIG_HOME/declarch/modules/$module.kdl
    test -r "$module_file" || {
        printf 'Missing Declarch module: %s\n' "$module" >&2
        exit 1
    }
done
declarch lint --mode validate
declarch --dry-run sync
declarch info --list --scope unmanaged
```

Add a package with `declarch install BACKEND:PACKAGE --module all --no-sync`, or edit it with `declarch edit all`, then review the native Declarch plan. A successful `declarch sync --hooks` stages the tracked `all.kdl`, creates a module-only Git commit, and pushes it. Rare baseline changes belong in the Chezmoi source for `cachyos.kdl`, not the live rendered file. Real sync, update, upgrade, cache-clean, or prune operations require explicit approval.

This uses the native `on-success "declarch-commit" --required` hook with `experimental { "enable-hooks" }`. Declarch schedules the command; `declarch-commit` stages and commits only the backing `all.kdl`, preserves unrelated staged changes, refuses an in-progress Git operation, and pushes the current branch. A failed push fails the required hook; rerunning it retries the push even when no new module commit is needed. Hook commands are executed directly, not through a shell, so shell variables and command chains cannot replace that body inline.

Prune is an optional maintenance operation, not a bootstrap step. Declarch 0.8.2 can report success without removing the last tool in a backend; verify removal with the native manager rather than trusting the plan. Prune normally targets packages that were represented in its state and later undeclared. It does not remove arbitrary unmanaged packages. After deleting a tracked declaration, preview and execute prune directly:

```bash
for module in all cachyos; do
    module_file=$XDG_CONFIG_HOME/declarch/modules/$module.kdl
    test -r "$module_file" || {
        printf 'Missing Declarch module: %s\n' "$module" >&2
        exit 1
    }
done
declarch lint --mode validate
declarch --dry-run sync --hooks prune
# after explicit review and approval
declarch sync --hooks prune
```

Do not run a plain sync between declaration removal and the intended prune; Declarch 0.8.2 may first drop the removed package from its state.

## Configuration ownership

Chezmoi owns stable authored configuration: shell setup, terminal/editor policy, Hyprland root and personal overlays, keybindings, service intent, fonts, and themes.

Applications own generated or mutable state, including Discord settings, pavucontrol UI state, DMS-generated modules/settings/output data, Obsidian workspaces and downloaded bundles, plugin checkouts, lock files, histories, caches, and SSH known hosts.

DMS owns its generated Hyprland modules. Chezmoi owns `hyprland.lua` and `custom/*` and does not duplicate DMS output.

## Service state

CachyOS setup uses package-provided units where available and Chezmoi only for authored units and finite activation commands. The minimal no-desktop CachyOS installer owns NetworkManager activation; its desktop-only Bluetooth and CUPS activation does not run for this bootstrap baseline. Chezmoi owns the remaining selected workstation state: Kanata's `uinput` group and udev rule, required device-group membership, PAM, greetd, SSH, firewall, printing, Bluetooth, virtualization, and user-service activation. `hyprpolkitagent.service` supplies graphical authorization prompts for applications that request elevated privileges.

On Infinity, the Hyprland target owns activation of the remappers and GUI authorization agent; these do not belong in Gamescope. Generic CachyOS retains the normal desktop enablement. Sunshine uses the active display and stays enabled on Infinity. Moonshine is installed and configured there but not enabled or started by bootstrap. Entering the dedicated Gamescope session can close applications with unsaved work. Infinity-specific mounts, symlinks, and hardware behavior remain hostname-gated. Infinity is a read-only reference during development and is never an acceptance target.

## Verification and rollback

Non-mutating verification uses synthetic Chezmoi data, rendered outputs, harmless package/service substitutes, native parsers, and Declarch dry runs. Real package, service, firewall, credential, or deployment changes require separate approval and a disposable minimal-CachyOS acceptance machine.

Rollback starts with Git: restore the prior reviewed source, render the affected targets, and inspect the resulting Chezmoi and Declarch previews. Do not perform live package or service rollback without separately reviewing the destructive plan.
