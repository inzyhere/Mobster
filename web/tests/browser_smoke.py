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
    account_id='aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa'
    post_id='bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb'
    def respond(self,data,status=200):
        raw=json.dumps(data).encode();self.send_response(status)
        self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(raw)))
        self.end_headers();self.wfile.write(raw)
    def do_POST(self):
        url=urlsplit(self.path);q=parse_qs(url.query);op=q.get('operation',[''])[0]
        body=json.loads(self.rfile.read(int(self.headers.get('Content-Length','0'))) or b'{}')
        if url.path!='/account.php': self.send_error(404);return
        if op=='login':
            assert body=={'username':'fixture','password':'fixture-password'}
            return self.respond({'signedIn':True,'accountId':self.account_id})
        assert self.headers.get('X-Mobster-Account')==self.account_id
        if op=='logout':return self.respond({'signedIn':False,'revoked':True})
        if op=='create-post':return self.respond({'postId':self.post_id},201)
        if op=='playlists':return self.respond({'playlistId':body['playlistId'],'name':body.get('name')})
        if op in ['reaction','comments','library','search-history','notifications','unblock','hidden-creators']:return self.respond({'accepted':True,'liked':True,'likeCount':2,'selected':True})
        return self.respond({'code':'invalid_request'},400)
    def do_PATCH(self):
        assert self.headers.get('X-Mobster-Account')==self.account_id
        body=json.loads(self.rfile.read(int(self.headers.get('Content-Length','0'))) or b'{}')
        assert body.get('displayName')=='Updated fixture'
        return self.respond({'accountId':self.account_id})

    def do_GET(self):
        url=urlsplit(self.path)
        if url.path=='/':
            self.path='/assets/v4/shell.html'
            return super().do_GET()
        if url.path=='/account.php':
            q=parse_qs(url.query);op=q.get('operation',[''])[0]
            if op=='session':return self.respond({'signedIn':False,'accountId':None})
            if op=='passkey-status':return self.respond({'available':False})
            assert self.headers.get('X-Mobster-Account')==self.account_id
            if op=='profile':return self.respond({'accountId':self.account_id,'displayName':'Fixture account','username':'fixture','bio':'Fixture profile','followerCount':2})
            if op=='search-history':return self.respond({'queries':['Synced query'],'enabled':True})
            if op=='library':return self.respond({'items':[{'url':'https://example.com/watch','title':'Saved fixture'}],'nextCursor':None})
            if op=='posts':return self.respond({'items':[{'postId':self.post_id,'authorId':self.account_id,'displayName':'Fixture account','body':'Fixture post','publicationState':'published','moderationState':'approved'}],'nextCursor':None})
            if op=='comments':return self.respond({'items':[{'authorName':'Test commenter','body':'Fixture comment','state':'approved'}],'nextCursor':None})
            if op=='playlists':return self.respond({'items':[{'playlistId':self.post_id,'name':'Fixture playlist'}]})
            if op=='relationships':return self.respond({'items':[{'accountId':self.post_id,'username':'example_member','displayName':'Fixture person'}]})
            if op=='hidden-creators':return self.respond({'keys':['youtube:fixture']})
            if op=='subscriptions':return self.respond({'items':[{'key':'youtube:fixture','name':'Fixture creator'}]})
            if op=='uploads':return self.respond({'items':[{'fileName':'Fixture upload','publicationState':'published'}]})
            if op=='music-library':return self.respond({'items':[]})
            return self.respond({'items':[]})
        if url.path=='/api.php':
            q=parse_qs(url.query)
            op=q.get('operation',[''])[0]
            if op=='topics':
                data={'items':[{'topicId':self.account_id,'label':'Music'}]}
            elif op=='feed':
                if q.get('surface')==['shorts']:
                    data={'items':[],'feedSessionToken':'fixture-session','nextCursor':None}
                elif q.get('surface')==['music']:
                    data={'items':[{'contentId':'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa','mediaType':'audio','title':'Fixture music row'}],'feedSessionToken':'fixture-session','nextCursor':None}
                else:
                    item={'contentId':'two' if q.get('cursor') else 'one','mediaType':'text','title':'Second fixture' if q.get('cursor') else 'First fixture','body':'Fixture only','creatorName':'Test publisher'}
                    data={'items':[item,{'contentId':'photo','mediaType':'image','title':'Fixture photo','mediaUrl':'https://example.com/photo.png'}],'feedSessionToken':'fixture-session','nextCursor':None if q.get('cursor') else 'next'}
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
                page.set_default_timeout(7000);errors=[];page.on('pageerror',lambda err:errors.append(str(err)))
                page.route('https://example.com/photo.png',lambda route:route.fulfill(status=200,content_type='image/svg+xml',body='<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16"><rect width="16" height="16" fill="red"/></svg>'));page.goto(self.url);page.get_by_text('First fixture').wait_for();page.locator('.image-post img').wait_for();self.assertEqual(page.locator('.image-post img').get_attribute('src'),'https://example.com/photo.png')
                page.get_by_role('button',name='Create',exact=True).click();page.get_by_role('heading',name='Create').wait_for();page.get_by_role('button',name='Close dialog').click()
                page.get_by_role('button',name='Music',exact=True).click();page.get_by_text('First fixture').wait_for();page.get_by_role('button',name='For You').click();page.get_by_text('First fixture').wait_for()
                self.assertEqual(page.evaluate('document.documentElement.scrollWidth'),viewport['width'])
                page.get_by_role('button',name='Load more').click();page.get_by_text('Second fixture').wait_for()
                page.get_by_role('link',name='Discover').click();page.get_by_text('Nothing here yet').wait_for()
                page.get_by_role('link',name='Music').click();page.get_by_text('Fixture music row').wait_for()
                page.get_by_role('button',name='Play Fixture music row').click();page.get_by_text('Playback unavailable. Try again from the item.').wait_for()
                page.get_by_role('button',name='Close player').click()
                page.get_by_role('link',name='Home',exact=True).click();page.get_by_text('First fixture').wait_for()
                page.get_by_role('button',name='Open search').click();page.get_by_role('searchbox').fill('Example query');page.get_by_role('button',name='Search',exact=True).click()
                page.get_by_text('Fixture video').wait_for();self.assertEqual(page.get_by_text('Fixture article').count(),0)
                self.assertEqual(page.get_by_role('link').filter(has_text='Fixture video').get_attribute('href'),'https://example.com/watch')
                page.get_by_role('button',name='Back',exact=True).click();page.get_by_role('link',name='Me',exact=True).click();page.get_by_role('button',name='Change color theme',exact=False).click()
                self.assertEqual(page.evaluate('document.documentElement.dataset.theme'),'light')
                page.get_by_role('button',name='Change color theme',exact=False).click()
                self.assertEqual(page.evaluate('document.documentElement.dataset.theme'),'dark')
                page.get_by_role('button',name='Back',exact=True).click();page.get_by_role('button',name='Open search').click();page.get_by_role('button',name='Example query',exact=True).wait_for()
                page.get_by_role('button',name='Example query',exact=True).click();page.get_by_text('Fixture video').wait_for()
                page.get_by_role('button',name='Back',exact=True).click();page.get_by_role('button',name='Open search').click();page.get_by_role('button',name='Example query',exact=True).wait_for()

                page.get_by_role('searchbox').fill('failure');page.get_by_role('button',name='Search',exact=True).click()
                page.get_by_text('Couldn’t load search results').wait_for()
                self.assertEqual(errors,[]);page.close()
    def test_authenticated_workflows(self):
        page=self.browser.new_page(viewport={'width':390,'height':844})
        page.set_default_timeout(7000);errors=[];page.on('pageerror',lambda err:errors.append(str(err)))
        page.goto(self.url);page.get_by_role('link',name='Me',exact=True).click()
        page.get_by_role('button',name='Use my password').click();page.get_by_label('Username',exact=True).fill('fixture')
        page.get_by_label('Password',exact=True).fill('fixture-password')
        page.get_by_role('button',name='Sign in',exact=True).click()
        page.locator('#content').get_by_text('Fixture account',exact=True).wait_for()
        page.get_by_role('button',name='Edit profile').click();page.get_by_label('Display name',exact=True).fill('Updated fixture')
        page.get_by_role('button',name='Save profile').click()
        page.locator('#content').get_by_text('Fixture account',exact=True).wait_for()
        page.get_by_role('button',name='Library',exact=True).click()
        page.get_by_role('button',name='Synced query',exact=True).wait_for()
        page.get_by_role('button',name='Saved',exact=True).click()
        page.get_by_text('Saved fixture').wait_for()
        page.get_by_role('button',name='Back',exact=True).click()
        page.get_by_role('button',name='My posts').click()
        page.get_by_text('Fixture post').wait_for()
        page.get_by_role('button',name='Like',exact=True).click()
        page.get_by_role('button',name='Liked · 2',exact=True).wait_for()
        page.get_by_role('button',name='Comments',exact=True).click()
        page.get_by_text('Fixture comment').wait_for()
        page.get_by_label('Write a comment').fill('Test comment')
        page.get_by_role('button',name='Post comment').click()
        page.get_by_role('button',name='Close dialog').click()
        page.get_by_role('button',name='Music playlists').click()
        page.get_by_role('button',name='Fixture playlist').wait_for()
        page.get_by_label('Playlist name').fill('New playlist')
        page.get_by_role('button',name='Create playlist').click()
        page.get_by_role('button',name='Close dialog').click()
        for name,value in [('Followers','Fixture person'),('Following','Fixture person'),('Blocked accounts','Fixture person'),('Hidden creators','youtube:fixture'),('Subscriptions','Fixture creator'),('My uploads','Fixture upload')]:
            page.get_by_role('button',name=name,exact=True).click();page.get_by_text(value,exact=True).wait_for();page.get_by_role('button',name='Close dialog').click()
        page.get_by_role('button',name='Sign out').click()
        page.get_by_role('button',name='Use my password',exact=True).wait_for()
        self.assertEqual(page.evaluate("Object.keys(localStorage).some(k=>/token|password/i.test(k))"),False)
        self.assertEqual(errors,[]);page.close()

if __name__=='__main__':unittest.main()
