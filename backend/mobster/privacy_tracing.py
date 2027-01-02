"""Opt-in bounded OpenTelemetry traces; no automatic header/SQL/URL capture.

The only exporter is a local sanitized logger. No inbound trace context is
trusted and no external collector or propagation is configured.
"""
from contextlib import contextmanager
from contextvars import ContextVar
import json
import logging

from .route_latency import ROUTES, METHODS

ROOT = "http.server.request"
STAGES = frozenset({"db.checkout", "public_topics.cache_read", "public_topics.query",
                    "public_topics.cache_write", "search.dispatch"})
_ACTIVE = ContextVar("mobster_private_trace", default=None)
MAX_CHILDREN = 8


class SafeLogExporter:
    """SpanExporter-compatible local output with an explicit field allowlist."""

    def __init__(self, logger=None):
        self.logger = logger or logging.getLogger("gunicorn.error")

    def export(self, spans):
        from opentelemetry.sdk.trace.export import SpanExportResult
        try:
            for span in spans:
                if span.name not in STAGES and span.name != ROOT:
                    continue
                attributes = span.attributes or {}
                record = {"name": span.name, "trace_id": format(span.context.trace_id, "032x"),
                          "span_id": format(span.context.span_id, "016x"),
                          "parent_span_id": format(span.parent.span_id, "016x") if span.parent else None,
                          "duration_us": max(0, (span.end_time - span.start_time) // 1000),
                          "error": span.status.status_code.name == "ERROR"}
                if span.name == ROOT:
                    route = attributes.get("http.route")
                    if route not in ROUTES:
                        continue
                    method = attributes.get("http.request.method")
                    status = attributes.get("http.response.status_code")
                    record["route"] = route
                    record["method"] = method if method in METHODS else "OTHER"
                    if type(status) is int and 100 <= status <= 599:
                        record["status"] = status
                # No exception messages, baggage, headers, events, resource
                # attributes, database statements or application payloads.
                self.logger.info("mobster_otel %s", json.dumps(record, separators=(",", ":")))
        except Exception:
            return SpanExportResult.FAILURE
        return SpanExportResult.SUCCESS

    def shutdown(self):
        pass

    def force_flush(self, timeout_millis=30000):
        return True


@contextmanager
def trace_stage(name):
    frame = _ACTIVE.get()
    if frame is None or name not in STAGES or frame["remaining"] <= 0:
        yield
        return
    from opentelemetry.trace import Status, StatusCode
    frame["remaining"] -= 1
    with frame["tracer"].start_as_current_span(name, record_exception=False,
                                               set_status_on_exception=False) as span:
        try:
            yield
        except BaseException:
            span.set_status(Status(StatusCode.ERROR))
            raise


class PrivateTraceMiddleware:
    def __init__(self, application, tracer):
        self.application = application
        self.tracer = tracer

    def __call__(self, environ, start_response):
        route = environ.get("PATH_INFO", "")
        if route not in ROUTES:
            return self.application(environ, start_response)
        method = environ.get("REQUEST_METHOD", "")
        method = method if method in METHODS else "OTHER"

        def response_body():
            from opentelemetry.context import Context
            from opentelemetry.trace import SpanKind, Status, StatusCode
            with self.tracer.start_as_current_span(ROOT, context=Context(), kind=SpanKind.SERVER,
                        attributes={"http.route": route, "http.request.method": method},
                        record_exception=False, set_status_on_exception=False) as span:
                token = _ACTIVE.set({"tracer": self.tracer, "remaining": MAX_CHILDREN}
                                    if span.is_recording() else None)
                result = None

                def observed(status, headers, exc_info=None):
                    code = status.split(" ", 1)[0] if isinstance(status, str) else ""
                    if len(code) == 3 and code.isascii() and code.isdigit() and 100 <= int(code) <= 599:
                        span.set_attribute("http.response.status_code", int(code))
                        if int(code) >= 500:
                            span.set_status(Status(StatusCode.ERROR))
                    return start_response(status, headers, exc_info) if exc_info is not None else start_response(status, headers)

                try:
                    result = self.application(environ, observed)
                    yield from result
                except GeneratorExit:
                    raise
                except BaseException:
                    # Never record the exception object or its potentially
                    # sensitive message/stack trace.
                    span.set_status(Status(StatusCode.ERROR))
                    raise
                finally:
                    try:
                        if result is not None and hasattr(result, "close"):
                            result.close()
                    finally:
                        _ACTIVE.reset(token)
        return response_body()


def configure_private_tracing(application, environ):
    if environ.get("MOBSTER_OTEL_LOCAL_ENABLED", "").strip().lower() != "true":
        return application
    try:
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor
        from opentelemetry.sdk.trace.sampling import ParentBased, TraceIdRatioBased
        # Hard cap: at most 1% sampling, 8 stage spans per accepted request,
        # bounded queue and local logging only. No OpenTelemetry env exporters.
        provider = TracerProvider(resource=Resource.create({"service.name": "mobster-api"}),
                                  sampler=ParentBased(TraceIdRatioBased(0.01)))
        provider.add_span_processor(BatchSpanProcessor(SafeLogExporter(), max_queue_size=128,
            max_export_batch_size=16, schedule_delay_millis=1000, export_timeout_millis=500))
        return PrivateTraceMiddleware(application, provider.get_tracer("mobster.private-trace"))
    except Exception:
        logging.getLogger(__name__).warning("Optional local OpenTelemetry tracing unavailable")
        return application
