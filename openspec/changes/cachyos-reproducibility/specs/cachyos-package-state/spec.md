## Purpose

Defines the packages a fresh installation must provide, not how a later operator removes them.

## ADDED Requirements

### Requirement: Current Infinity tool inventory
The bootstrap SHALL install the reviewed workstation tools using their intended native package managers. The maintained master declarations, approved omissions, and dated read-only evidence from Infinity define the comparison; the historical migration is not the current target.

#### Scenario: Establish the expected set
- **WHEN** reconciling `9c8d85fe6d4e8882b0a1f7e5913d643f336efd70` with the checkpoint
- **THEN** the reviewed declarations contain 251 shared plus 255 CachyOS Arch names with no overlap, 6 npm, 1 pipx and 1 uv name, omitting `alacritty`
- **AND** the full CachyOS module adds `obsidian` through Paru so the profile asset hook can run on the first apply; smoke omits it
- **AND** the shared declarations use `dux-search-bin` instead of `dsearch-bin` and `dux-greeter-git` instead of `greetd-dms-greeter-git`; these approved AUR replacements must still deliver `dsearch` and `dms-greeter` respectively
- **AND** `firecrawl-cli` is Arch-owned, `bash-language-server` is npm-owned, `vdf2json` is pipx-owned, and `libtmux-mcp` is uv-owned
- **AND** any further difference between those declarations and Infinity's intended tools is recorded by name and disposition, not silently accepted by changing a count

#### Scenario: Preserve the migration record
- **WHEN** reviewing historical migration evidence
- **THEN** the 488/6/1 checkpoint remains identifiable at `a010f62`; it does not constrain the current installed set

### Requirement: Fresh installation produces the declared tools
The `all` and `cachyos` modules SHALL select one provider per declared tool. Bootstrap SHALL fail or report the deployment incomplete if required tools are missing; no additional apply or manual package command may be needed to finish it.

#### Scenario: Verify the first successful invocation
- **WHEN** bootstrap reports success on the clean installed guest
- **THEN** compare the complete expected names and providers to actual installed inventories from Paru/pacman, npm, pipx and uv, before any remedial action
- **AND** check that the declared application entry points are available in the normal user environment; in particular `libtmux-mcp` is installed as a uv tool and its command is on the login PATH
- **AND** do not count unrequested base packages or transitive dependencies as missing parity or remove them to make lists identical

#### Scenario: GENV would choose the wrong manager or remove packages
- **WHEN** a preferred manager is unavailable, GENV selects an unintended manager, or the bootstrap plan contains removals
- **THEN** package provisioning stops before executing that plan
- **AND** the package phase does not enable project hooks or let GENV change the user’s shell startup files

#### Scenario: Invalid or incomplete package configuration
- **WHEN** a selected module is missing, invalid, or a required tool could not be installed
- **THEN** a successful native plan or command status alone is insufficient to declare the workstation ready

### Requirement: Fresh-install acceptance is non-destructive
The bootstrap SHALL provision tools through native configuration without a second package authority or reconciliation wrapper. Fresh-install validation SHALL NOT require pruning, uninstalling, editing package lists after installation, or successfully pushing to a production Git remote.

#### Scenario: Installed tools and configuration match
- **WHEN** the required tools are present and configured after a clean bootstrap
- **THEN** no last-tool removal, native prune, package replacement or Git maintenance exercise is needed to accept package installation
- **AND** optional maintenance behavior remains separate and no real credentials or production remote are used during guest testing

### Requirement: Convert the server settings package on a workstation install
Provisioning SHALL replace only `cachyos-server-settings` with the official `cachyos-settings` when the former is installed on the target CachyOS workstation or smoke guest. This is not authorization to resolve arbitrary package conflicts.

#### Scenario: Headless installation includes the conflicting server profile
- **WHEN** the exact server settings package is installed and workstation provisioning is requested
- **THEN** install the workstation settings before GENV applies the declared packages, without accepting any other removal
- **AND** fail if the transaction cannot safely complete; do not report the workstation provisioned

#### Scenario: Ordinary workstation has no server settings package
- **WHEN** the server settings package is absent
- **THEN** do not perform a replacement; keep normal declaration-based provisioning and repeat-apply behavior

### Requirement: Minimal desktop smoke manifest
Chezmoi SHALL select a reduced package manifest only for `.osid == "linux-cachyos"` with the exact guest hostname `cachy-validation`. The production inventory and its native owners remain unchanged.

#### Scenario: Named disposable guest
- **WHEN** the approved test VM renders its package configuration
- **THEN** its effective package list contains Git, workstation settings, and the dependencies needed for the authored Hyprland session and DMS greeter, without workstation-only games, hardware drivers or language-tool inventories
- **AND** verify the selected native inventory; do not prune the full workstation state to construct a smoke profile

#### Scenario: Nonmatching host or operating system
- **WHEN** rendering Infinity, another ordinary CachyOS host, a similarly named guest, or the exact smoke hostname on another OS
- **THEN** CachyOS workstations keep their full package declarations and other operating systems never select the CachyOS smoke manifest
