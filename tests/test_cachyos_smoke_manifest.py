"""Exercise the named guest's deployed manifest in an offline, manager-stubbed fixture."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from test_cachyos_reproducibility import GENV, HOME_SOURCE, sandbox_command, write_fixture_utils


SMOKE = set('''bash cachyos-settings dbus dux-greeter-git dux-search-bin dux-shell ghostty git gnome-keyring
               greetd gtk3 hyprland hyprpolkitagent mesa noto-fonts qt6-wayland ttf-jetbrains-mono-nerd ufw
               xdg-desktop-portal-gtk xdg-desktop-portal-hyprland'''.split())


class SmokeManifestTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / 'source'
        self.home = self.root / 'home'
        self.bin = self.root / 'bin'
        self.home.mkdir()
        self.bin.mkdir()
        self.config = self.home / '.config/genv'
        self.link = self.config / 'genv.json'
        self.smoke = self.config / 'smoke.json'
        shutil.copytree(HOME_SOURCE / 'dot_config/genv', self.source / 'dot_config/genv')
        shutil.copytree(GENV, self.source / '.externally_modified/genv')
        shutil.copy(HOME_SOURCE / '.chezmoiignore', self.source)
        (self.root / 'etc').mkdir()
        (self.root / 'etc/os-release').write_text('ID=cachyos\nID_LIKE=arch\n')
        for name in ('bash', 'env', 'python', 'realpath', 'sh', 'uname'):
            (self.bin / name).symlink_to('/usr/bin/' + name)
        for name in ('genv', 'chezmoi'):
            binary = os.environ.get(name.upper() + '_BIN')
            if not binary:
                self.skipTest(f'{name.upper()}_BIN required')
            shutil.copy2(binary, self.bin / name)
        self.env = {'HOME': str(self.home), 'PATH': str(self.bin)}

    def invoke(self, *args, check=True):
        result = subprocess.run(sandbox_command(self.root, list(map(str, args)), self.env),
                                text=True, capture_output=True, timeout=60)
        if check:
            self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        return result

    def chez(self, *args, host='cachy-validation', osid='linux-cachyos'):
        data = {'osid': osid, 'workHost': 'work', 'chezmoi': {'hostname': host.split('.')[0], 'fqdnHostname': host, 'os': osid.split('-')[0]}}
        return self.invoke('chezmoi', '--no-tty', '--config', '/dev/null', '--config-format', 'toml',
                           '--source', self.source, '--destination', self.home,
                           '--override-data', json.dumps(data), *args).stdout

    def test_only_exact_cachyos_guest_selects_smoke(self):
        for osid, host in [('linux-cachyos', 'cachy-validation'), ('linux-cachyos', 'cachy-validation-2'),
                           ('linux-cachyos', 'cachy-validation.local'), ('linux-cachyos', 'guest'), ('linux-cachyos', 'infinity'), ('linux-cachyos', 'Infinity'),
                           ('linux-arch', 'cachy-validation'), ('darwin', 'cachy-validation')]:
            with self.subTest(osid=osid, host=host):
                self.chez('apply', host=host, osid=osid)
                if osid != 'linux-cachyos':
                    self.assertNotIn('.config/genv/genv.json', self.chez('managed', host=host, osid=osid).splitlines())
                    self.assertFalse(self.smoke.exists())
                    continue
                self.assertTrue(self.link.is_symlink())
                if host == 'cachy-validation':
                    self.assertEqual(self.smoke, self.link.resolve())
                    self.assertFalse(self.smoke.is_symlink())
                    manifest = json.loads(self.smoke.read_text())
                    self.assertEqual({'schemaVersion', 'targets'}, set(manifest))
                    packages = manifest['targets']['arch']['packages']
                    self.assertCountEqual([{'id': p, 'prefer': 'paru'} for p in SMOKE], packages)
                else:
                    self.assertFalse(self.smoke.exists())
                    self.assertEqual(self.source / '.externally_modified/genv/genv.json', self.link.resolve())
                    config = self.invoke('genv', 'config', '--file', self.link.resolve(), '--target', 'arch', '--json')
                    self.assertEqual(513, json.loads(config.stdout)['counts']['packages'])

    def hook(self, phase, **identity):
        return self.chez('execute-template', '--file',
                         f'/repo/home/.chezmoiscripts/run_once_after_{phase}.sh.tmpl', **identity)

    def test_hook_selection_matches_manifest_selection(self):
        for host in ('cachy-validation', 'cachy-validation-2', 'cachy-validation.local', 'Cachy-validation', 'guest', 'infinity'):
            with self.subTest(host=host):
                script = self.hook('00install-backends', host=host)
                if host == 'cachy-validation':
                    self.assertFalse(script.strip())
                else:
                    self.assertIn('nvm install --lts=krypton', script)
                    self.assertEqual(self.hook('01install-packages', host='workstation'), self.hook('01install-packages', host=host))
        for phase in ('00install-backends', '01install-packages'):
            self.assertFalse(self.hook(phase, osid='linux-arch').strip())

    def stub(self, name, body):
        path = self.bin / name
        path.write_text(f'#!/bin/bash\nprintf "%s\\n" "{name} $*" >>"$HOME/calls"\n' + body)
        path.chmod(0o755)

    def test_paru_only_preview_hook_and_lock_boundary(self):
        self.chez('apply')
        write_fixture_utils(self.home)
        (self.home / '.profile').touch()
        hook = self.root / 'packages.sh'
        hook.write_text(self.hook('01install-packages'))
        stock = self.home / '.local/state/genv/genv.lock.json'
        stock.parent.mkdir(parents=True)
        stock.write_text('workstation state must not be read or changed\n')
        lock = self.home / '.local/state/genv-smoke/genv.lock.json'
        inventory = self.home / 'installed'
        inventory.write_text('outside-package\n')
        self.stub('pacman', '''case "$*" in
            "-Qqo ${0%/*}/genv") echo genv-bin;;
            -Qq|-Qqe) while read -r name; do echo "$name"; done <"$HOME/installed";;
            -Q) while read -r name; do echo "$name 1"; done <"$HOME/installed";; *) exit 2;; esac''')
        self.stub('paru', '''case "$1 $2" in
            '-S --noconfirm') [[ $# == 3 ]] && echo "$3" >>"$HOME/installed";;
            '-Q '*) while read -r name; do [[ $name != "$2" ]] || { echo "$name 1"; exit 0; }; done <"$HOME/installed"; exit 1;;
            *) exit 2;; esac''')
        apply = ('genv', 'apply', '--file', self.link.resolve(), '--target', 'arch', '--state-dir', lock.parent,
                 '--no-hooks', '--strict', '--dry-run', '--json')
        plan = json.loads(self.invoke(*apply).stdout)['data']
        self.assertEqual([], plan['toRemove'])
        self.assertEqual(0, plan['unresolved'])
        self.assertCountEqual([(p, 'paru') for p in SMOKE], [(p['id'], p['manager']) for p in plan['toInstall']])
        self.assertFalse(lock.exists())
        self.assertEqual('outside-package\n', inventory.read_text())

        paru = self.bin / 'paru'
        paru.rename(self.bin / 'disabled')
        missing = self.invoke('bash', hook, check=False)
        self.assertNotEqual(0, missing.returncode)
        self.assertIn('Missing package prerequisite: paru', missing.stderr)
        (self.bin / 'disabled').rename(paru)
        self.link.unlink()
        self.link.symlink_to(self.source / '.externally_modified/genv/genv.json')
        wrong = self.invoke('bash', hook, check=False)
        self.assertNotEqual(0, wrong.returncode)
        self.assertIn('Expected the rendered smoke manifest', wrong.stderr)
        self.assertFalse(lock.exists())
        self.assertNotRegex((self.home / 'calls').read_text(), r'(?m)^(?:paru|pacman) -[SR]')
        self.chez('apply', '--force')
        self.invoke('bash', hook)
        packages = json.loads(lock.read_text())['packages']
        self.assertCountEqual([(p, p, 'paru') for p in SMOKE], [(p['id'], p['pkgName'], p['manager']) for p in packages])
        self.assertCountEqual([*SMOKE, 'outside-package'], inventory.read_text().splitlines())
        self.assertEqual('workstation state must not be read or changed\n', stock.read_text())
        calls = self.home / 'calls'
        calls.write_text('')
        self.invoke('bash', hook)
        self.assertNotRegex(calls.read_text(), r'(?m)^(?:paru|pacman) -[SR]')

        data = json.loads(lock.read_text())
        data['packages'].append(dict(packages[0], id='outside-package', pkgName='outside-package'))
        lock.write_text(json.dumps(data))
        before = lock.read_bytes()
        refused = self.invoke('bash', hook, check=False)
        self.assertNotEqual(0, refused.returncode)
        self.assertIn('refusing apply', refused.stderr)
        self.assertIn(str(lock.parent), refused.stderr)
        self.assertEqual(before, lock.read_bytes())
        self.assertNotRegex(calls.read_text(), r'(?m)^(?:paru|pacman) -[SR]')
