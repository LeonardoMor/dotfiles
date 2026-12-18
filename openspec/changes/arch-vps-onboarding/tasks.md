## 1. Scope and dispatch

- [ ] 1.1 Agree on bootstrap order, private target policy and a per-workload recovery matrix with the owner. Document the replacement and rollback path before enabling it.
- [ ] 1.2 Cover explicit server selection and the workstation selector delta in `tests/test_arch_vps_onboarding.py` and `tests/test_cachyos_reproducibility.py`. Test fresh and saved choices, absent TTY, wrong OS/CPU, UID and home, stale data, conflicting roles and work-account isolation. Assert zero mutations on refusal.
- [ ] 1.3 Exercise real init, target archive, direct template reads, stale files, removals and two applies in isolated homes. Require only allowed target types and modes, zero provider calls for excluded targets and no second diff. Compare workstation renders with the accepted baseline.

## 2. Packages and access

- [ ] 2.1 Review prerequisite provenance and static package intent. Extend `tests/test_genv_runtime.py` for exact file selection, strict export, preview refusals, interrupted states, native verification and no workstation fallback. Prove a clean Arch install and repeat run.
- [ ] 2.2 Test recovery in `tests/test_arch_vps_ssh_identity.py` with a synthetic key, independent pin, unnamed staging, mode checks, mismatches and races. Verify a second administrative login before hardening. Real peer login remains owner-only.

## 3. Operational replacement

- [ ] 3.1 Exercise authorized environment materialization, per-consumer scope, rotation and failure paths with a fake provider. Verify no bulk lookups on unchanged apply, shell, CLI, gateway, direct jobs, cron or reboot. Check individual lookups separately.
- [ ] 3.2 Validate each approved profile with synthetic routing and tool operations. Check configuration preservation, isolation, gateway lifecycle, dashboard policy, disabled schedules and absence of duplicate jobs.
- [ ] 3.3 Rehearse each agreed workload with synthetic storage and backups, loss of dependencies, safe retry, data checks and rollback. Record any external checks reserved for the owner.

## 4. Acceptance

- [ ] 4.1 Run `openspec validate --all --strict`, the complete isolated fixture suite and independent review on the candidate. Check the proposed delta against the approved workstation base before archiving the VPS change.
- [ ] 4.2 Obtain a bounded, private VM authorization. Verify the clean installed Arch disk and EFI pair, use an isolated child, run the reviewed branch, reboot from disk, repeat provisioning and prove recovery. Record sanitized evidence and verify guest cleanup.
- [ ] 4.3 Repeat affected CachyOS and negative cross-platform checks. Provide an owner-visible walkthrough and exact head/base evidence for a PR into `refactor`. No automatic merge or production deployment.

## Design evidence only — 2026-12-18 UTC

At `0b68cf51447d5fd3a6557b99a6a43d598227e321`, `python -B -W error -m unittest discover -s tests -v` passed 108 tests without skips in a network-isolated namespace. A separate synthetic Arch render still selected desktop files, rendered five non-empty workstation hooks and requested a fixture Boat field without a saved role. The current bootstrap rejects Arch; this was not a live installation.

A disposable design experiment with Chezmoi 2.72.1 rejected seven invalid or missing saved choices, gated direct template reads, initialized without credentials and reused the saved answer. It admitted just a synthetic package file and private fixture config, no scripts. Two applies, empty diff, archive type/mode checks and preservation of unmanaged files passed. GENV 4.7.6 `config --json` and `export --strict` selected only the test sentinel on the server and all 514 workstation declarations from the original root. This is not a server inventory, a committed implementation or installed-guest evidence.
