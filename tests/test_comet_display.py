import json
from pathlib import Path
import runpy
import subprocess
import tempfile
import unittest


HOME = Path(__file__).resolve().parents[1] / 'home'


def render(path, hostname='infinity', platform='linux'):
    data = {'chezmoi': {'hostname': hostname, 'os': platform}, 'monitorProfile': 'alienware'}
    with tempfile.TemporaryDirectory() as source:
        return subprocess.check_output([
            'chezmoi', '--config', '/dev/null', '--config-format', 'toml', '--source', source,
            '--persistent-state', str(Path(source) / 'state'), '--override-data', json.dumps(data),
            'execute-template', '--file', str(HOME / path),
        ], text=True)


class CometDisplayTests(unittest.TestCase):
    def test_gamescope_prefers_direct_display_over_4k_capture(self):
        with tempfile.TemporaryDirectory() as directory:
            shim = Path(directory) / 'gamescope'
            shim.write_text(render('dot_local/libexec/gamescope-session/executable_gamescope.tmpl'))
            select = runpy.run_path(str(shim))['select_mode']
        hdmi = '1 2 connected HDMI-A-1 0x0 1 1\n #0 3840x2160 30 3840 0 0 0 2160 0\n'
        dp = ('3 4 connected DP-3 0x0 2 1\n #0 2560x1440 60 2560 0 0 0 1440 0\n'
              ' #1 2560x1440 280 2560 0 0 0 1440 0\n')
        with tempfile.TemporaryDirectory() as directory:
            drm = Path(directory)
            edid = drm / 'card2-HDMI-A-1/edid'
            edid.parent.mkdir()
            (edid.parent / 'connector_id').write_text('1\n')
            edid.write_bytes(bytes(54) + b'\0\0\0\xfc\0ROG PG248Q\n  ' + bytes(56))
            self.assertEqual(select(hdmi + dp, drm), ('DP-3', 2560, 1440, 280))
            self.assertEqual(select(hdmi, drm), ('HDMI-A-1', 3840, 2160, 30))
            self.assertEqual(select(hdmi.replace('1 2 connected', '9 2 connected') + dp, drm)[0], 'HDMI-A-1')
            edid.write_bytes(edid.read_bytes().replace(b'ROG PG248Q', b'LivingRoom'))
            self.assertEqual(select(hdmi + dp.replace('DP-3', 'DP-5'), drm)[0], 'HDMI-A-1')
            edid.unlink()
            self.assertEqual(select(hdmi + dp, drm)[0], 'HDMI-A-1')

    def test_display_bindings_and_host_guard(self):
        binds = 'dot_config/hypr/exact_custom/binds.lua.tmpl'
        config = render(binds)
        for key, mode in [('K', 'kvm'), ('D', 'dp')]:
            self.assertIn(f"'SUPER + ALT + {key}', hl.dsp.exec_cmd('~/bin/switch-display --{mode}')", config)
        for host, os in [('other', 'linux'), ('infinity', 'darwin')]:
            self.assertNotIn('switch-display', render(binds, host, os))
            self.assertEqual(render('exact_bin/executable_switch-display.tmpl', host, os), '')

    def test_switch_over_ssh(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            bin_dir = home / 'bin'
            bin_dir.mkdir()
            (bin_dir / 'utils.sh').write_text(render('.chezmoitemplates/utils'))
            script = bin_dir / 'switch-display'
            script.write_text(render('exact_bin/executable_switch-display.tmpl'))
            log = home / 'calls'
            log.touch()
            for name, body in [('ddcutil', 'exit "$DDC_STATUS"'), ('hyprctl', r"""
case $* in
    'instances -j') echo '[{"instance":"testing"}]' ;;
    '-i testing -j monitors all')
        if [[ -f $HOME/done ]]; then
            printf '%s\n' "$AFTER"
        elif [[ -f $HOME/enabled ]]; then
            printf '%s\n' "$BOTH"
        else
            printf '%s\n' "$BEFORE"
        fi ;;
    '-i testing eval '*)
        if [[ $* == *'disabled = true'* ]]; then
            touch "$HOME/done"
        elif [[ $* == *'disabled = false'* ]]; then
            touch "$HOME/enabled"
        fi
        echo ok ;;
    *) exit 1 ;;
esac""")]:
                stub = bin_dir / name
                stub.write_text('#!/usr/bin/env bash\necho "${0##*/} $*" >> "$HOME/calls"\n' + body)
                stub.chmod(0o755)
            dp = dict(name='DP-3', make='Dell Inc.', model='AW2725D', disabled=False)
            hdmi = dict(name='HDMI-A-1', make='ASUSTek COMPUTER INC', model='ROG PG248Q', disabled=False)

            def invoke(*args, before=(dp, hdmi), after=(), ddc=0):
                log.write_text('')
                (home / 'done').unlink(missing_ok=True)
                (home / 'enabled').unlink(missing_ok=True)
                return subprocess.run(['bash', script, *args], text=True, capture_output=True, timeout=8, env={
                    'PATH': f'{bin_dir}:/usr/bin', 'HOME': directory, 'DDC_STATUS': str(ddc),
                    'BEFORE': json.dumps(before), 'BOTH': json.dumps([dp, hdmi]), 'AFTER': json.dumps(after),
                })

            self.assertIn('--kvm', invoke('--help').stdout)
            for args in [(), ('--dp', '--kvm'), ('--help', '--dp'), ('--bad',)]:
                self.assertEqual(invoke(*args).returncode, 2)
                self.assertEqual(log.read_text(), '')
            self.assertEqual(invoke('--kvm', before=[dp, dict(hdmi, model='TV')]).returncode, 1)
            self.assertNotIn(' eval ', log.read_text())
            self.assertEqual(invoke('--kvm', ddc=1).returncode, 1)
            self.assertNotIn('disabled = true', log.read_text())
            for flag, value, target, source in [('--kvm', '0x12', hdmi, dp), ('--dp', '0x0f', dp, hdmi)]:
                result = invoke(flag, before=[source, dict(target, disabled=True)], after=[target, dict(source, disabled=True)])
                self.assertEqual(result.returncode, 0, result.stderr)
                calls = log.read_text()
                self.assertLess(calls.index('disabled = false'), calls.index('setvcp 60 ' + value))
                self.assertLess(calls.index('setvcp 60 ' + value), calls.index('disabled = true'))
                self.assertIn('hl.dsp.workspace.move', calls)
