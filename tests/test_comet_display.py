import json
from pathlib import Path
import runpy
import shutil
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

    @unittest.skipUnless(shutil.which('lua'), 'requires Lua')
    def test_hyprland_hdmi_policy(self):
        rules = 'dot_config/hypr/exact_custom/rules.lua.tmpl'
        setup = """
        local monitors, events, outputs = {}, {}, {}
        hl = {
          get_monitors = function(opts) assert(opts.all); return monitors end,
          monitor = function(rule) outputs[rule.output] = rule end,
          on = function(event, fn) events[event] = fn end,
          workspace_rule = function() end, window_rule = function() end,
        }
        local tv = {name = 'HDMI-A-1', enabled = true, description = 'Living Room TV'}
        local dp = {name = 'DP-3', enabled = true, description = 'Dell Inc. AW2725D Example'}
        local comet = {name = tv.name, enabled = true, description = 'ASUSTek COMPUTER INC ROG PG248Q Example'}
        monitors = {tv, dp, {name = 'eDP-1', enabled = true}}
        """
        check = """
        assert(not next(outputs))
        monitors[1] = comet
        events['monitor.added'](comet)
        local key = 'desc:' .. comet.description
        assert(outputs[key].mode == 'preferred' and outputs[key].mirror == 'DP-3')
        dp.enabled = false
        events['monitor.removed'](dp)
        assert(outputs[key].mirror == '')
        dp.enabled, dp.name = true, 'DP-5'
        events['monitor.added'](dp)
        assert(outputs[key].mirror == 'DP-5')
        monitors[1] = tv
        events['monitor.added'](tv)
        for output in pairs(outputs) do assert(output == key) end
        """
        for fixture in (setup, setup.replace(' Example', '')):
            subprocess.run(['lua', '-'], input=fixture + render(rules) + check, text=True, check=True)
        for other in (render(rules, 'other'), render(rules, platform='darwin')):
            subprocess.run(['lua', '-'], input=setup + other + '\nassert(not next(outputs) and not next(events))',
                           text=True, check=True)