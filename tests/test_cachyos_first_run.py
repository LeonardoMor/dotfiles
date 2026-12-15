import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


SOURCE = Path(__file__).resolve().parents[1] / 'home'
POST = 'run_once_after_97post-deploy.sh.tmpl'
VAULTS = 'run_once_after_98clone-vaults.sh.tmpl.tmpl'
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
        self.bin.mkdir(parents=True)
        self.env = {'HOME': str(self.home), 'XDG_CONFIG_HOME': str(self.home / '.config'),
                    'PATH': str(self.bin), 'TMPDIR': str(self.root)}
        self.data = {'osid': 'linux-cachyos', 'workHost': 'work', 'vaultsDir': str(self.home / 'Projects'),
                     'chezmoi': {'os': 'linux', 'hostname': 'guest'}}
        for name in ('bash', 'mkdir', 'mktemp', 'mv'):
            (self.bin / name).symlink_to(Path('/usr/bin') / name)
        (self.bin / 'utils.sh').write_text('emit() { :; }\n')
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

    def test_double_suffix_vault_hook_does_not_fetch_private_data(self):
        script = self.hook(VAULTS)
        target = '.chezmoiscripts/98clone-vaults.sh.tmpl'
        self.assertEqual(self.chez('target-path', script).strip(), str(self.home / target))
        self.assertIn(target, self.chez('managed', '--include=scripts').splitlines())
        self.stub('git')
        self.chez('apply')
        self.assertEqual(self.trace.read_text(), '')
        self.assertFalse((self.home / 'Projects').exists())
        # The migration verifier also renders and runs the source directly.
        subprocess.run(['/bin/bash'], input=self.chez('execute-template', '--file', script), env=self.env,
                       cwd=self.home, text=True, check=True, timeout=10)
        self.assertEqual(self.trace.read_text(), '')
        self.data['chezmoi']['hostname'] = 'infinity'
        self.assertFalse(self.chez('execute-template', '--file', script).strip())
        self.data['chezmoi']['hostname'] = 'guest'
        self.env['CHEZMOI_CLONE_PRIVATE_VAULTS'] = '1'
        self.chez('apply')
        self.assertIn('git clone ', self.trace.read_text())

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
