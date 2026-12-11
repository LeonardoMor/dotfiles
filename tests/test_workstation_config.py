import configparser
import json
from pathlib import Path
import subprocess
import tempfile
import tomllib
import unittest


HOME = Path(__file__).resolve().parents[1] / 'home'


def render(name, host='infinity', platform='linux', osid='linux-cachyos'):
    with tempfile.TemporaryDirectory() as directory:
        data = {'chezmoi': {'hostname': host, 'os': platform, 'osRelease': {'name': 'CachyOS'}},
                'osid': osid, 'workHost': 'work-fixture', 'brewPrefix': '/fixture',
                **dict.fromkeys(('xdgConfigHome', 'xdgCacheHome', 'xdgDataHome', 'xdgStateHome',
                                 'xdgDataDirs', 'xdgConfigDirs'), '/fixture')}
        return subprocess.check_output(['chezmoi', '--config', '/dev/null', '--config-format', 'toml',
                                       '--persistent-state', str(Path(directory) / 'state'), '--source', directory,
                                       '--override-data', json.dumps(data), 'execute-template', '--file', str(HOME / name)], text=True)


class WorkstationConfig(unittest.TestCase):
    def test_input_scopes_and_non_linux_configuration(self):
        for host, platform in [('infinity', 'linux'), ('other', 'linux'), ('infinity', 'darwin')]:
            hardware = host == 'infinity' and platform == 'linux'
            for path in ('.chezmoiscripts/linux/run_once_after_03neru-startup.sh.tmpl',
                         'dot_config/systemd/user/neru.service.d/20-kanata.conf.tmpl'):
                self.assertEqual(bool(render(path, host, platform).strip()), hardware)
            self.assertEqual('bin/kanata-wait-ready' in render('.chezmoiignore', host, platform), not hardware)
            unit = render('dot_config/systemd/user/kanata.service.tmpl', host, platform)
            self.assertIn('ExecStart=', unit)
            self.assertEqual('ExecStartPost=' in unit, hardware)
            kbd = render('dot_config/kanata/kanata.kbd.tmpl', host, platform)
            self.assertEqual(kbd.count('/dev/input/by-'), 4 if hardware else 0)
            self.assertEqual('linux-dev-names-exclude' in kbd, platform == 'linux')
            config = tomllib.loads(render('dot_config/neru/config.toml.tmpl', host, platform))
            self.assertEqual(config['recursive_grid']['max_depth'], 2 if platform == 'linux' else 10)
            if platform == 'linux':
                self.assertEqual(config['hints']['clickable_roles'], ['text_field', 'text_area', 'atspi:combo box'])
                self.assertNotIn('max_depth', config['hints'])
                self.assertEqual(config['hints']['hotkeys']['Space'], ['action left_click', 'idle'])
                self.assertEqual(config['logging']['log_level'], 'debug')
            else:
                self.assertEqual(config['hotkeys']['Primary+Alt+Shift+G'], 'recursive_grid')
                self.assertEqual(config['logging']['log_level'], 'info')

    def test_secure_sunshine_config_and_actual_service_guard(self):
        config = dict(line.split(' = ') for line in (HOME / 'dot_config/private_sunshine/private_sunshine.conf').read_text().splitlines())
        self.assertEqual({k: config[k] for k in ('capture', 'address_family', 'origin_web_ui_allowed', 'upnp',
                                                  'lan_encryption_mode', 'wan_encryption_mode')},
                         dict(capture='kms', address_family='ipv4', origin_web_ui_allowed='pc', upnp='disabled',
                              lan_encryption_mode='2', wan_encryption_mode='2'))
        unit = 'dot_config/systemd/user/app-dev.lizardbyte.app.Sunshine.service.tmpl'
        self.assertEqual(render(unit, 'other').strip(), '')
        self.assertEqual(render(unit), render(unit, platform='darwin'))  # Template guard, not deployment on Darwin.

    def test_vivaldi_associations_and_vendor_launcher(self):
        mime = configparser.ConfigParser(interpolation=None)
        mime.read(HOME / 'dot_config/mimeapps.list')
        for key in ('x-scheme-handler/http', 'x-scheme-handler/https', 'x-scheme-handler/about', 'x-scheme-handler/unknown', 'text/html'):
            self.assertEqual(mime['Default Applications'][key], 'vivaldi-stable.desktop')
        for key in ('x-scheme-handler/http', 'x-scheme-handler/https', 'x-scheme-handler/chrome'):
            self.assertEqual(mime['Added Associations'][key], 'vivaldi-stable.desktop;')
        desktop = 'com.heroicgameslauncher.hgl.desktop'
        self.assertEqual(mime['Default Applications']['x-scheme-handler/heroic'], desktop)
        for launcher in (desktop, 'discord.desktop'):
            app = configparser.ConfigParser(interpolation=None)
            app.read(HOME / 'dot_local/share/applications' / launcher)
            self.assertIn('--force-renderer-accessibility', app['Desktop Entry']['Exec'].split())
            if launcher == desktop:
                self.assertTrue(app['Desktop Entry']['Exec'].startswith('/usr/bin/heroic '))
        self.assertIn('--force-renderer-accessibility', (HOME / 'dot_config/electron-flags.conf').read_text().splitlines())
        self.assertIn('.local/share/applications/heroic.desktop', render('.chezmoiremove'))
        self.assertNotIn('BROWSER=', render('.chezmoitemplates/environment'))
        self.assertIn('BROWSER=zen-browser', render('.chezmoitemplates/environment', platform='darwin'))
        binds = (HOME / 'dot_config/hypr/exact_custom/binds.lua').read_text()
        self.assertIn("'SUPER + CTRL + ALT + B', launch_or_focus('vivaldi-stable', 'vivaldi')", binds)

    def test_browser_trust_overwrite_and_osid_gate(self):
        name = '.chezmoiscripts/run_once_after_961password-trust-zen.sh.tmpl'
        self.assertFalse(render(name, osid='linux-arch').strip())
        script = render(name)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            output = root / 'custom_allowed_browsers'
            output.write_text('old entry\n')
            self.assertIn('OPDIR=/etc/1password', script)
            for executable in ('bash', 'chmod', 'mkdir'):
                (root / executable).symlink_to('/usr/bin/' + executable)
            stubs = 'pidof() { return 1; }; sudo() { "$@"; }; chown() { :; }; export -f chown\n'
            subprocess.run(['/usr/bin/bash'], input=stubs + script.replace('OPDIR=/etc/1password', f'OPDIR="{directory}"'),
                           env={'PATH': directory, 'HOME': directory}, text=True, check=True)
            self.assertEqual(output.read_bytes(), b'zen-bin\nvivaldi-bin\n')

    def test_compact_overlay_and_layout_switch(self):
        overlay = render('dot_config/MangoHud/MangoHud.conf.tmpl').splitlines()
        for entry in ('position=top-left', 'horizontal', 'fps_metrics=avg,0.01', 'frame_timing', 'display_server',
                      'no_display', 'toggle_logging=Shift_L+F2', 'toggle_fps_limit=Shift_L+F1'):
            self.assertIn(entry, overlay)
        self.assertNotIn('custom_text=-', overlay)
        switch = render('exact_bin/executable_switch-layout.tmpl')
        self.assertIn('hyprctl switchxkblayout', switch)
        self.assertNotIn('toast', switch)
