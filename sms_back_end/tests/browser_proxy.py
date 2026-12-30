"""Loopback TLS proxy, disposable identity issuer and real Tutor ASGI middleware.

No startup seed, scheduled workers, remote dependencies or persistent key material.
"""
import json
import os
import ssl
import sys
import threading
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from uuid import uuid4

import httpx
import jwt
import uvicorn
from cryptography.hazmat.primitives.asymmetric import rsa
from sqlalchemy.engine import make_url

from browser_recovery import RUNTIME

HOST = "127.0.0.1"
ORIGIN = "https://127.0.0.1:3219"
UPSTREAM = "http://127.0.0.1:3220"
ISSUER = "http://127.0.0.1:3221"
PORTS = {3219, 3220, 3221, 55432}


def loopback(event, args):
    if event == "socket.getaddrinfo" and args[0] != HOST:
        raise RuntimeError("External name lookup prohibited")
    if event == "socket.connect" and (not isinstance(args[1], tuple)
                                      or args[1][:2] not in {(HOST, p) for p in PORTS}):
        raise RuntimeError("Only isolated test endpoints are allowed")


class QuietHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def body(self):
        length = int(self.headers.get("Content-Length", "0"))
        if not 0 <= length <= 16384:
            raise ValueError("Unexpected test request size")
        return self.rfile.read(length)

    def reply(self, status, data):
        body = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class Identity(QuietHandler):
    def do_GET(self):
        assert self.path == "/.well-known/jwks.json"
        self.server.lookups += 1
        self.reply(200, {"keys": [self.server.public]})

    def do_POST(self):
        data = json.loads(self.body())
        if self.path == "/v1/auth/logout":
            assert data == {"refresh_token": "rotated"}
            self.server.logouts += 1
            return self.reply(200, {})
        assert self.path == "/v1/auth/refresh" and data["client_id"] == "fixture"
        if data["refresh_token"] == "expired":
            return self.reply(401, {})
        assert data["refresh_token"] == "initial"
        if not self.server.available:
            return self.reply(503, {})
        token = jwt.encode({"iss": ISSUER, "aud": "fixture", "sub": str(uuid4()),
                            "token_use": "access", "exp": int(time.time()) + 120},
                           self.server.key, algorithm="RS256", headers={"kid": "fixture"})
        self.reply(200, {"access_token": token, "refresh_token": "rotated"})


class Proxy(QuietHandler):
    def forward(self):
        assert self.path.startswith("/api/")
        # Never copy incoming forwarding headers or use a client-controlled target.
        headers = {k: v for k, v in self.headers.items() if k.lower() in {
            "cookie", "content-type", "origin", "x-school-id", "access-control-request-method",
            "access-control-request-headers"}}
        headers.update({"Host": "127.0.0.1:3219", "X-Forwarded-Proto": "https",
                        "X-Forwarded-For": self.client_address[0], "Accept-Encoding": "identity"})
        with httpx.Client(trust_env=False, timeout=5) as upstream:
            response = upstream.request(self.command, UPSTREAM + self.path[4:],
                                        headers=headers, content=self.body())
        self.send_response(response.status_code)
        for key, value in response.headers.multi_items():
            if key not in {"transfer-encoding", "connection", "content-length", "server", "date"}:
                if key == "location" and value.startswith(ORIGIN + "/"):
                    value = ORIGIN + "/api" + value[len(ORIGIN):]
                self.send_header(key, value)
        self.send_header("Content-Length", str(len(response.content)))
        self.end_headers()
        self.wfile.write(response.content)

    do_GET = do_POST = do_OPTIONS = forward


@contextmanager
def listening(server):
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield
    finally:
        server.shutdown()
        thread.join(timeout=3)


@contextmanager
def application():
    from main import app
    from database.session import engine
    from database.config.config import settings

    assert engine.url == make_url(RUNTIME)
    assert settings.auth_jwks_url == ISSUER + "/.well-known/jwks.json"
    assert settings.auth_refresh_url == ISSUER + "/v1/auth/refresh"
    assert settings.auth_logout_url == ISSUER + "/v1/auth/logout"
    assert settings.TUTOR_FRONTEND_URL == ORIGIN
    server = uvicorn.Server(uvicorn.Config(app, host=HOST, port=3220, lifespan="off",
                            proxy_headers=True, forwarded_allow_ips=HOST, access_log=False))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        for _ in range(100):
            if server.started:
                break
            time.sleep(.05)
        assert server.started
        yield settings
    finally:
        server.should_exit = True
        thread.join(timeout=5)
        assert not thread.is_alive()


def check_school(client):
    from browser_rooms import admin_scope
    from database.session import SessionLocal

    with SessionLocal() as db:
        _, south = admin_scope(db, "south")
    # The real redirect must use the proxy scheme and host despite caller-supplied headers.
    redirect = client.get("/api/healthz/", headers={"X-Forwarded-Proto": "http"})
    assert redirect.status_code == 307 and redirect.headers["location"] == ORIGIN + "/api/healthz"
    assert client.get(redirect.headers["location"]).status_code == 200
    assert client.get("/api/schools/workspace").status_code == 401
    preflight = {"Access-Control-Request-Method": "GET", "Access-Control-Request-Headers": "X-School-ID"}
    allowed = client.options("/api/schools/workspace", headers=preflight)
    assert allowed.status_code == 200 and allowed.headers["access-control-allow-origin"] == ORIGIN
    assert allowed.headers["access-control-allow-credentials"] == "true"
    other = {"Origin": "https://other.invalid"}
    blocked = client.options("/api/schools/workspace", headers={**preflight, **other})
    assert blocked.status_code == 400 and "access-control-allow-origin" not in blocked.headers
    login = client.post("/api/auth/school/login", json={
        "email": "north@example.org", "password": os.environ["BROWSER_PASSWORD"]})
    assert login.status_code == 200 and login.headers["cache-control"] == "no-store"
    [local] = [h.lower() for h in login.headers.get_list("set-cookie")
               if h.startswith("__Host-tutor-school-session=")]
    assert all(flag in local for flag in ("httponly", "secure", "samesite=strict", "path=/"))
    workspace = client.get("/api/schools/workspace")
    assert workspace.status_code == 200 and workspace.json()["school"]["name"] == "Fixture north"
    assert client.get("/api/rooms", headers={"X-School-ID": str(south)}).status_code == 403
    assert client.post("/api/auth/logout", headers=other).status_code == 403
    assert client.get("/api/auth/me").status_code == 200
    assert client.post("/api/auth/logout").status_code == 200
    assert client.get("/api/auth/me").status_code == 401
    print("PASS middleware HTTPS forwarding, CORS, origin, secure cookie, school isolation and logout")


def check_renewal(client, issuer, settings):
    access, refresh = settings.AUTH_ACCESS_COOKIE_NAME, settings.AUTH_REFRESH_COOKIE_NAME
    client.cookies.set(refresh, "initial", domain=HOST, path="/")
    retry = client.post("/api/auth/refresh")
    assert retry.status_code == 503 and retry.headers["retry-after"] == "5"
    assert client.cookies[refresh] == "initial" and access not in client.cookies
    issuer.available = True
    renewed = client.post("/api/auth/refresh")
    assert renewed.status_code == 200 and renewed.headers["cache-control"] == "no-store"
    assert client.cookies[refresh] == "rotated" and client.cookies[access] == renewed.json()["access_token"]
    cookies = renewed.headers.get_list("set-cookie")
    assert len(cookies) == 2 and all("httponly" in c.lower() and "secure" in c.lower() for c in cookies)
    assert issuer.lookups == 1
    assert client.post("/api/auth/logout").status_code == 200
    assert issuer.lookups == 2 and issuer.logouts == 1
    assert refresh not in client.cookies and access not in client.cookies
    client.cookies.set(refresh, "expired", domain=HOST, path="/")
    assert client.post("/api/auth/refresh").status_code == 401
    assert refresh not in client.cookies and access not in client.cookies
    print("PASS proxy synthetic issuer outage, retry, renewal, signature validation, logout and expiry")


def main():
    if (not __debug__ or os.getenv("GITHUB_ACTIONS") != "true" or not os.getenv("BROWSER_PASSWORD")
            or os.getenv("DATABASE_URL") != RUNTIME):
        raise RuntimeError("Requires the isolated browser recovery job")
    sys.addaudithook(loopback)
    os.environ.update(AUTH_ISSUER=ISSUER, AUTH_INTERNAL_BASE_URL=ISSUER, AUTH_AUDIENCE="fixture",
                      AUTH_JWKS_URL=ISSUER + "/.well-known/jwks.json", TUTOR_FRONTEND_URL=ORIGIN,
                      NO_PROXY="*", no_proxy="*")
    tmp = Path(os.environ["RUNNER_TEMP"])
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain(tmp / "room.crt", tmp / "room.key")
    trust = ssl.create_default_context(cafile=str(tmp / "room.crt"))
    with ThreadingHTTPServer((HOST, 3221), Identity) as issuer, ThreadingHTTPServer((HOST, 3219), Proxy) as proxy:
        proxy.socket = tls.wrap_socket(proxy.socket, server_side=True)
        issuer.available = False
        issuer.lookups = issuer.logouts = 0
        issuer.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        issuer.public = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(issuer.key.public_key()))
        issuer.public.update(kid="fixture", alg="RS256", use="sig")
        with listening(issuer), application() as settings, listening(proxy):
            with httpx.Client(base_url=ORIGIN, headers={"Origin": ORIGIN}, trust_env=False,
                              verify=trust, timeout=8) as client:
                check_school(client)
                check_renewal(client, issuer, settings)


if __name__ == "__main__":
    main()
