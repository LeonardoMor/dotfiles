# Disposable CachyOS install baseline

Both validation roles start on the **official CachyOS Desktop ISO**, with no desktop or greeter selected for the **installed target**. Use the exact nodename `cachy-validation` only for reduced package/greeter smoke. Use a different ordinary nodename (for example `cachy-workstation`) for full acceptance; do not impersonate Infinity. The old server-settings, systemd-boot/ext4 checkpoint is historical evidence only, not a starting point for either role.

Boot the Desktop ISO and use its graphical installer. Select **Limine**, **Btrfs** and **No Desktop**. Reboot from the installed disk, then run the dotfiles bootstrap. Do not run a separate mirror-ranking command in the live session.

## Native CLI profile reference

Read [`tests/fixtures/cachyos-vm-profile.json`](../tests/fixtures/cachyos-vm-profile.json) as a top-level JSON object. Its five string fields are the shared native CLI choices, **not** a complete `--config` file.
Preserve the empty string in `desktop`: the non-server headless validator requires the key to be present; the desktop package step skips an empty value.[1][3]
`kernel` is the target package `linux-cachyos`, and the loader spelling is lower-case `limine`; select UEFI in the VM firmware, not via a JSON key.[1][2]

1. Match the approved guest ID and EFI firmware to the console, verify the ISO signature/checksum against the official release, and record the ISO identity and `cachyos-installer --version`. The schema below was checked against CLI 0.13.1, commit `2037b04f9ce1e62ce34b2191fb58a22075e428a7`. Stop on an unverified schema or a different guest.
2. In the live guest, confirm `/sys/firmware/efi` exists. Use `lsblk -b -o NAME,TYPE,SIZE,SERIAL,MODEL,RO,MOUNTPOINTS` to match the hypervisor's intended disk by stable ID/serial and exact byte size, never by enumeration order. Require exactly one writable disk, with no mounts or child devices (even unmounted partitions). Set `disk` to that verified whole-disk path and run `sudo wipefs --no-act -- "$disk"`. Before approving a write, require both probes to succeed and report no partitions and no filesystem, swap, RAID or partition-table signatures on the target. Stop on any finding, probe error or unknown; do not erase signatures to pass.
3. Construct the runtime object from scratch, not from an existing desktop/server example. Add only `install_type: "simple"`, `headless_mode: true`, `carry_network: false`, the role's `hostname`, the verified `device` and explicit `partitions` (GPT, FAT ESP at `/boot`, Btrfs root inheriting `fs_name`), and disposable `user_name`, `user_pass`, `root_pass`. Merge the five fixture fields without overrides. Do **not** set `server_profile` or `server_mode` (even to false); no automatic partitioning, post-install command, package overlay, SSH key, autologin or host HOME. Keep the merged file root-only (0600 on live tmpfs); never print, archive, commit or copy it to the target. Review the disk/layout and obtain approval immediately before the installer writes. The fragment belongs to the runner, outside Chezmoi's `home/` source root; do not deploy it to `$HOME`.

## Disk-only proof before bootstrap

Eject the ISO and boot the installed guest without network boot. In a normal guest TTY login, **before bootstrap, vault sign-in, or manual package corrections**, record these checks. A failed or unknown check rejects the base; do not repair it and call it clean.

| Check | Required evidence |
|---|---|
| Which machine and shell? | Give the owner the actual guest console/attach target. In that shell, `uname -n` must equal the selected nodename; `/etc/os-release` must identify CachyOS. Record `tty`, `id`, `getent passwd "$(id -un)"` and `ps -p "$$" -o user=,comm=`. Check `$HOME` against passwd and verify sudo access as that non-root user. Not the provider shell, live ISO or a chroot. |
| What actually booted? | Trace the root partition and the FAT ESP mounted at `/boot` to the verified disk serial/size with `lsblk`; record both PARTUUIDs. Match `efibootmgr -v` **BootCurrent**, not BootOrder, to that ESP and its Limine EFI image. If firmware reports only a generic/fallback path, identify its actual binary as Limine (compare against the installed Limine EFI image) or record the loader as unverified. Match `uname -r` to the installed `linux-cachyos` kernel (`/usr/lib/modules/$(uname -r)/pkgbase`). An installed loader package or an EFI entry alone is not active-boot proof. |
| Are all default subvolumes mounted? | Use `findmnt -t btrfs -o SOURCE,UUID,FSROOT,TARGET` to verify each exact FSROOT → TARGET pair on the same root partition and filesystem UUID: `/@` → `/`, `/@home` → `/home`, `/@root` → `/root`, `/@srv` → `/srv`, `/@cache` → `/var/cache`, `/@tmp` → `/var/tmp`, `/@log` → `/var/log`.[8] A subvolume that exists but is not mounted at its expected path does not pass. |
| What did the installer supply? | Record `pacman -Q` names/versions. Require `linux-cachyos` and `cachyos-settings` present, `cachyos-server-settings` absent. Review inventory for DEs, compositors and greeters (including Hyprland, Plasma, GNOME, greetd, SDDM and LightDM); inspect `/usr/share/{wayland-sessions,xsessions,xgreeters}` and display-manager/greetd unit files and state. Require no installed desktop session or greeter, even if disabled. A live ISO GUI or a GUI library is not an installed desktop. |
| Who owns the initial shell configuration? | Record `pacman -Q bash fish zsh cachyos-fish-config cachyos-zsh-config` and the passwd login shell (the headless default is `/bin/bash`), not just `$SHELL`. Use `pacman -Qo` on the resolved shell, system/vendor startup files and applicable `/etc/skel` originals; compare fresh home startup files (including `.bash_profile`, `.bashrc`, `.profile`, plus fish/zsh files if present) to those originals by type, checksum/link and `stat` owner. Record absences and explain differences. Do not print file contents or source a personal HOME. This distinguishes distro defaults from the Bash configuration Chezmoi delivers later. |

The pinned non-server base includes `cachyos-settings` and both distro shell-config packages even when `desktop` is empty.[4][5]
The CLI also tries the non-server service list independently of selecting a desktop; record actual pre-bootstrap unit state rather than assuming Bluetooth or CUPS started disabled.[5][7]
Its default net-profile URL follows upstream `master` with a local fallback: the pinned source is **not** proof of the packages delivered by a particular ISO/run.[6]

## Reuse and acceptance

After disk-only proof, shut down cleanly. Retain **only the pre-auth installed disk and its matching EFI variable store**, with hashes verified on restore; keep both originals read-only. Each attempt gets a fresh writable overlay and a private working copy of the EFI variables. Recheck guest identity, loader, root and role before bootstrap. Never export a post-auth overlay, mutated EFI store, memory snapshot, installer answer file or copied HOME.

On that overlay, run the reviewed bootstrap as the guest user. Its `sudo cachyos-rate-mirrors` must succeed before bootstrap package installs. On failure, stop before installs or authentication. Record the bootstrap SHA and exit status and first greeter/login. For **both smoke and full** roles, reboot disk-only after bootstrap and repeat the two boot/storage rows above: BootCurrent must again identify Limine on the same ESP, and the disk serial/size, root PARTUUID, Btrfs UUID and every mounted subvolume mapping must match that guest's pre-bootstrap evidence. A reduced smoke result never closes full workstation acceptance.

For **full acceptance**, keep the guest terminal interactive. Let Neovim initialize, then quit it to continue through tmux plugin setup. If `gh auth status` fails, the owner completes `gh auth login` using the browser flow. Use only an account approved for this guest. Keep the prompt, device code and credentials out of logs and chat. Do not push from the guest. If authorization is unavailable, report the gap rather than bypassing the interaction or treating bootstrap exit alone as proof. Verify the editor and GitHub login before the repeat apply; neither prompt should recur on an unchanged apply. The reduced smoke run skips this hook.

Full runs also attempt private Obsidian clones after GitHub login. In a disposable guest, redirect the vault URLs to local fixture repositories in the test harness before bootstrap. Verify the expected vaults under `~/Projects` and no Codice NFS access. Do not grant a guest access to private vault contents. Report fixture coverage separately from real repository access.

## Sources

[1] https://github.com/CachyOS/New-Cli-Installer/blob/2037b04f9ce1e62ce34b2191fb58a22075e428a7/installer-lib/src/installer_config.cpp — installer-lib/src/installer_config.cpp
[2] https://github.com/CachyOS/New-Cli-Installer/blob/2037b04f9ce1e62ce34b2191fb58a22075e428a7/gucc/src/bootloader.cpp — gucc/src/bootloader.cpp
[3] https://github.com/CachyOS/New-Cli-Installer/blob/2037b04f9ce1e62ce34b2191fb58a22075e428a7/installer-lib/src/steps/desktop.cpp — installer-lib/src/steps/desktop.cpp
[4] https://github.com/CachyOS/New-Cli-Installer/blob/2037b04f9ce1e62ce34b2191fb58a22075e428a7/gucc/src/package_list.cpp — gucc/src/package_list.cpp
[5] https://github.com/CachyOS/New-Cli-Installer/blob/2037b04f9ce1e62ce34b2191fb58a22075e428a7/net-profiles.toml — net-profiles.toml
[6] https://github.com/CachyOS/New-Cli-Installer/blob/2037b04f9ce1e62ce34b2191fb58a22075e428a7/installer-lib/include/cachyos/types.hpp — installer-lib/include/cachyos/types.hpp
[7] https://github.com/CachyOS/New-Cli-Installer/blob/2037b04f9ce1e62ce34b2191fb58a22075e428a7/installer-lib/src/packages.cpp — installer-lib/src/packages.cpp
[8] https://github.com/CachyOS/New-Cli-Installer/blob/2037b04f9ce1e62ce34b2191fb58a22075e428a7/installer-lib/src/disk.cpp#L119-L129 — `default_btrfs_subvolumes()`
