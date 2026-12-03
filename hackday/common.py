"""Shared helpers for the agentic ecosystem hack day. Standard library plus PyJWT."""

import base64
import hashlib
import json
import socket
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

ALG = "ES256"


# ---------- keys ----------

def new_key():
    return ec.generate_private_key(ec.SECP256R1())


def public_jwk(private_key, kid):
    numbers = private_key.public_key().public_numbers()
    return {
        "kty": "EC",
        "crv": "P-256",
        "kid": kid,
        "x": b64u(numbers.x.to_bytes(32, "big")),
        "y": b64u(numbers.y.to_bytes(32, "big")),
    }


def key_from_jwk(jwk):
    return jwt.algorithms.ECAlgorithm.from_jwk(json.dumps(jwk))


def pem(private_key):
    return private_key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )


def b64u(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def sha256_b64u(text: str) -> str:
    return b64u(hashlib.sha256(text.encode()).digest())


def now():
    return int(time.time())


# ---------- http client ----------

def http(method, url, body=None, headers=None, timeout=5):
    """Returns (status, parsed json or text)."""
    data = None
    hdrs = dict(headers or {})
    if body is not None:
        data = json.dumps(body).encode()
        hdrs["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, method=method, headers=hdrs)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode()
            status = resp.status
    except urllib.error.HTTPError as e:
        raw = e.read().decode()
        status = e.code
    try:
        return status, json.loads(raw)
    except ValueError:
        return status, raw


# ---------- http server ----------

class Handler(BaseHTTPRequestHandler):
    """Tiny router. Subclasses define routes = {("GET", "/path"): method_name}."""

    routes = {}

    def log_message(self, fmt, *args):  # quieter console
        pass

    def _dispatch(self, method):
        parsed = urlparse(self.path)
        self.query = {k: v[0] for k, v in parse_qs(parsed.query).items()}
        self.body = {}
        self.form = {}  # form fields with all values, for repeated keys
        length = int(self.headers.get("Content-Length") or 0)
        if length:
            raw = self.rfile.read(length).decode()
            ctype = self.headers.get("Content-Type", "")
            if "json" in ctype:
                self.body = json.loads(raw)
            else:
                self.form = parse_qs(raw)
                self.body = {k: v[0] for k, v in self.form.items()}
        handler = self.routes.get((method, parsed.path))
        if handler is None:
            # prefix routes, e.g. ("POST", "/op/")
            for (m, p), name in self.routes.items():
                if m == method and p.endswith("/") and parsed.path.startswith(p):
                    self.tail = parsed.path[len(p):]
                    handler = name
                    break
        if handler is None:
            return self.send_json(404, {"error": "no such route"})
        getattr(self, handler)()

    def do_GET(self):
        self._dispatch("GET")

    def do_POST(self):
        self._dispatch("POST")

    def send_json(self, status, obj, extra_headers=None):
        raw = json.dumps(obj, indent=2).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        for k, v in (extra_headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(raw)

    def send_html(self, html, status=200):
        raw = html.encode()
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def redirect(self, location):
        self.send_response(303)
        self.send_header("Location", location)
        self.end_headers()


class _DualStackServer(ThreadingHTTPServer):
    """Listen on IPv6 and IPv4 together, so "localhost" (which Windows tries as ::1 first) answers at once."""
    address_family = socket.AF_INET6

    def server_bind(self):
        self.socket.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
        super().server_bind()


def serve(handler_cls, port, banner):
    try:
        server = _DualStackServer(("::", port), handler_cls)
    except OSError:  # no IPv6 on this machine
        server = ThreadingHTTPServer(("0.0.0.0", port), handler_cls)
    print(banner)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


STYLE = """
<style>
body{font-family:system-ui,sans-serif;max-width:900px;margin:2rem auto;padding:0 1rem;line-height:1.4}
table{border-collapse:collapse;width:100%}td,th{border:1px solid #ccc;padding:.3rem .5rem;text-align:left;font-size:.9rem}
th{background:#f3f3f3}.allow{color:#166534;font-weight:600}.refuse{color:#b91c1c;font-weight:600}
code{background:#f3f3f3;padding:.1rem .3rem}label{display:block;margin:.5rem 0}
button{padding:.4rem .9rem}input[type=number]{width:5rem}.box{border:1px solid #ddd;padding:1rem;margin:1rem 0;border-radius:6px}
small{color:#555}
</style>
"""


def params_hash(params) -> str:
    """A stable hash of request parameters, so an approval covers exactly one request's content."""
    return sha256_b64u(json.dumps(params or {}, sort_keys=True, separators=(",", ":")))
