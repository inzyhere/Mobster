import json
import unittest

from backend.mobster.video_provider_admission import verify_peer, peer_refresh_hint

UID = '7a7a7a7a-1234-4123-8123-123456789abc'
ORIGIN = 'https://media.example.org'
URL = ORIGIN + '/videos/watch/' + UID
HIT = {'url': URL, 'provider_video_uuid': UID}


def metadata(**changes):
    data = {'uuid': UID, 'url': URL, 'name': 'Ocean currents',
            'isLocal': True, 'nsfw': False, 'isLive': False,
            'state': {'id': 1}, 'privacy': {'id': 1},
            'licence': {'id': 1}, 'thumbnailPath': '/static/thumb.jpg',
            'duration': 180}
    data.update(changes)
    return data


class ProviderAdmissionTests(unittest.TestCase):
    def verify(self, data, robots=b'User-agent: *\nDisallow:'):
        calls = []
        def fetcher(url, origin, size, **kwargs):
            calls.append(url)
            return robots if url.endswith('/robots.txt') else json.dumps(data).encode()
        record = verify_peer(HIT, fetcher=fetcher, sleeper=lambda _: None)
        return record, calls

    def test_independent_public_api_record(self):
        record, calls = self.verify(metadata())
        self.assertEqual(record[1], URL)
        self.assertEqual(record[4], 'Ocean currents')
        self.assertEqual(calls, [ORIGIN+'/robots.txt', ORIGIN+'/api/v1/videos/'+UID])

    def test_private_unlicensed_mature_stale_or_wrong_identity(self):
        for changes in ({'nsfw': True}, {'nsfw': None}, {'privacy': {'id': 2}},
                        {'licence': {'id': 0}}, {'isLocal': False},
                        {'isLive': True}, {'state': {'id': 2}}, {'duration': 0},
                        {'isFamilyFriendly': False}, {'uuid': 'invalid'},
                        {'url': ORIGIN+'/videos/watch/other'},
                        {'thumbnailPath': '//other.example.org/file.jpg'}):
            with self.subTest(changes=changes):
                self.assertIsNone(self.verify(metadata(**changes))[0])

    def test_renewal_identity_is_bound_to_original_instance(self):
        api = ORIGIN+'/api/v1/videos/'+UID
        self.assertEqual(peer_refresh_hint(URL, api), HIT)
        self.assertEqual(peer_refresh_hint(ORIGIN+'/w/abcd1234', api)['provider_video_uuid'], UID)
        for endpoint in (api+'?token=private', api+'#fragment', api.replace(ORIGIN, 'https://other.example.org'),
                         api+'/extra', api.replace(UID, 'invalid')):
            self.assertIsNone(peer_refresh_hint(URL, endpoint))
        self.assertIsNone(peer_refresh_hint(ORIGIN+'/videos/watch/not-the-id', api))

    def test_robots_denial_blocks_api(self):
        record, calls = self.verify(metadata(), b'User-agent: *\nDisallow: /api/')
        self.assertIsNone(record)
        self.assertEqual(calls, [ORIGIN+'/robots.txt'])


if __name__ == '__main__':
    unittest.main()
