import unittest
from unittest.mock import MagicMock, patch
from backend.mobster.music_offline_policy import change_permission, listener_downloads_enabled, LISTENER_CONDITION
from backend.mobster.feed_repository import ModeratorAccessDenied
from backend.mobster.rate_limit import DatabaseRateLimitMiddleware

ASSET="11111111-1111-4111-8111-111111111111"
OWNER="22222222-2222-4222-8222-222222222222"
OTHER="33333333-3333-4333-8333-333333333333"
PERMISSION="44444444-4444-4444-8444-444444444444"


class MusicOfflinePolicyTests(unittest.TestCase):
    def setUp(self):
        self.connection=MagicMock()
        self.cur=self.connection.cursor.return_value.__enter__.return_value

    def test_default_disabled(self):
        with patch.dict("os.environ", {}, clear=True):
            self.assertFalse(listener_downloads_enabled())

    def test_other_account_cannot_request(self):
        self.cur.fetchone.return_value=(OWNER,)
        with self.assertRaises(PermissionError):
            change_permission(self.connection, OTHER, ASSET,
                {"action":"request","permissionId":PERMISSION,"evidence":"license","attested":True})

    def test_creator_cannot_approve(self):
        self.cur.fetchone.side_effect=[(OWNER,), (1,)]
        with self.assertRaises(ModeratorAccessDenied):
            change_permission(self.connection, OWNER, ASSET,
                {"action":"approve","permissionId":PERMISSION,"reviewNote":"reviewed"})

    def test_request_does_not_grant_permission(self):
        self.cur.fetchone.side_effect=[(OWNER,), None, None, (PERMISSION,)]
        result=change_permission(self.connection, OWNER, ASSET,
            {"action":"request","permissionId":PERMISSION,"evidence":"license","attested":True})
        self.assertEqual(result["state"],"pending")
        self.assertIn("p.state = 'approved'", LISTENER_CONDITION)
        self.assertIn("p.object_sha256 = u.verified_sha256", LISTENER_CONDITION)

    def test_owner_can_revoke(self):
        self.cur.fetchone.side_effect=[(OWNER,), (PERMISSION,)]
        self.assertEqual(change_permission(self.connection, OWNER, ASSET,
            {"action":"revoke","permissionId":PERMISSION})["state"],"revoked")

    def test_rate_limit(self):
        self.assertEqual(DatabaseRateLimitMiddleware._policy(
            "/music/tracks/"+ASSET+"/download-policy","POST"),("music-download-policy",15,60))
