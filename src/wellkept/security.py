"""Request guard: Host check, per-run token on /api, Origin check on writes."""

import secrets

from starlette.responses import PlainTextResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from wellkept import csp

TOKEN_HEADER = "x-wellkept-token"
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def new_token() -> str:
    return secrets.token_urlsafe(32)


class Guard:
    """Pure ASGI middleware: every check happens before routing, so a bad request learns nothing."""

    def __init__(self, app: ASGIApp, token: str, port: int) -> None:
        self.app = app
        self.token = token
        self.hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        self.origins = {f"http://{h}" for h in self.hosts}

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers = {
            k.decode("latin-1").lower(): v.decode("latin-1")
            for k, v in scope["headers"]
        }

        # 1. DNS rebinding: the browser must be talking to us by our own name.
        if headers.get("host") not in self.hosts:
            return await PlainTextResponse("bad host", 400)(scope, receive, send)

        if scope["path"].startswith("/api"):
            # 2. Token: header only (never query string), constant-time compare (as bytes: text must be ASCII).
            if not secrets.compare_digest(headers.get(TOKEN_HEADER, "").encode(), self.token.encode()):
                return await PlainTextResponse("unauthorized", 401)(
                    scope, receive, send
                )
            # 3. CSRF: writes must come from our own page.
            if (
                scope["method"] not in SAFE_METHODS
                and headers.get("origin") not in self.origins
            ):
                return await PlainTextResponse("forbidden origin", 403)(
                    scope, receive, send
                )

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                given = list(message.get("headers", []))
                if not any(k.lower() == csp.HEADER.encode() for k, _ in given):  # a page brings its own
                    given.append((csp.HEADER.encode(), csp.NOTHING.encode()))
                message["headers"] = given + [
                    (b"x-frame-options", b"DENY"),
                    (b"referrer-policy", b"no-referrer"),
                    (b"x-content-type-options", b"nosniff"),
                    (b"cache-control", b"no-store"),
                ]
            await send(message)

        await self.app(scope, receive, send_with_headers)
