"""Local guest search smoke. Uses Chromium, PHP CLI and no public network."""
from pathlib import Path
import os
import json
import shutil
import socket
import subprocess
import tempfile
import time
import urllib.request
from urllib.error import HTTPError
from playwright.sync_api import sync_playwright

web = Path(__file__).resolve().parents[1]
host = 'search.mobster.online'
row = dict(title='Ocean currents', url='https://video.example.org/watch/1',
           content_type='video', duration='812')


def start_server(root):
    for name in ('gateway.php', 'transport.php'):
        shutil.copy(web/'public'/name, root/name)
    site = root/'search'
    shutil.copytree(web/'search',site)
    for name in ('core.js','logo.svg'):
        shutil.copy(web/'public/assets'/name,site/name)
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0))
        port = sock.getsockname()[1]
    address = f'127.0.0.1:{port}'
    # No cURL extension. Test requests never need the production upstream.
    server = subprocess.Popen([os.getenv('PHPBIN','php'),'-n','-S',address,'-t',str(site)],
                              stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    return server, 'http://'+address+'/'


def test_api(url):
    def call(data, origin='https://'+host):
        req = urllib.request.Request(url, json.dumps(data).encode(), headers={
            'Host':host, 'Origin':origin, 'Content-Type':'application/json'})
        try:
            return urllib.request.urlopen(req,timeout=2).status
        except HTTPError as error:
            return error.code
    for _ in range(50):
        try:
            if call({},'https://invalid.example') == 403:
                break
        except OSError:
            time.sleep(.05)
    else:
        raise AssertionError('search gateway did not reject foreign origin')
    assert call(dict(operation='feed',q='test')) == 400
    assert call(dict(q='test',page='1',refresh='1')) == 400
    assert call(dict(q='test',page='0',cursor='unexpected')) == 400
    assert call(dict(q='test',personalized='1')) == 400
    assert call(dict(q='test',kind='suggest',personalized='1')) == 400
    assert call(dict(q='test',kind='suggest',refresh='1')) == 400
    assert call(dict(q='x',kind='suggest')) == 400
    assert call(dict(q='ocean',kind='suggest',page='1')) == 400
    assert call(dict(q='ocean',kind='suggest')) == 503  # no cURL
    return urllib.request.urlopen(urllib.request.Request(url,headers={'Host':host})).read()


def render(browser,url,html,width):
    page = browser.new_page(viewport={'width':width,'height':820})
    requests, errors = [], []
    page.on('pageerror', lambda err:errors.append(str(err)))
    def mock(route):
        request=route.request
        if request.url != url:
            if request.url.startswith(url):
                return route.continue_()
            return route.abort()
        if request.method=='GET':
            return route.fulfill(body=html,content_type='text/html; charset=utf-8')
        data=request.post_data_json
        requests.append(data)
        assert 'cookie' not in request.headers
        if data.get('kind') == 'suggest':
            assert set(data) == {'q','kind'}
            return route.fulfill(json={'suggestions':['Ocean currents','Ocean waves','Ocean currents',
                '<script>not executable</script>', 12, 'x'*513, 'extra outside limit']})
        if data['q']=='missing':
            return route.fulfill(status=429,body='{}')
        if data['q']=='late':
            if 'refresh' not in data:
                return route.fulfill(json={'discovery':'partial','results':[],
                                           'recheck_after_seconds':None})
            return route.fulfill(json={'discovery':'partial',
                'recheck_after_seconds':None,
                'results':[dict(row,title='Late publisher match')]})
        if data['q']=='warm':
            if 'refresh' not in data:
                return route.fulfill(json={'discovery':'partial','results':[row],
                                           'recheck_after_seconds':None})
            return route.fulfill(json={'results':[row,dict(row,title='Live match',url=row['url']+'c')]})
        if data['page']=='1':
            return route.fulfill(json={'results':[row,dict(row,title='Lesson two',url=row['url']+'b')]})
        if 'refresh' not in data:
            return route.fulfill(json={'discovery':'discovering','results':[],
                                       'recheck_after_seconds':None})
        return route.fulfill(json={'results':[row,dict(row,content_type='text'),
            dict(row,url='javascript:alert(1)')],'has_more':True,'next_cursor':'signed'})
    page.route('**/*',mock)
    page.goto(url)
    notice = page.locator('#notice')
    assert notice.is_visible()
    assert all(name in notice.inner_text() for name in ('Firecrawl', 'Dailymotion', 'FreeSerp', 'Sepia Search', 'Internet Archive'))
    assert not requests
    page.fill('#query','o')
    page.wait_for_timeout(350)
    assert not requests
    page.fill('#query','oc')
    page.fill('#query','ocean')
    page.wait_for_selector('#suggestions li')
    assert requests == [{'q':'ocean','kind':'suggest'}]
    assert page.locator('#suggestions li').count()==3
    assert page.locator('#suggestions script').count()==0
    assert page.locator('#query').get_attribute('aria-expanded') == 'true'
    page.press('#query','ArrowDown')
    assert page.locator('#query').get_attribute('aria-activedescendant')=='suggestion-0'
    page.press('#query','Escape')
    assert page.locator('#suggestions').is_hidden()
    requests.clear()
    if os.getenv('PREVIEW_DIR'):
        page.screenshot(path=f"{os.environ['PREVIEW_DIR']}/search-{width}.png")
    page.click('#theme')
    page.fill('#query','topic')
    page.press('#query','Enter')
    page.wait_for_selector('.card', timeout=5000)
    assert page.locator('.card').count()==1 and page.locator('.time').inner_text()=='13:32'
    assert requests == [{'q':'topic','page':'0'},{'q':'topic','page':'0','refresh':'1'}]
    assert 'topic' not in page.url
    page.click('#more')
    page.wait_for_selector('text=Lesson two')
    assert len(page.locator('.card').all())==2 and requests[-1]['cursor']=='signed'
    page.fill('#query','ocean')
    page.wait_for_selector('#suggestion-0')
    assert page.locator('.card').count()==2  # drafts never erase submitted results
    assert page.locator('#status').inner_text()=='Results for “topic”'
    assert requests[-1]=={'q':'ocean','kind':'suggest'}
    page.press('#query','ArrowDown')
    page.press('#query','Enter')
    page.wait_for_selector('.card')
    assert requests[-2:]==[{'q':'Ocean currents','page':'0'},{'q':'Ocean currents','page':'0','refresh':'1'}]
    assert page.locator('#suggestions').is_hidden()
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    page.fill('#query','warm')
    page.press('#query','Enter')
    page.wait_for_selector('.card')
    page.locator('.card').first.focus()
    page.evaluate("window.initialSearchCard=document.querySelector('.card')")
    page.wait_for_selector('text=Live match', timeout=5000)
    assert page.evaluate("window.initialSearchCard===document.querySelector('.card')")
    assert page.evaluate("document.activeElement===window.initialSearchCard")
    assert page.locator('.card').count()==2
    assert requests[-2:]==[{'q':'warm','page':'0'},{'q':'warm','page':'0','refresh':'1'}]
    # A verification can finish well past the early poll window.
    # Advance the browser clock rather than sleeping for a minute.
    page.clock.install()
    page.fill('#query','late')
    page.press('#query','Enter')
    page.wait_for_selector('text=Looking for videos across more sources')
    assert not page.locator('.card').count()
    page.clock.fast_forward(55000)
    page.wait_for_selector('text=Late publisher match',timeout=5000)
    assert requests[-2:]==[{'q':'late','page':'0'},{'q':'late','page':'0','refresh':'1'}]
    late_requests=len(requests)
    page.clock.fast_forward(70000)
    assert len(requests)==late_requests  # one late read, never a submit
    page.fill('#query','missing')
    page.press('#query','Enter')
    page.wait_for_selector('text=Too many requests')
    assert not page.locator('.card').count() and not errors
    assert 'missing' not in page.url
    page.close()
    print(width, 'passed')


if __name__=='__main__':
    with tempfile.TemporaryDirectory() as directory:
        server,url=start_server(Path(directory))
        try:
            html=test_api(url)
            with sync_playwright() as pw:
                browser=pw.chromium.launch(executable_path=os.getenv('CHROMIUM_BIN'))
                for width in (360,1280):
                    render(browser,url,html,width)
                browser.close()
        finally:
            server.terminate()
            server.wait(timeout=5)
