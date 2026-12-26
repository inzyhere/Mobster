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
