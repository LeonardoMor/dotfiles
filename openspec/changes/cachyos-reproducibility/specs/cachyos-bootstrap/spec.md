## Purpose

Defines the observable contract for turning a minimal CachyOS installation into the declared workstation state through one fail-closed bootstrap invocation.

## ADDED Requirements

### Requirement: CachyOS-only bootstrap scope
The bootstrap SHALL select the CachyOS machine class only when Chezmoi data contains the exact selector `.osid == "linux-cachyos"` and SHALL NOT claim support for macOS, Windows, generic Arch, or another Linux distribution.

#### Scenario: Exact CachyOS selector is accepted
- **WHEN** bootstrap runs with Chezmoi data whose `.osid` is exactly `linux-cachyos`
- **THEN** it selects the CachyOS machine-class deployment
- **AND** it does not require the hostname to be `infinity`

#### Scenario: Non-matching selector is rejected
- **WHEN** bootstrap runs with a missing or different `.osid` value
- **THEN** it exits with a clear unsupported-system diagnostic
- **AND** it does not begin package or Chezmoi mutation

### Requirement: One-invocation deployment
A successful bootstrap invocation SHALL execute exactly one Chezmoi apply through `chezmoi init --apply` and complete the reviewed package, user-environment, and service setup phases without a second manual or automated `chezmoi apply`.

#### Scenario: Bootstrap succeeds
- **WHEN** bootstrap finishes successfully with required prerequisites and credentials available
- **THEN** the Chezmoi apply phase has completed
- **AND** no second manual or automated `chezmoi apply` occurs

#### Scenario: Deployment phase fails
- **WHEN** any required bootstrap or Chezmoi deployment phase fails
- **THEN** bootstrap exits unsuccessfully
- **AND** it does not report the workstation as deployed

### Requirement: Minimal bootstrap prerequisites
Bootstrap SHALL install or obtain only the prerequisites needed to retrieve the source and execute the declared deployment; steady-state package intent SHALL remain in the selected package declarations.

#### Scenario: Prerequisite installation completes
- **WHEN** a required bootstrap prerequisite is absent on minimal CachyOS
- **THEN** bootstrap installs or obtains that prerequisite
- **AND** the later package phase remains authoritative for steady-state package intent

#### Scenario: Rank CachyOS mirrors before installs
- **WHEN** bootstrap begins on the installed guest
- **THEN** it runs `sudo cachyos-rate-mirrors` before any package installation, even if the live ISO ranked its own mirrors
- **AND** a missing command or nonzero exit stops deployment before installation or authentication

#### Scenario: Provision the package tool and managers
- **WHEN** bootstrap obtains GENV for the workstation
- **THEN** Paru installs the upstream-maintained `genv-bin` AUR package on a fresh system; package sources are verified by the native build process and bootstrap verifies the supported GENV version before use
- **AND** Paru, npm, pipx and uv must be provisioned and callable before GENV applies the workstation package declarations
- **AND** if a bootstrap prerequisite fails, Chezmoi does not start; if Node setup or provider verification fails inside the Chezmoi hook, the package plan is not executed and bootstrap exits unsuccessfully

### Requirement: Credential failure is closed
Bootstrap SHALL NOT expose, persist, or substitute secret values, and a required unavailable credential SHALL stop or omit only the dependent feature with a clear diagnostic.

#### Scenario: Required 1Password access is unavailable
- **WHEN** a required template value cannot be retrieved from 1Password
- **THEN** bootstrap does not render a placeholder or secret value into source or logs
- **AND** it exits unsuccessfully or explicitly reports the dependent feature as omitted

#### Scenario: Fresh machine has no configured 1Password account
- **WHEN** 1Password CLI is installed but has no configured account
- **THEN** bootstrap interactively adds and signs in to the account
- **AND** it verifies the authenticated session before Chezmoi apply
- **AND** personal bootstrap retries only unsuccessful enrollment or sign-in, at most three attempts total; a failed required read after successful sign-in stops deployment without asking for the password again

#### Scenario: Personal CachyOS identity and first enrollment
- **WHEN** a personal CachyOS machine initializes without a supplied name, email, or sign-in address
- **THEN** Git uses `Leonardo Mora Castro <leomc145@gmail.com>` without prompting for those values
- **AND** first enrollment of `my` passes `--address my.1password.com --email leomc145@gmail.com` to `op account add`; only 1Password prompts for secrets
- **AND** after prerequisites, personal bootstrap uses the 1Password CLI's shell session setup (or existing app integration) and verifies it by reading the public signing key with `--account my.1password.com` before starting Chezmoi
- **AND** one successful authentication serves `chezmoi init --apply`, including native 1Password template reads and apply hooks; credentials from the calling environment are not passed through, and the session token is not written into config, command arguments or trace output
- **AND** the work host retains its own name prompt, `cisco` enrollment and work email lookup, without personal enrollment arguments

### Requirement: Infinity remains read-only
No operation in this change SHALL apply configuration, mutate packages, alter services, or change credentials on Infinity.

#### Scenario: Verification references Infinity
- **WHEN** implementation or verification needs reference-state evidence from Infinity
- **THEN** only read-only inspection is performed
- **AND** no acceptance run targets Infinity

### Requirement: End-to-end acceptance boundary
Real convergence from minimal CachyOS SHALL be considered verified only by an explicitly approved run on a disposable machine; otherwise it SHALL be reported as unverified.

#### Scenario: Disposable acceptance is approved
- **WHEN** explicit approval is given for end-to-end acceptance
- **THEN** the tested commit’s `.bootstrap/bootstrap.sh` runs once on minimal CachyOS with no desktop installed, on its own verified disposable disk, not on the provider host or the installation ISO
- **AND** evidence identifies the verified image, installed root, kernel, reboot from that disk, commit and bootstrap exit status
- **AND** before any second apply, the installed tools and authored config are compared with the dated Infinity reference; desktop login and activation needed by those tools work with synthetic inputs and no production access

#### Scenario: Verify convergence after successful deployment
- **WHEN** the one-invocation bootstrap has already returned successfully
- **THEN** an immediate verification-only apply produces no unexplained changes; it is not required to complete the first deployment
- **AND** after reboot and graphical login the specified services have the intended ownership and activation states, including on-demand units

#### Scenario: Build a clean base for either guest role
- **WHEN** preparing a new reduced smoke or full acceptance run
- **THEN** use the verified official CachyOS Desktop ISO and checked-in native profile fragment with an explicit empty `desktop`, no `server_profile` or `server_mode`, `linux-cachyos`, UEFI Limine and Btrfs with default subvolumes
- **AND** before authorizing a write, verify guest identity, UEFI, one approved blank writable disk by serial and size, and explicit ESP/root layout; never include disk selectors, credentials or commands in the fragment or deploy it into HOME
- **AND** reject the old systemd-boot/ext4/server checkpoint for both roles; exact `cachy-validation` runs reduced smoke only, and full acceptance requires a different ordinary nodename

#### Scenario: Prove the installed baseline before bootstrap
- **WHEN** the ISO is detached and the installed guest boots its own disk
- **THEN** verify CachyOS, exact nodename, stable disk, active Limine EFI image/ESP, Btrfs root subvolume and running target kernel; installer settings and package presence alone do not prove boot state
- **AND** require `cachyos-settings` present, `cachyos-server-settings` absent, and no installed desktop or greeter; identify the guest user's actual login shell, package-owned distro shell defaults and pristine home startup files before bootstrap, without importing a HOME
- **AND** retain only the cleanly stopped pre-auth disk and matching EFI variables; use writable copies/overlays and verify the same disk-only loader and root again after bootstrap, without retaining authenticated guest state

#### Scenario: Disposable acceptance is not approved
- **WHEN** the checkpoint pull request is prepared without an approved disposable acceptance run
- **THEN** end-to-end convergence is listed as unverified
- **AND** static or fixture validation is not described as equivalent evidence
