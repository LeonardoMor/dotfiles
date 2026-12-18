## MODIFIED Requirements

### Requirement: CachyOS-only bootstrap scope
The bootstrap SHALL select the workstation path only for exact `linux-cachyos` on CachyOS and SHALL reject other systems except an explicitly validated Arch VPS using its separate role in the same bootstrap.

#### Scenario: Exact CachyOS selector is accepted
- **WHEN** a compatible workstation is bootstrapped with `.osid` exactly `linux-cachyos`
- **THEN** it retains the full workstation `chezmoi init --apply` flow without requiring the hostname `infinity`
- **AND** server packages, private server files, credential reads and service actions are excluded even if stale server data exists

#### Scenario: Non-matching selector is rejected
- **WHEN** the system is unsupported, the selector is invalid or the actual host is ordinary Arch without explicit VPS opt-in
- **THEN** it exits with a clear diagnostic before package or Chezmoi mutation
- **AND** neither work nor personal credentials are requested

#### Scenario: Explicit Arch VPS
- **WHEN** an eligible operator on installed Arch explicitly selects `VPS` and the host checks pass
- **THEN** only the `arch-vps` contract applies, without CachyOS mirror ranking or workstation authentication
