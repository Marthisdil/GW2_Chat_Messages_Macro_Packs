# SPDX-License-Identifier: LGPL-3.0-only
"""A web server on this PC that plays GitHub, and the patch that sends github_api's connections to it."""
import http.client
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock


class LocalServer:
    """answers: {path: (status, headers, body)}; seen: what was asked, as (method, host, path, headers, body)."""

    def __init__(self, case):
        self.answers, self.seen, self._hosts = {}, [], {}
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def answer(self):
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                outer.seen.append((self.command, self.headers["Host"], self.path, dict(self.headers), body))
                status, headers, data = outer.answers.get(self.path, (404, {}, b"{}"))
                self.send_response(status)
                for name, value in {"Content-Length": str(len(data)), **headers}.items():
                    self.send_header(name, value)
                self.end_headers()
                try:
                    self.wfile.write(data)
                    if "Connection" not in headers:
                        # Closing at once can lose the end of a big answer on Windows, so the client
                        # closes first. "Connection: close" is for an answer that breaks off.
                        self.connection.settimeout(5)
                        self.connection.recv(1)
                except OSError:
                    pass  # the client had enough

            do_GET = do_POST = do_PATCH = do_PUT = do_DELETE = answer

            def log_message(self, *_):
                pass

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._server.daemon_threads = True
        threading.Thread(target=self._server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()
        case.addCleanup(self._server.server_close)
        case.addCleanup(self._server.shutdown)
        patch = mock.patch("github_api._connect", self.connect)
        patch.start()
        case.addCleanup(patch.stop)

    def connect(self, host, timeout):
        port = self._server.server_address[1]

        class Connection(http.client.HTTPConnection):
            def putheader(self, header, *values):
                super().putheader(header, *((host,) if header == "Host" else values))

        return Connection("127.0.0.1", port, timeout=timeout)
