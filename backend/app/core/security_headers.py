"""
core/security_headers.py — the browser protections every API reply carries.

Plain ASGI, so streamed answers (the assistant's SSE) pass through unbuffered. A header the route set itself is kept:
some document previews are shown in a frame on purpose and set their own policy.
"""
_HEADERS = (
    (b"x-content-type-options", b"nosniff"),
    (b"referrer-policy", b"strict-origin-when-cross-origin"),
    (b"strict-transport-security", b"max-age=31536000"),
)
_NO_FRAMES = (b"x-frame-options", b"SAMEORIGIN")


class SecurityHeadersMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        async def with_headers(message):
            if message["type"] == "http.response.start":
                headers = list(message.get("headers") or [])
                present = {k.lower() for k, _ in headers}
                extra = [h for h in _HEADERS if h[0] not in present]
                kind = next((v for k, v in headers if k.lower() == b"content-type"), b"")
                # only JSON and text: PDFs and files are previewed in frames by the web app, which is another origin
                if _NO_FRAMES[0] not in present and b"content-security-policy" not in present and kind.startswith(b"application/json"):
                    extra.append(_NO_FRAMES)
                message = {**message, "headers": headers + extra}
            await send(message)

        await self.app(scope, receive, with_headers)
