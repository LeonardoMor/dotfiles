from pathlib import Path
import subprocess
import tempfile
import unittest


BINDS = Path(__file__).resolve().parents[1] / 'home/dot_config/hypr/exact_custom/binds.lua.tmpl'


class LaunchOrFocusTests(unittest.TestCase):
    def test_game_aware_quick_access_and_window_cycling(self):
        with tempfile.TemporaryDirectory() as source:
            binds = subprocess.check_output([
                'chezmoi', '--config', '/dev/null', '--config-format', 'toml', '--source', source,
                'execute-template', '--file', str(BINDS),
            ], text=True)
        subprocess.run(['lua', '-'], text=True, check=True, input='''
local shortcuts, windows, calls, events = {}, {}, {}, {}
local active = { content_type = 'game' }
local enabled = {}
hl = {
  bind = function(key, action)
    shortcuts[key], enabled[key] = action, true
    return { set_enabled = function(_, value) enabled[key] = value end }
  end,
  on = function(event, callback) events[event] = callback end,
  get_active_window = function() return active end,
  get_windows = function() return windows end,
  dispatch = function(action) table.insert(calls, action) end,
  dsp = {
    focus = function(opts) return opts.window end,
    exec_cmd = function(cmd) return cmd end,
    workspace = { toggle_special = function() end },
    window = { move = function() end },
  },
}
''' + binds + '''
local quick = 'CTRL + SHIFT + space'
assert(shortcuts[quick] == '1password --quick-access', 'missing Quick Access binding')
events['config.reloaded']()
assert(enabled[quick] == false)
active = { content_type = 'none' }
events['window.active'](active)
assert(enabled[quick] == true)
active = { content_type = 'game' }
events['window.active'](active)
assert(enabled[quick] == false and enabled['SUPER + G'])
active = nil
events['window.active'](nil)
assert(enabled[quick] == true)

local function press(key, expected)
  calls = {}
  shortcuts[key]()
  assert(calls[1] == expected and not calls[2], key .. ': unexpected dispatch')
end

local browser = 'SUPER + CTRL + ALT + B'
local a = { initial_class = 'vivaldi-stable', stable_id = 'f', workspace = 1 }
local b = { initial_class = 'Vivaldi', stable_id = '10', workspace = 2 }
local c = { initial_class = 'vivaldi-stable', stable_id = '11', workspace = 1 }
local other = { initial_class = 'discord', stable_id = '12' }
windows = {a, other, b, c}
a.active = true
press(browser, b)
a.active, b.active = false, true
windows = {c, a, other, b}
press(browser, c)
b.active, c.active = false, true
press(browser, a)
windows = {other, c}
press(browser, nil)
c.active, other.active = false, true
windows = {other, c, a, b}
press(browser, c)
windows = {other}
press(browser, 'gtk-launch vivaldi-stable')

local steam = { initial_class = 'Steam', stable_id = '14', active = true }
windows = {{ initial_class = 'steam_app_730', stable_id = '13' }, steam}
press('SUPER + G', nil)
steam.active = false
press('SUPER + G', steam)
press('SUPER + CTRL + ALT + D', 'gtk-launch discord')
press('SUPER + CTRL + ALT + T', 'gtk-launch com.mitchellh.ghostty')
''')
