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

    def test_scopebuddy_wayland_monitor(self):
        config = HOME / 'dot_config/scopebuddy'
        probe = '''
            hyprctl() { [[ $* == '-j monitors' && -n $outputs ]] && printf '%s' "$outputs"; }
            source "$1"
            printenv WAYLANDDRV_PRIMARY_MONITOR || true
        '''
        panel = dict(name='eDP-1', disabled=False, dpmsStatus=True, hardwareDetails={'backend': 'drm'})
        dp = dict(panel, name='DP-5')
        hdmi = dict(panel, name='HDMI-A-1')
        for outputs, gaming, overrides, expected in [
            ([panel, dict(hdmi, disabled=True), dp], '0', {}, 'DP-5\n'),
            ([dict(dp, dpmsStatus=False), hdmi, dict(dp, name='DP-3')], '0', {}, 'HDMI-A-1\n'),
            ([panel, dict(dp, name='HEADLESS-1', hardwareDetails={'backend': 'headless'})], '0', {}, ''),
            ([dp], '1', {}, ''),
            ([dp], '0', {'WAYLANDDRV_PRIMARY_MONITOR': 'DP-9'}, 'DP-9\n'),
            ([dp], '0', {'PROTON_WAYLAND_MONITOR': 'DP-9'}, ''),
            ([dp], '0', {'WAYLANDDRV_PRIMARY_MONITOR': ''}, '\n'),
            ([dp], '0', {'PROTON_WAYLAND_MONITOR': ''}, ''),
            (None, '0', {}, ''),
        ]:
            with self.subTest(outputs=outputs, gaming=gaming):
                entry = 'gamemode.conf' if gaming == '1' else 'noscope.conf'
                env = {'outputs': json.dumps(outputs) if outputs is not None else '',
                       'SCB_GAMEMODE': gaming, 'SCB_CONFIGDIR': str(config), **overrides}
                result = subprocess.check_output(['bash', '-eo', 'pipefail', '-c', probe, 'bash', config / entry],
                                                 env=env, text=True)
                self.assertEqual(result, expected)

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
            for name, body in [('logger', 'exit 0'), ('notify-send', 'exit 0'), ('sleep', 'exit 0'), ('ddcutil', r"""
case $* in
    '--model AW2725D --noverify setvcp 60 '*)
        if [[ $RACE == busy && ! -f $HOME/retried ]]; then
            touch "$HOME/retried"
            exit 1
        fi
        (( DDC_STATUS == 0 )) || exit "$DDC_STATUS"
        printf '%s' "${6}" > "$HOME/input" ;;
    '--model AW2725D getvcp 60')
        value=$READBACK
        if [[ -z $value ]]; then
            [[ -f $HOME/input ]] || exit 1
            value=$(<"$HOME/input")
        fi
        printf 'VCP code 0x60 (Input Source): input (sl=%s)\n' "$value" ;;
    *) exit 1 ;;
esac"""), ('hyprctl', r"""
case $* in
    'instances -j') echo '[{"instance":"testing"}]' ;;
    '-i testing -j monitors all')
        if [[ -f $HOME/done ]]; then
            printf '%s\n' "$AFTER"
            if [[ $RACE == rebound && ! -f $HOME/retried ]]; then
                mv "$HOME/done" "$HOME/retried"
            elif [[ $RACE == disconnect && ! -f $HOME/retried ]]; then
                printf '0x0f' > "$HOME/input"
                touch "$HOME/retried"
            fi
        elif [[ $RACE == reconnect && -f $HOME/input && ! -f $HOME/retried ]]; then
            touch "$HOME/retried"
            echo '[]'
        elif [[ -f $HOME/enabled ]]; then
            printf '%s\n' "$BOTH"
        else
            printf '%s\n' "$BEFORE"
        fi ;;
    '-i testing eval '*)
        printf 'do\n%s\nend\n' "$4" >> "$HOME/actions.lua"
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

            def invoke(*args, before=(dp, hdmi), after=(), ddc=0, readback='', race=''):
                log.write_text('')
                (home / 'actions.lua').write_text('')
                (home / 'retried').unlink(missing_ok=True)
                (home / 'input').unlink(missing_ok=True)
                (home / 'done').unlink(missing_ok=True)
                (home / 'enabled').unlink(missing_ok=True)
                return subprocess.run(['bash', script, *args], text=True, capture_output=True, timeout=8, env={
                    'PATH': f'{bin_dir}:/usr/bin', 'HOME': directory, 'DDC_STATUS': str(ddc), 'READBACK': readback, 'RACE': race,
                    'BEFORE': json.dumps(before), 'BOTH': json.dumps([dp, hdmi]), 'AFTER': json.dumps(after),
                })

            self.assertIn('--kvm', invoke('--help').stdout)
            for args in [(), ('--dp', '--kvm'), ('--help', '--dp'), ('--bad',)]:
                self.assertEqual(invoke(*args).returncode, 2)
                self.assertEqual(log.read_text(), '')
            self.assertEqual(invoke('--kvm', before=[dp, dict(hdmi, model='TV')]).returncode, 1)
            self.assertNotIn(' eval ', log.read_text())
            state = [hdmi, dict(dp, disabled=True)]
            for value in ['0x0f', '0x120', 'unknown']:
                result = invoke('--kvm', after=state, readback=value)
                self.assertEqual(result.returncode, 1)
                self.assertIn('getvcp 60', log.read_text())
                self.assertNotIn('disabled = true', log.read_text())
                self.assertIn('logger -t switch-display', log.read_text())
                self.assertIn('notify-send -u critical', log.read_text())
            self.assertEqual(invoke('--kvm', ddc=1).returncode, 1)
            self.assertNotIn('disabled = true', log.read_text())
            for flag, value, target, source in [('--kvm', '0x12', hdmi, dp), ('--dp', '0x0f', dp, hdmi)]:
                result = invoke(flag, before=[source, dict(target, disabled=True)], after=[target, dict(source, disabled=True)])
                self.assertEqual(result.returncode, 0, result.stderr)
                calls = log.read_text()
                self.assertLess(calls.index("hl.env('INFINITY_DISPLAY', '')"), calls.index('disabled = false'))
                self.assertLess(calls.index('disabled = false'), calls.index('setvcp 60 ' + value))
                self.assertLess(calls.index('setvcp 60 ' + value), calls.index('disabled = true'))
                self.assertIn('hl.dsp.workspace.move', calls)

            for race in ['reconnect', 'rebound', 'busy']:
                result = invoke('--kvm', after=state, race=race)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn('complete output=HDMI-A-1', log.read_text())
                self.assertTrue((home / 'done').exists())
            result = invoke('--kvm', after=[dp], race='disconnect')
            self.assertEqual(result.returncode, 1)
            self.assertEqual(log.read_text().count('setvcp 60'), 1)
            self.assertEqual((home / 'input').read_text(), '0x0f')
            result = invoke('--dp', after=[dp, hdmi], readback='0x0f')
            self.assertEqual(result.returncode, 1)
            self.assertNotIn("hl.env('INFINITY_DISPLAY', 'dp')", log.read_text())
            self.assertNotIn('setvcp', log.read_text())
            self.assertIn('notify-send', log.read_text())

            rules = 'dot_config/hypr/exact_custom/rules.lua.tmpl'
            self.assertNotIn('INFINITY_DISPLAY', render(rules, 'other'))
            (home / 'rules.lua').write_text(render(rules))
            for flag, target, source in [('--kvm', hdmi, dp), ('--dp', dp, hdmi)]:
                state = [target, dict(source, disabled=True)]
                for before, mode in [([target, source], 'switch'), (state, 'repeat')]:
                    result = invoke(flag, before=before, after=state)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    args = ['lua', '-', str(target['name']), str(source['name']), mode]
                    subprocess.run(args, cwd=home, check=True, text=True, input="""
local target, source, mode = arg[1], arg[2], arg[3]
local panel = {name = 'eDP-1'}
local active = {name = target}
local displays = {['desc:Dell Inc. AW2725D'] = 'DP-3', ['desc:ASUSTek COMPUTER INC ROG PG248Q'] = 'HDMI-A-1'}
local from = mode == 'switch' and {name = source} or active
local workspaces = {{id = 1, monitor = panel}, {id = 7, monitor = panel}, {id = 6, monitor = from}}
local transient = {id = 8, monitor = from}
table.insert(workspaces, transient)
local disabled, fail = false, true
local rules, env = {}, {}
os.getenv = function(key) return env[key] end
hl = {
  env = function(k, v) env[k] = v end,
  get_monitor = function(name)
    name = displays[name] or name
    if name == target then return active end
    if name == from.name then return from end
  end,
  get_workspaces = function() return workspaces end,
  workspace_rule = function(r)
    local old = rules[r.workspace] or {}
    for k, v in pairs(r) do old[k] = v end
    rules[r.workspace] = old
  end,
  window_rule = function() end,
  monitor = function(r)
    assert(displays[r.output] == source and r.disabled, 'unexpected monitor change: ' .. r.output)
    disabled = true
  end,
  dsp = {workspace = {move = function(r) return r end}},
  dispatch = function(r)
    assert(r.monitor == target)
    if fail then return {ok = false, error = 'move failed'} end
    transient.id, transient.monitor = nil, nil
    r.workspace.monitor = active
    return {ok = true}
  end,
}
package.preload['custom.rules'] = assert(loadfile('rules.lua'))
require('custom.rules')
env.INFINITY_DISPLAY = from.name == 'DP-3' and 'dp' or 'kvm'
local ok, err = pcall(dofile, 'actions.lua')
assert(not ok and err:match('move failed') and not disabled)
rules = {}
package.loaded['custom.rules'] = nil
require('custom.rules')
assert(not disabled)
if mode == 'repeat' then assert(displays[rules['7'].monitor] == target, 'repeat reload lost workspace 7 on ' .. target) end
fail = false
dofile('actions.lua')
assert(disabled == (mode == 'switch'))
assert(workspaces[2].monitor == active and workspaces[1].monitor == panel and workspaces[3].monitor == active)
local function check()
  for _, id in ipairs({'2', '3', '4', '5', '7'}) do
    local output = rules[id].monitor
    assert((displays[output] or output) == target)
  end
  assert(rules['7'].persistent and rules['5'].gaps_in == 0)
end
check()
rules, disabled = {}, false
dofile('rules.lua')
assert(disabled)
check()
""")
