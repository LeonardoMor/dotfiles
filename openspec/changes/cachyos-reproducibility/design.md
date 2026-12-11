## Context

The original migration reconciled `cd9931d` to checkpoint `a010f62`: 488 Arch, 6 npm and 1 pipx name after the deliberate Alacritty omission. That explains the old tests; it is not the definition of the workstation today.

## Goals / Non-Goals

**Goal:** One successful `.bootstrap/bootstrap.sh` invocation on installed, minimal CachyOS with no desktop delivers Infinity’s current intended tools and authored config, usable at normal login. No manual package installs, config copies, or second apply may be needed to finish setup.

**Non-goals:** reproducing a machine image, freezing the dependency closure, cloning personal/work data or secrets, or proving day-two package editing, push, removal, or prune. No other OS role or production deployment belongs to this acceptance run.

## Decisions

1. Pin the reference used for comparison. Start with the reviewed `master` SHA in the proposal and reconcile against dated, read-only Infinity observations (package identities/providers, authored targets and applicable settings). Explain unexpected differences by name; neither the old count nor an installed-package dump decides intent. Keep the deliberate Alacritty omission. Do not silently discard authored settings that differ from Git.
2. Retain native ownership. Chezmoi deploys authored files and invokes package setup once; GENV 4.7.6 selects `all` and `cachyos`, backed by Paru, npm, pipx and uv. Provision every preferred manager before GENV runs: an unavailable `prefer` can fall back to a different manager even with `--strict`. Keep GENV state machine-local, separate from authored configuration and shell startup. Use the packaged greeter/session tools without a second package installer. Confirm success from the managers' actual inventories and installed files, not a successful exit or empty plan alone.
3. Keep the shared desktop independent of hostname. Preserve the actual guards for monitor, GPU, input devices, private mounts and session-specific activation. In the Infinity profile, Sunshine is enabled; Moonshine is installed and configured but disabled. The comparison does not copy paired clients, credentials or runtime-generated state. Use synthetic structures for secrets in guest tests; never publish their values.
4. Prove the first deployment before any second apply. Record the commit, verified image, installed root, bootstrap status, first-login state and expected paths/contents/permissions or symlink targets. Compare native inventories and the rendered/installed configurations with the same reference. A verification rerun can detect drift but cannot rescue an incomplete first apply. Keep real-hardware-only behavior separate from the guest proof.
5. Preserve existing maintenance functionality, but do not add to it for this change. GENV can report a previously installed package as unchanged after it disappears; fail the native inventory check instead of accepting that lock as proof. No prune, uninstall workaround, remote Git push or maintenance simulation is required for the fresh-install acceptance run. Use a disposable Git origin if the existing hook runs. Independent review and owner handoff remain unchanged.

## Risks / Trade-offs

Use the same [native installer fragment and baseline checks](../../../documentation/README.md) for both roles. An explicit empty desktop on the normal Desktop ISO skips the DE/greeter without selecting Server Edition. The fragment contains only static choices; the live runner binds the verified disk, role and throwaway login. Neither a copied HOME nor a server-to-workstation settings swap demonstrates a clean workstation baseline. Capture distro shell file ownership and service state before Chezmoi changes them.

Retire the `261122` systemd-boot/ext4/server checkpoint from all new tests. Boot the new Limine/Btrfs installation disk-only, record the active loader, stable disk ID and root subvolume, power off before authentication, and keep only the clean disk plus matching EFI variables. Test writable children, never the originals. Only exact `cachy-validation` selects reduced smoke; a separate ordinary hostname must prove full workstation convergence. Reformatting, bootloader migration, Secure Boot key enrollment and copying Infinity's storage identifiers are not bootstrap tasks.

A changing distro, unavailable tool or unexpected target drift can make a nominally successful bootstrap incomplete. Report mismatches and distinguish missing tools from hardware unavailable to a VM. Do not compensate by weakening assertions, enabling inappropriate services or substituting a container for an installed guest.

**QMK device access (owner decision):** Match Infinity exactly, including blanket HID access. The CachyOS first-run hook installs the [unmodified QMK rule](https://github.com/qmk/qmk_firmware/blob/58323017ffe62e91200a0e1c814fc960a7605f08/util/udev/50-qmk.rules) (4,000 bytes; SHA-256 `07bc92419d44862d6be491b9d7c2d78480800035b91fb8cd428a348b7e13aa70`). The [upstream GPLv2 license](https://github.com/qmk/qmk_firmware/blob/58323017ffe62e91200a0e1c814fc960a7605f08/LICENSE) accompanies the vendored bytes. Of 33 directives, 32 match USB vendor/product IDs; the other matches **every** `hidraw*` device, not just QMK keyboards. Its `0660`, `plugdev`, `uaccess` and `udev-acl` settings can give group members and the active local user raw read/write access to unrelated HID devices. None of the directives runs a program. The hook adds no package, fetches nothing at apply time, and does not trigger devices. A matching regular file is left alone; a different file or symlink blocks installation rather than being replaced.

## Migration Plan

Preserve historical results without reusing the old VM baseline. Reconcile the named tool/config differences, use isolated fixtures, then run the reviewed candidate on a separately approved disposable installed guest. Do not copy a live HOME. Leave tasks 7.1–7.3 open until their evidence and handoff exist.

Rollback before deployment is a source revert; do not uninstall packages, change services or deploy to Infinity as part of this change.
