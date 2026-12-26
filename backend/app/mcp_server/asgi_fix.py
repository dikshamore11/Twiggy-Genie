"""Normalise non-streaming responses from the MCP ASGI app.

With mcp 2.4.1 + uvicorn 0.58 the Content-Length header of the MCP app's plain
JSON responses (401s and json_response=True replies) is lost on the way out, and
the body reaches the client unframed under `transfer-encoding: chunked`, which
HTTP clients reject. This wrapper buffers any response that is not an SSE stream
and re-emits it as a single body with an exact Content-Length. SSE responses
(text/event-stream) are passed through untouched.
"""

from __future__ import annotations

from starlette.types import ASGIApp, Message, Receive, Scope, Send

_DROP = {b"content-length", b"transfer-encoding"}


class FixedLengthResponses:
    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        start: Message | None = None
        chunks: list[bytes] = []
        streaming = False

        async def wrapped(message: Message) -> None:
            nonlocal start, streaming
            if message["type"] == "http.response.start":
                ctype = next((v for k, v in message.get("headers", []) if k.lower() == b"content-type"), b"")
                if ctype.startswith(b"text/event-stream"):
                    streaming = True
                    await send(message)
                else:
                    start = message
                return
            if message["type"] == "http.response.body" and not streaming and start is not None:
                chunks.append(message.get("body", b""))
                if not message.get("more_body", False):
                    body = b"".join(chunks)
                    headers = [(k, v) for k, v in start.get("headers", []) if k.lower() not in _DROP]
                    headers.append((b"content-length", str(len(body)).encode()))
                    await send({**start, "headers": headers})
                    await send({"type": "http.response.body", "body": body})
                return
            await send(message)

        await self.app(scope, receive, wrapped)
