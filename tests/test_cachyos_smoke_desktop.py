import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import tomllib
import unittest

from test_cachyos_reproducibility import HOME_SOURCE, sandbox_command, write_fixture_utils


SMOKE = 'cachy-validation'
HOOKS = Path('.chezmoiscripts')
SETUP = HOOKS / 'linux/run_once_after_02setup-desktop.sh.tmpl'
FIREWALL = HOOKS / 'linux/run_once_after_05enable-firewall.sh.tmpl'


class SmokeDesktop(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.home = self.root / 'home'
        write_fixture_utils(self.home)
        self.bin = self.home / 'bin'
        self.pam = self.root / 'etc/pam.d/greetd'
        self.pam.parent.mkdir(parents=True)
        self.pam.write_text('auth include system-local-login\nsession include system-local-login\n')
        self.log = self.home / 'calls'
        self.env = {'HOME': str(self.home), 'USER': 'fixture', 'PATH': str(self.bin)}
        self.chezmoi = os.getenv('CHEZMOI_BIN') or shutil.which('chezmoi') or 'chezmoi'
        for name in ('bash', 'grep', 'sed', 'mkdir', 'dircolors'):
            (self.bin / name).symlink_to('/usr/bin/' + name)
        for name in ('sudo', 'systemctl', 'dms-greeter', 'obsidian'):
            stub = self.bin / name
            stub.write_text('#!/bin/bash\nprintf "%s\\n" "${0##*/} $*" >> "$HOME/calls"\n'
                            '[[ "${0##*/} $*" != "$FAIL" ]] || exit 42\n'
                            'if [[ ${0##*/} == sudo && $1 == sed ]]; then exec sed "${@:2}"; fi\n')
            stub.chmod(0o755)

    def render(self, path, host=SMOKE, osid='linux-cachyos', *flags):
        data = {'chezmoi': {'hostname': host.split('.')[0], 'fqdnHostname': host, 'os': 'linux', 'osRelease': {'id': osid[6:], 'idLike': 'arch'}},
                'osid': osid, 'workHost': 'work', 'vaultsDir': '/fixture/vaults', 'monitorProfile': 'none',
                **dict.fromkeys(('xdgConfigHome', 'xdgDataHome', 'xdgStateHome', 'xdgCacheHome',
                                 'xdgConfigDirs', 'xdgDataDirs'), str(self.home / '.fixture'))}
        return subprocess.check_output([self.chezmoi, '--no-tty', '--config', '/dev/null', '--config-format', 'toml',
                                       '--source', str(HOME_SOURCE), '--destination', str(self.home), '--persistent-state',
                                       str(self.root / 'state'), '--override-data', json.dumps(data), 'execute-template',
                                       *flags, '--file', str(HOME_SOURCE / path)], env=self.env, text=True,
                                       stdin=subprocess.DEVNULL, timeout=10)

    def run_hook(self, script, fail=''):
        self.log.write_text('')
        result = subprocess.run(sandbox_command(self.root, ['/usr/bin/bash'], {**self.env, 'FAIL': fail}),
                                input=script, text=True, capture_output=True, timeout=10)
        return result, self.log.read_text().splitlines()

    def test_only_greeter_pam_graphical_units_and_closed_firewall_run(self):
        setup = self.render(SETUP)
        result, calls = self.run_hook(setup)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual([call for call in calls if not call.startswith('sudo sed -i ')], [
            'sudo -v', 'dms-greeter enable --yes', 'dms-greeter sync --yes', 'systemctl --user daemon-reload',
            'systemctl --user enable dms.service hyprpolkitagent.service'])
        self.assertEqual(self.pam.read_text().splitlines(), ['auth include system-local-login',
                         'auth       optional     pam_gnome_keyring.so', 'session include system-local-login',
                         'session    optional     pam_gnome_keyring.so'])
        result, calls = self.run_hook(setup, 'dms-greeter sync --yes')
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(calls[-1], 'dms-greeter sync --yes')

        firewall = self.render(FIREWALL)
        result, calls = self.run_hook(firewall)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, ['sudo ufw default deny incoming', 'sudo ufw default allow outgoing',
                                 'sudo ufw enable', 'sudo ufw reload', 'sudo systemctl enable --now ufw.service'])
        result, calls = self.run_hook(firewall, 'sudo ufw default deny incoming')
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(calls, ['sudo ufw default deny incoming'])

    def test_session_wants_auth_not_omitted_remappers(self):
        unit = 'dot_config/systemd/user/hyprland-session.target.tmpl'
        for host, osid in [(SMOKE, 'linux-cachyos'), (SMOKE + '-2', 'linux-cachyos'),
                           (SMOKE + '.local', 'linux-cachyos'), ('infinity', 'linux-cachyos'), (SMOKE, 'linux-arch')]:
            text = self.render(unit, host, osid)
            wants, = [line[6:].split() for line in text.splitlines() if line.startswith('Wants=')]
            self.assertIn('hyprpolkitagent.service', wants)
            self.assertIn('BindsTo=graphical-session.target', text)
            self.assertIn('xdg-desktop-autostart.target', wants)
            for remapper in ('kanata.service', 'kanata-switcher.service'):
                self.assertEqual(remapper in wants, (host, osid) != (SMOKE, 'linux-cachyos'))
        units = self.root / 'units'
        units.mkdir()
        (units / 'hyprland-session.target').write_text(self.render(unit))
        (units / 'hyprpolkitagent.service').write_text('[Service]\nExecStart=/usr/bin/true\n')
        subprocess.run(sandbox_command(self.root, ['/usr/bin/systemd-analyze', '--user', '--generators=no', '--man=no',
                                       'verify', 'hyprland-session.target'], {**self.env, 'XDG_RUNTIME_DIR': str(self.root),
                                       'SYSTEMD_UNIT_PATH': f'{units}:/usr/lib/systemd/user'}), check=True)

    def test_smoke_login_shell_needs_no_workstation_packages(self):
        for name, omitted in [('profile', ('init-nvm.sh',)), ('bashrc', ('/ble.sh', 'starship init'))]:
            path = f'dot_{name}.tmpl'
            profile = self.render(path)
            for command in omitted:
                self.assertNotIn(command, profile)
                self.assertIn(command, self.render(path, SMOKE + '-2'))
                self.assertIn(command, self.render(path, SMOKE, 'linux-arch'))
            (self.home / ('.' + name)).write_text(profile)
        bash_profile = self.render('dot_bash_profile.tmpl')
        result = subprocess.run(sandbox_command(self.root, ['/usr/bin/bash', '--noprofile', '--norc', '-ic',
                                bash_profile + '\ncommand -v grep && test -d "$XDG_STATE_HOME"'], self.env),
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn('command not found', result.stderr)
        self.assertNotIn('No such file', result.stderr)

    def test_smoke_monitor_never_uses_a_physical_workstation_profile(self):
        for host in (SMOKE, SMOKE + '-2'):
            config = tomllib.loads(self.render('.chezmoi.toml.tmpl', host, 'linux-cachyos', '--init', '--promptChoice',
                                               'External monitor profile=alienware'))
            self.assertEqual(config['data']['monitorProfile'], 'none' if host == SMOKE else 'alienware')
            self.assertEqual(config['data']['monitorModel'], '' if host == SMOKE else 'AW2725D')
            self.assertFalse(config['onepassword']['prompt'])  # The existing personal bootstrap owns authentication.

    def test_only_exact_smoke_host_skips_workstation_hooks(self):
        for path in ('run_after_02steam-launcher.py.tmpl', 'linux/run_once_after_03neru-startup.sh.tmpl',
                     'linux/run_once_after_04set-qmk-devrules.sh.tmpl', 'run_once_after_95ssh-access.sh.tmpl',
                     'run_once_after_961password-trust-zen.sh.tmpl', 'run_once_after_97post-deploy.sh.tmpl',
                     'run_once_after_98clone-vaults.sh.tmpl.tmpl', 'run_onchange_after_99install-obsidian-profile-assets.sh.tmpl'):
            with self.subTest(path=path):
                self.assertFalse(self.render(HOOKS / path).strip())
                ordinary = self.render(HOOKS / path, 'ordinary')
                self.assertEqual(self.render(HOOKS / path, SMOKE + '-2'), ordinary)
                self.assertEqual(self.render(HOOKS / path, SMOKE + '.local'), ordinary)
                self.assertEqual(self.render(HOOKS / path, SMOKE, 'linux-arch'),
                                 self.render(HOOKS / path, 'ordinary', 'linux-arch'))
                if '03neru-' not in path:
                    self.assertTrue(ordinary.strip())
        for host in ('infinity', 'ordinary', SMOKE + '-2'):
            self.assertIn('cups.service libvirtd.service', self.render(SETUP, host))
            self.assertIn('ufw allow 22/tcp', self.render(FIREWALL, host))
