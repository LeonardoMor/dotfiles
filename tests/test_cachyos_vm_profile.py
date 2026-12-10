import json
from pathlib import Path
import unittest


class CachyOSVMProfileTest(unittest.TestCase):
    def test_fragment_contains_only_static_native_choices(self):
        path = Path(__file__).parent / 'fixtures' / 'cachyos-vm-profile.json'
        self.assertTrue(path.is_file(), 'missing installer profile fragment')
        # Compare pairs so a duplicate key cannot hide a conflicting choice.
        pairs = json.loads(path.read_text(), object_pairs_hook=list)
        self.assertCountEqual(pairs, [
            ('desktop', ''), ('fs_name', 'btrfs'), ('subvolumes', 'default'),
            ('bootloader', 'limine'), ('kernel', 'linux-cachyos'),
        ])


if __name__ == '__main__':
    unittest.main()
