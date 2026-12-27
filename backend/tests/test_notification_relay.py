from unittest import TestCase
from unittest.mock import Mock, patch

from backend.mobster.notification_relay import NotificationRelay


class NotificationRelayTests(TestCase):
    @patch("backend.mobster.notification_relay.process_one")
    @patch("backend.mobster.notification_relay.drain_live_notices", return_value=0)
    @patch("backend.mobster.notification_relay.drain_publication_notices", side_effect=[1,0])
    def test_fanout_does_not_require_push_credentials(self,publication,live,process):
        connect=Mock()
        relay=NotificationRelay(connect,env={})
        relay._drain()
        self.assertEqual(publication.call_count,2)
        live.assert_called_once_with(connect)
        process.assert_not_called()

    def test_wakeup_only_after_real_authenticated_api_call(self):
        relay=NotificationRelay(Mock(),env={})
        relay.wake=Mock()
        def app(environ,start_response):
            # Prefix middleware can mutate PATH_INFO in-place.
            environ["PATH_INFO"]="/me/notifications"
            return [b"ok"]
        handler=relay.wrap(app)
        handler({"PATH_INFO":"/health","HTTP_AUTHORIZATION":"ignored"},Mock())
        handler({"PATH_INFO":"/v1/me/notifications"},Mock())
        relay.wake.assert_not_called()
        handler({"PATH_INFO":"/v1/me/notifications","HTTP_AUTHORIZATION":"Bearer foo"},Mock())
        relay.wake.assert_called_once()

    @patch("backend.mobster.notification_relay.drain_live_notices", return_value=0)
    @patch("backend.mobster.notification_relay.drain_publication_notices", return_value=0)
    def test_request_during_drain_is_not_lost(self, publication, live):
        relay=NotificationRelay(Mock(),env={})
        relay._running=True
        relay.wake()
        self.assertTrue(relay._pending)
        relay._pending_delay=Mock(return_value=None)
        relay._schedule_locked=Mock()
        relay._drain()
        relay._schedule_locked.assert_called_once_with(5)
        self.assertFalse(relay._running)

    @patch("backend.mobster.notification_relay.drain_live_notices", return_value=0)
    @patch("backend.mobster.notification_relay.drain_publication_notices", return_value=0)
    def test_deferred_publication_schedules_only_real_due_job(self, publication, live):
        relay=NotificationRelay(Mock(),env={})
        relay._schedule_locked=Mock()
        relay._pending_delay=Mock(return_value=117.0)
        relay._drain()
        relay._schedule_locked.assert_called_once_with(117.0)
        relay._schedule_locked.reset_mock()
        relay._pending_delay.return_value=None
        relay._drain()
        relay._schedule_locked.assert_not_called()
