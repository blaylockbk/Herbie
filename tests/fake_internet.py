"""An internet that only has the files that a test puts there.

Two pieces, for tests without a network:

``FakeServer``
    A real HTTP server on this computer, so that the download code is tested from
    end to end, with all the ways in which real servers misbehave.
``FakeInternet``
    Sends requests for real addresses (``https://noaa-hrrr-bdp-pds...``) to a
    ``FakeServer``. So the real templates and all of Herbie can be tested, and
    nothing in it has to be replaced. Used by the fixture ``web``.
"""

from __future__ import annotations

import re
import threading
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from urllib.parse import parse_qsl, urlsplit

import requests
from requests.adapters import HTTPAdapter
from urllib3 import HTTPResponse

THIS_COMPUTER = {"127.0.0.1", "localhost", "::1"}

real_send = HTTPAdapter.send


@dataclass
class FakeServer:
    """A tiny web server whose files and failures are set by each test."""

    files: dict[str, bytes] = field(default_factory=dict)
    faults: dict[str, list[str]] = field(default_factory=dict)
    """Path -> failures to serve, one per GET, before behaving normally.

    ``"drop"`` closes the connection halfway, ``"ignore-range"`` answers a
    range request with the whole file, and a number is an HTTP status.
    """
    modified: dict[str, str] = field(default_factory=dict)
    """Path -> when the file was last changed, if the server should tell."""
    requests: list[tuple[str, str, str | None]] = field(default_factory=list)
    url: str = ""
    page: int = 1000
    """How many files of a bucket are listed at once."""

    def list_files(self, folder: str, query: str) -> bytes | None:
        """List a folder as a web page, or everything below it as Amazon S3 does."""
        names = sorted(p.removeprefix(folder) for p in self.files if folder in p)
        ask = dict(parse_qsl(query))
        if "list-type" in ask:
            after = ask.get("continuation-token") or ask.get("start-after", "")
            names = [n for n in names if n.startswith(ask["prefix"]) and n > after]
            page = names[: int(ask.get("max-keys", self.page))]
            text = "".join(
                f"<Key>{escape(name)}</Key><Size>{len(self.files[folder + name])}</Size>"
                for name in page
            )
            if len(names) > len(page):
                text += f"<NextContinuationToken>{page[-1]}</NextContinuationToken>"
            return text.encode()
        links = [
            f'<a href="{escape(n)}">{escape(n)}</a>' for n in names if "/" not in n
        ]
        return "".join(links).encode() if links else None

    def count(self, method: str) -> Counter[str]:
        """Count requests per path for one HTTP method."""
        return Counter(path for m, path, _ in self.requests if m == method)


@contextmanager
def running_server() -> Iterator[FakeServer]:
    """Run a FakeServer."""
    state = FakeServer()

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *_args) -> None:
            pass

        def _send(self, status: int, body: bytes, headers=(), *, head=False) -> None:
            self.send_response(status)
            for key, value in headers:
                self.send_header(key, value)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if not head:
                self.wfile.write(body)

        def _handle(self, *, head: bool) -> None:
            path = self.path.split("?")[0]
            byte_range = self.headers.get("Range")
            state.requests.append((self.command, self.path, byte_range))
            queue = state.faults.get(path, [])
            # Numbers also answer a HEAD request; the others need a body.
            fault = queue.pop(0) if queue and (queue[0].isdigit() or not head) else None

            if fault and fault.isdigit():
                self._send(int(fault), b"", head=head)
                return
            body = state.files.get(path)
            if body is None and path.endswith("/"):
                body = state.list_files(path, self.path.partition("?")[2])
            if body is None:
                self._send(404, b"", head=head)
                return

            status, headers = 200, [("Accept-Ranges", "bytes")]
            if path in state.modified:
                headers.append(("Last-Modified", state.modified[path]))
            match = re.fullmatch(r"bytes=(\d+)-(\d*)", byte_range or "")
            if match and fault != "ignore-range":
                start = int(match[1])
                end = min(int(match[2] or len(body) - 1), len(body) - 1)
                headers.append(("Content-Range", f"bytes {start}-{end}/{len(body)}"))
                status, body = 206, body[start : end + 1]

            if fault == "drop":
                self.send_response(status)
                for key, value in headers:
                    self.send_header(key, value)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body[: len(body) // 2])
                self.wfile.flush()
                self.close_connection = True
                return
            self._send(status, body, headers, head=head)

        def do_GET(self) -> None:
            self._handle(head=False)

        def do_HEAD(self) -> None:
            self._handle(head=True)

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    httpd.daemon_threads = True
    thread = threading.Thread(target=httpd.serve_forever, args=(0.005,), daemon=True)
    thread.start()
    state.url = f"http://127.0.0.1:{httpd.server_port}"
    yield state
    httpd.shutdown()
    httpd.server_close()


class FakeInternet:
    """Answer requests for real addresses with the files of a test.

    Without any files, everything is "404 Not Found".
    """

    def __init__(self) -> None:
        self._running = None
        self._files: FakeServer | None = None
        self._down: dict[str, requests.RequestException] = {}
        self.requests: list[tuple[str, str]] = []
        """All requests so far, as ("GET", "https://...")."""

    @property
    def _server(self) -> FakeServer:
        """The server with the files, which only runs if there are any."""
        if self._files is None:
            self._running = running_server()
            self._files = self._running.__enter__()
        return self._files

    def close(self) -> None:
        """Stop the server."""
        if self._running is not None:
            self._running.__exit__(None, None, None)

    @staticmethod
    def _path(url: str) -> str:
        parts = urlsplit(url)
        return f"/{parts.hostname}{parts.path}"

    def __setitem__(self, url: str, body: bytes | str) -> None:
        """Put a file on the internet."""
        body = body.encode() if isinstance(body, str) else body
        self._server.files[self._path(url)] = body

    def __getitem__(self, url: str) -> bytes:
        """Return a file that a test has put there."""
        return self._server.files[self._path(url)]

    def __delitem__(self, url: str) -> None:
        """Remove a file."""
        del self._server.files[self._path(url)]

    @property
    def page(self) -> int:
        """How many files of a bucket are listed at once."""
        return self._server.page

    @page.setter
    def page(self, size: int) -> None:
        self._server.page = size

    def fail(self, url: str, *faults: str) -> None:
        """Let the next downloads of a file fail; see ``FakeServer.faults``."""
        self._server.faults[self._path(url)] = list(faults)

    def take_down(self, host: str, error: requests.RequestException) -> None:
        """Let a whole server not answer any more."""
        self._down[host] = error

    def asked(self, method: str) -> list[str]:
        """Return the addresses that were asked for with one HTTP method."""
        return [url for m, url in self.requests if m == method]

    def send(
        self, adapter: HTTPAdapter, request: requests.PreparedRequest, **options
    ) -> requests.Response:
        """Answer a request for a real address."""
        url = request.url or ""
        host = urlsplit(url).hostname or ""
        self.requests.append((request.method or "", url))
        if host in self._down:
            raise self._down[host]
        files = self._files.files if self._files else {}
        if not any(path.startswith(f"/{host}/") for path in files):
            return not_found(request)
        local = request.copy()
        query = urlsplit(url).query
        local.url = f"{self._server.url}{self._path(url)}" + (query and f"?{query}")
        response = real_send(adapter, local, **options | {"proxies": {}})
        response.url, response.request = url, request
        return response


def not_found(request: requests.PreparedRequest) -> requests.Response:
    """Return "404 Not Found" without asking any server."""
    response = requests.Response()
    response.status_code = 404
    response.reason = "Not Found"
    response.url, response.request = request.url or "", request
    response.raw = HTTPResponse(BytesIO(), status=404, preload_content=False)
    return response
