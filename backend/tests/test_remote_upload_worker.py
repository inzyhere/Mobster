import io
import json
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch
from uuid import uuid4

from backend.mobster.remote_upload_worker import RemoteUploadWorker, PinnedPromotion, _job, PREFIX
from backend.mobster.upload_outbox_worker import InvalidScanEvidence, UploadOutboxWorker

TOKEN = "a"*64


def make_job(event="scan_file"):
    upload, content, outbox, owner = (str(uuid4()) for _ in range(4))
    sha = "b"*64
    immutable = f"private/fluxhub/immutable/{content}/{sha}"
    key = f"private/mobster/{owner}/{upload}" if event == "scan_file" else immutable
    version = f"sha256:{sha}:etag:date"
    payload = {"objectKey":key,"sha256":sha,"objectVersion":version}
    return dict(uploadId=upload,contentId=content,event=event,key=key,version=version,
                sha256=sha,sizeBytes=6,mimeType="image/png",immutable=immutable,
                outboxId=outbox,attempts=1,payload=payload,owner=owner)


class RemoteUploadWorkerTests(unittest.TestCase):
    def setUp(self):
        self.db = MagicMock()
        self.storage = MagicMock()
        self.env = {"MOBSTER_REMOTE_UPLOAD_WORKER_TOKEN":TOKEN,
                    "MOBSTER_REMOTE_UPLOAD_WORKER_EXPIRES_AT":
                        (datetime.now(timezone.utc)+timedelta(hours=1)).isoformat()}
        self.relay = RemoteUploadWorker(self.db,self.storage,env=self.env)
        self.application = MagicMock()
        self.handler = self.relay.wrap(self.application)

    def call(self,path,body=None,token=TOKEN,method="POST"):
        status = []
        raw = json.dumps(body if body is not None else {}).encode()
        result = self.handler({"PATH_INFO":PREFIX+path,"REQUEST_METHOD":method,
                               "HTTP_AUTHORIZATION":"Bearer "+token,"CONTENT_LENGTH":str(len(raw)),
                               "wsgi.input":io.BytesIO(raw)},lambda s,h:status.append(s))
        return status[0],json.loads(b"".join(result))

    def test_untrusted_and_expired_operator_never_reads_storage_or_db(self):
        self.assertEqual(self.call("next",token="x")[0],"404 Not Found")
        self.env["MOBSTER_REMOTE_UPLOAD_WORKER_EXPIRES_AT"]="2000-01-01T00:00:00Z"
        self.assertEqual(self.call("next")[0],"404 Not Found")
        self.db.assert_not_called()
        self.storage.assert_not_called()

    def test_invalid_method_and_body_are_rejected(self):
        self.assertEqual(self.call("next",method="GET")[0],"405 Method Not Allowed")
        self.assertEqual(self.call("next",{"unexpected":True})[0],"409 Conflict")
        self.db.assert_not_called()

    @patch("backend.mobster.remote_upload_worker._job")
    @patch("backend.mobster.remote_upload_worker.UploadOutboxWorker")
    def test_next_uses_database_claim_and_exact_immutable_get(self,worker_class,job_func):
        job = make_job()
        worker = worker_class.return_value
        worker.worker_id = str(uuid4())
        worker._claim.return_value=(job["outboxId"],job["uploadId"],job["contentId"],job["payload"],1)
        job_func.return_value=job
        promoted="sha256:"+job["sha256"]+":copy:date"
        self.storage.promote_object.return_value=(job["immutable"],promoted)
        self.storage.create_download_url.return_value=("https://test.storage.aws.neon.tech/b/signed",900)
        status,result=self.call("next")
        self.assertEqual(status,"200 OK")
        claim=self.relay._decode_ticket(result["job"]["ticket"])
        self.assertEqual((claim["worker"],claim["outboxId"],claim["attempts"]),
                         (worker.worker_id,job["outboxId"],1))
        self.assertEqual(claim["promotedVersion"],promoted)
        self.storage.create_download_url.assert_called_once_with(job["immutable"],"scan.bin","image/png",expires_in=900)
        self.assertNotIn("key",result["job"])

    @patch("backend.mobster.remote_upload_worker._job",return_value=None)
    @patch("backend.mobster.remote_upload_worker.UploadOutboxWorker.process_one")
    def test_replay_expired_or_reassigned_claim_is_harmless(self,process,job_func):
        job=make_job()
        ticket=self.relay._ticket(job,str(uuid4()),job["version"])
        for _ in range(2):
            self.assertEqual(self.call("complete",{"ticket":ticket})[1],{"state":"not_claimable"})
        process.assert_not_called()
        self.storage.assert_not_called()
        self.assertEqual(job_func.call_count,2)

    @patch("backend.mobster.remote_upload_worker._job")
    @patch("backend.mobster.remote_upload_worker.UploadOutboxWorker.process_one")
    def test_exact_hash_version_and_current_lease_required(self,process,job_func):
        job=make_job()
        job_func.return_value=job
        version="sha256:"+job["sha256"]+":copy:date"
        worker_id=str(uuid4())
        ticket=self.relay._ticket(job,worker_id,version)
        evidence={"sha256":job["sha256"],"scannerName":"ClamAV","scannerVersion":"ClamAV 1.5.5/28222/Sat Dec 26 11:57:06 2026",
                  "verdict":"clean","findings":{"matches":[]}}
        self.storage.get_object_version.side_effect=[version,job["version"]]
        process.return_value={"processed":True,"state":"completed","safetyState":"clean"}
        self.assertEqual(self.call("complete",{"ticket":ticket,"scan":evidence})[0],"200 OK")
        args=process.call_args[1]["claimed_job"]
        self.assertEqual((args[0],args[1],args[4]),(job["outboxId"],job["uploadId"],1))
        self.assertEqual(job_func.call_args.kwargs["claim"],(job["outboxId"],worker_id,1))
        process.reset_mock()
        self.storage.get_object_version.side_effect=None
        self.storage.get_object_version.return_value="changed"
        self.assertEqual(self.call("complete",{"ticket":ticket,"scan":evidence})[0],"409 Conflict")
        process.assert_not_called()
        self.assertEqual(self.call("complete",{"ticket":ticket[:-1]+"x","scan":evidence})[0],"409 Conflict")

    def test_pinned_promotion_does_not_recopy_or_accept_wrong_source(self):
        job=make_job()
        version="sha256:"+job["sha256"]+":copy:date"
        pinned=PinnedPromotion(self.storage,job,version)
        self.storage.get_object_version.side_effect=[job["version"],version]
        self.assertEqual(pinned.promote_object(job["key"],job["contentId"],job["sha256"],job["version"]),
                         (job["immutable"],version))
        self.storage.promote_object.assert_not_called()
        with self.assertRaises(InvalidScanEvidence):
            pinned.promote_object("wrong",job["contentId"],job["sha256"],job["version"])


class ExactClaimQueryTests(unittest.TestCase):
    def test_only_current_claim_or_one_upload_can_be_selected(self):
        db=MagicMock()
        cur=db.cursor.return_value.__enter__.return_value
        cur.fetchone.return_value=None
        job=make_job()
        claim=(job["outboxId"],str(uuid4()),1)
        self.assertIsNone(_job(db,job["uploadId"],job["event"],claim=claim))
        sql,params=cur.execute.call_args.args
        self.assertIn("o.lease_until>clock_timestamp()",sql)
        self.assertEqual(params[:3],claim)
        self.assertEqual(sql.count("%s"),len(params))
        worker=UploadOutboxWorker(lambda:db,MagicMock(),only_upload_id=job["uploadId"])
        worker._claim(db)
        sql,params=cur.execute.call_args.args
        self.assertIn("AND upload_id = %s::uuid",sql)
        self.assertEqual(sql.count("%s"),len(params))
        self.assertEqual(params[1],job["uploadId"])


class RemoteClientTransferTests(unittest.TestCase):
    @patch("backend.remote_worker_client.requests.get")
    def test_download_accepts_only_exact_hash_size_and_neon_https(self, get):
        import hashlib
        import tempfile
        from pathlib import Path
        from backend.remote_worker_client import _download
        data = b"synthetic safe test fixture"
        digest = hashlib.sha256(data).hexdigest()
        response = get.return_value.__enter__.return_value
        response.status_code = 200
        response.iter_content.return_value = [data]
        job = {"downloadUrl":"https://test.storage.aws.neon.tech/b/private",
               "sha256":digest,"sizeBytes":len(data)}
        with tempfile.TemporaryDirectory() as local:
            storage = _download(job,Path(local)/"object")
            result = storage.download_to_file("local",Path(local)/"copy")
            self.assertEqual(result,{"sha256":digest,"sizeBytes":len(data)})
            self.assertEqual((Path(local)/"copy").read_bytes(),data)
            self.assertFalse(get.call_args.kwargs["allow_redirects"])
            job["sha256"]="a"*64
            with self.assertRaisesRegex(ValueError,"hash or size mismatch"):
                _download(job,Path(local)/"other")
            job["downloadUrl"]="https://invalid.example/private"
            get.reset_mock()
            with self.assertRaises(ValueError):
                _download(job,Path(local)/"other")
            get.assert_not_called()
