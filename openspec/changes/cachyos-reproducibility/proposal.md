## Why

Leonardo wants a fresh, minimal CachyOS machine with no desktop to become his Infinity workstation setup by running `.bootstrap/bootstrap.sh` once. The result is the tools and authored configuration available to the user at first login, not the ability to manage a later removal.

## What Changes

- Use Infinity's maintained tools and effective authored settings as the reference. Start with the reviewed `master` snapshot `9c8d85fe6d4e8882b0a1f7e5913d643f336efd70`; reconcile differences with read-only Infinity evidence. Git alone does not prove live parity.
- Install the tools, deploy their configuration, and provide the desktop/session setup they need in that one invocation. Honor the actual hardware/host guards; a different hostname must still receive the shared workstation setup.
- Verify the workstation on a clean installed guest. Reserve the exact CachyOS hostname `cachy-validation` for a faster desktop/greeter smoke test with a reduced package template. A smoke result does not establish full workstation parity. The only intentional package removal is the installed server settings package when converting to the workstation settings package; no general pruning or production deployment is in scope.

## Capabilities

### New Capabilities

- `cachyos-bootstrap`: One fail-closed deployment from a no-desktop installation.
- `cachyos-package-state`: Current workstation tools installed under the intended native managers.
- `cachyos-user-environment`: Effective authored settings and native paths, excluding personal/generated state.
- `cachyos-service-state`: Login, session and activation behavior needed by those tools and settings, without applying Infinity-only actions to another host.

### Modified Capabilities

None.

## Impact

Replace Declarch with GENV as the sole package declaration tool. Keep Chezmoi in charge of authored files and service setup; preserve the current package names and native managers. No new orchestration framework, destructive cleanup, other OS role, or live deployment is in scope. Infinity is read-only; guest testing remains subject to the recorded private, disposable-machine limits.
