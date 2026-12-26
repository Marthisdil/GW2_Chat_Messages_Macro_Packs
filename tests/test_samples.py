# SPDX-License-Identifier: LGPL-3.0-only
"""The sample packs against the real PackCheck: the other tests use a stand-in, which doesn't know
the addon's rules. It runs where PACK_CHECK names the program, as in the "packs" job of tests.yml.
"""
import json
import os
import unittest

from support import SAMPLES
from check_packs import load_pin, run_check

PACK_CHECK = os.environ.get("PACK_CHECK")


@unittest.skipUnless(PACK_CHECK, "PACK_CHECK doesn't name PackCheck.exe")
class TheSamples(unittest.TestCase):
    def test_the_real_pack_check_accepts_them(self):
        folders = sorted((SAMPLES / "packs").iterdir())
        self.assertTrue(folders)
        for folder in folders:
            with self.subTest(folder.name):
                name = json.loads((folder / "info.json").read_bytes())["name"]
                result, made = run_check([PACK_CHECK], (folder / "pack.json").read_bytes(), name,
                                         load_pin()["max_format"])
                self.assertIsNotNone(made, result["errors"])


if __name__ == "__main__":
    unittest.main()
