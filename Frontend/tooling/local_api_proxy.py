"""Loopback-only proxy for local Flutter web development against Agry-Key staging.

This adds permissive CORS only on 127.0.0.1. Requests are forwarded to the
fixed staging API host, and request bodies/headers are never logged.
"""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


UPSTREAM = "https://agry-key.onrender.com"
HOST = "127.0.0.1"
PORT = 8787
HOP_BY_HOP = {"connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te", "trailers", "transfer-encoding", "upgrade"}


class ProxyHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", self.headers.get("Origin", "*"))
        self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, PATCH, DELETE, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", self.headers.get("Access-Control-Request-Headers", "Authorization, Content-Type"))
        self.send_header("Access-Control-Max-Age", "600")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        self._forward()

    def do_POST(self):
        self._forward()

    def do_PUT(self):
        self._forward()

    def do_PATCH(self):
        self._forward()

    def do_DELETE(self):
        self._forward()

    def _forward(self):
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length) if length else None
        headers = {
            key: value
            for key, value in self.headers.items()
            if key.lower() not in HOP_BY_HOP | {"host", "origin", "content-length"}
        }
        request = Request(UPSTREAM + self.path, data=body, headers=headers, method=self.command)
        try:
            try:
                upstream = urlopen(request, timeout=35)
            except HTTPError as error:
                upstream = error
            with upstream:
                response_body = upstream.read()
                self.send_response(upstream.status)
                for key, value in upstream.headers.items():
                    if key.lower() not in HOP_BY_HOP | {"content-length", "access-control-allow-origin", "access-control-allow-credentials"}:
                        self.send_header(key, value)
                self.send_header("Access-Control-Allow-Origin", self.headers.get("Origin", "*"))
                self.send_header("Vary", "Origin")
                self.send_header("Content-Length", str(len(response_body)))
                self.end_headers()
                if response_body:
                    self.wfile.write(response_body)
        except (TimeoutError, URLError, OSError):
            payload = b'{"detail":"Local staging API proxy could not reach the upstream service."}'
            self.send_response(502)
            self.send_header("Access-Control-Allow-Origin", self.headers.get("Origin", "*"))
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

    def log_message(self, _format, *_args):
        # Avoid writing request paths or phone numbers to console logs.
        return


if __name__ == "__main__":
    print(f"Local API proxy listening on http://{HOST}:{PORT} -> {UPSTREAM}")
    ThreadingHTTPServer((HOST, PORT), ProxyHandler).serve_forever()
