# SPDX-License-Identifier: LGPL-3.0-only
import base64
import time
import unittest

import support  # noqa: F401 - the path to scripts/
from packlib import PackError
from share_code import MAX_CODE, decode


def code(data: bytes) -> str:
    return "CHATMSG1:" + base64.b64encode(data).decode()


class Decode(unittest.TestCase):
    def test_good(self):
        self.assertEqual(decode(code(b'{"format":2}')), b'{"format":2}')
        text = code(b"x" * 100)
        self.assertEqual(decode(f"\n {text[:40]}\r\n{text[40:]}\t"), b"x" * 100)

    def test_the_longest(self):  # 9 characters before the base64, and no line break counts
        data = b"x" * ((MAX_CODE - 9) // 4 * 3)
        self.assertEqual(decode("\n".join(code(data))), data)

    def test_refused(self):
        for why, bad in (
                ("isn't a share code", "hello"), ("isn't a share code", "CHATMSG:e30="),
                ("isn't a share code", "chatmsg1:e30="), ("isn't a share code", "CHATMSG01:e30="),
                ("isn't a share code", "```CHATMSG1:e30="), ("isn't a share code", "CHATMSG\u0661:e30="),
                ("newer version", "CHATMSG2:e30="), ("newer version", "CHATMSG10:e30="),
                ("damaged", "CHATMSG1:"), ("damaged", "CHATMSG1:e30"),
                ("damaged", "CHATMSG1:e31="),  # unused bits that aren't zero
                ("damaged", "CHATMSG1:e30=e30="), ("damaged", "CHATMSG1:e3-="), ("damaged", "CHATMSG1:e30=\u200b"),
                ("damaged", "CHATMSG1:e30=\u00a0"), ("damaged", "CHATMSG1:e30=```"),
                ("too long", "CHATMSG1:" + "A" * 65_536)):
            with self.subTest(bad[:20]), self.assertRaisesRegex(PackError, why):
                decode(bad)

    def test_crafted_codes_take_no_time(self):
        for bad in ("CHATMSG" + "9" * 65_000, "CHATMSG1:" * 7_000, " " * 65_000 + "x", "CHATMSG1:" + "=" * 65_000):
            started = time.perf_counter()
            with self.assertRaises(PackError):
                decode(bad)
            self.assertLess(time.perf_counter() - started, 0.5, bad[:20])


if __name__ == "__main__":
    unittest.main()
