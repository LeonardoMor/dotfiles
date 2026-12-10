#!/usr/bin/env python3
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[1]
module = json.loads((root / 'home/.externally_modified/genv/modules/cachyos.json').read_text())
paru = [p.get('managers', {}).get('paru', p['id']) for p in module['defaults']['packages'] if p['prefer'] == 'paru']
assert paru.count('gamescope-session-cachyos') == 1
helper = root / 'home/exact_bin/executable_steamos-session-select.tmpl'
assert helper.is_file(), 'Missing greetd-compatible session exit helper'
with tempfile.TemporaryDirectory() as source:
    def render(path, hostname='infinity'):
        return subprocess.check_output([
            'chezmoi', '--config', '/dev/null', '--config-format', 'toml', '--source', source,
            '--persistent-state', str(Path(source) / 'state'), '--override-data',
            json.dumps({'osid': 'linux-cachyos', 'chezmoi': {'os': 'linux', 'hostname': hostname}}),
            'execute-template', '--file', str(path),
        ], text=True)

    assert render(helper, 'other') == ''
    script = render(helper)
    subprocess.run(['bash', '-n'], input=script, text=True, check=True)
    for mode in ('plasma', 'desktop'):
        for status in (0, 23):
            stub = 'systemctl() { printf "%s\\n" "$*"; return "$STATUS"; }\n'
            result = subprocess.run(['bash', '-c', stub + script, 'check', mode],
                                    capture_output=True, text=True,
                                    env={**os.environ, 'STATUS': str(status)})
            assert result.returncode == status, result
            assert result.stdout == '--user --no-block stop gamescope-session.target\n', result
    mask = root / 'home/dot_config/systemd/user/symlink_cachyos-gamescope-autologin.service.tmpl'
    assert mask.is_file(), 'Missing mask for the unsupported autologin helper'
    assert render(mask).strip() == '/dev/null'
    assert render(mask, 'other') == ''
    dropin = root / 'home/dot_config/systemd/user/gamescope-session.service.d/10-unset-wayland.conf.tmpl'
    assert dropin.is_file(), 'Missing stale Wayland display isolation'
    rendered_dropin = render(dropin)
    assert 'Environment="PATH=%h/.local/libexec/gamescope-session:%h/bin:%h/.local/bin:/usr/local/bin:/usr/bin"' in rendered_dropin
    subprocess.run([sys.executable, str(root / 'scripts/verify-gamescope-display.py')], check=True)
    assert 'Environment="OUTPUT_CONNECTOR=DP-5"' not in rendered_dropin
    assert 'UnsetEnvironment=WAYLAND_DISPLAY' in rendered_dropin
    assert 'Environment="VK_DRIVER_FILES=/usr/share/vulkan/icd.d/nvidia_icd.json"' in rendered_dropin
    assert 'ExecStart=/usr/bin/prime-run /usr/lib/steamos/gamescope-session' in rendered_dropin
    assert 'unset-environment WAYLAND_DISPLAY DISPLAY XAUTHORITY HYPRLAND_INSTANCE_SIGNATURE' in rendered_dropin
    assert 'After=hyprland-session.target' in rendered_dropin
    assert 'ExecStartPre=/usr/bin/systemctl --user stop app-*.scope run-*.scope' in rendered_dropin
    assert render(dropin, 'other') == ''

    units = root / 'home/dot_config/systemd/user'
    desktop = (units / 'hyprland-session.target').read_text()
    kanata = render(units / 'kanata.service.tmpl')
    assert 'graphical-session-pre.target' in desktop
    assert 'kanata.service kanata-switcher.service' in desktop
    assert 'PartOf=hyprland-session.target' in kanata
    assert 'WantedBy=hyprland-session.target' in kanata
    assert 'ConditionEnvironment=XDG_CURRENT_DESKTOP=Hyprland' in kanata
    configs = {
        str(p.relative_to(units)).removesuffix('.tmpl'): render(p)
        for p in units.rglob('*.tmpl')
        if p.name.endswith(('.conf.tmpl', '.service.tmpl'))
        and not p.name.startswith('symlink_')
    }
    for name in ('graphical-session.target.d/10-clean-session.conf',
                 'gamescope-session.target.d/10-session-isolation.conf',
                 'kanata-switcher.service.d/10-hyprland-only.conf',
                 'hyprpolkitagent.service.d/10-hyprland-only.conf',
                 'app-dev.lizardbyte.app.Sunshine.service',
                 'gamescope-sunshine.service'):
        assert configs[name]
        assert render(units / (name + '.tmpl'), 'other') == ''
    cleanup = configs['graphical-session.target.d/10-clean-session.conf']
    assert 'PartOf=graphical-session-pre.target' in cleanup
    assert 'app.slice' not in cleanup
    switcher = configs['kanata-switcher.service.d/10-hyprland-only.conf']
    assert 'PartOf=hyprland-session.target' in switcher
    assert 'WantedBy=\nWantedBy=hyprland-session.target' in switcher
    assert 'ConditionEnvironment=XDG_CURRENT_DESKTOP=Hyprland' in switcher
    sunshine = configs['app-dev.lizardbyte.app.Sunshine.service']
    assert 'After=basic.target' in sunshine
    assert 'graphical-session.target' not in sunshine
    assert 'Slice=background.slice' in sunshine
    assert 'WantedBy=default.target' in sunshine
    assert 'PartOf=' not in sunshine
    for config in configs.values():
        assert 'After=\n' not in config and 'PartOf=\n' not in config, 'Dependencies cannot be reset in drop-ins'
    refresh = configs['gamescope-sunshine.service']
    assert 'After=gamescope-session.service graphical-session.target' in refresh
    assert 'Requisite=gamescope-session.service graphical-session.target' in refresh
    assert 'PartOf=gamescope-session.target' in refresh
    assert 'RemainAfterExit=yes' in refresh
    assert 'ExecStart=/usr/bin/systemctl --user restart app-dev.lizardbyte.app.Sunshine.service' in refresh
    link = units / 'default.target.wants/symlink_app-dev.lizardbyte.app.Sunshine.service.tmpl'
    assert render(link).strip() == '../app-dev.lizardbyte.app.Sunshine.service'
    assert render(link, 'other') == ''
    setup = root / 'home/.chezmoiscripts/linux/run_once_after_02setup-desktop.sh.tmpl'
    for host in ('infinity', 'other'):
        activation = render(setup, host).split('systemctl --user daemon-reload', 1)[1]
        for unit in ('dms.service', 'openrazer-daemon.service'):
            assert unit in activation
        for unit in ('hyprpolkitagent.service', 'kanata.service', 'kanata-switcher.service'):
            assert unit in desktop and (unit in activation) == (host != 'infinity')
    lua = (root / 'home/dot_config/hypr/hyprland.lua').read_text()
    assert 'unset-environment XDG_DESKTOP_PORTAL_DIR && dbus-update-activation-environment --systemd --all && systemctl --user start hyprland-session.target' in lua

    with tempfile.TemporaryDirectory() as unit_path:
        # Model the package units absent on a non-gaming validation host. Verify never starts them.
        for name in ('default.target', 'basic.target', 'paths.target', 'sockets.target', 'timers.target',
                     'shutdown.target', 'graphical-session.target', 'graphical-session-pre.target',
                     'xdg-desktop-autostart.target', 'background.slice', 'app.slice'):
            (Path(unit_path) / name).symlink_to(Path('/usr/lib/systemd/user') / name)
        for name in ('kanata-switcher', 'hyprpolkitagent', 'gamescope-session'):
            (Path(unit_path) / (name + '.service')).write_text('[Service]\nExecStart=/usr/bin/true\n')
        (Path(unit_path) / 'gamescope-session.target').write_text('[Unit]\nWants=gamescope-session.service\n')
        for name, content in {**configs, 'hyprland-session.target': desktop, 'kanata.service': kanata}.items():
            path = Path(unit_path) / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content.replace('ExecStart=/usr/bin/prime-run ', 'ExecStart=/usr/bin/true '))
        (Path(unit_path) / 'default.target.wants').mkdir()
        (Path(unit_path) / 'default.target.wants/app-dev.lizardbyte.app.Sunshine.service').symlink_to(render(link).strip())
        subprocess.run(['systemd-analyze', '--user', '--man=no', '--generators=no', 'verify',
                        'default.target', 'hyprland-session.target', 'gamescope-session.target', 'kanata.service',
                        'kanata-switcher.service', 'app-dev.lizardbyte.app.Sunshine.service',
                        'gamescope-sunshine.service'], check=True,
                       env={**os.environ, 'SYSTEMD_UNIT_PATH': unit_path, 'XDG_RUNTIME_DIR': unit_path})

# Exercise the authored shell profiles, not an installed ScopeBuddy or a live Steam process.
config = root / 'home/dot_config/scopebuddy'
for app in ('2767030', '3454980', '388410', '4115450', '814380', 'heroic/cyberpunk2077'):
    for mode in ('0', '1'):
        profile = config / ('gamemode.conf' if mode == '1' else 'noscope.conf')
        probe = '''source "$1" && source "$2" || exit 1
printf '%s\\n' "$PROTON_DXVK_LOWLATENCY" "$SCB_NOSCOPE" "$PROTON_ENABLE_WAYLAND" "$MANGOHUD" "$SDL_GAMECONTROLLER_IGNORE_DEVICES" "$command"'''
        result = subprocess.check_output(['/usr/bin/bash', '-c', probe, 'check', str(profile), str(config / f'AppID/{app}.conf')],
                                         env={'SCB_CONFIGDIR': str(config), 'SCB_GAMEMODE': mode, 'PATH': '/nonexistent'}, text=True)
        assert result.splitlines() == ['1', '1', '1' if mode == '0' else '',
                                       '' if app in ('388410', '814380') else '1',
                                       '0x3434/0x0630' if app == '814380' else '', ''], (app, mode, result)
print('PASS: isolated session units, selectors, desktop exit and six game profiles in both modes')
