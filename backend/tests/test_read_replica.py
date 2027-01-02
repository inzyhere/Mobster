import json
from pathlib import Path
import unittest

from backend.mobster.read_replica import READ_ROUTES, ReadReplicaMiddleware, replica_mode


class ReadReplicaTests(unittest.TestCase):
    def test_replica_requires_explicit_capacity_and_restricted_small_pool(self):
        self.assertFalse(replica_mode({}))
        admission = {"MOBSTER_READ_REPLICA_MODE": "true",
                     "MOBSTER_READ_SCALE_ADMITTED": "true",
                     "MOBSTER_REQUIRE_RESTRICTED_RUNTIME": "true",
                     "MOBSTER_DB_POOL_ENABLED": "true",
                     "MOBSTER_DB_POOL_MAX_SIZE": "3",
                     "MOBSTER_APPLY_MIGRATIONS": "false",
                     "MOBSTER_SEARCH_GATEWAY_ENABLED": "false"}
        self.assertTrue(replica_mode(admission))
        for key, val in [
            ("MOBSTER_READ_SCALE_ADMITTED", "false"),
            ("MOBSTER_REQUIRE_RESTRICTED_RUNTIME", "false"),
            ("MOBSTER_DB_POOL_ENABLED", "false"),
            ("MOBSTER_DB_POOL_MAX_SIZE", "6"),
            ("MOBSTER_APPLY_MIGRATIONS", "true"),
            ("MOBSTER_SEARCH_GATEWAY_ENABLED", "true"),
        ]:
            with self.assertRaises(RuntimeError):
                replica_mode({**admission, key: val})

    def test_only_exact_get_routes_and_probes_delegate(self):
        seen = []

        def app(environ, start_response):
            seen.append(environ)
            start_response("200 OK", [])
            return [b"authoritative"]

        wrapper = ReadReplicaMiddleware(app)
        def request(method, path):
            response = {}
            env = {"REQUEST_METHOD": method, "PATH_INFO": path,
                   "HTTP_AUTHORIZATION": "Bearer opaque-fixture"}
            body = b"".join(wrapper(env, lambda s, h: response.update(status=s, headers=dict(h))))
            return response, body
        for route in READ_ROUTES | {"/health", "/ready"}:
            response, body = request("GET", route)
            self.assertEqual(response["status"], "200 OK")
            self.assertEqual(body, b"authoritative")
            self.assertEqual(seen[-1]["HTTP_AUTHORIZATION"], "Bearer opaque-fixture")
        count = len(seen)
        for method, path in [
            ("POST", "/v1/me/profile"), ("GET", "/v1/search"), ("GET", "/v1/feed"),
            ("GET", "/v1/me/library/saved/other"), ("GET", "/v1/media/private-original/x"),
            ("GET", "/v1/auth/accounts"), ("POST", "/v1/me/follow-requests"),
            ("GET", "/v1/operator/moderation"), ("GET", "/v1/me/profile/"), ("HEAD", "/v1/topics"),
        ]:
            response, body = request(method, path)
            self.assertEqual(response["status"], "503 Service Unavailable")
            self.assertEqual(response["headers"]["Cache-Control"], "no-store")
            self.assertEqual(json.loads(body), {"code": "primary_required"})
        self.assertEqual(len(seen), count)

    def test_proxy_and_application_route_sets_cannot_drift(self):
        root = Path(__file__).resolve().parents[2]
        cfg = (root / "deploy/selfhost/read-scale-haproxy.cfg").read_text().splitlines()
        line = next(row.strip() for row in cfg if row.strip().startswith("acl read_path path "))
        self.assertEqual(set(line.split()[3:]), READ_ROUTES)
        self.assertIn("    retries 0", cfg)
