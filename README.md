# CachyOS dotfiles

This repository reproduces the intended Infinity workstation experience from a minimal CachyOS installation with no desktop environment.

## Bootstrap

On personal CachyOS, Git uses `Leonardo Mora Castro <leomc145@gmail.com>`. After installing prerequisites, bootstrap signs in to `my.1password.com` once. First enrollment supplies the address and email; enter the Secret Key, password or verification code only at 1Password's prompt. A failed sign-in allows up to three attempts total. Once sign-in succeeds, bootstrap checks the public signing key; a failed read stops deployment without asking for the password again.

`chezmoi init --apply` and its child processes (including apply hooks) inherit the authenticated environment so templates can read other required fields. Run only a trusted branch. Nothing is added to `.bashrc` or exported back to the calling shell. Work-host enrollment and identity are unchanged.

Full workstation setup is interactive. Quit Neovim after it initializes to continue with tmux plugin setup. The hook checks `gh auth status` and starts `gh auth login` if needed. Choose the browser flow and complete it yourself. The hook clears the bootstrap's 1Password session from its own environment before launching these tools.

The next hook restores missing Obsidian vaults under `~/Projects` automatically. It clones `Splunk_Cloud_Support` and `Meta_Work` over HTTPS. Infinity links `Codice` to `/mnt/Codice` only when Rook’s NFS port (`192.168.100.144:2049`) is reachable. Otherwise it defers Codice until a later `chezmoi apply` without touching `fstab` or cloning Codice. The work host omits it. Other full workstations clone `Codice` from GitHub, so they need repository access but not the home LAN. The reduced `cachy-validation` profile skips vault setup.

Run as the intended user with sudo access. Bootstrap reads `BRANCH` from the environment and defaults to `master`. A personal rerun reuses the existing checkout only if its branch and origin match and the tree is clean; it does not fetch a newer revision. For a VM test, set `BRANCH` to the reviewed candidate branch before fetching the script and verify the candidate commit.

```bash
BRANCH=${BRANCH:-master}
curl -fsSL "https://raw.githubusercontent.com/LeonardoMor/dotfiles/$BRANCH/.bootstrap/bootstrap.sh" -o bootstrap.sh && BRANCH="$BRANCH" bash bootstrap.sh
```

The bootstrap accepts only CachyOS and performs exactly one `chezmoi init --apply`. On a fresh machine Paru installs the upstream-maintained AUR package `genv-bin`; its PKGBUILD checks the upstream release archive. The tested GENV version is 4.7.6. There is no separate curl installer. A second apply is not part of the bootstrap workflow.

For either validation role, start from the **official CachyOS Desktop ISO**, select **no desktop or greeter**, and install the workstation base with **Limine (UEFI)** and a **Btrfs** root. Follow the [VM installer fragment and disk-only checkpoint checks](documentation/README.md). The old server/systemd-boot/ext4 checkpoint is not valid for new smoke or full tests. Bootstrap does not partition disks or change bootloaders; on the installed system `sudo cachyos-rate-mirrors` must succeed before it installs packages.

## Package state

Only CachyOS with the exact hostname `cachy-validation` selects the reduced desktop smoke profile. `home/dot_config/genv/smoke.json.tmpl` declares 20 Paru packages for Git, Hyprland, DMS/greetd and their session tools. Smoke state is kept in `${XDG_STATE_HOME:-$HOME/.local/state}/genv-smoke`; dependencies and bootstrap prerequisites are additional. Use a different ordinary hostname for full acceptance; even `cachy-validation.local` does not select smoke. Neither profile prunes packages. On legacy installations, bootstrap uses `pactrans` (from `extra/pacutils`) to swap only `cachyos-server-settings` for `cachyos/cachyos-settings` in one transaction. Other conflicts stop the run. New validation guests must already have workstation settings before bootstrap.

Chezmoi deploys the package configuration; GENV selects packages and delegates installation to their native managers. The `arch` target selects `all` and `cachyos` from `home/.externally_modified/genv/`. Together they declare 506 Arch/AUR packages through Paru (including `obsidian`), six npm globals, `vdf2json` through pipx, and `libtmux-mcp` through uv. The desktop setup does not separately install `dux-search-bin`, `dux-shell`, `greetd`, or `dux-greeter-git`.

The bootstrap provisions the preferred managers before GENV runs, including npm under the user's NVM Node 24 LTS (Krypton). This matters because `prefer` is not a hard pin: without npm, for example, GENV can plan a Pacman install. The package step rejects wrong-manager plans and removals, disables hooks, and checks actual native inventories after applying. It does not commit or push to Git.

To preview as the workstation user, resolve the Chezmoi-managed link so GENV finds both modules beside their tracked root:

```bash
spec=$(realpath -e "${XDG_CONFIG_HOME:-$HOME/.config}/genv/genv.json") || exit 1
state=${XDG_STATE_HOME:-$HOME/.local/state}/genv
genv apply --target arch --file "$spec" --state-dir "$state" --no-hooks --strict --dry-run
```

Edit `modules/all.json` for shared tools and `modules/cachyos.json` for CachyOS-specific tools, next to the resolved manifest. Review the plan before approving changes, particularly removals. `genv-commit` commits only the three manifests; use `genv-commit --push` only on the physical workstation when you intend to push its branch. Keep machine-local locks and rendered shell fragments out of Git. GENV is not responsible for shell startup, services, or Chezmoi application files.

### Recover an interrupted first package install

If Paru fails during the first package install, GENV 4.7.6 can leave a partial `genv.lock.json`. An ordinary retry then stops with `foreign lock refused: lock is missing target/goos metadata`. Missing metadata alone does **not** prove the lock is local.

Use this procedure only if you saw that failed run start with no GENV state, on this machine, as this user, with the same XDG paths and unchanged reviewed `arch` manifest. Stop all bootstrap/GENV runs and fix the original package error first. Inspect the lock: both `target` and `goos` must be absent, the modules must be `all` and `cachyos`, and any package records must match their declared IDs, managers and native names. Stop if the directory is shared, has unrelated or non-package state, or its history is uncertain. Do not move an established or foreign lock, edit its metadata, or use `--force-new-lock`.

In a workstation-user Bash shell with the same NVM Node 24 (at least 24.15.0) and native managers as the hook, preview against **fresh state** while the original is still in place:

```bash
spec=$(realpath -e "${XDG_CONFIG_HOME:-$HOME/.config}/genv/genv.json") || exit 1
state=${XDG_STATE_HOME:-$HOME/.local/state}/genv
backup=$(mktemp -d -- "${state}.interrupted.XXXXXXXX") || exit 1
genv apply --target arch --file "$spec" --state-dir "$backup/preview" --no-hooks --strict --dry-run --json || exit 1
```

Stop unless the preview succeeds, `toRemove` is empty, `unresolved` is zero, and every install, adoption or unchanged entry matches the intended package and manager. Only then, in the **same shell**, preserve the entire interrupted directory outside the active state path:

```bash
mv -T -- "$state" "$backup/original" || exit 1
printf 'Interrupted GENV state saved in %s/original\n' "$backup" >&2
```

Keep the backup. Rerun the normal [bootstrap](#bootstrap) once with the same clean checkout, origin, branch and reviewed revision. Its package hook previews again at the normal state path and checks native inventories. Do not prune, uninstall, run a separate wet `genv apply`, or add a second Chezmoi apply.

## Configuration ownership

Chezmoi owns stable authored configuration: shell setup, terminal/editor policy, Hyprland root and personal overlays, keybindings, service intent, fonts, and themes.

Applications own generated or mutable state, including Discord settings, pavucontrol UI state, DMS-generated modules/settings/output data, Obsidian workspaces and downloaded bundles, plugin checkouts, lock files, histories, caches, and SSH known hosts.

DMS owns its generated Hyprland modules. Chezmoi owns `hyprland.lua` and `custom/*` and does not duplicate DMS output.

## Service state

CachyOS setup uses package-provided units where available and Chezmoi only for authored units and finite activation commands. The installer enables NetworkManager; a non-server install can also enable Bluetooth or CUPS before bootstrap, even without a desktop. Record that baseline separately from the final workstation state Chezmoi configures: Kanata's `uinput` group and udev rule, required device-group membership, PAM, greetd, SSH, firewall, printing, Bluetooth, virtualization, and user-service activation. `hyprpolkitagent.service` supplies graphical authorization prompts for applications that request elevated privileges.

On Infinity, the Hyprland target owns activation of the remappers and GUI authorization agent; these do not belong in Gamescope. Generic CachyOS retains the normal desktop enablement. Sunshine uses the active display and stays enabled on Infinity. Moonshine is installed and configured there but not enabled or started by bootstrap. Entering the dedicated Gamescope session can close applications with unsaved work. Infinity-specific mounts, symlinks, and hardware behavior remain hostname-gated. Infinity is a read-only reference during development and is never an acceptance target.

## Verification and rollback

Non-mutating verification uses synthetic Chezmoi data, rendered outputs, harmless package/service substitutes, native parsers, and GENV dry runs. Real package, service, firewall, credential, or deployment changes require separate approval and a disposable minimal-CachyOS acceptance machine.

Rollback starts with Git: restore the prior reviewed source, render the affected targets, and inspect the resulting Chezmoi and GENV previews. Do not perform live package or service rollback without separately reviewing the destructive plan.
