"""Deterministic browser contract smoke; fixture rows are never production content."""
import json
import os
import pathlib
import threading
import unittest
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit, parse_qs
from functools import partial
from playwright.sync_api import sync_playwright
ROOT=pathlib.Path(__file__).resolve().parents[1]/"public"

class Server(SimpleHTTPRequestHandler):
    def do_GET(self):
        url=urlsplit(self.path)
        if url.path=='/':
            self.path='/assets/shell.html'
            return super().do_GET()
        if url.path=='/api.php':
            q=parse_qs(url.query)
            op=q.get('operation',[''])[0]
            if op=='feed':
                if q.get('surface')==['shorts']:
                    data={'items':[],'feedSessionToken':'fixture-session','nextCursor':None}
                elif q.get('surface')==['music']:
                    data={'items':[{'contentId':'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa','mediaType':'audio','title':'Fixture music row'}],'feedSessionToken':'fixture-session','nextCursor':None}
                else:
                    item={'contentId':'two' if q.get('cursor') else 'one','mediaType':'text','title':'Second fixture' if q.get('cursor') else 'First fixture','body':'Fixture only','creatorName':'Test publisher'}
                    data={'items':[item],'feedSessionToken':'fixture-session','nextCursor':None if q.get('cursor') else 'next'}
                    if q.get('cursor') and self.headers.get('X-Feed-Session')!='fixture-session':
                        self.send_error(400);return
            elif op=='search':
                if q.get('q')==['failure']:
                    self.send_response(503); self.send_header('Content-Type','application/json'); self.end_headers(); self.wfile.write(b'{"code":"search_unavailable"}'); return
                data={'results':[{'content_type':'video','title':'Fixture video','url':'https://example.com/watch','domain':'example.com'},{'content_type':'web','title':'Fixture article','url':'https://example.com/article'}],'has_more':False}
            elif op=='music-playback':
                data={'mediaUrl':None}
            else:
                self.send_error(400);return
            raw=json.dumps(data).encode()
            self.send_response(200);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(raw)));self.end_headers();self.wfile.write(raw)
            return
        return super().do_GET()
    def log_message(self,*args): pass

class BrowserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server=ThreadingHTTPServer(('127.0.0.1',0),partial(Server,directory=ROOT))
        threading.Thread(target=cls.server.serve_forever,daemon=True).start()
        cls.url=f'http://127.0.0.1:{cls.server.server_port}'
        cls.p=sync_playwright().start()
        cls.browser=cls.p.chromium.launch(executable_path=os.environ.get('CHROMIUM_EXECUTABLE'),args=['--no-sandbox'])
    @classmethod
    def tearDownClass(cls):
        cls.browser.close();cls.p.stop();cls.server.shutdown();cls.server.server_close()
    def test_desktop_and_phone(self):
        for viewport in ({'width':1440,'height':900},{'width':390,'height':844}):
            with self.subTest(viewport=viewport):
                page=self.browser.new_page(viewport=viewport)
                errors=[];page.on('pageerror',lambda err:errors.append(str(err)))
                page.goto(self.url);page.get_by_text('First fixture').wait_for()
                self.assertEqual(page.evaluate('document.documentElement.scrollWidth'),viewport['width'])
                page.get_by_role('button',name='Load more').click();page.get_by_text('Second fixture').wait_for()
                page.get_by_role('link',name='Shorts').click();page.get_by_text('Nothing here yet').wait_for()
                page.get_by_role('link',name='Music').click();page.get_by_text('Fixture music row').wait_for()
                page.get_by_role('button',name='Play Fixture music row').click();page.get_by_text('Playback unavailable. Try again from the item.').wait_for()
                page.get_by_role('button',name='Close player').click()
                page.get_by_role('searchbox').fill('Example query');page.get_by_role('button',name='Search',exact=True).click()
                page.get_by_text('Fixture video').wait_for();self.assertEqual(page.get_by_text('Fixture article').count(),0)
                self.assertEqual(page.get_by_role('link').filter(has_text='Fixture video').get_attribute('href'),'https://example.com/watch')
                page.get_by_role('button',name='Change color theme',exact=False).click()
                self.assertEqual(page.evaluate('document.documentElement.dataset.theme'),'light')
                page.get_by_role('button',name='Change color theme',exact=False).click()
                self.assertEqual(page.evaluate('document.documentElement.dataset.theme'),'dark')
                page.get_by_role('link',name='History').click();page.get_by_role('button',name='Example query',exact=True).wait_for()
                page.go_back();page.get_by_text('Fixture video').wait_for()
                page.get_by_role('link',name='History').click();page.get_by_role('button',name='Example query',exact=True).wait_for()
                page.get_by_role('button',name='Clear').click();page.get_by_text('No recent searches').wait_for()
                page.get_by_role('searchbox').fill('failure');page.get_by_role('button',name='Search',exact=True).click()
                page.get_by_text('Couldn’t load search results').wait_for()
                self.assertEqual(errors,[]);page.close()
if __name__=='__main__':unittest.main()
