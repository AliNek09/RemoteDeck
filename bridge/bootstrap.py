"""Render a Deck-side installer and optionally deliver it once on the LAN."""

import base64
import binascii
import hashlib
from http.server import BaseHTTPRequestHandler, HTTPServer
import re
import secrets
import shlex
import time

from .profiles import ROOT, address, network


def render(public_key, pc, lan, port):
    net = network(lan)
    pc = address(pc, net)
    parts = public_key.strip().split()
    if (
        len(parts) < 2
        or parts[0] != "ssh-ed25519"
        or not re.fullmatch(r"[A-Za-z0-9+/]+={0,2}", parts[1])
    ):
        raise ValueError("Expected an Ed25519 public key")
    try:
        blob = base64.b64decode(parts[1], validate=True)
    except binascii.Error as error:
        raise ValueError("Invalid public key encoding") from error
    if len(blob) != 51 or not blob.startswith(
        b"\x00\x00\x00\x0bssh-ed25519\x00\x00\x00\x20"
    ):
        raise ValueError("Invalid Ed25519 key data")
    port = int(port)
    if not 1024 <= port <= 65535:
        raise ValueError("Port must be in 1024..65535")
    template = (ROOT / "bridge/install.sh").read_text(encoding="utf-8")
    return (
        template.replace("@PC@", pc)
        .replace("@LAN@", str(net))
        .replace("@PORT@", str(port))
        .replace("@KEY@", " ".join(parts[:2]))
    ).encode()


def serve(body, pc, deck):
    if pc == deck:
        raise ValueError("Controller and Deck must use different IPv4 addresses")
    token = "/" + secrets.token_urlsafe(24)

    class Download(BaseHTTPRequestHandler):
        delivered = False

        def log_message(self, *_):
            pass

        def do_GET(self):
            if self.path != token:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            self.wfile.flush()
            type(self).delivered = True

    class LANServer(HTTPServer):
        def verify_request(self, request, client_address):
            request.settimeout(2)
            return client_address[0] == deck

    with LANServer((pc, 8721), Download) as server:
        server.timeout = 1
        url = shlex.quote(f"http://{pc}:8721{token}")
        print(f"curl --fail --output deck-install.sh {url}", flush=True)
        print(f"SHA-256: {hashlib.sha256(body).hexdigest()}", flush=True)
        deadline = time.monotonic() + 300
        while not Download.delivered and time.monotonic() < deadline:
            server.handle_request()
        if not Download.delivered:
            raise ValueError(
                "Installer delivery expired. Retry or transfer the bootstrap manually."
            )
    return {"delivered": True}
