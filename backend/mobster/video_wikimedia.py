"""Official Commons catalogue metadata. Never read media bytes or grant playback.

Source API: https://www.mediawiki.org/wiki/Extension:TimedMediaHandler/API
and https://www.mediawiki.org/wiki/API:Etiquette. The query is supplied by the
existing public-only demand dispatcher. Unlike third-party search snippets,
the publisher's own File: identity + videoinfo are independently observed
public-video evidence. No inference from a file suffix alone.
"""
from urllib.parse import quote, urlencode, urlsplit, unquote

HOST = "commons.wikimedia.org"
ORIGIN = "https://" + HOST
API = ORIGIN + "/w/api.php"
AGENT = "MobsterVideoSearch/1.0 (https://mobster.online/)"
MAX_RESULTS = 12
_VIDEO_EXT = (".webm", ".ogv", ".mp4", ".mov", ".mpeg", ".mpg")


def file_title(url):
    """Accept an exact public Commons File namespace page, never its media URL."""
    if not isinstance(url, str) or len(url)>2048 or any(c.isspace() or ord(c)<32 or c=="\\" for c in url):
        return None
    try:
        p = urlsplit(url)
        if p.scheme!="https" or p.netloc!=HOST or p.query or p.fragment:
            return None
        path = unquote(p.path, errors="strict")
    except (ValueError, UnicodeError):
        return None
    prefix = "/wiki/File:"
    if not path.startswith(prefix):
        return None
    name = path[len(prefix):]
    if (not name or len(name)>250 or "/" in name or "\\" in name or any(ord(c)<32 for c in name)
            or any(c in name for c in "#?") or not name.casefold().endswith(_VIDEO_EXT)):
        return None
    return "File:"+name.replace("_"," ")


def _page_record(page):
    from .video_search import identity, row, specific_video_metadata, episode
    if not isinstance(page,dict) or page.get("ns")!=6 or type(page.get("pageid")) is not int or not 1<=page["pageid"]<2**63:
        return None
    if "missing" in page or "invalid" in page or "redirect" in page:
        return None
    title = page.get("title")
    if not isinstance(title,str) or not title.startswith("File:") or len(title)>255:
        return None
    watch = ORIGIN+"/wiki/"+quote(title.replace(" ","_"),safe=":")
    if file_title(watch) is None:
        return None
    info = page.get("videoinfo")
    if not isinstance(info,list) or len(info)!=1 or not isinstance(info[0],dict):
        return None
    item=info[0]
    # VIDEO + video/* + valid dimensions: reject audio, animation, thumbnails
    # or ordinary Wiki pages. Do not store the underlying video URL.
    mime=item.get("mime")
    if (item.get("mediatype")!="VIDEO" or not isinstance(mime,str) or not mime.startswith("video/")
            or not all(type(item.get(k)) is int and 0<item[k]<=32768 for k in ("width","height"))
            or any(k in item for k in ("filehidden","suppressed","sha1hidden"))):
        return None
    thumb=item.get("thumburl")
    try:
        if (not isinstance(thumb,str) or len(thumb)>2048 or urlsplit(thumb).netloc!="upload.wikimedia.org"
                or urlsplit(thumb).query or urlsplit(thumb).fragment
                or urlsplit(thumb).scheme!="https"):
            return None
    except ValueError:
        return None
    # Filename is publisher metadata; never invent a duration or creator.
    name=title[5:].replace("_"," ").rsplit(".",1)[0].strip()
    candidate=row(name,watch,thumbnail=thumb,provider="Wikimedia Commons")
    if not candidate or not specific_video_metadata(name,watch,thumb):
        return None
    duration=item.get("duration")
    secs=(int(duration) if type(duration) in (int,float) and 1<=duration<=864000 else None)
    # API timestamp means file revision upload, not the recording date.
    # Leave published_at unknown rather than relabeling it.
    evidence=API+"?"+urlencode({"action":"query","pageids":str(page["pageid"]),"prop":"videoinfo"})
    record=(identity(watch),watch,evidence,HOST,name[:300],thumb,secs,None,
            *(episode(name) or (None,None)),None)
    candidate["_commons_record"]=record
    return candidate


def parse_pages(payload):
    if not isinstance(payload,dict):
        raise ValueError("invalid Commons metadata")
    if "error" in payload:
        # MediaWiki maxlag and throttling may return HTTP 200. Raise a typed
        # error consumed by the existing shared provider backoff; no retry loop.
        raise ValueError("Commons metadata unavailable")
    query=payload.get("query",{})
    pages=query.get("pages",[]) if isinstance(query,dict) else None
    if not isinstance(pages,list) or len(pages)>MAX_RESULTS:
        raise ValueError("invalid Commons metadata page")
    return [hit for page in pages if (hit:=_page_record(page))]


def search(phrase, *, requester=None):
    from .video_discovery_providers import _request, lookup_phrase
    if lookup_phrase(phrase) != phrase:
        return []
    # Documented Action API, bounded, keyless; only explicit video file
    # namespace candidates. Direct official metadata in the same response
    # avoids repeating the phrase or fetching the candidate media.
    params={"action":"query","generator":"search","gsrsearch":phrase+" filetype:video",
            "gsrnamespace":"6","gsrlimit":str(MAX_RESULTS),"prop":"videoinfo",
            "viprop":"mediatype|mime|dimensions|url","viurlwidth":"320",
            "format":"json","formatversion":"2","maxlag":"5"}
    fetch=requester or _request
    return parse_pages(fetch(API+"?"+urlencode(params),{"User-Agent":AGENT},timeout=6))
