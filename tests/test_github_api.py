# SPDX-License-Identifier: LGPL-3.0-only
import json
import unittest
from unittest import mock

import support  # noqa: F401 (the path to scripts/)
import github_api
from github_api import Api, ApiError, Once, download, fetch
from local_server import LocalServer
from packlib import PackError

URL = "https://github.com/user-attachments/files/123/end.json"
PATH = "/user-attachments/files/123/end.json"
STORE = "https://objects.githubusercontent.com"


def to(url):
    return (302, {"Location": url}, b"")


class TheApi(unittest.TestCase):
    def setUp(self):
        self.server = LocalServer(self)
        self.api = Api("some-player/packs", "a-token")

    def answer(self, path, value, status=200, **headers):
        self.server.answers["/repos/some-player/packs/" + path] = (status, headers, json.dumps(value).encode())

    def test_get(self):
        self.answer("issues/7", {"number": 7})
        self.assertEqual(self.api.get("issues/7"), {"number": 7})
        method, host, _, headers, _ = self.server.seen[0]
        self.assertEqual((method, host, headers["Authorization"]), ("GET", "api.github.com", "Bearer a-token"))

    def test_query(self):
        self.answer("issues?state=open&labels=a%26b", [])
        self.assertEqual(self.api.get("issues", state="open", labels="a&b"), [])

    def test_a_query_called_path(self):
        self.answer("commits?path=packs%2Fx", [])
        self.assertEqual(self.api.get("commits", path="packs/x"), [])

    def test_get_all_reads_every_page(self):
        def link(*names):
            return ", ".join(f'<https://api.github.com/x?page=9>; rel="{name}"' for name in names)
        pages = "issues?state=all&per_page=100&page="
        self.answer(pages + "1", list(range(97)), Link=link("next", "last"))  # GitHub may send fewer than asked
        self.answer(pages + "2", [], Link=link("prev", "next", "last"))
        self.answer(pages + "3", list(range(97, 197)), Link=link("prev", "first"))
        self.assertEqual(self.api.get_all("issues", state="all"), list(range(197)))
        self.assertEqual(len(self.server.seen), 3)

    def test_get_all_of_one_page(self):
        self.answer("issues?per_page=100&page=1", [1])
        self.assertEqual(self.api.get_all("issues"), [1])

    def test_send(self):
        self.answer("issues/7/comments", {"id": 1}, 201)
        self.assertEqual(self.api.send("POST", "issues/7/comments", {"body": "Équipe"}), {"id": 1})
        method, _, _, _, body = self.server.seen[0]
        self.assertEqual((method, json.loads(body)), ("POST", {"body": "Équipe"}))

    def test_an_answer_without_text(self):
        self.server.answers["/repos/some-player/packs/git/refs/heads/x"] = (204, {}, b"")
        self.assertIsNone(self.api.send("DELETE", "git/refs/heads/x", None))
        self.assertEqual(self.server.seen[0][4], b"")

    def test_an_error_says_what_and_why(self):
        self.answer("issues/7", {"message": "No\n::error::x ##[error]"}, 403)
        with self.assertRaises(ApiError) as caught:
            self.api.get("issues/7")
        self.assertEqual(caught.exception.status, 403)
        self.assertIn("issues/7", str(caught.exception))
        self.assertNotIn("\n", str(caught.exception))
        self.assertNotIn("##[", str(caught.exception))

    def test_once(self):
        self.answer("issues/7", {"number": 7})
        self.answer("issues?state=open&per_page=100&page=1", [1])
        self.answer("issues?state=all&per_page=100&page=1", [1, 2])
        once = Once(self.api)
        for _ in range(2):
            self.assertEqual(once.get("issues/7"), {"number": 7})
            self.assertEqual(once.get_all("issues", state="open"), [1])
            self.assertEqual(once.get_all("issues", state="all"), [1, 2])
        self.assertEqual((len(self.server.seen), once.repo), (3, "some-player/packs"))

    def test_once_asks_again_after_an_error(self):
        once = Once(self.api)
        with self.assertRaises(ApiError):
            once.get("issues/7")
        self.answer("issues/7", 7)
        self.assertEqual(once.get("issues/7"), 7)

    def test_the_token_never_follows_a_redirect(self):
        self.server.answers["/repos/some-player/packs/issues/7"] = to(STORE + "/x")
        with self.assertRaises(ApiError):
            self.api.get("issues/7")
        self.assertEqual(len(self.server.seen), 1)

    def test_from_the_environment(self):
        with mock.patch.dict("os.environ", {"GITHUB_REPOSITORY": "a/b", "GITHUB_TOKEN": "t"}):
            self.server.answers["/repos/a/b/issues/1"] = (200, {}, b"{}")
            self.assertEqual(Api().get("issues/1"), {})


class Download(unittest.TestCase):
    def setUp(self):
        self.server = LocalServer(self)

    def test_a_redirect_to_the_store(self):
        self.server.answers = {PATH: to(STORE + "/x?sign=1"), "/x?sign=1": (200, {}, b"{}")}
        self.assertEqual(download(URL, 10), b"{}")
        self.assertEqual([seen[1] for seen in self.server.seen], ["github.com", "objects.githubusercontent.com"])

    def test_no_token_is_sent(self):
        self.server.answers = {PATH: (200, {}, b"{}")}
        with mock.patch.dict("os.environ", {"GITHUB_TOKEN": "secret-token"}):
            download(URL, 10)
        self.assertNotIn("secret-token", str(self.server.seen))

    def test_the_limit(self):
        self.server.answers = {PATH: (200, {}, b"x" * 10)}
        self.assertEqual(len(download(URL, 10)), 10)
        self.server.answers = {PATH: (200, {}, b"x" * 11)}
        with self.assertRaisesRegex(PackError, "too big"):
            download(URL, 10)

    def test_it_stops_reading_at_the_limit(self):
        read, real = [], github_api._read_some
        self.server.answers = {PATH: (200, {}, b"x" * 5_000_000)}
        with mock.patch("github_api._read_some", lambda answer, size: read.append(real(answer, size)) or read[-1]):
            with self.assertRaises(PackError):
                download(URL, 100_000)
        self.assertEqual(sum(map(len, read)), 100_001)

    def test_other_places_are_refused(self):
        for place in ("https://example.com/x", "http://objects.githubusercontent.com/x", "https://github.com/x",
                      "https://objects.githubusercontent.com.example.com/x", "https://objects.githubusercontent.com:81/x",
                      "https://a@objects.githubusercontent.com/x", "/x", "//example.com/x", "https://[/x", ""):
            with self.subTest(place):
                self.server.seen.clear()
                self.server.answers = {PATH: to(place), "/x": (200, {}, b"{}")}
                with self.assertRaises(ApiError):
                    download(URL, 10)
                self.assertEqual(len(self.server.seen), 1)

    def test_the_first_address(self):
        for url in ("http" + URL[5:], STORE + "/x", "https://example.com" + PATH, "file:///x"):
            with self.subTest(url), self.assertRaises(ApiError):
                download(url, 10)
        self.assertEqual(self.server.seen, [])

    def test_at_most_two_redirects(self):
        self.server.answers = {PATH: to(STORE + "/1"), "/1": to(STORE + "/2"), "/2": (200, {}, b"{}")}
        self.assertEqual(download(URL, 10), b"{}")
        self.server.answers.update({"/2": to(STORE + "/3"), "/3": (200, {}, b"{}")})
        with self.assertRaises(ApiError):
            download(URL, 10)

    def test_a_file_that_is_gone_is_for_the_submitter(self):
        with self.assertRaisesRegex(PackError, "again"):
            download(URL, 10)

    def test_github_being_down_is_not(self):
        self.server.answers = {PATH: (503, {}, b"")}
        with self.assertRaises(ApiError) as caught:
            download(URL, 10)
        self.assertEqual(caught.exception.status, 503)

    def test_half_a_file_is_not_a_file(self):
        self.server.answers = {PATH: (200, {"Content-Length": "9", "Connection": "close"}, b"{}")}
        with self.assertRaises(ApiError):
            download(URL, 10)

    def test_it_gives_up_in_time(self):
        now = [0.0]

        def slow(answer, size):
            now[0] += 20
            return b"x"

        self.server.answers = {PATH: (200, {}, b"x" * 9)}
        with mock.patch("github_api._read_some", slow), mock.patch("github_api._now", lambda: now[0]):
            with self.assertRaises(TimeoutError):
                download(URL, 10)
        self.assertLessEqual(now[0], 40)


class Fetch(unittest.TestCase):
    """A file of a website that isn't GitHub's API."""

    def setUp(self):
        self.server = LocalServer(self)

    def test_it(self):
        for status in (200, 206):  # 206 is the maps' answer when some ids don't exist
            self.server.answers["/x?ids=1,2"] = (status, {}, b"[]")
            self.assertEqual(fetch("example.org", "/x?ids=1,2", 2), b"[]")
        method, host, _, headers, _ = self.server.seen[0]
        self.assertEqual((method, host), ("GET", "example.org"))
        self.assertNotIn("Authorization", headers)

    def test_no_answer_that_counts(self):
        for answer in ((404, {}, b""), (500, {}, b""), to("https://example.org/y")):
            self.server.answers["/x"] = answer
            with self.subTest(answer), self.assertRaises(ApiError):
                fetch("example.org", "/x", 9)
        self.assertEqual(len(self.server.seen), 3)

    def test_too_big(self):
        self.server.answers["/x"] = (200, {}, b"123")
        with self.assertRaises(PackError):
            fetch("example.org", "/x", 2)


if __name__ == "__main__":
    unittest.main()
