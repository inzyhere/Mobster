import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock

from mobster.creator_cloud_onboarding import CloudConsentError
from mobster.creator_b2_onboarding import creator_prefix, B2Authorization
from mobster.creator_multipart import CreatorMultipartTransfer, MultipartTarget, choose_part_size, MIB
from mobster.creator_storage_router import resolve_creator_transfer


class MultipartTests(unittest.TestCase):
    OWNER = "00000000-0000-0000-0000-000000000001"
    CONNECTION = "00000000-0000-0000-0000-000000000002"
    UPLOAD = "00000000-0000-0000-0000-000000000003"
    OTHER = "00000000-0000-0000-0000-000000000004"

    def setUp(self):
        self.client = Mock()
        self.transfer = CreatorMultipartTransfer(self.client, owner=self.OWNER,
            connection_id=self.CONNECTION, provider="backblaze_b2", bucket="mobster-test")
        self.target = MultipartTarget(self.OWNER,self.CONNECTION,self.UPLOAD,
            "backblaze_b2","mobster-test","provider-id",35*MIB,16*MIB)

    def test_part_plan(self):
        self.assertEqual(self.target.part_count,3)
        self.assertEqual(self.target.part_length(3),3*MIB)
        self.assertGreaterEqual(choose_part_size(5*1024**4), 5*MIB)
        self.assertLessEqual((5*1024**4+choose_part_size(5*1024**4)-1)//choose_part_size(5*1024**4),10000)

    def test_initiate_requires_reserved_capacity_and_spending_control(self):
        for reserved,control in ((35*MIB,False),(34*MIB,True)):
            with self.assertRaises(CloudConsentError):
                self.transfer.initiate(self.UPLOAD,35*MIB,"video/mp4",
                    reserved_limit_bytes=reserved,spending_control_verified=control)
        self.client.create_multipart_upload.assert_not_called()

    def test_part_url_scoped_to_exact_bytes(self):
        now=datetime(2026,1,1,tzinfo=timezone.utc)
        self.client.generate_presigned_url.return_value="https://example.invalid/part"
        grant=self.transfer.part_grant(self.target,3,expires_at=now+timedelta(seconds=30),now=now)
        self.assertEqual(grant["sizeBytes"],3*MIB)
        self.assertEqual(grant["offset"],32*MIB)
        self.assertEqual(grant["expiresInSeconds"],30)
        self.assertEqual(self.client.generate_presigned_url.call_args.kwargs["Params"]["ContentLength"],3*MIB)

    def test_cross_connection_and_expired_grant_rejected(self):
        target=MultipartTarget(self.OWNER,self.OTHER,self.UPLOAD,
            "backblaze_b2","mobster-test","provider-id",35*MIB,16*MIB)
        now=datetime(2026,1,1,tzinfo=timezone.utc)
        for selected,expiry in ((target,now+timedelta(seconds=60)),(self.target,now)):
            with self.assertRaises(CloudConsentError):
                self.transfer.part_grant(selected,1,expires_at=expiry,now=now)
        self.client.generate_presigned_url.assert_not_called()

    def test_resume_and_complete_use_provider_parts(self):
        self.client.list_parts.side_effect=[
            {"Parts":[{"PartNumber":1,"Size":16*MIB,"ETag":'"one"'}],
             "IsTruncated":True,"NextPartNumberMarker":1},
            {"Parts":[{"PartNumber":2,"Size":16*MIB,"ETag":'"two"'},
                      {"PartNumber":3,"Size":3*MIB,"ETag":'"three"'}],"IsTruncated":False}]
        self.transfer.complete(self.target)
        parts=self.client.complete_multipart_upload.call_args.kwargs["MultipartUpload"]["Parts"]
        self.assertEqual([p["PartNumber"] for p in parts],[1,2,3])

    def test_incomplete_or_wrong_size_cannot_complete(self):
        for size in (16*MIB,1):
            self.client.list_parts.return_value={"Parts":[{"PartNumber":1,"Size":size,"ETag":'"one"'}]}
            with self.assertRaises(CloudConsentError): self.transfer.complete(self.target)
        self.client.complete_multipart_upload.assert_not_called()

    def test_router_rejects_bucket_switch(self):
        store, factory=Mock(),Mock()
        store.read_authorization.return_value=("backblaze_b2","subject",{
            "bucket_name":"other-bucket","prefix":creator_prefix(self.OWNER)})
        with self.assertRaises(CloudConsentError):
            resolve_creator_transfer(store,self.OWNER,self.CONNECTION,expected_provider="backblaze_b2",
                expected_subject="subject",expected_bucket="mobster-test",expected_bucket_id="bucket123",client_factory=factory)
        factory.assert_not_called()

    def test_router_uses_verified_endpoint(self):
        store,factory=Mock(),Mock()
        store.read_authorization.return_value=("backblaze_b2","subject",{
            "bucket_name":"mobster-test","bucket_id":"bucket123","prefix":creator_prefix(self.OWNER),
            "s3_endpoint":"https://s3.us-west-002.backblazeb2.com","region":"us-west-002",
            "key_id":"id","application_key":"secret"})
        authorize=Mock(return_value=B2Authorization("subject","bucket123","mobster-test",
            creator_prefix(self.OWNER),"https://s3.us-west-002.backblazeb2.com","us-west-002"))
        result=resolve_creator_transfer(store,self.OWNER,self.CONNECTION,expected_provider="backblaze_b2",
            expected_subject="subject",expected_bucket="mobster-test",expected_bucket_id="bucket123",
            client_factory=factory,authorize=authorize)
        authorize.assert_called_once_with(self.OWNER,key_id="id",application_key="secret")
        self.assertEqual(result.client,factory.return_value)
        self.assertEqual(factory.call_args.kwargs["region_name"],"us-west-002")

    def test_router_denies_changed_privacy_or_identity(self):
        store,factory=Mock(),Mock()
        store.read_authorization.return_value=("backblaze_b2","subject",{
            "bucket_name":"mobster-test","bucket_id":"bucket123","prefix":creator_prefix(self.OWNER),
            "s3_endpoint":"https://s3.us-west-002.backblazeb2.com","region":"us-west-002",
            "key_id":"id","application_key":"secret"})
        for authorize in (Mock(side_effect=CloudConsentError("bucket now public")),
                          Mock(return_value=B2Authorization("subject","different","mobster-test",
                              creator_prefix(self.OWNER),"https://s3.us-west-002.backblazeb2.com","us-west-002"))):
            with self.assertRaises(CloudConsentError):
                resolve_creator_transfer(store,self.OWNER,self.CONNECTION,expected_provider="backblaze_b2",
                    expected_subject="subject",expected_bucket="mobster-test",expected_bucket_id="bucket123",
                    client_factory=factory,authorize=authorize)
        factory.assert_not_called()
