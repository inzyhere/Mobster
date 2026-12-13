import io
import json
import unittest
from unittest.mock import MagicMock, Mock, patch
from urllib.parse import urlencode

from mobster.remote_creator_verification import (
    RemoteVerifierApp, RemoteVerifierClient, RemoteVerificationUnavailable,
    encode, sign, validate_job, valid_signature,
)
from mobster.creator_version_verification import CreatorMediaRejected


class RemoteVerificationTests(unittest.TestCase):
    KEY = b"k"*32
    NOW = 1800000000
    NONCE = "a"*32

    def setUp(self):
        self.app=RemoteVerifierApp(self.KEY,Mock(),Mock(),clock=lambda:self.NOW)

    def call(self,payload,*,nonce=None,stamp=None,signature=None):
        body=encode(payload)
        nonce=nonce or self.NONCE
        stamp=self.NOW if stamp is None else stamp
        start=Mock()
        output=b"".join(self.app({"REQUEST_METHOD":"POST","PATH_INFO":"/verify",
            "CONTENT_LENGTH":str(len(body)),"wsgi.input":io.BytesIO(body),
            "HTTP_X_MOBSTER_NONCE":nonce,"HTTP_X_MOBSTER_TIMESTAMP":str(stamp),
            "HTTP_X_MOBSTER_SIGNATURE":signature or sign(self.KEY,"request",nonce,stamp,body)},start))
        status,headers=start.call_args.args
        return status,dict(headers),output

    def job(self):
        return {"url":"https://s3.us-west-002.backblazeb2.com/bucket/key?"+urlencode(
            {"versionId":"v1","X-Amz-Algorithm":"AWS4-HMAC-SHA256","X-Amz-Signature":"a"*64}),
            "versionId":"v1","sha256":"b"*64,"sizeBytes":3,"mimeType":"video/mp4"}

    def test_readiness_response_signed_and_replay_denied(self):
        with patch("mobster.remote_creator_verification.tools_ready",return_value=True):
            status,headers,body=self.call({"operation":"ready"})
        self.assertEqual(status,"200 OK")
        self.assertTrue(json.loads(body)["ready"])
        self.assertTrue(valid_signature(self.KEY,"response",self.NONCE,
            int(headers["X-Mobster-Timestamp"]),body,headers["X-Mobster-Signature"]))
        self.assertEqual(self.call({"operation":"ready"})[0],"409 Conflict")

    def test_bad_signature_and_expired_request_denied(self):
        self.assertEqual(self.call({"operation":"ready"},signature="b"*64)[0],"401 Unauthorized")
        self.assertEqual(self.call({"operation":"ready"},stamp=self.NOW-61)[0],"401 Unauthorized")

    def test_source_domain_and_version_pin_required(self):
        valid=self.job()
        self.assertEqual(validate_job(valid),valid)
        for url in (valid["url"].replace(".com/",".com.example.org/"),
                    valid["url"].replace("versionId=v1","versionId=other"),
                    valid["url"].replace("https:","http:")):
            with self.assertRaises(ValueError):
                validate_job(dict(valid,url=url))

    def test_rejection_and_operational_failure_differ(self):
        with patch("mobster.remote_creator_verification.verify_source",
                   side_effect=CreatorMediaRejected("rejected")):
            status,_,body=self.call(self.job())
        self.assertEqual(status,"200 OK")
        self.assertEqual(json.loads(body),{"state":"rejected","versionId":"v1","sha256":"b"*64})
        with patch("mobster.remote_creator_verification.verify_source",
                   side_effect=RuntimeError("scanner offline")):
            status,_,body=self.call(self.job(),nonce="c"*32)
        self.assertEqual(status,"503 Service Unavailable")
        self.assertNotIn(b"scanner offline",body)

    def test_response_tampering_is_detected(self):
        post=MagicMock()
        response=post.return_value.__enter__.return_value
        response.status_code=200
        response.headers={"X-Mobster-Timestamp":str(self.NOW),"X-Mobster-Signature":"0"*64}
        response.iter_content.return_value=[b'{"ready":true,"maxBytes":100}']
        client=RemoteVerifierClient("https://verifier.example/verify",self.KEY,
            http_post=post,clock=lambda:self.NOW)
        with self.assertRaises(RemoteVerificationUnavailable):
            client._call({"operation":"ready"},5)
        self.assertFalse(post.call_args.kwargs["allow_redirects"])

    def test_request_and_response_signature_domains_differ(self):
        body=encode({"operation":"ready"})
        self.assertNotEqual(sign(self.KEY,"request",self.NONCE,self.NOW,body),
                            sign(self.KEY,"response",self.NONCE,self.NOW,body))
