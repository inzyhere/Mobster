import json
import unittest

from backend.mobster.video_provider_admission import verify_peer, peer_refresh_hint, verify_archive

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
    def verify(self, data, robots=b'User-agent: *\nDisallow:', **options):
        calls = []
        def fetcher(url, origin, size, **kwargs):
            calls.append(url)
            return robots if url.endswith('/robots.txt') else json.dumps(data).encode()
        record = verify_peer(HIT, fetcher=fetcher, sleeper=lambda _: None, **options)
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

    def test_public_search_uses_publisher_thumbnail_array_and_creator_without_reuse_grant(self):
        thumb='https://media.example.org/thumbnails/art.jpg'
        data=metadata(licence=None,nsfw=True,isFamilyFriendly=False,thumbnailPath=None,
                      account={'displayName':'Ocean Studio'},
                      thumbnails=[None,{'fileUrl':'https://127.0.0.1/bad.jpg'},
                                  {'fileUrl':thumb+'?access=private'},{'fileUrl':thumb}])
        record,calls=self.verify(data,public_metadata=True)
        self.assertEqual((record[4],record[5],record[10]),('Ocean currents',thumb,'Ocean Studio'))
        self.assertEqual(calls,[ORIGIN+'/robots.txt',ORIGIN+'/api/v1/videos/'+UID])
        self.assertIsNone(self.verify(data)[0])
        self.assertEqual(self.verify(metadata(licence={'id':5}),public_metadata=True)[0][1],URL)
        self.assertIsNone(self.verify(metadata(isLive=True,duration=0),public_metadata=True)[0][6])

    def test_public_listing_keeps_publisher_access_and_identity_checks(self):
        for change in ({'privacy':{'id':2}},{'privacy':{'id':True}},{'isLocal':False},
                       {'blacklisted':True},{'passwordProtected':True},{'state':{'id':2}},
                       {'url':ORIGIN+'/videos/watch/other'},{'uuid':'bad'},{'duration':0},
                       {'thumbnailPath':None,'thumbnails':[{'fileUrl':'http://media.example.org/a.png'}]}):
            with self.subTest(change=change):
                self.assertIsNone(self.verify(metadata(**change),public_metadata=True)[0])
        record,calls=self.verify(metadata(),b'User-agent: *\nDisallow: /api/',public_metadata=True)
        self.assertIsNone(record)
        self.assertEqual(calls,[ORIGIN+'/robots.txt'])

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



class ArchiveAdmissionTests(unittest.TestCase):
    def verify(self, *, changes=None, files=None, url='https://archive.org/details/ocean-test', robots=b'User-agent: *\nDisallow:'):
        meta = {'identifier': 'ocean-test', 'mediatype': 'movies', 'title': 'Ocean currents',
                'licenseurl': 'https://creativecommons.org/licenses/by/4.0/'}
        meta.update(changes or {})
        data = {'metadata': meta, 'files': files if files is not None else [
            {'name': 'movie.mp4', 'length': '180.25'}]}
        calls = []
        def fetcher(target, origin, size, **kwargs):
            calls.append(target)
            return robots if target.endswith('/robots.txt') else json.dumps(data).encode()
        return verify_archive({'url': url}, fetcher=fetcher, sleeper=lambda _: None), calls

    def test_public_metadata_verified_without_fetching_media(self):
        record, calls = self.verify()
        self.assertEqual(record[4], 'Ocean currents')
        self.assertEqual(record[6], 180)
        self.assertEqual(calls, ['https://archive.org/robots.txt',
                                 'https://archive.org/metadata/ocean-test'])

    def test_verified_archive_description_is_bounded_publisher_metadata(self):
        record,_=self.verify(changes={'description':'Glaciers shape valleys'})
        self.assertEqual(record[10],'Glaciers shape valleys')
        record,_=self.verify(changes={'description':'x'*1025})
        self.assertIsNone(record[10])

    def test_public_metadata_does_not_require_media_reuse_license(self):
        for license_url in (None, 'https://creativecommons.org/licenses/by-nc/4.0/'):
            with self.subTest(license_url=license_url):
                record, calls = self.verify(changes={'licenseurl': license_url})
                self.assertEqual(record[4], 'Ocean currents')
                self.assertEqual(len(calls), 2)

    def test_reject_restricted_wrong_identity_or_nonmovie(self):
        for changes in ({'access-restricted-item': 'true'},
                        {'identifier': 'other'}, {'mediatype': 'texts'}, {'private': True}):
            with self.subTest(changes=changes):
                self.assertIsNone(self.verify(changes=changes)[0])
        for files in ([], [{'name': 'book.pdf', 'length': '180'}],
                      [{'name': 'movie.mp4', 'length': '180', 'private': 'true'}],
                      [{'name': 'a.mp4', 'length': '180'}, {'name': 'b.mp4', 'length': '400'}]):
            self.assertIsNone(self.verify(files=files)[0])

    def test_reject_noncanonical_url_and_robots_denial(self):
        for url in ('https://archive.org/details/..', 'https://archive.org/details/ocean-test?x=1',
                    'https://other.example.org/details/ocean-test'):
            self.assertEqual(self.verify(url=url), (None, []))
        self.assertEqual(self.verify(robots=b'User-agent: *\nDisallow: /metadata/'),
                         (None, ['https://archive.org/robots.txt']))


if __name__ == '__main__':
    unittest.main()

class ArchiveContextRecallTests(unittest.TestCase):
    def test_one_bounded_context_query_and_description_hint(self):
        from urllib.parse import parse_qs,urlsplit
        from unittest.mock import patch
        from backend.mobster.video_search import archive_page
        phrase='clay pot spinning pottery wheel hands'
        payload={'response':{'numFound':1,'docs':[{
            'identifier':'sample-movie','mediatype':'movies','title':'Potter and clay wheel',
            'description':'Traditional pottery spinning by hand'}]}}
        with patch('backend.mobster.video_search.read_json',return_value=payload) as fetch:
            candidates,_=archive_page(None,phrase,0,20,discovery_recall=True)
            args=parse_qs(urlsplit(fetch.call_args.args[1]).query)
            self.assertEqual(fetch.call_count,1)
            self.assertIn('mediatype:movies',args['q'][0])
            self.assertIn('NOT access-restricted-item:true',args['q'][0])
            self.assertIn('description:',args['q'][0])
            self.assertLess(len(args['q'][0]),1000)
            self.assertIn('description',args['fl[]'])
            self.assertEqual(candidates[0]['_publisher_description'],'Traditional pottery spinning by hand')
    def test_bounded_natural_prose_and_no_html_execution(self):
        from backend.mobster.video_search import bounded_catalogue_description
        raw='<p>'+('clay pottery wheel and hands. '*100)+'</p><script>bad</script>'
        value=bounded_catalogue_description(raw)
        self.assertLessEqual(len(value.encode()),1024)
        self.assertIn('clay pottery wheel',value)
        self.assertNotIn('<',value)
        self.assertNotIn('bad',value)
        self.assertIsNone(bounded_catalogue_description('x'*1025))
