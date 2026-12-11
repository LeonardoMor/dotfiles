"""Exercise only the package boundary; no network, credentials, or host package state."""
import filecmp
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from test_cachyos_reproducibility import sandbox_command, write_fixture_utils


class GenvRuntimeTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.home = self.root / 'home'
        self.bin = self.root / 'bin'
        self.bin.mkdir()
        self.home.mkdir()
        (self.root / 'etc').mkdir()
        (self.root / 'etc/os-release').write_text('ID=cachyos\nID_LIKE=arch\n')
        self.log = self.root / 'calls'
        self.log.touch()
        self.env = {'HOME': str(self.home), 'PATH': str(self.bin), 'LOG': str(self.log),
                    'OP_SESSION': 'test-only-secret', 'OP_SESSION_fixture': 'test-only-secret',
                    'OP_CONNECT_TOKEN': 'test-only-secret', 'OP_SERVICE_ACCOUNT_TOKEN': 'test-only-secret'}
        for name in ('bash', 'sh', 'env', 'uname', 'realpath', 'python'):
            (self.bin / name).symlink_to('/usr/bin/' + name)
        (self.bin / 'cachyos-rate-mirrors').symlink_to('/usr/bin/true')
        self.stub('sudo', '[[ $# == 1 && $1 == cachyos-rate-mirrors ]] || exit 17\nexec "$@"')
        self.genv = os.environ.get('GENV_BIN', '')
        if not self.genv:
            self.skipTest('GENV_BIN (real GENV 4.7.6) required')
        shutil.copy2(self.genv, self.bin / 'genv')

    def stub(self, name, body):
        path = self.bin / name
        path.write_text('#!/bin/bash\n'
                        '[[ ! ${OP_SESSION+x}${!OP_SESSION_@}${OP_CONNECT_TOKEN+x}${OP_SERVICE_ACCOUNT_TOKEN+x} ]] || exit 91\n'
                        f'printf "%s\\n" "{name} $*" >>"$LOG"\n' + body + '\n')
        path.chmod(0o755)

    def invoke(self, *args):
        cmd = sandbox_command(self.root, list(args), self.env)
        result = subprocess.run(cmd, input='fixture-stdin\n', text=True, capture_output=True, timeout=60)
        self.assertNotIn('test-only-secret', result.stdout + result.stderr)
        return result

    def test_smoke_bootstrap_only_installs_required_prerequisites(self):
        (self.bin / 'uname').unlink()
        self.stub('uname', 'if [[ $1 == -n ]]; then echo "$FIXTURE_HOST"; else exec /usr/bin/uname "$@"; fi')
        self.stub('paru', 'exit 17')  # Stop before any subsequent install or authentication.
        for host in ('cachy-validation', 'cachy-validation.local'):
            with self.subTest(host=host):
                self.env['FIXTURE_HOST'] = host
                self.log.write_text('')
                result = self.invoke('/bin/bash', '/repo/.bootstrap/bootstrap.sh')
                self.assertIn('Failed to install bootstrap prerequisites', result.stderr)
                argv, = [line.split() for line in self.log.read_text().splitlines() if line.startswith('paru ')]
                names = {arg for arg in argv[1:] if not arg.startswith('-')}
                self.assertEqual(names, {'1password-cli', 'chezmoi', 'curl', 'git'} if host == 'cachy-validation'
                                 else {'1password', '1password-cli', 'chezmoi', 'curl', 'nvm', 'python-pipx', 'uv'})

    def test_bootstrap_aborts_before_install_if_mirror_ranking_is_unavailable_or_fails(self):
        ranker = self.bin / 'cachyos-rate-mirrors'
        ranker.unlink()
        for missing in (True, False):
            with self.subTest(missing=missing):
                if not missing:
                    ranker.symlink_to('/usr/bin/false')
                self.log.write_text('')
                result = self.invoke('/bin/bash', '/repo/.bootstrap/bootstrap.sh')
                self.assertNotEqual(0, result.returncode)
                self.assertIn('cachyos-rate-mirrors is required' if missing else 'cachyos-rate-mirrors failed', result.stderr)
                self.assertEqual([] if missing else ['sudo cachyos-rate-mirrors'], self.log.read_text().splitlines())

    def test_unsupported_architecture_is_rejected_before_mirror_ranking(self):
        (self.bin / 'uname').unlink()
        self.stub('uname', 'echo aarch64')
        result = self.invoke('/bin/bash', '/repo/.bootstrap/bootstrap.sh')
        self.assertNotEqual(0, result.returncode)
        self.assertIn('requires x86_64', result.stderr)
        self.assertEqual(['uname -m'], self.log.read_text().splitlines())

    def test_early_sysupgrades_preserve_unrelated_packages(self):
        if not all(shutil.which(tool) for tool in ('paru', 'pacman', 'repo-add', 'bsdtar')):
            self.skipTest('requires native Arch package tools')

        def native(*args, check=True):
            cmd = sandbox_command(self.root, ['--unshare-user', '--uid', '0', '--gid', '0', *args],
                                  {'HOME': str(self.home), 'PATH': '/usr/bin', 'LC_ALL': 'C', 'TMPDIR': str(self.root)})
            result = subprocess.run(cmd, stdin=subprocess.DEVNULL, text=True, capture_output=True, timeout=30)
            if check:
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            return result

        def package(name, version='1-1', metadata=''):
            (self.root / '.PKGINFO').write_text(f'pkgname = {name}\npkgver = {version}\narch = any\n'
                                                f'pkgdesc = fixture\nsize = 0\nbuilddate = 1\n{metadata}')
            path = self.root / f'{name}-{version}-any.pkg.tar'
            native('bsdtar', '-cf', path, '-C', self.root, '.PKGINFO')
            return path

        db = self.root / 'db'
        cache = self.root / 'cache'
        cache.mkdir()
        (self.root / 'etc/paru.conf').write_text('[bin]\nSudo = /usr/bin/env\n')  # Already root in the namespace.
        (self.root / 'etc/pacman.conf').write_text(
            f'[options]\nArchitecture = auto\nSigLevel = Never\nRootDir = {self.root}\nDBPath = {db}\n'
            f'CacheDir = {cache}\nLogFile = {self.root}/pacman.log\nDisableSandbox\n'
            f'[fixture]\nServer = file://{self.root}\n[base]\nServer = file://{self.root}\n')
        smoke = ('1password-cli', 'chezmoi', 'curl', 'git')
        legacy, blocker, old = (package(n) for n in ('legacy', 'blocker', 'updatable'))
        native('repo-add', self.root / 'base.db.tar.gz', legacy, blocker)
        native('repo-add', self.root / 'fixture.db.tar.gz', package('successor', metadata='replaces = legacy\n'),
               package('updatable', '2-1'), *(package(n, metadata='conflict = blocker\n') for n in ('paru', *smoke)))

        for manager, targets in (('pacman', ('paru',)), ('paru', smoke)):
            if manager == 'paru':
                self.stub('paru', 'exit 17')
            self.log.write_text('')
            self.invoke('--unshare-uts', '--hostname', 'cachy-validation', '/bin/bash', '/repo/.bootstrap/bootstrap.sh')
            calls = self.log.read_text().splitlines()
            self.assertEqual(['sudo cachyos-rate-mirrors'], calls[:-1])
            call = calls[-1]
            argv = call.removeprefix('sudo ').split()
            self.assertEqual(manager, argv[0])
            for conflict in (False, True):
                with self.subTest(manager=manager, conflict=conflict):
                    db.mkdir()
                    native('pacman', '-Sy')  # Paru classifies repo targets before its early upgrade.
                    native('pacman', '-U', '--noconfirm', legacy, old, *([blocker] if conflict else []))
                    result = native(*argv, check=False)
                    output = result.stdout + result.stderr
                    self.assertIn('Synchronizing package databases', output)
                    self.assertIn('Replace legacy with fixture/successor?', output)
                    if conflict:
                        self.assertIn('Remove blocker?', output)
                        self.assertNotEqual(0, result.returncode, output)
                        expected = {'legacy 1-1', 'updatable 1-1', 'blocker 1-1'}
                    else:
                        self.assertEqual(0, result.returncode, output)
                        expected = {'legacy 1-1', 'updatable 2-1', *(f'{n} 1-1' for n in targets)}
                    self.assertEqual(expected, set(native('pacman', '-Q').stdout.splitlines()), output)
                shutil.rmtree(db)

    def test_bootstrap_verifies_postprocessed_genv_against_the_package_mtree(self):
        self.stub('paru', 'exit 0')
        self.stub('op', 'exit 92')
        self.stub('chezmoi', 'exit 1')  # Stop at the checkout check, before authentication.
        self.stub('pacman', 'exec /usr/bin/pacman --config /dev/null --root "${LOG%/*}" --dbpath "${LOG%/*}/db" "$@"')
        binary = self.bin / 'genv'
        debug = self.root / 'fixture-genv.debug'
        subprocess.run(['objcopy', '--only-keep-debug', binary, debug], check=True)
        subprocess.run(['strip', '--remove-section=.gnu_debuglink', binary], check=True)
        subprocess.run(['objcopy', f'--add-gnu-debuglink={debug}', binary], check=True)
        self.assertFalse(filecmp.cmp(self.genv, binary, shallow=False))
        package = self.root / 'db/local/genv-bin-4.7.6-1'
        package.mkdir(parents=True)
        (package.parent / 'ALPM_DB_VERSION').write_text('9\n')
        (package / 'desc').write_text('%NAME%\ngenv-bin\n\n%VERSION%\n4.7.6-1\n\n')
        (package / 'files').write_text('%FILES%\nbin/genv\n\n')
        mtree = package / 'mtree'
        subprocess.run(['bsdtar', '-czf', mtree, '--format=mtree', '--options',
                        '!all,type,uid,gid,mode,time,size,sha256', '-C', self.root, 'bin/genv'], check=True)
        boot = ('/bin/bash', '-x', '/repo/.bootstrap/bootstrap.sh')
        result = self.invoke(*boot)
        self.assertIn('Cannot locate Chezmoi working tree', result.stderr)
        lines = self.log.read_text().splitlines()
        self.assertTrue(any('python-pipx' in line and 'uv' in line.split() for line in lines))

        st = binary.stat()
        with binary.open('r+b') as elf:
            elf.seek(-1, os.SEEK_END)
            byte = elf.read(1)[0]
            elf.seek(-1, os.SEEK_END)
            elf.write(bytes([byte ^ 1]))
        os.utime(binary, ns=(st.st_atime_ns, st.st_mtime_ns))
        for missing_mtree in (False, True):
            with self.subTest(missing_mtree=missing_mtree):
                if missing_mtree:
                    mtree.unlink()
                self.log.write_text('')
                result = self.invoke(*boot)
                self.assertNotEqual(0, result.returncode)
                self.assertIn('no mtree file' if missing_mtree else 'SHA256 checksum mismatch', result.stderr)
                self.assertNotIn(f'{binary} version', result.stderr)
                self.assertNotRegex(self.log.read_text(), r'(?m)^(op|chezmoi) ')
        shadow = self.root / 'shadow'
        shadow.mkdir()
        (shadow / 'genv').symlink_to('/usr/bin/false')
        self.env['PATH'] = f'{shadow}:{self.bin}'
        result = self.invoke('/bin/bash', '/repo/.bootstrap/bootstrap.sh')
        self.assertNotEqual(0, result.returncode)
        self.assertNotIn('Cannot locate Chezmoi working tree', result.stderr)
        self.assertIn('Expected genv-bin 4.7.6-1 to own', result.stderr)

    def test_real_package_hook_guards_plan_and_checks_native_inventory(self):
        import re

        chezmoi = os.environ.get('CHEZMOI_BIN')
        if not chezmoi:
            self.skipTest('CHEZMOI_BIN required')
        shutil.copy2(chezmoi, self.bin / 'chezmoi')
        settings = self.root / 'chezmoi.toml'
        settings.write_text('[data]\nosid="linux-cachyos"\n')
        render = self.invoke('chezmoi', '--config', str(settings), '--source', '/repo/home', 'execute-template',
                             '--file', '/repo/home/.chezmoiscripts/run_once_after_01install-packages.sh.tmpl')
        self.assertEqual(0, render.returncode, render.stderr)
        script = self.root / 'packages.sh'
        script.write_text(render.stdout)
        write_fixture_utils(self.home)
        source = self.root / 'mutable source'
        (source / 'modules').mkdir(parents=True)
        config = self.home / '.config/genv'
        config.mkdir(parents=True)
        (config / 'genv.json').symlink_to(source / 'genv.json')
        (source / 'genv.json').write_text(json.dumps({'schemaVersion': '10',
            'modules': {m: f'modules/{m}.json' for m in ('all', 'cachyos')},
            'targets': {'arch': {'useModules': ['all', 'cachyos']}}}))
        for module, packages in [('all', [('scoped', 'npm'), ('vdf2json', 'pipx'), ('libtmux-mcp', 'uv')]),
                                 ('cachyos', [('git', 'paru')])]:
            rows = [dict(id=p, prefer=m, **({'managers': {'npm': '@fission-ai/openspec'}} if p == 'scoped' else {}))
                    for p, m in packages]
            (source / f'modules/{module}.json').write_text(json.dumps({'schemaVersion': '10', 'defaults': {'packages': rows}}))
        self.env['XDG_STATE_HOME'] = str(self.home / 'state')
        prefix = self.home / '.nvm/versions/node/v24.24.0'
        (prefix / 'bin').mkdir(parents=True)
        (self.home / '.profile').write_text(f'export NVM_BIN="{prefix}/bin"\nexport PATH="$NVM_BIN:$PATH"\n')
        self.stub('pacman', '''case "$*" in
           '-Qq'|'-Qqe'|'-Q') echo qq-git; [[ ! -e $HOME/git ]] || echo "${NATIVE_GIT:-git}";;
           '-Q genv-bin') echo 'genv-bin 4.7.6-1';; "-Qqo ${LOG%/*}/bin/genv") echo genv-bin;; *) exit 2;; esac''')
        self.stub('paru', '''case "$*" in '-S --noconfirm git')
            [[ ! $FAIL_PARU ]] || exit 42
            read -r line && [[ $line == fixture-stdin ]] && : >"$HOME/git";;
            '-Q git') [[ -e $HOME/git ]] && echo 'git 1';; *) exit 2;; esac''')
        self.stub('node', 'echo "${NODE_VERSION:-v24.24.0}"')
        self.stub('npm', '''case "$*" in
            'prefix -g'|'prefix --global') echo "${NVM_BIN%/bin}";;
            list*) echo '{"dependencies":{"@fission-ai/openspec":{"version":"1"}}}';; *) exit 2;; esac''')
        for name in ('node', 'npm'):
            (prefix / 'bin' / name).symlink_to(self.bin / name)
        self.stub('pipx', '''case "$*" in 'list --short') echo 'vdf2json 1';; 'list --json')
            echo '{"venvs":{"vdf2json":{"metadata":{"main_package":{"package":"vdf2json","package_version":"1"}}}}}';; *) exit 2;; esac''')
        self.stub('uv', '''case "$*" in 'tool dir') echo "$HOME/tools";; 'tool list'*) echo 'libtmux-mcp v1';; *) exit 2;; esac''')
        entry = self.home / 'tools/libtmux-mcp/bin/libtmux-mcp'
        entry.parent.mkdir(parents=True)
        entry.symlink_to('/usr/bin/true')
        (self.bin / 'libtmux-mcp').symlink_to(entry)
        originals = {p: p.read_bytes() for p in source.rglob('*.json')}
        for version in ('v20.20.2', 'v22.22.2', 'v24.14.99', 'v25.0.0', 'v26.0.0'):
            with self.subTest(version=version):
                self.log.write_text('')
                self.env['NODE_VERSION'] = version
                incompatible = self.invoke('bash', str(script))
                self.assertEqual(1, incompatible.returncode, incompatible.stderr)
                self.assertIn('Node', incompatible.stderr)
                self.assertNotIn('paru -S --noconfirm git', self.log.read_text().splitlines())
        self.env['NODE_VERSION'] = 'v24.15.0'
        lock = self.home / 'state/genv/genv.lock.json'
        self.assertFalse(lock.parent.exists())
        self.env['FAIL_PARU'] = '1'
        interrupted = self.invoke('bash', str(script))
        self.assertEqual(1, interrupted.returncode, interrupted.stderr)
        self.assertIn('paru -S --noconfirm git', self.log.read_text().splitlines())
        partial = lock.read_bytes()
        self.assertTrue({'target', 'goos'}.isdisjoint(json.loads(partial)))
        del self.env['FAIL_PARU']
        self.log.write_text('')
        blocked = self.invoke('bash', str(script))
        self.assertEqual(1, blocked.returncode, blocked.stderr)
        self.assertIn('foreign lock refused: lock is missing target/goos metadata', blocked.stderr)
        self.assertIn('README', blocked.stderr)
        self.assertEqual(partial, lock.read_bytes())
        self.assertNotRegex(self.log.read_text(), r'(?m)^paru -[SR] ')

        readme = (Path(__file__).resolve().parents[1] / 'README.md').read_text()
        recovery = readme.partition('### Recover an interrupted first package install')[2].split('\n##', 1)[0]
        steps = re.findall(r'```bash\n(.*?)\n```', recovery, re.S)
        self.assertEqual(2, len(steps), 'Expected separate preview and preservation steps in the recovery instructions')
        for tool in ('mv', 'mktemp'):
            (self.bin / tool).symlink_to('/usr/bin/' + tool)
        reviewed = self.invoke('bash', '-ec', 'unset OP_SESSION "${!OP_SESSION_@}" OP_CONNECT_TOKEN OP_SERVICE_ACCOUNT_TOKEN\n'
                               'source "$HOME/.profile"\n' + steps[0] + '\n[[ -f $state/genv.lock.json ]]\n' + steps[1])
        self.assertEqual(0, reviewed.returncode, reviewed.stderr)
        plan = json.loads(reviewed.stdout)['data']
        self.assertEqual([('git', 'paru')], [(p['id'], p['manager']) for p in plan['toInstall']])
        self.assertEqual([], plan['toRemove'])
        self.assertFalse(lock.exists())
        self.assertNotRegex(self.log.read_text(), r'(?m)^paru -[SR] ')
        result = self.invoke('bash', '-x', str(script))
        self.assertEqual(0, result.returncode, result.stderr)
        saved, = lock.parent.parent.glob('genv.interrupted.*/original/genv.lock.json')
        self.assertEqual(partial, saved.read_bytes())
        data = json.loads(lock.read_text())
        self.assertEqual({'git', 'scoped', 'vdf2json', 'libtmux-mcp'}, {p['id'] for p in data['packages']})
        self.assertEqual(originals, {p: p.read_bytes() for p in source.rglob('*.json')})
        self.assertFalse((self.home / '.bashrc').exists())
        self.assertIn('paru -S --noconfirm git', self.log.read_text().splitlines())
        self.assertNotRegex(self.log.read_text(), r'(?m)^(?:paru|pacman) -R|^(?:npm|pipx|uv tool) uninstall ')
        self.log.write_text('')
        result = self.invoke('bash', str(script))
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertNotIn('paru -S --noconfirm git', self.log.read_text().splitlines())
        self.env['NATIVE_GIT'] = 'qq-git'
        result = self.invoke('bash', str(script))
        self.assertNotEqual(0, result.returncode)
        self.assertIn('paru:git', result.stderr)
        del self.env['NATIVE_GIT']
        for altered in ([*data['packages'], dict(id='extra', pkgName='extra', manager='paru')],
                        [{**p, 'manager': 'pacman'} if p['id'] == 'git' else p for p in data['packages']],
                        [{**p, 'pkgName': 'qq-git'} if p['id'] == 'git' else p for p in data['packages']]):
            lock.write_text(json.dumps({**data, 'packages': altered}))
            before = lock.read_bytes()
            self.log.write_text('')
            result = self.invoke('bash', str(script))
            self.assertNotEqual(0, result.returncode)
            self.assertEqual(before, lock.read_bytes())
            self.assertNotRegex(self.log.read_text(), r'(?m)^paru -[SR] ')
