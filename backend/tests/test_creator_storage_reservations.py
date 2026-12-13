import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock
from mobster.creator_storage_reservations import CapacityEvidence, reserve_creator_capacity
from mobster.creator_cloud_onboarding import CloudConsentError


class CreatorStorageReservationTests(unittest.TestCase):
    OWNER = "00000000-0000-0000-0000-000000000001"
    CONNECTION = "00000000-0000-0000-0000-000000000002"
    UPLOAD = "00000000-0000-0000-0000-000000000003"

    def setUp(self):
        self.now = datetime(2026,12,13,tzinfo=timezone.utc)
        self.db = MagicMock()
        self.cur = self.db.cursor.return_value.__enter__.return_value
        self.evidence = CapacityEvidence(self.OWNER,self.CONNECTION,"backblaze_b2",
            "subject",1000,1000,1000,1000,self.now,True,True)

    def reserve(self,evidence,size=500):
        return reserve_creator_capacity(self.db,self.OWNER,self.UPLOAD,size,evidence,now=self.now)

    def test_missing_stale_or_unverified_capacity_denied_before_db(self):
        for evidence in (None,replace(self.evidence,spending_control_verified=False),
                         replace(self.evidence,observed_at=self.now-timedelta(seconds=61))):
            with self.assertRaises(CloudConsentError):
                self.reserve(evidence)
        self.db.cursor.assert_not_called()

    def test_account_wide_reservations_reduce_limit(self):
        self.cur.fetchone.side_effect = [(self.CONNECTION,),None,(600,)]
        with self.assertRaises(CloudConsentError):
            self.reserve(self.evidence)
        self.assertIn("provider_subject",self.cur.execute.call_args.args[0])
        self.assertFalse(any("INSERT" in c.args[0] for c in self.cur.execute.call_args_list))

    def test_reservation_is_persisted_under_account_lock(self):
        self.cur.fetchone.side_effect = [(self.CONNECTION,),None,(100,)]
        self.assertTrue(self.reserve(self.evidence))
        self.assertIn("pg_advisory_xact_lock",self.cur.execute.call_args_list[0].args[0])
        self.assertEqual(self.cur.execute.call_args.args[1],
            (self.UPLOAD,self.OWNER,self.CONNECTION,"backblaze_b2","subject",500))

    def test_replayed_reservation_is_not_inserted_twice(self):
        self.cur.fetchone.side_effect = [(self.CONNECTION,),
            (self.OWNER,self.CONNECTION,"backblaze_b2","subject",500,None)]
        self.assertFalse(self.reserve(self.evidence))
        self.assertFalse(any("INSERT" in c.args[0] for c in self.cur.execute.call_args_list))
