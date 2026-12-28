import importlib.machinery
import importlib.util
import os
from pathlib import Path
import select
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
HELPER = ROOT / 'home/exact_bin/executable_kanata-wait-ready'


class ReadinessTests(unittest.TestCase):
    def load_helper(self):
        self.assertTrue(HELPER.exists(), 'Missing Kanata readiness check')
        loader = importlib.machinery.SourceFileLoader('kanata_ready', str(HELPER))
        spec = importlib.util.spec_from_loader(loader.name, loader)
        assert spec is not None
        module = importlib.util.module_from_spec(spec)
        loader.exec_module(module)
        return module

    def setUp(self):
        self.module = self.load_helper()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.module.SYS_INPUT = self.root / 'sys'
        self.module.DEV_INPUT = self.root
        self.config = self.root / 'kanata.kbd'
        self.config.write_text('(defcfg linux-dev-names-exclude ("neru-keyboard-proxy" "libvirtualhid Keyboard"))')

    def keyboard(self, event, name='USB keyboard', keys='40000000', rel='0'):
        device = self.module.SYS_INPUT / event / 'device'
        caps = device / 'capabilities'
        caps.mkdir(parents=True)
        (device / 'name').write_text(name + '\n')
        (caps / 'key').write_text(keys + '\n')
        (caps / 'rel').write_text(rel + '\n')
        path = self.root / event
        os.mkfifo(path)
        return path

    def test_autodetection_policy(self):
        template = (ROOT / 'home/dot_config/kanata/kanata.kbd.tmpl').read_text()
        self.assertNotIn('linux-dev (', template)
        self.assertIn('linux-device-detect-mode keyboard-only', template)
        for name in ('neru-keyboard-proxy', 'neru-pointer-proxy', 'neru-keyboard', 'libvirtualhid Keyboard'):
            self.assertIn(f'"{name}"', template)

    def test_waits_for_connected_keyboards_not_proxies_or_mice(self):
        first = self.keyboard('event3')
        second = self.keyboard('event28', 'New BT keyboard', '1 40000000')
        self.keyboard('event4', keys='0')
        self.keyboard('event5', rel='3')
        self.keyboard('event6', 'neru-keyboard-proxy')
        self.keyboard('event7', 'libvirtualhid Keyboard')
        self.keyboard('event8', 'kanata')
        with first.open('r+b', buffering=0) as a, second.open('r+b', buffering=0) as b, select.epoll() as poll:
            poll.register(a, select.EPOLLIN)
            with self.assertRaisesRegex(TimeoutError, 'event28'):
                self.module.wait_ready(os.getpid(), self.config, timeout=0)
            poll.register(b, select.EPOLLIN)
            self.module.wait_ready(os.getpid(), self.config, timeout=0)

    def test_hotplug_during_startup(self):
        laptop = self.keyboard('event3')
        usb = self.keyboard('event28')
        with laptop.open('r+b', buffering=0) as fd, select.epoll() as poll:
            poll.register(fd, select.EPOLLIN)
            with patch('time.sleep', side_effect=lambda _: usb.unlink()):
                self.module.wait_ready(os.getpid(), self.config, timeout=1)
            old = self.keyboard('event9')

            def replace(_):
                old.unlink()
                self.keyboard('event256')

            with patch('time.sleep', side_effect=replace), patch('time.monotonic', side_effect=[0, 0, 1]):
                with self.assertRaisesRegex(TimeoutError, 'event256'):
                    self.module.wait_ready(os.getpid(), self.config, timeout=1)
            with (self.root / 'event256').open('r+b', buffering=0) as replacement:
                poll.register(replacement, select.EPOLLIN)
                self.module.wait_ready(os.getpid(), self.config, timeout=0)

    def test_no_keyboards_is_not_ready(self):
        with self.assertRaises(TimeoutError):
            self.module.wait_ready(os.getpid(), self.config, timeout=0)

    def test_cli_fails_for_missing_process(self):
        result = subprocess.run([sys.executable, str(HELPER), '999999999', str(self.config)],
                                capture_output=True, text=True, timeout=3)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Kanata readiness failed', result.stderr)

    def test_service_dependencies_wait_for_readiness_and_coordinate_restart(self):
        kanata = ROOT / 'home/dot_config/systemd/user/kanata.service.tmpl'
        neru = ROOT / 'home/dot_config/systemd/user/neru.service.d/20-kanata.conf.tmpl'
        self.assertTrue(kanata.exists(), 'Missing Kanata readiness drop-in')
        self.assertTrue(neru.exists(), 'Missing Neru ordering drop-in')
        self.assertIn('ExecStartPost=/usr/bin/python3 %h/bin/kanata-wait-ready $MAINPID %h/.config/kanata/kanata.kbd', kanata.read_text())
        for setting in ('Requires=kanata.service', 'After=kanata.service', 'PartOf=kanata.service'):
            self.assertIn(setting, neru.read_text())


if __name__ == '__main__':
    unittest.main()
