## Why

A fresh Arch server needs the operator's shell, access, automation and data, not a copy of a workstation or a running host. The current bootstrap rejects Arch. Simply admitting it would expose workstation files and hooks, including an SSH policy change, before safe replacement access exists.

## What Changes

**Proposal for review, not installation instructions.** Keep `.bootstrap/bootstrap.sh` and the existing Chezmoi `home/` source. Add one explicit, saved deployment choice. Preserve the full CachyOS installation and the work identity boundary. Support only opted-in, installed x86_64 Arch for the headless path.

- Admit headless files and hooks by exception. Select static GENV JSON through `.chezmoiignore` and verify the native package result.
- Restore access without replacing an existing key. Separate service enrollment, private inputs and application data from authored configuration.
- Bring up the agreed services and agent profiles in dependency order. Verify real operations in an isolated rehearsal before asking for a production cutover.

## Capabilities

### New Capabilities

- `arch-vps`: opt-in, headless convergence, identity recovery, service readiness and replacement rehearsal.

### Modified Capabilities

- `cachyos-bootstrap`: scope the existing selector to the workstation path. Only validated Arch VPS deployments may take the other path. Keep the CachyOS one-apply contract.

## Impact

No parallel installer, second source root, desktop subset, automatic host migration, remote administration or live credential switch. macOS onboarding remains a separate phase. Review the order, private file policy and workload list in [design.md](design.md) before changing deployable files.
