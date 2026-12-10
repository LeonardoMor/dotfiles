#!/usr/bin/env python3
import json
from pathlib import Path
import subprocess
import tempfile
import tomllib

root = Path(__file__).resolve().parents[1]
module = json.loads((root / 'home/.externally_modified/genv/modules/cachyos.json').read_text())
paru = [p.get('managers', {}).get('paru', p['id']) for p in module['defaults']['packages'] if p['prefer'] == 'paru']
assert paru.count('moonshine-bin') == 1
assert not any((root / 'home/dot_config/systemd').rglob('*moonshine*'))
assert not any('moonshine' in path.read_text().lower() for path in (root / 'home/.chezmoiscripts').rglob('*.tmpl'))
config = root / 'home/dot_config/moonshine/config.toml.tmpl'
assert config.is_file(), 'Missing infinity Moonshine configuration'
with tempfile.TemporaryDirectory() as source:
    def render(os, hostname):
        return subprocess.check_output([
            'chezmoi', '--config', '/dev/null', '--config-format', 'toml', '--source', source,
            '--persistent-state', str(Path(source) / 'state.boltdb'),
            '--override-data', json.dumps({'chezmoi': {'os': os, 'hostname': hostname}}),
            'execute-template', '--file', str(config),
        ], text=True)

    assert render('linux', 'other') == ''
    assert render('darwin', 'infinity') == ''
    values = tomllib.loads(render('linux', 'infinity'))
    assert values['name'] == 'infinity (Moonshine)'
    assert values['application_scanner'] == []
    assert values['compositor'] == {'gpu': '0000:01:00.0', 'hdr': False}
    assert values['application'] == [{
        'title': 'Steam', 'command': ['/usr/bin/steam', 'steam://open/bigpicture'],
        'stdout': 'journal', 'stderr': 'journal',
    }]
print('PASS: Moonshine package, host isolation, NVIDIA selection and Steam configuration')
