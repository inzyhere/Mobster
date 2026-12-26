import unittest
from unittest.mock import Mock, MagicMock, patch
from types import SimpleNamespace

from mobster.creator_upload_policy import creator_upload_options, connection_limit
from mobster.creator_catalogue_delivery import CreatorCatalogueDelivery
from mobster.creator_owner_uploads import merge_owner_uploads
from mobster.http_api import create_feed_app


class CreatorUploadUiPolicyTests(unittest.TestCase):
    OWNER = "00000000-0000-0000-0000-000000000001"

    def test_advertised_byos_limit_is_one_gib(self):
        db = MagicMock()
        db.__enter__.return_value = db
        db.cursor.return_value.__enter__.return_value.fetchone.return_value = (0,)
        cap = 1024**3
        evidence = SimpleNamespace(available_bytes=5*cap, provider_file_limit=5*cap,
            processing_limit=5*cap, platform_limit=5*cap, delivery_verified=True,
            spending_control_verified=True)
        with patch.dict("os.environ", {"MOBSTER_IMMEDIATE_PROCESSING_LIMIT_BYTES": str(5*cap)}):
            self.assertEqual(connection_limit(lambda:db, evidence, "backblaze_b2", "subject"), cap)

    def test_factory_accepts_optional_publication_service(self):
        publisher = Mock()
        api = create_feed_app(Mock(), b"x"*32, Mock(), creator_publication_service=publisher)
        self.assertIs(api.creator_publication_service,publisher)

    def test_no_services_no_creator_choices(self):
        self.assertEqual(creator_upload_options(SimpleNamespace(),self.OWNER),[])

    def test_mismatched_delivery_never_advertises_upload(self):
        multipart=Mock()
        api=SimpleNamespace(creator_multipart_service=multipart,
            creator_publication_service=SimpleNamespace(multipart=multipart),
            media_delivery=CreatorCatalogueDelivery(None,Mock()))
        self.assertEqual(creator_upload_options(api,self.OWNER),[])
        multipart.store.list_connections.assert_not_called()

    def test_capacity_subtracts_reservations(self):
        multipart=MagicMock()
        db=MagicMock()
        multipart.connect.return_value.__enter__.return_value=db
        db.cursor.return_value.__enter__.return_value.fetchone.return_value=(200,)
        multipart.store.list_connections.return_value=[{"provider":"backblaze_b2",
            "state":"authorized","connectionId":"connection"}]
        multipart.store.read_authorization.return_value=("backblaze_b2","subject",
            {"bucket_name":"bucket","bucket_id":"id"})
        multipart._verified.return_value=SimpleNamespace(available_bytes=1000,
            provider_file_limit=1000,processing_limit=900,platform_limit=1000,
            spending_control_verified=True,delivery_verified=True)
        api=SimpleNamespace(creator_multipart_service=multipart,
            creator_publication_service=SimpleNamespace(multipart=multipart,scanner=Mock(),extractor=Mock()),
            media_delivery=CreatorCatalogueDelivery(None,multipart))
        options=creator_upload_options(api,self.OWNER)
        self.assertEqual(options,[{"provider":"backblaze_b2","connectionId":"connection","maxUploadBytes":800}])

    def test_history_merges_and_respects_limit(self):
        old={"uploadId":"a","createdAt":"2026-01-01"}
        new={"uploadId":"b","createdAt":"2026-01-02","creatorCloud":True}
        self.assertEqual(merge_owner_uploads({"items":[old]},[new],1),{"items":[new],"count":1})
