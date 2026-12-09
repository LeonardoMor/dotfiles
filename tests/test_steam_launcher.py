import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from test_cachyos_reproducibility import sandbox_command

SOURCE = Path(__file__).resolve().parents[1] / 'home'
VENDOR = '''[Desktop Entry]
Type=Application
Name=Steam
Name[de]=Steam (Spiele)
Exec=/usr/bin/steam %U
MimeType=x-scheme-handler/steam;
Actions=Library;Open;

[Desktop Action Library]
Name=Library
Exec=/usr/bin/steam steam://open/games

[Desktop Action Open]
Name=Open
Exec=/usr/bin/steam %U
'''
EXPECTED = VENDOR.replace('Exec=/usr/bin/steam %U', 'Exec=prime-run /usr/bin/steam %U', 1)


class SteamLauncher(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.home = root / 'home'
        self.home.mkdir()
        self.dest = self.home / '.local/share/applications/steam.desktop'
        self.vendor = root / 'applications/steam.desktop'
        self.vendor.parent.mkdir()
        self.src = root / 'src'
        self.data = {'osid': 'linux-cachyos', 'workHost': 'work', 'chezmoi': {'os': 'linux', 'hostname': 'guest'}}
        for path in [SOURCE / '.chezmoiignore', *SOURCE.glob('dot_local/share/applications/*steam*'),
                     *SOURCE.glob('.chezmoiscripts/**/*steam*')]:
            dst = self.src / path.relative_to(SOURCE)
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(path, dst)
        package_hook, = SOURCE.glob('.chezmoiscripts/**/run_*install-packages.sh.tmpl')
        pkg = self.src / package_hook.relative_to(SOURCE)
        pkg.parent.mkdir(parents=True, exist_ok=True)
        (root / 'package.desktop').write_text(VENDOR)
        pkg.write_text('{{ if eq .osid "linux-cachyos" -}}\n#!/bin/sh\n'
                       'test ! -e "$HOME/fail" || exit 42\n'
                       'cp "$HOME/../package.desktop" /usr/share/applications/steam.desktop\n{{ end }}')
        binary = os.environ.get('CHEZMOI_BIN') or shutil.which('chezmoi')
        if not binary:
            self.skipTest('chezmoi is required for the launcher fixture')
        self.env = {'HOME': str(self.home), 'PATH': '/usr/bin:/bin', 'TMPDIR': str(root)}
        self.cmd = sandbox_command(root, ['--ro-bind', binary, '/chezmoi', '--bind', str(self.vendor.parent),
                    '/usr/share/applications', '--', '/chezmoi', '--no-tty',
                    '--source', str(self.src), '--destination', str(self.home), '--config', '/dev/null',
                    '--config-format', 'toml', '--persistent-state', str(root / 'state')], self.env)

    def apply(self, success=True):
        result = subprocess.run([*self.cmd, '--override-data', json.dumps(self.data), 'apply'], env=self.env,
                                cwd=self.home, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=15)
        self.assertEqual(success, result.returncode == 0, result.stderr)
        return result.stderr

    def test_one_apply_and_repeat(self):
        self.assertFalse(self.vendor.exists())
        self.apply()
        self.assertEqual(self.vendor.read_text(), VENDOR)
        self.assertTrue(self.dest.is_file(), 'package installed but first apply missed steam.desktop')
        self.assertEqual(self.dest.read_text(), EXPECTED)
        before = self.dest.stat().st_mtime_ns
        self.apply()
        self.assertEqual(self.dest.read_text(), EXPECTED)
        self.assertEqual(self.dest.stat().st_mtime_ns, before)
        self.vendor.write_text(VENDOR.replace('Name=Steam\n', 'Name=Steam Updated\n'))
        self.apply()
        self.assertEqual(self.dest.read_text(), EXPECTED.replace('Name=Steam\n', 'Name=Steam Updated\n'))

    def test_package_failure_preserves_launcher_and_can_retry(self):
        failure = self.home / 'fail'
        failure.touch()
        self.assertIn('42', self.apply(success=False))
        self.assertFalse(self.dest.exists())
        self.dest.parent.mkdir(parents=True, exist_ok=True)
        self.dest.write_text('previous launcher\n')
        self.assertIn('42', self.apply(success=False))
        self.assertEqual(self.dest.read_text(), 'previous launcher\n')
        failure.unlink()
        self.apply()
        self.assertEqual(self.dest.read_text(), EXPECTED)

    def test_non_target_retains_existing_policy(self):
        self.data['osid'] = 'linux-arch'
        self.apply()
        self.assertFalse(self.dest.exists())
        self.vendor.write_text(VENDOR)
        self.apply()
        self.assertEqual(self.dest.read_text(), VENDOR.replace('Exec=/usr/bin/steam %U', 'Exec=prime-run /usr/bin/steam %U'))
        self.dest.unlink()
        self.data.update(osid='darwin')
        self.data['chezmoi']['os'] = 'darwin'
        self.apply()
        self.assertFalse(self.dest.exists())

    def test_missing_or_changed_vendor_leaves_good_launcher_in_place(self):
        self.apply()
        self.vendor.unlink()
        self.assertIn('steam.desktop', self.apply(success=False))
        self.assertEqual(self.dest.read_text(), EXPECTED)
        self.vendor.write_text(VENDOR.replace('Exec=/usr/bin/steam %U', 'Exec=unknown %U', 1))
        self.assertIn('expected Steam launch command', self.apply(success=False))
        self.assertEqual(self.dest.read_text(), EXPECTED)
