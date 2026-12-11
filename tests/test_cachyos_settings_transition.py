"""Real ALPM transactions against unsigned local fixture packages, never the host DB."""
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile
import unittest

from test_cachyos_reproducibility import HOME_SOURCE, sandbox_command, write_fixture_utils


OLD = 'cachyos-server-settings'
NEW = 'cachyos-settings'
HOOK = 'run_once_after_00transition-cachyos-settings.sh.tmpl'


class SettingsTransitionTest(unittest.TestCase):
    def setUp(self):
        pactrans = shutil.which('pactrans')
        chezmoi = os.getenv('CHEZMOI_BIN') or shutil.which('chezmoi')
        if not (pactrans and chezmoi and shutil.which('repo-add') and shutil.which('pacman')):
            self.skipTest('requires pacman, repo-add, pacutils and chezmoi')
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.home = self.root / 'home'
        self.repo = self.root / 'mirror'
        self.db = self.root / 'db'
        self.bin = self.root / 'usr-bin'
        self.pactrans = Path(pactrans).resolve()
        self.log = self.root / 'pacman.log'
        self.scripts = self.root / 'source/.chezmoiscripts'
        for path in (self.home, self.repo, self.db, self.bin, self.scripts, self.root / 'etc', self.root / 'cache'):
            path.mkdir(parents=True)
        (self.root / 'etc/pacman.conf').write_text(
            f'[options]\nArchitecture = auto\nDBPath = {self.db}\n'
            f'LogFile = {self.log}\nCacheDir = {self.root}/cache\nSigLevel = Never\n'
            f'[cachyos]\nServer = {self.repo.as_uri()}\n')
        write_fixture_utils(self.home)
        # ALPM owns real files at their production paths, inside the namespace only.
        for name in ('bash', 'env', 'pacman'):
            (self.bin / name).symlink_to(f'/bin/{name}')
        sudo = self.bin / 'sudo'
        sudo.write_text('#!/bin/bash\n'
                        '[[ ! ${OP_SESSION+x}${!OP_SESSION_@}${OP_CONNECT_TOKEN+x}${OP_SERVICE_ACCOUNT_TOKEN+x} ]] || exit 91\n'
                        'echo "$*" >> "$HOME/calls"\n'
                        '[[ $1 == /usr/bin/pacman || $1 == /usr/bin/pactrans ]] || exit 92\nexec "$@"\n')
        sudo.chmod(0o755)
        (self.home / 'calls').touch()
        self.env = {'HOME': str(self.home), 'PATH': f'{self.home}/bin:/usr/bin:/bin',
                    'LD_LIBRARY_PATH': '/pacutils/lib', 'LC_ALL': 'C'}
        self.mounts = ['--unshare-user', '--uid', '0', '--gid', '0',
                       '--bind', str(self.bin), '/usr/bin',
                       '--tmpfs', '/usr/share/libalpm/hooks',
                       '--ro-bind', str(self.pactrans.parents[1] / 'lib'), '/pacutils/lib',
                       '--ro-bind', chezmoi, '/chezmoi']
        self.data = {'osid': 'linux-cachyos', 'chezmoi': {'hostname': 'cachy-validation', 'os': 'linux'}}
        source = HOME_SOURCE / '.chezmoiscripts' / HOOK
        if source.exists():  # Without the hook, exercise the baseline unchanged.
            shutil.copy(source, self.scripts)

    def command(self, *args, check=True, credentials=False, stdin=''):
        env = dict(self.env)
        if credentials:
            env.update(dict.fromkeys(('OP_SESSION', 'OP_SESSION_fixture', 'OP_CONNECT_TOKEN', 'OP_SERVICE_ACCOUNT_TOKEN'), 'fixture-only'))
        cmd = sandbox_command(self.root, [*self.mounts, *map(str, args)], env)
        result = subprocess.run(cmd, input=stdin, capture_output=True, text=True, timeout=20)
        if check:
            self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        return result

    def chez(self, *args, **kwargs):
        return self.command('/chezmoi', '--no-tty', '--config', '/dev/null', '--config-format', 'toml',
                            '--source', self.scripts.parent, '--destination', self.home,
                            '--override-data', json.dumps(self.data), *args, credentials=True, **kwargs)

    def package(self, name, *metadata, pactrans=False):
        archive = self.repo / f'{name}-1-1-any.pkg.tar.gz'
        info = [f'pkgname = {name}', 'pkgver = 1-1', 'arch = any', 'size = 5', f'backup = etc/{name}', *metadata]
        with tarfile.open(archive, 'w:gz') as tar:
            for path, data in [('.PKGINFO', ('\n'.join(info) + '\n').encode()), (f'etc/{name}', b'stock')]:
                item = tarfile.TarInfo(path)
                item.size = len(data)
                tar.addfile(item, io.BytesIO(data))
            if pactrans:
                tar.add(self.pactrans, arcname='usr/bin/pactrans')
        return archive

    def publish(self, *archives, repo='cachyos'):
        db = self.repo / f'{repo}.db.tar.gz'
        if repo == 'extra' and not db.exists():
            with (self.root / 'etc/pacman.conf').open('a') as conf:
                conf.write(f'[extra]\nServer = {self.repo.as_uri()}\n')
        self.command('repo-add', db, *archives)
        self.command('/usr/bin/pacman', '-Syy')  # Fixture databases may be rewritten within one second.

    def install(self, *archives):
        self.command('/usr/bin/pacman', '-U', '--noconfirm', *archives)

    def inventory(self):
        return set(self.command('/usr/bin/pacman', '-Qq').stdout.splitlines())

    def test_replaces_only_server_in_one_transaction_and_preserves_edited_backup(self):
        self.publish(self.package(NEW, 'depend = settings-dep'), self.package('settings-dep'))
        self.install(self.package(OLD, f'conflict = {NEW}'), self.package('unrelated'), self.package('pacutils', pactrans=True))
        config = self.root / 'etc' / OLD
        config.write_text('local edits')
        ordinary = self.command('/usr/bin/pacman', '-S', '--noconfirm', f'cachyos/{NEW}', check=False)
        self.assertNotEqual(0, ordinary.returncode)
        self.assertIn('conflict', ordinary.stderr)
        self.assertEqual({OLD, 'unrelated', 'pacutils'}, self.inventory())
        self.log.write_text('')
        self.chez('apply')
        self.assertEqual({NEW, 'settings-dep', 'unrelated', 'pacutils'}, self.inventory())
        log = self.log.read_text()
        self.assertEqual(1, log.count('[ALPM] transaction started'))
        self.assertEqual(1, log.count('[ALPM] transaction completed'))
        self.assertEqual('local edits', config.with_suffix('.pacsave').read_text())
        self.chez('apply')
        self.assertEqual(log, self.log.read_text())

    def direct_hook(self, **kwargs):
        script = self.home / 'hook'
        script.write_text(self.chez('execute-template', '--file', self.scripts / HOOK).stdout)
        return self.command('bash', script, credentials=True, stdin='local/unrelated\n', **kwargs)

    def test_without_server_leaves_workstation_install_to_genv(self):
        self.publish(self.package(NEW))
        self.install(self.package('unrelated'))
        for state in ({'unrelated'}, {'unrelated', NEW}):
            if NEW in state:
                self.install(self.package(NEW))
            self.log.write_text('')
            self.direct_hook()
            self.assertEqual(state, self.inventory())
            self.assertEqual('', self.log.read_text())
        self.assertEqual('', (self.home / 'calls').read_text())

    def test_untrusted_stdin_cannot_add_a_removal(self):
        self.publish(self.package(NEW))
        self.install(self.package(OLD, f'conflict = {NEW}'), self.package('unrelated'), self.package('pacutils', pactrans=True))
        self.direct_hook()
        self.assertEqual({NEW, 'unrelated', 'pacutils'}, self.inventory())

    def test_unsafe_or_unresolved_transaction_preserves_original_packages(self):
        self.install(self.package(OLD, f'conflict = {NEW}'), self.package('unrelated'), self.package('pacutils', pactrans=True))
        config = self.root / 'etc' / OLD
        config.write_text('local edits')
        cases = {
            'unavailable': ([], f"could not locate package 'cachyos/{NEW}'"),
            'missing dependency': (['depend = unavailable'], "missing dependency 'unavailable'"),
            'extra conflict': (['conflict = unrelated', 'provides = unrelated', 'replaces = unrelated'], 'package conflict'),
            'missing artifact': ([], f'{NEW}-1-1-any.pkg.tar.gz'),
            'reverse dependency': ([], f"missing dependency '{OLD}'"),
        }
        for case, (metadata, expected) in cases.items():
            with self.subTest(case=case):
                if case == 'unavailable':
                    # Neither a higher-priority repo nor a virtual provider is the requested target.
                    self.command('repo-add', self.repo / 'foreign.db.tar.gz', self.package(NEW))
                    conf = self.root / 'etc/pacman.conf'
                    conf.write_text(conf.read_text().replace('[cachyos]', f'[foreign]\nServer = {self.repo.as_uri()}\n[cachyos]'))
                    self.publish(self.package('other', f'provides = {NEW}'))
                else:
                    archive = self.package(NEW, *metadata)
                    self.publish(archive)
                    if case == 'missing artifact':
                        archive.unlink()
                    if case == 'reverse dependency':
                        self.install(self.package('consumer', f'depend = {OLD}'))
                before = self.inventory()
                self.log.write_text('')
                result = self.chez('apply', check=False)
                self.assertNotEqual(0, result.returncode, result.stdout + result.stderr)
                self.assertIn(expected, result.stdout + result.stderr)
                self.assertEqual(before, self.inventory())
                self.assertEqual('local edits', config.read_text())
                self.assertNotIn('[ALPM] transaction started', self.log.read_text())
        # Failed run_once hooks remain eligible after the resolver issue is corrected.
        self.command('/usr/bin/pacman', '-R', '--noconfirm', 'consumer')
        self.chez('apply')
        self.assertEqual({NEW, 'unrelated', 'pacutils'}, self.inventory())

    def test_installs_exact_helper_and_ignores_path_shadows(self):
        self.install(self.package(OLD, f'conflict = {NEW}'))
        self.publish(self.package(NEW))
        self.publish(self.package('pacutils', pactrans=True), repo='extra')
        # Canary files must not execute, either for preflight or under sudo.
        for name in ('pacman', 'pactrans', 'sudo'):
            canary = self.home / 'bin' / name
            canary.write_text('#!/bin/bash\necho "$0" >> "$HOME/shadow-called"\nexit 90\n')
            canary.chmod(0o755)
        result = self.direct_hook(check=False)
        self.assertFalse((self.home / 'shadow-called').exists())
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual({'pacutils', NEW}, self.inventory())
        calls = (self.home / 'calls').read_text().splitlines()
        self.assertEqual(['/usr/bin/pacman', '/usr/bin/pactrans'], [line.split()[0] for line in calls])

    def test_absent_exact_extra_package_never_requests_install(self):
        self.install(self.package(OLD))
        self.publish(self.package(NEW), self.package('pacutils', pactrans=True))
        self.publish(self.package('unrelated'), repo='extra')
        for provider in (False, True):
            with self.subTest(provider=provider):
                if provider:
                    self.publish(self.package('alternate', 'provides = pacutils', pactrans=True), repo='extra')
                    plan = self.command('/usr/bin/pacman', '-Sp', '--print-format', '%r/%n', 'extra/pacutils')
                    self.assertEqual('extra/alternate', plan.stdout.strip())
                self.log.write_text('')
                result = self.direct_hook(check=False)
                self.assertNotEqual(0, result.returncode)
                self.assertEqual('', (self.home / 'calls').read_text())
                self.assertEqual({OLD}, self.inventory())
                self.assertNotIn('[ALPM] transaction started', self.log.read_text())

    def test_failed_or_incomplete_helper_install_never_runs_transition(self):
        self.publish(self.package(NEW))
        self.install(self.package(OLD))
        for metadata, expected in [(['depend = missing'], {OLD}), ([], {OLD, 'pacutils'})]:
            with self.subTest(metadata=metadata):
                self.publish(self.package('pacutils', *metadata), repo='extra')
                calls = self.home / 'calls'
                calls.write_text('')
                self.assertNotEqual(0, self.direct_hook(check=False).returncode)
                self.assertEqual(['/usr/bin/pacman -S --needed --noconfirm extra/pacutils'], calls.read_text().splitlines())
                self.assertEqual(expected, self.inventory())

    def test_wrong_owner_cannot_supply_the_helper(self):
        self.publish(self.package(NEW))
        self.install(self.package(OLD), self.package('pacutils'), self.package('alternate', pactrans=True))
        self.assertNotEqual(0, self.direct_hook(check=False).returncode)
        self.assertEqual('', (self.home / 'calls').read_text())
        self.assertEqual({OLD, 'pacutils', 'alternate'}, self.inventory())

    def test_owned_helper_must_be_a_regular_executable_at_the_exact_path(self):
        self.publish(self.package(NEW))
        self.install(self.package(OLD), self.package('pacutils', pactrans=True))
        helper = self.bin / 'pactrans'
        helper.rename(self.bin / 'elsewhere')
        for state in ('missing', 'symlink', 'not executable'):
            with self.subTest(state=state):
                if state == 'symlink':
                    helper.symlink_to('elsewhere')
                if state == 'not executable':
                    helper.unlink()
                    (self.bin / 'elsewhere').rename(helper)
                    helper.chmod(0o644)
                self.assertNotEqual(0, self.direct_hook(check=False).returncode)
                self.assertEqual('', (self.home / 'calls').read_text())
                self.assertEqual({OLD, 'pacutils'}, self.inventory())

    def test_local_database_failure_is_not_absence(self):
        self.install(self.package('unrelated'))
        (self.db / 'local/ALPM_DB_VERSION').write_text('0\n')
        result = self.chez('apply', check=False)
        self.assertNotEqual(0, result.returncode)
        self.assertIn('Cannot query', result.stderr)
        self.assertEqual('', (self.home / 'calls').read_text())

    def test_exact_cachyos_guard_and_hook_order(self):
        scripts = HOME_SOURCE / '.chezmoiscripts'
        self.assertLess('run_once_after_00install-backends.sh.tmpl', HOOK)
        self.assertLess(HOOK, 'run_once_after_01install-packages.sh.tmpl')
        self.assertTrue((scripts / HOOK).is_file())
        for osid, host, enabled in [('linux-cachyos', 'infinity', True), ('linux-cachyos', 'other', True),
                                    ('linux-cachyos', 'cachy-validation', True), ('linux-arch', 'cachy-validation', False),
                                    ('linux-cachyos-other', 'infinity', False), ('darwin', 'infinity', False)]:
            with self.subTest(osid=osid, host=host):
                self.data.update(osid=osid, chezmoi={'hostname': host, 'os': osid.split('-')[0]})
                rendered = self.chez('execute-template', '--file', self.scripts / HOOK).stdout
                self.assertEqual(enabled, bool(rendered.strip()))
                if enabled:
                    self.command('bash', '-n', stdin=rendered)
