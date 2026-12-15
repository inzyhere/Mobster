import io
import json
import unittest
from unittest.mock import patch

from backend.mobster.provider_batch import aggregate, validate, BATCH_PATH, QUOTA_KEY
from backend.mobster.provider_gateway import ProviderUnavailable
from backend.mobster.rate_limit import DatabaseRateLimitMiddleware
from backend.mobster.http_api import FeedHttpApi

SECRET = b"x" * 32
SESSION = "00000000-0000-4000-8000-000000000001"
LANES = {"lanes":[{"provider":"peertube","surface":"home","q":"film"},
                  {"provider":"openverse","surface":"music","q":"film"}]}


def example(provider, secret, account, *, surface, term, cursor, session):
    if provider == "openverse":
        raise ProviderUnavailable()
    return {"provider":provider,"surface":surface,"feedSessionId":SESSION,
            "items":[{"id":"peertube:example","provider":provider,
                      "sourcePage":"https://video.example.org/watch/a",
                      "playbackPolicy":"source_page_only","licenseVerified":False,
                      "mediaUrl":"must-not-be-exposed"}],
            "hasMore":True,"nextCursor":"test_cursor"}


class ProviderBatchTests(unittest.TestCase):
    @patch("backend.mobster.provider_batch.discover_provider", side_effect=example)
    def test_partial_response_keeps_independent_positions(self, discovery):
        result=aggregate(SECRET,None,LANES,lambda provider:(True,0))
        self.assertTrue(result["partial"])
        first,second=result["lanes"]
        self.assertEqual(first["continuation"]["cursor"],"test_cursor")
        self.assertEqual(second["status"],"unavailable")
        self.assertIsNone(second["continuation"]["cursor"])
        self.assertNotIn("mediaUrl",result["items"][0])
        self.assertEqual(discovery.call_count,2)

    @patch("backend.mobster.provider_batch.discover_provider")
    def test_denied_quota_never_calls_provider(self, discovery):
        result=aggregate(SECRET,None,LANES,lambda provider:(False,40))
        self.assertEqual([r["status"] for r in result["lanes"]],["rate_limited","rate_limited"])
        self.assertTrue(all(r["retryAfterSeconds"]==40 for r in result["lanes"]))
        discovery.assert_not_called()

    def test_shape_and_scope(self):
        with self.assertRaises(ValueError):
            validate({"lanes":[{"provider":"openverse","surface":"shorts","q":"film"}]})
        with self.assertRaises(ValueError):
            validate({"lanes":[LANES["lanes"][0]]*2})
        with self.assertRaises(ValueError):
            validate({"lanes":[dict(LANES["lanes"][0],cursor="abc")]})

    def test_existing_quota_buckets(self):
        m=DatabaseRateLimitMiddleware(lambda *_: [b"ok"],lambda:None,SECRET)
        calls=[]
        m._consume_many=lambda buckets:(calls.extend(buckets) or (True,1))
        for provider,path in (("peertube","/feed/providers/peertube"),("openverse","/feed/providers/openverse")):
            calls.clear()
            m({"PATH_INFO":path,"REQUEST_METHOD":"GET"},lambda *_:None)
            direct=list(calls)
            calls.clear()
            m._reserve_batch_provider(provider,"unknown")
            self.assertEqual(direct,calls)

    @patch("backend.mobster.provider_batch.enabled",return_value=True)
    def test_missing_trusted_quota_fails_closed(self, flag):
        api=FeedHttpApi(lambda:self.fail("unexpected DB access"),SECRET,lambda _:None)
        raw=json.dumps(LANES).encode()
        statuses=[]
        api({"PATH_INFO":BATCH_PATH,"REQUEST_METHOD":"POST","CONTENT_TYPE":"application/json",
             "CONTENT_LENGTH":str(len(raw)),"wsgi.input":io.BytesIO(raw)},
            lambda status,headers:statuses.append(status))
        self.assertEqual(statuses,["503 Service Unavailable"])

    @patch("backend.mobster.provider_batch.enabled",return_value=False)
    def test_disabled_flag_distinct_from_limiter_failure(self, flag):
        api=FeedHttpApi(lambda:self.fail("unexpected DB access"),SECRET,lambda _:None)
        raw=json.dumps(LANES).encode()
        statuses=[]
        body=api({"PATH_INFO":BATCH_PATH,"REQUEST_METHOD":"POST","CONTENT_TYPE":"application/json",
             "CONTENT_LENGTH":str(len(raw)),"wsgi.input":io.BytesIO(raw),
             QUOTA_KEY:lambda _:self.fail("disabled route must not reserve quota")},
            lambda status,headers:statuses.append(status))
        self.assertEqual(statuses,["503 Service Unavailable"])
        self.assertEqual(json.loads(b"".join(body))["code"],"provider_batch_disabled")

    def test_exact_unicode_query_echo(self):
        lane={"provider":"openverse","surface":"music","q":"Straße   Jazz"}
        result=aggregate(SECRET,None,{"lanes":[lane]},lambda provider:(False,20))
        self.assertEqual(result["lanes"][0]["q"],lane["q"])
