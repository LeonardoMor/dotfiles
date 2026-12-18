## ADDED Requirements

### Requirement: Explicit server selection
The shared bootstrap SHALL require an explicit `VPS` choice on installed x86_64 Arch Linux with a non-root operator and owned home, and persist the validated choice in Chezmoi data.

#### Scenario: First deployment and repeat
- **WHEN** the operator selects `VPS` on an eligible host
- **THEN** bootstrap initializes the same source without resolving secrets, validates the saved choice before server setup and performs exactly one apply
- **AND** a repeat run rechecks the host and reuses the choice without asking again

#### Scenario: No valid deployment
- **WHEN** selection is missing, malformed, incompatible with the actual system or conflicts with an existing workstation identity
- **THEN** bootstrap stops before package changes, credential reads, target writes or service operations
- **AND** direct apply cannot bypass the server guards using a stale OS value or private reference

### Requirement: Headless target and package ownership
Chezmoi SHALL select only reviewed server targets and hooks; GENV SHALL use the server's static manifest and independent local state.

#### Scenario: Headless apply
- **WHEN** an authorized VPS is provisioned
- **THEN** the regular `.config/genv/vps.json` is the only managed package root, and the strict plan and native inventory agree on each selected package and provider
- **AND** workstation launchers, display configuration, desktop hooks, personal vault access, workstation removals and repository pushes are absent

#### Scenario: Invalid input or plan
- **WHEN** a selected manifest is absent, linked or ambiguous, a lock is foreign, or a plan proposes removals, substitutions or unresolved packages
- **THEN** no package change is attempted from that plan, and no existing workstation manifest is used instead

### Requirement: Safe access and private recovery
Provisioning SHALL separate generated host identity from restored operator identity and SHALL fail closed before publishing invalid private material or withdrawing working access.

#### Scenario: Restore or retry
- **WHEN** an authorized outbound key is provided
- **THEN** its public fingerprint matches an independent pin before any named private key is created, and a pre-existing match is reused without overwrite
- **AND** missing credentials, a mismatch, an unsafe path or a competing writer cannot disclose the input or overwrite a destination

#### Scenario: Connectivity is unproven
- **WHEN** the new access path has not passed independent login and policy validation
- **THEN** the current administrative route remains usable and restrictive changes do not proceed

### Requirement: Operational replacement
Bootstrap SHALL report success only after required private inputs, local workloads, user profiles and approved automation have passed their readiness checks.

#### Scenario: Dependent operation succeeds
- **WHEN** the replacement starts from its installed disk after provisioning
- **THEN** required storage, restored data, services, routed agent operations and scheduled work pass their agreed checks without duplicate actors or unintended public listeners
- **AND** unchanged apply preserves unowned settings and disabled jobs and does not re-fetch the shared environment

#### Scenario: Recovery is incomplete
- **WHEN** a required dependency, enrollment, recovery step or readiness probe fails
- **THEN** provisioning exits unsuccessfully with a non-secret diagnosis, leaves dependent actors inactive and permits a safe retry
- **AND** rehearsal uses synthetic data and isolated dependencies, never production cutover or external side effects
