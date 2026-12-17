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
        dp = ('3 4 connected DP-5 0x0 2 1\n #0 2560x1440 60 2560 0 0 0 1440 0\n'
              ' #1 2560x1440 280 2560 0 0 0 1440 0\n')
        self.assertEqual(select(hdmi + dp), ('DP-5', 2560, 1440, 280))
        self.assertEqual(select(dp.replace('connected', 'disconnected') + hdmi), ('HDMI-A-1', 3840, 2160, 30))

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
        local hdmi = {name = 'HDMI-A-1', enabled = true, available_modes = {{width = 1920, height = 1080, refresh_rate = 59.94}}}
        monitors = {hdmi, {name = 'eDP-1'}}
        """
        check = """
        local rule = assert(outputs[hdmi.name])
        assert(rule.mode == '1920x1080@60' and rule.mirror == '')
        monitors[3] = {name = 'DP-5', enabled = true}
        events['monitor.added'](monitors[3])
        assert(outputs[hdmi.name].mirror == 'DP-5')
        assert(not outputs['eDP-1'] and not outputs['DP-5'])
        hdmi.available_modes = {}
        events['monitor.added'](hdmi)
        assert(outputs[hdmi.name].mode == 'preferred')
        monitors[3].enabled = false
        events['monitor.removed'](monitors[3])
        assert(outputs[hdmi.name].mirror == '')
        """
        subprocess.run(['lua', '-'], input=setup + render(rules) + check, text=True, check=True)
        for other in (render(rules, 'other'), render(rules, platform='darwin')):
            subprocess.run(['lua', '-'], input=setup + other + '\nassert(not next(outputs) and not next(events))',
                           text=True, check=True)
