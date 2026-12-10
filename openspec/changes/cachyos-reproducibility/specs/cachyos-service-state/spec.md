## Purpose

Defines the intended CachyOS system and user service state, its ownership boundaries, and the safeguards around privileged activation.

## ADDED Requirements

### Requirement: Service intent has one authority
Each required CachyOS service or system integration SHALL have one explicit setup authority, separate from package declaration, and package migration SHALL NOT preserve privileged Metapac shell hooks as a second authority.

#### Scenario: Service authority map is inspected
- **WHEN** service and system setup paths are enumerated
- **THEN** each intended action has one declared owner
- **AND** no GENV package entry duplicates the same privileged setup through a copied Metapac hook

### Requirement: Intended user services are activatable
Chezmoi’s finite CachyOS setup SHALL activate the specified user units, except that the authored Hyprland configuration SHALL start `hyprland-session.target`.

#### Scenario: Disposable acceptance reaches user session
- **WHEN** an approved disposable acceptance machine completes bootstrap and starts the user session
- **THEN** every listed unit has the exact owner and enabled/running state specified below
- **AND** package-supplied units and Chezmoi-authored units resolve from their respective owners

- `dms.service`: package-owned; enabled and running in the graphical user session.
- `hyprpolkitagent.service`: package-owned; active in Hyprland for GUI authorization. On Infinity, the Hyprland target owns activation of this agent and both remappers; generic CachyOS retains explicit enablement.
- `kanata.service`: Chezmoi-owned; active for the Hyprland session where the required input devices exist, not a requirement to run a physical remapper without that hardware.
- `kanata-switcher.service`: package-owned; follows the intended Hyprland session rather than starting in Gamescope on Infinity.
- `openrazer-daemon.service`: package-owned; enabled and running for the user.
- `hyprland-session.target`: Chezmoi-owned; started by Hyprland for the session and not enabled as a persistent user unit.

### Requirement: Intended system services are activatable
The minimal CachyOS installer and Chezmoi’s finite setup SHALL each own only the specified system-unit activation.

#### Scenario: Disposable acceptance reaches system targets
- **WHEN** an approved disposable acceptance machine completes bootstrap
- **THEN** every listed unit has the exact owner and enabled/running or native-activation state specified below
- **AND** an enabled Infinity service not declared as intent is not copied automatically

- `greetd.service`: package-owned unit configured and enabled through the packaged `dms-greeter` CLI invoked by Chezmoi; started by the normal boot target.
- `NetworkManager.service`: package-owned and enabled by the minimal no-desktop CachyOS installer; Chezmoi does not duplicate its activation.
- `bluetooth.service`: package-owned; enabled and running through Chezmoi because CachyOS enables it only for installer-selected desktop profiles.
- `sshd.service`: package-owned with explicit Chezmoi setup; enabled and running.
- `ufw.service`: package-owned and configured through UFW; enabled with the firewall active.
- `cups.socket` and `cups.path`: enabled and running through Chezmoi because CachyOS enables printing only for installer-selected desktop profiles; `cups.service`: enabled and activatable through those native units.
- `libvirtd.service`: enabled and activatable through libvirt's native unit relationships; it is not required to run continuously while idle.

### Requirement: DMS configuration does not duplicate package installation
DMS-native setup SHALL use the standalone packaged `dms-greeter` CLI to enable greetd and sync DMS theme/settings only after declared packages exist, and SHALL NOT independently install packages already owned by the package declaration.

#### Scenario: Desktop setup executes
- **WHEN** DMS desktop or greeter setup runs after package provisioning
- **THEN** it uses application-native configuration behavior
- **AND** it does not invoke a second package installation path for declared packages

#### Scenario: Reduced guest tests the actual desktop setup
- **WHEN** the reserved `cachy-validation` smoke guest is provisioned
- **THEN** use the real greeter, PAM and Hyprland desktop setup and omit actions for workstation-only packages not selected there
- **AND** record greeter availability and graphical user login separately; neither a green package plan nor an enabled unit proves a usable desktop session

### Requirement: Privileged mutations are explicit and approval-bounded
Group membership, udev, PAM, greetd, SSH, UFW, fstab, and service enablement changes SHALL be visible as explicit CachyOS setup actions and SHALL NOT execute during non-mutating fixture validation.

#### Scenario: Fixture validation covers privileged setup
- **WHEN** service setup is exercised in a fixture
- **THEN** harmless substitutes receive the intended arguments and paths
- **AND** no real systemctl, firewall, package, credential, group, mount, or `/etc` mutation occurs

#### Scenario: Real privileged acceptance is requested
- **WHEN** real service setup is required for end-to-end verification
- **THEN** it runs only after explicit approval on the disposable acceptance machine
- **AND** it never targets Infinity

### Requirement: Machine-specific service state remains machine-specific
Infinity-specific mounts, symlinks, hardware setup, and similar behavior SHALL NOT become unconditional CachyOS machine-class service state.

#### Scenario: Future CachyOS host lacks Infinity identity
- **WHEN** the deployment runs on a CachyOS host other than Infinity
- **THEN** Infinity-specific vault mount and hardware actions are not applied
- **AND** the shared CachyOS user experience remains deployable
#### Scenario: Reproduce Infinity’s streaming configuration
- **WHEN** the workstation configuration is rendered for synthetic Infinity data
- **THEN** Sunshine has its persistent user service, secured settings and dynamic output selector; Moonshine is installed and configured without enabling or starting its service
- **AND** a different CachyOS hostname retains the shared desktop without inheriting Infinity-specific service activation or physical-device paths
- **AND** asserting these configuration choices does not claim that physical capture, encoding or controller input was tested on virtual hardware
