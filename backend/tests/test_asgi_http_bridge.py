"""Source-only ASGI parity smoke tests with an isolated WSGI fixture.

These tests exercise the actual adapter without external services, production
credentials, a real listener, or uploading media to anyone's storage.
"""
import asyncio
import hashlib
import importlib.util
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch

try:
    import a2wsgi  # optional runtime installed only for ASGI validation
except ImportError:
    a2wsgi = None


@unittest.skipUnless(a2wsgi, "requires optional ASGI runtime")
class AsgiHttpBridgeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.events = []
        self.requests = []
        self.websocket_scope = None

        def fixture(environ, start_response):
            method = environ["REQUEST_METHOD"]
            path = environ["PATH_INFO"]
            if path == "/v1/upload-test":
                digest = hashlib.sha256()
                total = 0
                while raw := environ["wsgi.input"].read(32768):
                    total += len(raw)
                    digest.update(raw)
                self.requests.append((method, path, environ.get("HTTP_AUTHORIZATION"), total, digest.hexdigest()))
                start_response("202 Accepted", [("Content-Type", "application/json"), ("X-Test", "fixture")])
                return [b'{"accepted":', b'true}']
            if path == "/health":
                start_response("200 OK", [("Content-Type", "application/json")])
                return [b'{"status":"ok"}']
            start_response("404 Not Found", [("Content-Type", "application/json")])
            return [b'{"error":"not found"}']

        tests = self
        class GatewayFixture:
            def __init__(self, *args, **kwargs):
                pass
            async def start(self):
                tests.events.append("start")
            async def stop(self):
                tests.events.append("stop")
            async def socket(self, scope, receive, send):
                tests.websocket_scope = scope
                await send({"type":"websocket.accept"})

        stub = types.ModuleType("wsgi")
        stub.app = fixture
        stub.connect_database = lambda: None
        spec = importlib.util.spec_from_file_location(
            "mobster_test_asgi_adapter", Path(__file__).resolve().parents[1] / "asgi.py")
        self.module = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, {"wsgi": stub}), patch("mobster.realtime_gateway.Gateway", GatewayFixture):
            spec.loader.exec_module(self.module)

    async def http(self, path, method="GET", chunks=(), headers=()):
        chunks = list(chunks)
        messages = [{"type":"http.request","body":chunk,"more_body":i < len(chunks)-1}
                    for i,chunk in enumerate(chunks)] or [{"type":"http.request","body":b"","more_body":False}]
        incoming = asyncio.Queue()
        for m in messages:
            incoming.put_nowait(m)
        sent = []
        async def receive():
            if incoming.empty():
                return {"type":"http.disconnect"}
            return await incoming.get()
        async def send(message):
            sent.append(message)
        scope = {"type":"http","asgi":{"version":"3.0"},"http_version":"1.1","method":method,
                 "scheme":"https","path":path,"raw_path":path.encode(),"query_string":b"",
                 "root_path":"","headers":list(headers),"server":("mobster.test",443),
                 "client":("127.0.0.1",12345)}
        await self.module.app(scope,receive,send)
        start = next(m for m in sent if m["type"]=="http.response.start")
        body = b"".join(m.get("body",b"") for m in sent if m["type"]=="http.response.body")
        return start,body

    async def test_health_and_error_statuses_preserved(self):
        start,body = await self.http("/health")
        self.assertEqual((start["status"],body),(200,b'{"status":"ok"}'))
        error,body = await self.http("/missing")
        self.assertEqual((error["status"],body),(404,b'{"error":"not found"}'))

    async def test_streamed_request_body_and_auth_are_forwarded(self):
        chunks = [bytes([i % 251])*65536 for i in range(96)]
        count = sum(map(len,chunks))
        digest = hashlib.sha256()
        for chunk in chunks:
            digest.update(chunk)
        response,body = await self.http("/v1/upload-test","POST",chunks,(
            (b"content-length",str(count).encode()),(b"content-type",b"application/octet-stream"),
            (b"authorization",b"Bearer fixture-not-a-secret")))
        self.assertEqual(response["status"],202)
        self.assertEqual(body,b'{"accepted":true}')
        self.assertEqual(self.requests,[("POST","/v1/upload-test","Bearer fixture-not-a-secret",count,digest.hexdigest())])

    async def test_lifespan_and_websocket_dispatch(self):
        queue = asyncio.Queue()
        queue.put_nowait({"type":"lifespan.startup"})
        queue.put_nowait({"type":"lifespan.shutdown"})
        output = []
        async def send(value): output.append(value)
        await self.module.app({"type":"lifespan"},queue.get,send)
        self.assertEqual(self.events,["start","stop"])
        self.assertEqual([x["type"] for x in output],["lifespan.startup.complete","lifespan.shutdown.complete"])
        scope = {"type":"websocket","path":"/v1/realtime"}
        await self.module.app(scope,queue.get,send)
        self.assertEqual(self.websocket_scope,scope)
        self.assertEqual(output[-1]["type"],"websocket.accept")
