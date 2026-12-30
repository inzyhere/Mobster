import json
import unittest
from concurrent.futures import ThreadPoolExecutor

from mobster.route_latency import RouteLatency, RouteLatencyMiddleware, BOUNDS_MS


class Clock:
    value = 0.0

    def __call__(self):
        return self.value


class Logger:
    def __init__(self):
        self.rows = []

    def info(self, _template, message):
        self.rows.append(json.loads(message))


class RouteLatencyTest(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.logger = Logger()
        self.metrics = RouteLatency(self.clock, self.logger)

    def test_fixed_bins_and_overflow_and_window(self):
        self.clock.value = 0.02
        for _ in range(19):
            self.metrics.record("/v1/feed", "GET", "200 OK", 0.0)
        self.clock.value = 0.1
        self.metrics.record("/v1/feed", "GET", "200 OK", 0.0)
        self.clock.value = 61
        self.metrics.record("/v1/search", "secret-method", "999 secret", 0)
        self.clock.value = 121
        self.metrics.record("/v1/feed", "GET", "200 OK", 121)
        first, second = self.logger.rows
        self.assertEqual(first["count"], 20)
        self.assertEqual(first["histogram"][1], 19)
        self.assertEqual(first["p95_upper_ms"], 25)
        self.assertEqual(first["bounds_ms"], list(BOUNDS_MS))
        self.assertEqual(second["method"], "OTHER")
        self.assertEqual(second["status_family"], "other")
        self.assertIsNone(second["p95_upper_ms"])
        self.assertEqual(second["histogram"][-1], 1)
        self.assertNotIn("secret", json.dumps(self.logger.rows))

    def test_exact_route_and_wsgi_lazy_semantics(self):
        class Body:
            closed = False

            def __iter__(self):
                self.outer.clock.value = 0.01
                self.write = self.start("200 OK", [("X-Test", "secret")])
                self.start("200 OK", [])
                yield b"unchanged"

            def close(self):
                self.closed = True

        body = Body()
        body.outer = self
        def app(environ, start):
            body.start = start
            return body
        callbacks = []
        def start(status, headers, exc_info=None):
            callbacks.append((status, headers))
            return "write"
        wrapped = RouteLatencyMiddleware(app, self.metrics)
        env = {"PATH_INFO": "/v1/feed", "REQUEST_METHOD": "GET", "QUERY_STRING": "secret", "HTTP_AUTHORIZATION": "secret"}
        result = wrapped(env, start)
        self.assertIs(result, body)
        self.assertFalse(self.metrics._histograms)
        self.assertEqual(list(result), [b"unchanged"])
        self.assertEqual(body.write, "write")
        self.assertEqual(len(callbacks), 2)
        result.close()
        self.assertTrue(body.closed)
        self.clock.value = 61
        self.metrics.record("/v1/feed", "GET", "200 OK", 61)
        self.assertEqual(self.logger.rows[0]["count"], 1)
        self.assertNotIn("secret", json.dumps(self.logger.rows))
        self.metrics.record("/v1/feed/secret", "GET", "200 OK", 0)
        self.assertEqual(len(self.metrics._histograms), 1)

    def test_start_response_failure_and_metrics_failure(self):
        def app(env, start):
            start("200 OK", [])
            return [b"ok"]
        wrapped = RouteLatencyMiddleware(app, self.metrics)
        env = {"PATH_INFO": "/v1/feed"}
        def broken(*args):
            raise RuntimeError("downstream")
        with self.assertRaisesRegex(RuntimeError, "downstream"):
            wrapped(env, broken)
        self.assertFalse(self.metrics._histograms)
        self.metrics.record = broken
        self.assertEqual(wrapped(env, lambda *args: None), [b"ok"])

    def test_unknown_route_passes_through_without_instrumentation(self):
        def bad_clock():
            self.fail("unlisted route must not call the metrics clock")
        self.metrics.clock = bad_clock
        def app(env, start):
            self.assertEqual(env["PATH_INFO"], "/v1/feed/private-id")
            start("404 Not Found", [])
            return [b"original"]
        wrapped = RouteLatencyMiddleware(app, self.metrics)
        self.assertEqual(wrapped({"PATH_INFO": "/v1/feed/private-id"}, lambda *args: None),
                         [b"original"])
        self.assertFalse(self.metrics._histograms)

    def test_concurrent_observations(self):
        self.clock.value = 0.02
        with ThreadPoolExecutor(max_workers=8) as executor:
            list(executor.map(lambda _: self.metrics.record("/v1/feed", "GET", "200 OK", 0), range(2000)))
        self.clock.value = 61
        self.metrics.record("/v1/feed", "GET", "200 OK", 61)
        self.assertEqual(self.logger.rows[0]["count"], 2000)
        self.assertEqual(self.logger.rows[0]["p95_upper_ms"], 25)


if __name__ == "__main__":
    unittest.main()
