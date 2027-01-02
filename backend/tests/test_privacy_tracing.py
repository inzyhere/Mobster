import json
import unittest
from unittest.mock import Mock

from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.sdk.trace.sampling import ALWAYS_ON

from backend.mobster.privacy_tracing import (
    MAX_CHILDREN, PrivateTraceMiddleware, SafeLogExporter, configure_private_tracing, trace_stage,
)


class PrivateTracingTests(unittest.TestCase):
    def setUp(self):
        self.provider = TracerProvider(sampler=ALWAYS_ON)
        self.memory = InMemorySpanExporter()
        self.logger = Mock()
        self.provider.add_span_processor(SimpleSpanProcessor(self.memory))
        self.provider.add_span_processor(SimpleSpanProcessor(SafeLogExporter(self.logger)))
        self.tracer = self.provider.get_tracer("test")
        self.addCleanup(self.provider.shutdown)

    def call(self, app, path="/v1/topics"):
        headers = {}
        response = PrivateTraceMiddleware(app, self.tracer)(
            {"PATH_INFO": path, "REQUEST_METHOD": "GET",
             "QUERY_STRING": "search=private secret", "HTTP_AUTHORIZATION": "Bearer secret",
             "HTTP_TRACEPARENT": "00-0123456789abcdef0123456789abcdef-0123456789abcdef-01"},
            lambda s, h: headers.update(status=s, headers=h))
        return b"".join(response), headers

    def test_two_stages_related_to_root_and_no_ingested_context_or_secrets(self):
        def app(environ, start_response):
            with trace_stage("db.checkout"):
                pass
            with trace_stage("public_topics.query"):
                pass
            with trace_stage("private arbitrary action"):
                pass
            start_response("200 OK", [("Content-Type", "text/plain")])
            yield b"hello"
        payload, result = self.call(app)
        self.assertEqual(payload, b"hello")
        self.assertEqual(result["status"], "200 OK")
        spans = self.memory.get_finished_spans()
        root = next(s for s in spans if s.name == "http.server.request")
        children = [s for s in spans if s is not root]
        self.assertEqual({s.name for s in children}, {"db.checkout", "public_topics.query"})
        self.assertTrue(all(s.context.trace_id == root.context.trace_id for s in children))
        self.assertTrue(all(s.parent.span_id == root.context.span_id for s in children))
        self.assertNotEqual(root.context.trace_id, int("0123456789abcdef0123456789abcdef", 16))
        logs = [json.loads(c.args[1]) for c in self.logger.info.call_args_list]
        self.assertEqual(len(logs), 3)
        self.assertNotIn("secret", repr(logs))
        self.assertNotIn("private arbitrary", repr(logs))

    def test_exact_route_allowlist_and_child_cap(self):
        def app(environ, start_response):
            for _ in range(MAX_CHILDREN + 4):
                with trace_stage("db.checkout"):
                    pass
            start_response("204 No Content", [])
            return [b""]
        self.call(app, "/v1/media/private-original/social_post/id/id/image")
        self.assertEqual(len(self.memory.get_finished_spans()), 0)
        self.call(app)
        self.assertEqual(len(self.memory.get_finished_spans()), MAX_CHILDREN + 1)

    def test_error_is_recorded_but_exception_text_is_never_exported(self):
        def app(environ, start_response):
            with trace_stage("db.checkout"):
                raise RuntimeError("secret DSN and authorization")
        with self.assertRaises(RuntimeError):
            self.call(app)
        logs = [json.loads(c.args[1]) for c in self.logger.info.call_args_list]
        self.assertTrue(all(v["error"] for v in logs))
        self.assertNotIn("secret", repr(logs))
        self.assertTrue(all(not s.events for s in self.memory.get_finished_spans()))

    def test_disabled_returns_original_callable(self):
        def app(environ, start_response):
            return [b"x"]
        self.assertIs(configure_private_tracing(app, {}), app)
        self.assertIs(configure_private_tracing(app, {"MOBSTER_OTEL_LOCAL_ENABLED": "false"}), app)
