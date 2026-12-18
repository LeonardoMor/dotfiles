import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from test_cachyos_reproducibility import HOME_SOURCE, sandbox_command, write_fixture_utils


class FirstBootConfig(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        write_fixture_utils(self.root)

    def render(self, file, host='fresh', osid='linux-cachyos', platform='linux'):
        data = {'chezmoi': {'hostname': host, 'os': platform, 'homeDir': '/home/test user',
                            'osRelease': {'name': 'CachyOS'}}, 'osid': osid}
        return subprocess.check_output([
            os.getenv('CHEZMOI_BIN', 'chezmoi'), '--config', '/dev/null', '--config-format', 'toml',
            '--source', str(self.root), '--persistent-state', str(self.root / 'state'),
            '--override-data', json.dumps(data), 'execute-template', '--file', str(HOME_SOURCE / file),
        ], env={'HOME': str(self.root), 'PATH': os.environ['PATH']}, text=True)

    def run_shell(self, script, fail_at='', effective='passwordauthentication no\nkbdinteractiveauthentication no'):
        # sudo only records arguments, even inside the isolated mount/network namespace.
        stub = '''sudo() {
    printf '%s\\n' "$*" >> "$HOME/calls"
    case $1 in
        mktemp) printf '%s\\n' fixture-candidate ;;
        sshd) [[ $2 != -T ]] || printf '%s\\n' "$EFFECTIVE" ;;
    esac
    [[ $* != "$FAIL_AT" ]] || return 42
}
'''
        log = self.root / 'calls'
        log.unlink(missing_ok=True)
        result = subprocess.run(sandbox_command(self.root, ['/usr/bin/bash'], {
            'HOME': str(self.root), 'PATH': '/usr/bin', 'FAIL_AT': fail_at, 'EFFECTIVE': effective,
        }), input=stub + script, text=True, capture_output=True)
        return result.returncode, log.read_text().splitlines()

    def test_host_keys_before_validation_and_no_publish_on_failure(self):
        file = '.chezmoiscripts/run_once_after_95ssh-access.sh.tmpl'
        script = self.render(file)
        rc, calls = self.run_shell(script)
        self.assertEqual(rc, 0)
        self.assertIn('ssh-keygen -A', calls)
        self.assertLess(calls.index('ssh-keygen -A'), calls.index('sshd -t -f fixture-candidate'))
        rc, calls = self.run_shell(script, 'ssh-keygen -A')
        self.assertNotEqual(rc, 0)
        self.assertFalse(any(c.startswith(('sshd ', 'mv ', 'systemctl ')) for c in calls))
        for platform, osid in [('linux', 'linux-arch'), ('darwin', 'darwin')]:
            self.assertNotIn('ssh-keygen', self.render(file, osid=osid, platform=platform))

    def test_ssh_requires_both_disabled_settings_before_publication(self):
        script = self.render('.chezmoiscripts/run_once_after_95ssh-access.sh.tmpl')
        valid = 'PasswordAuthentication no\nKbdInteractiveAuthentication no'
        inspect = 'sshd -T -f fixture-candidate'
        publish = 'mv fixture-candidate /etc/ssh/sshd_config'
        for output in (valid, valid.lower()):
            with self.subTest(output=output):
                rc, calls = self.run_shell(script, effective=output)
                self.assertEqual(rc, 0)
                self.assertLess(calls.index(inspect), calls.index(publish))

        for output, failure in (
            ('PasswordAuthentication yes\nKbdInteractiveAuthentication no', ''),
            ('PasswordAuthentication no\nKbdInteractiveAuthentication yes', ''),
            ('PasswordAuthentication no', ''), ('KbdInteractiveAuthentication no', ''),
            ('', ''), ('Not' + valid, ''), (valid + ' extra', ''), (valid, inspect),
        ):
            with self.subTest(output=output, failure=failure):
                rc, calls = self.run_shell(script, fail_at=failure, effective=output)
                self.assertNotEqual(rc, 0)
                self.assertIn(inspect, calls)
                self.assertFalse(any(c.startswith(('mv ', 'systemctl ')) for c in calls))
                self.assertIn('rm -f fixture-candidate', calls)

    def test_firewall_is_enabled_at_boot_only_after_rules_succeed(self):
        file = '.chezmoiscripts/linux/run_once_after_05enable-firewall.sh.tmpl'
        script = self.render(file)
        enable = 'systemctl enable --now ufw.service'
        rc, calls = self.run_shell(script)
        self.assertEqual(rc, 0)
        self.assertIn(enable, calls)
        self.assertLess(calls.index('ufw enable'), calls.index(enable))
        rc, calls = self.run_shell(script, 'ufw allow 22/tcp comment SSH')
        self.assertNotEqual(rc, 0)
        self.assertNotIn(enable, calls)
        self.assertNotEqual(self.run_shell(script, enable)[0], 0)
        self.assertFalse(self.render(file, osid='linux-arch').strip())

    def test_qmk_rules_are_pinned_and_installed_only_if_absent(self):
        import hashlib

        hook = '.chezmoiscripts/linux/run_once_after_04set-qmk-devrules.sh.tmpl'
        asset = '.chezmoitemplates/qmk/50-qmk.rules'
        digest = '07bc92419d44862d6be491b9d7c2d78480800035b91fb8cd428a348b7e13aa70'
        self.assertTrue((HOME_SOURCE / hook).is_file(), 'missing offline QMK installer')
        for platform, osid in [('linux', 'linux-arch'), ('darwin', 'darwin')]:
            self.assertFalse(self.render(hook, osid=osid, platform=platform).strip())
        with self.assertRaises(subprocess.CalledProcessError):
            self.render(hook)
        source = self.root / asset
        source.parent.mkdir(parents=True)
        source.write_text('unreviewed rule\n')
        with self.assertRaises(subprocess.CalledProcessError):
            self.render(hook)
        shutil.copyfile(HOME_SOURCE / asset, source)
        script = self.render(hook)
        target = self.root / 'etc/udev/rules.d/50-qmk.rules'
        target.parent.mkdir(parents=True)
        log = self.root / 'calls'

        def run(fail=''):
            log.write_text('')
            stub = '''sudo() {
    printf '%s\\n' "$1" >> "$HOME/calls"
    case $1 in mktemp|install|ln|rm) ;; *) return 99 ;; esac
    [[ $1 != "$FAIL" ]] || return 42
    if [[ $1 == ln && $FAIL == race ]]; then printf 'local rule' > "${@: -1}"; fi
    command "$@"
}
udevadm() { printf 'unexpected udevadm\\n' >> "$HOME/calls"; return 99; }
'''
            return subprocess.run(sandbox_command(self.root, ['/usr/bin/bash'], {
                'HOME': str(self.root), 'PATH': '/usr/bin', 'FAIL': fail,
            }), input=stub + script, text=True, capture_output=True)

        for command in ('mktemp', 'install', 'ln'):
            self.assertNotEqual(run(command).returncode, 0, command)
            self.assertEqual(list(target.parent.iterdir()), [])
        self.assertNotEqual(run('race').returncode, 0)
        self.assertEqual(target.read_text(), 'local rule')
        target.unlink()
        result = run()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(log.read_text().splitlines(), ['mktemp', 'install', 'ln', 'rm'])
        self.assertEqual(hashlib.sha256(target.read_bytes()).hexdigest(), digest)
        self.assertEqual(target.stat().st_mode & 0o777, 0o644)
        self.assertEqual(run().returncode, 0)
        self.assertEqual(log.read_text(), '')
        target.write_text('local rule\n')
        self.assertNotEqual(run().returncode, 0)
        self.assertEqual(target.read_text(), 'local rule\n')
        target.unlink()
        target.symlink_to('absent')
        self.assertNotEqual(run().returncode, 0)
        self.assertEqual(os.readlink(target), 'absent')
        self.assertFalse((target.parent / 'absent').exists())

    @unittest.skipUnless(shutil.which('lua'), 'Lua 5.2+ required to exercise Hyprland module loading')
    def test_authored_modules_load_with_missing_or_partial_dms_state(self):
        config = HOME_SOURCE / 'dot_config/hypr/hyprland.lua'
        dms = ['dms.' + name for name in ('colors', 'outputs', 'layout', 'cursor', 'binds', 'binds-user', 'windowrules')]
        custom = ['custom.binds', 'custom.rules']
        def module(name):
            return self.root.joinpath(*name.split('.')).with_suffix('.lua')
        def evaluate():
            return subprocess.run(['lua', '-'], cwd=self.root, env={'HOME': str(self.root), 'PATH': os.environ['PATH']},
                                  text=True, capture_output=True, input="package.path = './?.lua'; "
                                  "hl = setmetatable({}, {__index = function() return function() end end})\n" + config.read_text())
        for present in ([], dms[::2], dms):
            for name in present + custom:
                file = module(name)
                file.parent.mkdir(exist_ok=True)
                file.write_text(f'print("{name}")')
            result = evaluate()
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.splitlines(), present + custom)
        module(dms[0]).write_text('error("broken module")')
        self.assertIn('broken module', evaluate().stderr)
        module(dms[0]).unlink()
        module(custom[0]).unlink()
        self.assertNotEqual(evaluate().returncode, 0)

    def test_layout_binding_targets_only_the_main_keyboard_on_linux(self):
        file = 'exact_bin/executable_switch-layout.tmpl'
        binds = (HOME_SOURCE / 'dot_config/hypr/exact_custom/binds.lua').read_text()
        self.assertIn("'CTRL + ALT + space', hl.dsp.exec_cmd('switch-layout')", binds)
        for host, osid in [('fresh', 'linux-cachyos'), ('infinity', 'linux-cachyos'), ('other', 'linux-arch')]:
            script = self.render(file, host, osid)
            result = subprocess.run(['/usr/bin/bash'], env={'HOME': str(self.root), 'PATH': '/nonexistent'},
                                    input='hyprctl() { printf "%s\\n" "$*"; return 7; }\n' + script,
                                    text=True, capture_output=True)
            self.assertEqual(result.stdout.splitlines(), ['switchxkblayout current next'])
            self.assertEqual(result.returncode, 7)
        self.assertFalse(self.render(file, 'infinity', 'darwin', 'darwin').strip())

    def test_mangohud_targets_the_users_home_and_only_infinitys_gpu(self):
        file = 'dot_config/MangoHud/MangoHud.conf.tmpl'
        for host, platform in [('generic', 'linux'), ('infinity', 'linux'), ('infinity', 'darwin')]:
            lines = self.render(file, host, platform=platform).splitlines()
            self.assertEqual([l for l in lines if l.startswith('output_folder=')], ['output_folder=/home/test user'])
            self.assertEqual([l for l in lines if l.startswith('pci_dev=')],
                             ['pci_dev=0:01:00.0'] if (host, platform) == ('infinity', 'linux') else [])
