"""Provider-scoped explicit subscription identity, never a display-name match."""
import re
from urllib.parse import urlsplit

PROVIDERS=frozenset(["youtube","instagram","facebook","tiktok","x","vimeo","dailymotion","reddit","rumble","twitch","kick","odysee","bilibili","vk","bitchute","internet archive","wikimedia commons","soundcloud","bandcamp","peertube"])
ALIASES={"twitter":"x","youtube music":"youtube"}

def creator_key(platform, channel_id="", channel_url=""):
    platform=str(platform or "").strip().lower()
    platform=ALIASES.get(platform,platform)
    if platform not in PROVIDERS:
        return None
    if platform=="peertube":
        # Local numeric IDs collide across federation instances.
        try:
            u=urlsplit(str(channel_url or ""))
            if (u.scheme!="https" or not u.hostname or "." not in u.hostname or u.username or u.password
                or u.port not in (None,443) or u.query or u.fragment
                or not re.fullmatch(r"/(?:accounts|video-channels)/[A-Za-z0-9_.@-]{1,100}/?",u.path)):
                return None
            return platform+":https://"+u.hostname.lower()+u.path.rstrip("/")
        except ValueError:
            return None
    identifier=str(channel_id or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9_@.~-]{1,180}",identifier):
        return None
    if platform=="youtube" and not re.fullmatch(r"UC[A-Za-z0-9_-]{22}",identifier):
        return None
    return platform+":"+identifier

def from_item(item):
    return creator_key(item.get("platform"),item.get("channel_id") or item.get("creator_id"),item.get("channel_url"))

def validate_key(key):
    if not isinstance(key,str) or len(key)>300:
        raise ValueError("invalid creator identity")
    platform,sep,identifier=key.partition(":")
    if not sep or creator_key(platform,identifier,identifier)!=key:
        raise ValueError("invalid creator identity")
    return key


def is_followed(item, profile):
    """Explicit native and external relationships must never share namespaces."""
    provider=str(item.get("platform") or "").strip().lower()
    if provider=="mobster":
        native_ids=profile.get("_followed_creator_id_set")
        if not isinstance(native_ids,set):
            native_ids=set(profile.get("followed_creator_ids") or [])
        identifier=str(item.get("channel_id") or item.get("creator_id") or "").strip()
        return bool(identifier and identifier in native_ids)
    key=from_item(item)
    if key is None:
        return False
    keys=profile.get("_external_subscription_set")
    if not isinstance(keys,set):
        keys=set(profile.get("external_subscription_keys") or [])
    return key in keys
