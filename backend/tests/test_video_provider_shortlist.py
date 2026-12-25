"""Publisher breadth in bounded public-web hint shortlists."""
import unittest
from unittest.mock import patch


class WebShortlistBreadthTests(unittest.TestCase):
    def test_dominant_web_page_retains_later_direct_publishers(self):
        from backend.mobster.video_discovery_providers import firecrawl
        items = [{'url': f'https://busy.example.org/watch/{i}', 'title': 'Ocean currents'}
                 for i in range(12)]
        other = [{'url': f'https://p{i}.example.org/watch/lesson', 'title': 'Ocean currents'}
                 for i in range(4)]
        items.extend(other)
        items.append({'url': 'https://unrelated.example.org/watch/moon', 'title': 'Moon landing'})
        with patch('backend.mobster.video_discovery_providers._request',
                   return_value={'success': True, 'data': {'web': items}}) as lookup:
            hits = firecrawl('ocean currents')
        lookup.assert_called_once()
        self.assertEqual(len(hits), 12)
        self.assertTrue({r['url'] for r in other}.issubset({h['url'] for h in hits}))
        self.assertEqual(len({h['domain'] for h in hits}), 5)
        self.assertNotIn(items[-1]['url'], {h['url'] for h in hits})


if __name__ == '__main__':
    unittest.main()
