import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from test_cachyos_reproducibility import write_fixture_utils


SOURCE = Path(__file__).resolve().parents[1] / 'home'
POST = 'run_once_after_97post-deploy.sh.tmpl'
VAULTS = 'run_after_98clone-vaults.sh.tmpl.tmpl'
ASSETS = 'run_onchange_after_99install-obsidian-profile-assets.sh.tmpl'


class CachyFirstRun(unittest.TestCase):
    def setUp(self):
        self.binary = os.environ.get('CHEZMOI_BIN') or shutil.which('chezmoi') or 'chezmoi'
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.src = self.root / 'src'
        self.scripts = self.src / '.chezmoiscripts'
        self.scripts.mkdir(parents=True)
        self.home = self.root / 'home'
        self.bin = self.home / 'bin'
        write_fixture_utils(self.home)
        self.env = {'HOME': str(self.home), 'XDG_CONFIG_HOME': str(self.home / '.config'),
                    'PATH': str(self.bin), 'TMPDIR': str(self.root)}
        self.data = {'osid': 'linux-cachyos', 'workHost': 'work', 'vaultsDir': str(self.home / 'Projects'),
                     'chezmoi': {'os': 'linux', 'hostname': 'guest'}}
        for name in ('bash', 'mkdir', 'mktemp', 'mv'):
            (self.bin / name).symlink_to(Path('/usr/bin') / name)

        self.trace = self.home / 'calls'
        self.trace.touch()

    def chez(self, *args):
        return subprocess.check_output([self.binary, '--no-tty', '--config', '/dev/null', '--config-format', 'toml',
                                        '--persistent-state', str(self.root / 'state'), '--source', str(self.src),
                                        '--destination', str(self.home), '--override-data', json.dumps(self.data), *args],
                                       cwd=self.home, env=self.env, stdin=subprocess.DEVNULL, text=True, timeout=10)

    def hook(self, name):
        return shutil.copy(SOURCE / '.chezmoiscripts' / name, self.scripts)

    def stub(self, name, body=':'):
        path = self.bin / name
        path.write_text(f'#!/bin/bash\nprintf "%s\\n" "{name} $*" >> "$HOME/calls"\n{body}\n')
        path.chmod(0o755)

    def run_post_deploy(self, host, gh_status):
        self.data['chezmoi'].update(hostname=host.split('.')[0], fqdnHostname=host)
        self.hook(POST)
        (self.home / '.profile').touch()
        self.stub('chsh')
        self.stub('sleep')
        self.env['OP_SESSION_fixture'] = 'marker'
        guard = '[[ ! ${OP_SESSION_fixture+x} ]] || echo inherited-session >> "$HOME/calls"\n'
        self.stub('nvim', guard)
        self.stub('gh', guard + f'if [[ $* == "auth status" ]]; then exit {gh_status}; fi')
        tpm = self.home / '.config/tmux/plugins/tpm/tpm'
        tpm.parent.mkdir(parents=True)
        tpm.touch()
        self.chez('apply')
        calls = self.trace.read_text()
        self.chez('apply')
        self.assertEqual(self.trace.read_text(), calls)
        return [call.rstrip() for call in calls.splitlines()]

    def test_full_guest_opens_nvim_and_offers_github_login_once(self):
        self.assertEqual(self.run_post_deploy('cachy-workstation', 1), [
            'chsh -s /usr/bin/bash', 'sleep 2', 'nvim', 'gh --version', 'gh auth status', 'gh auth login',
        ])

    def test_infinity_opens_nvim_but_skips_login_when_authenticated(self):
        self.assertEqual(self.run_post_deploy('infinity', 0), [
            'chsh -s /usr/bin/bash', 'sleep 2', 'nvim', 'gh --version', 'gh auth status',
        ])

    def test_full_guest_clones_vaults_after_login_without_lan(self):
        script = self.hook(VAULTS)
        target = '.chezmoiscripts/98clone-vaults.sh.tmpl'
        self.assertEqual(self.chez('target-path', script).strip(), str(self.home / target))
        self.assertIn(target, self.chez('managed', '--include=scripts').splitlines())
        self.stub('git', '[[ ! ${OP_SESSION_fixture+x} ]] || exit 42\n[[ $1 != clone ]] || mkdir "$3"')
        self.stub('sudo', 'exit 43')
        calls = self.run_post_deploy('cachy-workstation', 1)
        names = ('Splunk_Cloud_Support', 'Meta_Work', 'Codice')
        projects = self.home / 'Projects'
        self.assertEqual(calls[calls.index('gh auth login') + 1:], [
            f'git clone https://github.com/LeonardoMor/{name}.git {projects / name}' for name in names
        ])
        self.assertTrue(all((projects / name).is_dir() for name in names))

    def test_failed_clone_retries_only_missing_work_vaults(self):
        self.data['chezmoi'].update(hostname='work', fqdnHostname='work')
        self.hook(VAULTS)
        existing = self.home / 'Projects/Splunk_Cloud_Support'
        existing.mkdir(parents=True)
        (existing / 'note.md').write_text('local edit')
        self.stub('git', '[[ $1 != clone ]] || exit 1')
        with self.assertRaises(subprocess.CalledProcessError):
            self.chez('apply')
        self.stub('git', '[[ $1 != clone ]] || mkdir "$3"')
        self.chez('apply')
        self.assertEqual((existing / 'note.md').read_text(), 'local edit')
        self.assertTrue((existing.parent / 'Meta_Work').is_dir())
        self.assertFalse((existing.parent / 'Codice').exists())

    def test_missing_git_does_not_mark_vault_setup_complete(self):
        self.hook(VAULTS)
        with self.assertRaises(subprocess.CalledProcessError):
            self.chez('apply')

    def test_infinity_defers_codice_until_nfs_is_reachable(self):
        self.data['chezmoi'].update(hostname='infinity', fqdnHostname='infinity')
        self.hook(VAULTS)
        self.stub('git', '[[ $1 != clone ]] || mkdir "$3"')
        self.stub('awk')
        self.stub('sudo')
        self.stub('timeout', 'exit 124')
        for name in ('ln', 'readlink'):
            (self.bin / name).symlink_to(Path('/usr/bin') / name)
        projects = self.home / 'Projects'
        link = projects / 'Codice'
        self.chez('apply')
        calls = self.trace.read_text()
        self.assertNotIn('sudo ', calls)
        self.assertNotIn('/etc/fstab', calls)
        self.assertFalse(link.is_symlink() or link.exists())
        self.assertTrue(all((projects / name).is_dir() for name in ('Splunk_Cloud_Support', 'Meta_Work')))
        self.assertNotIn('/Codice.git', calls)
        self.assertIn('192.168.100.144', calls)
        self.assertIn('/2049', calls)

        self.stub('timeout', 'exit 127')
        with self.assertRaises(subprocess.CalledProcessError):
            self.chez('apply')
        self.assertNotIn('sudo ', self.trace.read_text())

        self.stub('timeout', 'exit 1')
        self.chez('apply')
        self.assertNotIn('sudo ', self.trace.read_text())
        self.stub('timeout')
        self.chez('apply')
        self.assertEqual(os.readlink(link), '/mnt/Codice')
        calls = self.trace.read_text()
        self.assertEqual(calls.count('git clone '), 2)
        self.assertEqual(calls.count('sudo systemctl start mnt-Codice.mount'), 1)
        self.chez('apply')
        self.assertEqual(self.trace.read_text(), calls)

    def test_infinity_links_codice_only_after_mount_succeeds(self):
        self.data['chezmoi'].update(hostname='infinity', fqdnHostname='infinity')
        self.hook(VAULTS)
        self.stub('timeout')
        self.stub('git')
        self.stub('awk')
        for name in ('ln', 'readlink'):
            (self.bin / name).symlink_to(Path('/usr/bin') / name)
        link = self.home / 'Projects/Codice'
        self.stub('sudo', '[[ $* != "systemctl start mnt-Codice.mount" ]]')
        with self.assertRaises(subprocess.CalledProcessError):
            self.chez('apply')
        self.assertFalse(link.is_symlink())
        self.stub('sudo')
        self.chez('apply')
        self.assertEqual(os.readlink(link), '/mnt/Codice')
        calls = self.trace.read_text()
        self.assertEqual(calls.count('sudo systemctl start mnt-Codice.mount'), 2)
        self.assertNotIn('chown', calls)
        self.assertNotIn('/Codice.git', calls)

    def test_infinity_preserves_conflicting_codice_link(self):
        self.data['chezmoi'].update(hostname='infinity', fqdnHostname='infinity')
        self.hook(VAULTS)
        self.stub('git')
        self.stub('sudo')
        for name in ('ln', 'readlink'):
            (self.bin / name).symlink_to(Path('/usr/bin') / name)
        link = self.home / 'Projects/Codice'
        link.parent.mkdir()
        link.symlink_to('local-copy')
        with self.assertRaises(subprocess.CalledProcessError):
            self.chez('apply')
        self.assertEqual(os.readlink(link), 'local-copy')
        self.assertNotIn('sudo', self.trace.read_text())

    def test_first_apply_installs_assets_after_package_setup(self):
        self.hook(ASSETS)
        self.stub('curl', '[[ ! ${OP_SESSION+x}${OP_SESSION_fixture+x}${OP_CONNECT_TOKEN+x}${OP_SERVICE_ACCOUNT_TOKEN+x} ]] || echo inherited-session >> "$HOME/calls"')
        for var in ('OP_SESSION', 'OP_SESSION_fixture', 'OP_CONNECT_TOKEN', 'OP_SERVICE_ACCOUNT_TOKEN'):
            self.env[var] = 'marker'
        profile = self.home / '.config/obsidian/Profiles/default'
        existing = [profile / 'plugins/obsidian-git/manifest.json', profile / 'themes/Tokyo Night/manifest.json']
        for manifest in existing:
            manifest.parent.mkdir(parents=True)
            manifest.write_text('custom')
        (self.scripts / 'run_once_after_01install-packages.sh').write_text(
            '#!/bin/bash\nln -s /usr/bin/true "$HOME/bin/obsidian"\n')
        (self.bin / 'ln').symlink_to('/usr/bin/ln')
        self.chez('apply')
        for manifest in existing:
            self.assertEqual(manifest.read_text(), 'custom')
        self.assertTrue((profile / 'plugins/obsidian-git/main.js').is_file())
        self.assertTrue((profile / 'themes/Tokyo Night/theme.css').is_file())
        first = self.trace.read_text()
        self.assertIn('curl ', first)
        self.assertNotIn('inherited-session', first)
        self.chez('apply')
        self.assertEqual(self.trace.read_text(), first)

    def test_smoke_skips_assets_even_with_obsidian_installed(self):
        self.data['chezmoi']['fqdnHostname'] = 'cachy-validation'
        self.hook(ASSETS)
        self.stub('curl')
        self.stub('obsidian')
        self.chez('apply')
        self.assertEqual(self.trace.read_text(), '')

    def test_obsidian_assets_wait_for_the_app(self):
        self.hook(ASSETS)
        self.stub('curl')
        self.chez('apply')
        self.assertEqual(self.trace.read_text(), '')
        profile = self.home / '.config/obsidian/Profiles/default'
        self.assertFalse(profile.exists())
        self.stub('obsidian')
        self.chez('apply')
        self.assertTrue((profile / 'plugins/obsidian-git/main.js').is_file())
        self.assertTrue((profile / 'themes/Tokyo Night/theme.css').is_file())

    def test_existing_alacritty_preferences_survive_apply(self):
        for name in ('.chezmoiignore', '.chezmoiremove'):
            shutil.copy(SOURCE / name, self.src)
        prefs = self.home / '.config/alacritty/alacritty.toml'
        prefs.parent.mkdir(parents=True)
        prefs.write_text('# personal preferences')
        self.chez('apply', '--force')
        self.assertTrue(prefs.is_file())
        self.assertEqual(prefs.read_text(), '# personal preferences')
        self.assertNotIn('.config/alacritty', self.chez('managed').splitlines())

    def test_onepassword_used_items_are_unmanaged_and_left_in_place(self):
        for name in ('.chezmoiignore', '.chezmoiremove'):
            shutil.copy(SOURCE / name, self.src)
        op = Path('dot_config/private_op')
        metadata = op / 'private_plugins/private_used_items'
        (self.src / metadata).mkdir(parents=True)
        (self.src / metadata / 'private_glab.json').write_text('source fixture')
        shutil.copy(SOURCE / op / 'plugins.sh', self.src / op)
        item = self.home / '.config/op/plugins/used_items/glab.json'
        item.parent.mkdir(parents=True)
        item.write_text('owned by app')
        managed = self.chez('managed').splitlines()
        self.assertIn('.config/op/plugins.sh', managed)
        self.assertFalse(any('used_items' in path for path in managed), managed)
        self.chez('apply')
        self.assertEqual(item.read_text(), 'owned by app')
        self.assertFalse((SOURCE / metadata / 'private_glab.json').exists())

    def test_authored_editor_and_obsidian_config_deploy_without_private_vaults(self):
        for directory in ('.chezmoitemplates/nvim', 'dot_config/nvim', 'dot_config/private_obsidian'):
            shutil.copytree(SOURCE / directory, self.src / directory)
        self.chez('apply')
        config = self.home / '.config'
        self.assertIn('obsidian-nvim/obsidian.nvim', (config / 'nvim/lua/plugins.lua').read_text())
        self.assertIn(str(self.home / 'Projects/Codice'), (config / 'nvim/lua/custom/utils.lua').read_text())
        self.assertIn('obsidian-git', json.loads((config / 'obsidian/Profiles/default/community-plugins.json').read_text()))
        self.assertFalse((self.home / 'Projects').exists())
