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

    def test_waits_for_every_connected_configured_keyboard(self):
        module = self.load_helper()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            first, second, absent = [root / name for name in ('first', 'second', 'absent')]
            os.mkfifo(first)
            os.mkfifo(second)
            config = root / 'kanata.kbd'
            config.write_text(f'(defcfg linux-dev ("{first}" "{second}" "{absent}"))')
            with first.open('r+b', buffering=0) as first_fd, select.epoll() as poll:
                poll.register(first_fd, select.EPOLLIN)
                with self.assertRaisesRegex(TimeoutError, 'keyboards'):
                    module.wait_ready(os.getpid(), config, timeout=0)
                with second.open('r+b', buffering=0) as second_fd:
                    # Opening a device is not readiness: Kanata can still be waiting for key-up.
                    with self.assertRaisesRegex(TimeoutError, 'keyboards'):
                        module.wait_ready(os.getpid(), config, timeout=0)
                    poll.register(second_fd, select.EPOLLIN)
                    module.wait_ready(os.getpid(), config, timeout=0)

    def test_hotplug_during_startup(self):
        wait_ready = self.load_helper().wait_ready
        for action in ('disconnect', 'renumber', 'unregistered', 'all_gone'):
            with self.subTest(action=action), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                laptop, old, new, usb = [root / n for n in ('laptop', 'event9', 'event256', 'keychron')]
                for dev in (laptop, old, new):
                    os.mkfifo(dev)
                usb.symlink_to(old)
                config = root / 'kanata.kbd'
                config.write_text(f'(defcfg linux-dev ("{laptop}" "{usb}"))')
                with (
                    laptop.open('r+b', buffering=0) as built_in,
                    new.open('r+b', buffering=0) as replacement,
                    select.epoll() as poll,
                ):
                    poll.register(built_in, select.EPOLLIN)

                    def change(_):
                        usb.unlink()
                        if action == 'all_gone':
                            laptop.unlink()
                        if action in ('renumber', 'unregistered'):
                            usb.symlink_to(new)
                        if action == 'renumber':
                            poll.register(replacement, select.EPOLLIN)

                    with patch('time.sleep', side_effect=change), patch('time.monotonic', side_effect=[0, 0, 1]):
                        if action == 'unregistered':
                            with self.assertRaisesRegex(TimeoutError, 'event256'):
                                wait_ready(os.getpid(), config, timeout=1)
                        elif action == 'all_gone':
                            with self.assertRaisesRegex(ValueError, 'No configured'):
                                wait_ready(os.getpid(), config, timeout=1)
                        else:
                            wait_ready(os.getpid(), config, timeout=1)

    def test_cli_waits_for_delayed_keyboard_registration(self):
        with tempfile.TemporaryDirectory() as directory:
            device = Path(directory) / 'keyboard'
            os.mkfifo(device)
            config = Path(directory) / 'kanata.kbd'
            config.write_text(f'(defcfg linux-dev ("{device}"))')
            with device.open('r+b', buffering=0) as fd, select.epoll() as poll:
                process = subprocess.Popen(
                    [sys.executable, str(HELPER), str(os.getpid()), str(config)],
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                )
                try:
                    with self.assertRaises(subprocess.TimeoutExpired):
                        process.wait(timeout=0.2)
                    poll.register(fd, select.EPOLLIN)
                    _, stderr = process.communicate(timeout=3)
                    self.assertEqual(process.returncode, 0, stderr)
                finally:
                    if process.poll() is None:
                        process.kill()
                    process.communicate()

    def test_cli_fails_closed_for_missing_devices_config_or_process(self):
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory) / 'kanata.kbd'
            device = Path(directory) / 'keyboard'
            for contents, pid in (
                ('(defcfg)', os.getpid()),
                (f'(defcfg linux-dev ("{device}"))', os.getpid()),
                (f'(defcfg linux-dev ("{config}"))', 999999999),
            ):
                with self.subTest(contents=contents, pid=pid):
                    config.write_text(contents)
                    result = subprocess.run([sys.executable, str(HELPER), str(pid), str(config)],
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
