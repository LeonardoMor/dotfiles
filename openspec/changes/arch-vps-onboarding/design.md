## Context

The accepted workstation baseline is `69c359a0b2b52abc25e848ed827c55138212502d`. The synchronized VPS branch at `0b68cf51447d5fd3a6557b99a6a43d598227e321` adds the existing private Boat template and its ignore rule. It does **not** support server bootstrap. The following is a proposed contract.

## Decisions for review

### One entry point, one apply

Keep the existing branch and checkout checks. Validate the actual OS, architecture, non-root account and owned home. Never infer a server from a hostname, a credential reference or the absence of a display. Check saved data again on direct apply. Refuse incompatible existing deployments rather than attempting an in-place conversion.

| Selection | Proposed behavior |
| --- | --- |
| `infinity` on CachyOS | Preserve mirror ranking before installation, parent-shell authentication and `chezmoi init --apply`. Install the full workstation on ordinary hostnames; keep physical hardware gates. |
| `Work host` | Preserve the existing exact work-host and account rules. Reject mismatches before personal or work authentication. Do not add employer-managed actions. |
| `VPS` on Arch | Require explicit opt-in before package changes. Run `chezmoi init` without secrets, validate its saved deployment, provision headless prerequisites and scoped authentication, then run `chezmoi apply` once. No personal login, monitor prompt or Git auto-push. |

Use `promptChoiceOnce` in `home/.chezmoi.toml.tmpl`. If a minimal host lacks Chezmoi, collect the choice in the same bootstrap before installing prerequisites and pass it to init via `--promptChoice`; do not ask twice. A preflight may read an existing choice, never execute untrusted checkout code with credentials. Compare the exact choice, not just exit status: in a no-input fixture `chezmoi execute-template --init` returned the question text and exited zero. Preserve compatible workstation re-applies and reject missing Arch opt-in even without a TTY.

### What a VPS owns

- Begin the Arch target with `**` ignored. Re-include only reviewed parent directories and exact children. Gate `.chezmoiremove`, exact-directory cleanup, scripts and credential templates independently. Do not run the project migration, workstation SSH policy, interactive workstation post-deploy, vault clone or Obsidian desktop hooks on the server. Keep those workflows on their intended machines. Headless sync is a separate workload.
- Select `home/dot_config/genv/vps.json` as a regular file. Use an explicit `--file` and `--target arch`, isolated state, strict preview, no hooks or pruning, and exact native verification. Preserve the workstation's editable GENV symlink, both modules and checkpoint workflow. An ignored stale manifest is not removed or used as a fallback.
- Start from reviewed Arch package provenance, not an installed-package dump. Record rolling versions at rehearsal, pin and verify non-repository inputs and GENV compatibility, and pin service images by digest. Do not assume CachyOS repositories, a preinstalled AUR helper or a desktop credential agent.
- Restore the operator's public access first. Validate SSH configuration and a second independent admin session before any restrictive change. Verify outbound identity against an independent public fingerprint **before** publishing a private file. Reuse a match; stop on a conflict, unsafe path or concurrent creation.

### Private configuration and recovery

Proposed, subject to approval: resolve the allowed HomeLab fields once into `~/.config/hermes/secrets/homelab.env` (owner-only directory `0700`, regular file `0600`). This is plaintext at rest. Exclude it from ordinary backups and exports. Revocation does not erase a saved value: rotate explicitly, verify each consumer, then retire the old value. Keep individual credentials separately scoped. Restrict the enrollment token to the authorized provider child; exclude it from shared files, general subprocess environments and the repository.

Own selected Hermes configuration fields, not whole mutable profile directories. Preserve unrelated settings, disabled jobs and schedules. Verify provider routing, tools, plugins, profile isolation, native gateway startup and lingering, container boundaries and the disabled dashboard. Do not duplicate production bots or schedulers.

**Scope to confirm privately:** local container definitions, private networking and firewall rules, mounts, sync, monitoring, application data and backup/restore timers. For each, record its owner, version, dependencies, private inputs, readiness check and rollback. Keep external services external. Generate new host keys and machine identity; restore authorized identities, databases and attachments separately.

Rehearse with synthetic backups and isolated endpoints. Prove access, then private connectivity and storage, then data integrity, services, routed operations and finally scheduling. Keep the old host authoritative. Cutover requires approval; on failure stop replacement actors before restoring previous routing and configuration. Never migrate a disposable test disk into production.

## Implementation boundary

The workstation spec is still an open change. OpenSpec therefore reports that the `MODIFIED` selector cannot yet be archived. Keep its historical evidence intact. Archive the workstation change first, only after its own acceptance and approval. Revalidate this delta against the resulting base before archiving the VPS change. A disposable check with the proposed base present passed strict validation without that notice; neither change has been archived. No earlier guest result qualifies a new shared bootstrap revision.
