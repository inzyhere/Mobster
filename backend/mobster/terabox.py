"""TeraBox Open Platform. Only the server holds device codes and bearer tokens."""
import base64
import hashlib
import os
import re
import time
import uuid
from datetime import datetime, timezone
from urllib.parse import urlsplit

import requests

from .creator_cloud_onboarding import CloudConsentError, CloudReauthorizationRequired, _owner
from .creator_cloud_store import CredentialVault, CreatorCloudStore, hide_connection_media
from .creator_multipart_service import MultipartUnavailable
from .creator_storage_reservations import CapacityEvidence
from .upload_policy import processing_limit

HOST = "https://www.terabox.com"
ROOT = "/me/storage/terabox/"
ACTIONS = {"connect", "poll", "cancel", "disconnect", "preflight"}
PART = 8 * 1024**2


def require(condition):
    if not condition:
        raise CloudConsentError("TeraBox request unavailable")


def positive(value):
    require(type(value) is int and 0 < value <= 2**63 - 1)
    return value


def text(value):
    require(isinstance(value, str) and 0 < len(value) <= 4096 and value.isprintable())
    return value


def trusted_url(url):
    parsed = urlsplit(text(url))
    require(parsed.scheme == "https" and not parsed.fragment and
            re.fullmatch(r"(?:[a-z0-9-]+\.)*terabox\.com", parsed.netloc))
    return url


def domain(value):
    host = text(value).removeprefix("https://").removesuffix("/")
    require("/" not in host and "?" not in host and "#" not in host)
    return trusted_url("https://" + host)


def request(method, url, *, polling=False, **kwargs):
    try:
        reply = requests.request(method, trusted_url(url), timeout=(5, 25),
                                 allow_redirects=False, **kwargs)
        if (reply.status_code in (400, 401) and url == HOST + "/oauth/refreshtoken"
                and reply.json().get("error") == "invalid_grant"):
            raise CloudReauthorizationRequired("TeraBox authorization expired")
        if reply.status_code != 200:
            raise MultipartUnavailable("TeraBox unavailable")
        data = reply.json()
        if not isinstance(data, dict):
            raise ValueError()
        if polling and str(data.get("errno")) == "400001":
            return None
        # The documented shard receipt does not include errno. Only this
        # exact endpoint may omit it, and only for a matching typed receipt.
        if "errno" not in data and method == "POST" and urlsplit(url).path == "/rest/2.0/pcs/superfile2":
            params = kwargs.get("params", {})
            require(isinstance(data.get("md5"), str) and re.fullmatch(r"[0-9a-f]{32}", data["md5"])
                    and isinstance(data.get("uploadid"), str) and data["uploadid"] == params.get("uploadid")
                    and type(data.get("partseq")) is int and data["partseq"] == params.get("partseq"))
        elif str(data.get("errno")) != "0":
            raise MultipartUnavailable("TeraBox operation failed")
        return data
    except CloudReauthorizationRequired:
        raise
    except (requests.RequestException, ValueError, TypeError, AttributeError):
        raise MultipartUnavailable("TeraBox unavailable") from None


def list_local_connections(connect, owner):
    """Opaque, owner-scoped metadata remains readable without provider keys."""
    owner = _owner(owner)
    with connect() as db, db.cursor() as cur:
        # A disabled adapter may be running before the creator migrations.
        cur.execute("SELECT to_regclass('mobster_creator_cloud_connection')")
        if not cur.fetchone()[0]:
            return []
        cur.execute("""SELECT connection_id,state
            FROM mobster_creator_cloud_connection WHERE owner_account_id=%s
            AND provider='terabox' ORDER BY created_at,connection_id""", (owner,))
        return [{"connectionId": str(row[0]), "provider": "terabox", "state": row[1],
                 "publicUploadAvailable": False} for row in cur.fetchall()]


def disconnect_local(connect, owner, cid):
    """Erase locally stored credentials even if provider access is disabled.

    Do not obtain/decrypt credentials or make provider calls. Publication
    withdrawal and removal of pending consent are in the same transaction.
    """
    owner, cid = _owner(owner), _owner(cid)
    with connect() as db, db.cursor() as cur:
        cur.execute("DELETE FROM mobster_terabox_device WHERE owner_account_id=%s", (owner,))
        cur.execute("""UPDATE mobster_creator_cloud_connection SET state='revoked',
            sealed_credentials=NULL,updated_at=now() WHERE owner_account_id=%s
            AND provider='terabox' AND connection_id=%s AND state='authorized'""", (owner, cid))
        require(cur.rowcount == 1)
        hide_connection_media(cur, cid)
    return {"state": "revoked"}


class TeraBox:
    def __init__(self, connect, vault, config):
        self.connect = connect
        self.vault = vault
        self.store = CreatorCloudStore(connect, vault)
        self.client = text(config["CLIENT_ID"])
        self.secret = text(config["CLIENT_SECRET"])
        self.private = text(config["PRIVATE_SECRET"])
        self.root = text(config["APP_ROOT"])
        require(re.fullmatch(r"/From: Other Device/[A-Za-z0-9 _-]{1,80}", self.root))
        self.namespace = hashlib.sha256((self.client + ":" + self.root).encode()).hexdigest()
        self.origin = config.get("PUBLIC_ORIGIN", "")
        self.limit = self.budget = 0
        self.accounts = set()
        if (config.get("PUBLIC_PLAYBACK_APPROVED") == "true"
                and config.get("COMMERCIAL_USE_APPROVED") == "true"
                and config.get("FREE_ONLY_VERIFIED") == "true"
                and re.fullmatch(r"https://[a-z0-9.-]+", self.origin)):
            self.limit = positive(int(config["MAX_FILE_BYTES"]))
            self.budget = positive(int(config["DAILY_RELAY_BYTES"]))
            self.accounts = set(config["APPROVED_SUBJECT_HASHES"].split(","))
            require(all(re.fullmatch("[a-f0-9]{64}", item) for item in self.accounts))

    @classmethod
    def configured(cls, connect):
        if os.getenv("MOBSTER_TERABOX_ENABLED") != "true":
            return None
        try:
            config = {k.removeprefix("MOBSTER_TERABOX_"): v for k, v in os.environ.items()
                      if k.startswith("MOBSTER_TERABOX_")}
            return cls(connect, CredentialVault.from_environment(), config)
        except (KeyError, ValueError):
            return None

    def start(self, owner):
        result = request("GET", HOST + "/oauth/devicecode", params={"client_id": self.client})["data"]
        ttl = min(600, positive(result["expires_in"]))
        interval = max(3, positive(result["interval"]))
        require(interval <= 60 and ttl > interval)
        png = result["qrcode_url"]
        prefix = "data:image/png;base64,"
        require(isinstance(png, str) and len(png) <= 200000 and png.startswith(prefix))
        raw = base64.b64decode(png[len(prefix):], validate=True)
        require(raw.startswith(b"\x89PNG\r\n\x1a\n") and len(raw) >= 24 and
                all(1 <= int.from_bytes(raw[i:i+4], "big") <= 1536 for i in (16, 20)))
        attempt = str(uuid.uuid4())
        sealed = self.vault.seal(text(result["device_code"]), context=f"terabox:{owner}:{attempt}")
        with self.connect() as db, db.cursor() as cur:
            cur.execute("""SELECT 1 FROM mobster_creator_cloud_connection WHERE owner_account_id=%s
                        AND provider='terabox' AND state='authorized'""", (owner,))
            require(cur.fetchone() is None)
            cur.execute("""INSERT INTO mobster_terabox_device VALUES
                (%s,%s,%s,%s,now()+make_interval(secs=>%s),now()+make_interval(secs=>%s))
                ON CONFLICT (owner_account_id) DO UPDATE SET attempt_id=excluded.attempt_id,
                sealed_code=excluded.sealed_code,poll_seconds=excluded.poll_seconds,
                next_poll=excluded.next_poll,expires_at=excluded.expires_at""",
                (owner, attempt, sealed, interval, interval, ttl))
        return {"attemptId": attempt, "qrPng": png[len(prefix):],
                "intervalSeconds": interval, "expiresInSeconds": ttl}

    def tokens(self, refresh_token=None, *, code=None):
        stamp = str(int(time.time()))
        # Provider-required signature. Media integrity uses SHA-256 separately.
        sign = hashlib.md5(f"{self.client}_{stamp}_{self.secret}_{self.private}".encode(),
                           usedforsecurity=False).hexdigest()
        form = dict(client_id=self.client, client_secret=self.secret, timestamp=stamp, sign=sign)
        if code:
            form.update(grant_type="device_code", code=code)
        else:
            form.update(refresh_token=text(refresh_token))
        reply = request("POST", HOST + ("/oauth/gettoken" if code else "/oauth/refreshtoken"),
                        polling=bool(code), data=form)
        if reply is None:
            return None
        data = reply["data"]
        return dict(access_token=text(data["access_token"]), refresh_token=text(data["refresh_token"]),
                    expires_in=positive(data["expires_in"]), bucket_name="terabox", bucket_id=self.namespace)

    def identity(self, credentials):
        require(credentials.get("bucket_id") == self.namespace)
        info = request("POST", HOST + "/oauth/tokeninfo",
                       data={"access_token": credentials["access_token"]})["data"]
        subject = info["user_id"]
        require(type(subject) in (int, str) and re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", str(subject)))
        api = domain(info["api_domain"])
        return str(subject), api, domain(info.get("upload_domain") or api)

    def poll(self, owner, attempt, cancel):
        with self.connect() as db, db.cursor() as cur:
            cur.execute("""SELECT sealed_code,next_poll<=clock_timestamp(),expires_at>clock_timestamp()
                FROM mobster_terabox_device WHERE owner_account_id=%s AND attempt_id=%s FOR UPDATE""",
                (owner, attempt))
            row = cur.fetchone()
            require(row)
            if cancel or not row[2]:
                cur.execute("DELETE FROM mobster_terabox_device WHERE attempt_id=%s", (attempt,))
                return {"state": "cancelled" if cancel else "expired"}
            if not row[1]:
                return {"state": "pending"}
            code = self.vault.open(row[0], context=f"terabox:{owner}:{attempt}")
            credentials = self.tokens(code=code)
            if not credentials:
                cur.execute("""UPDATE mobster_terabox_device
                    SET next_poll=clock_timestamp()+make_interval(secs=>poll_seconds)
                    WHERE attempt_id=%s""", (attempt,))
                return {"state": "pending"}
            subject, _, _ = self.identity(credentials)
            credentials["expires_at"] = int(time.time()) + credentials["expires_in"]
            cur.execute("""DELETE FROM mobster_terabox_device
                WHERE attempt_id=%s AND expires_at>clock_timestamp()""", (attempt,))
            require(cur.rowcount == 1)
            cid = self.store.save_authorization(owner, "terabox", subject, credentials, transaction=db)
            return {"state": "authorized", "connectionId": cid}

    def session(self, owner, cid):
        _, subject, credentials = self.store.refresh_authorization(
            owner, cid, self.tokens, expected_provider="terabox", expected_namespace=self.namespace)
        actual, api, upload = self.identity(credentials)
        require(subject == actual)
        return subject, api, upload, credentials["access_token"]

    def approved(self, subject):
        return hashlib.sha256(subject.encode()).hexdigest() in self.accounts

    def capacity(self, owner, cid):
        subject, api, _, token = self.session(owner, cid)
        quota = request("GET", api + "/openapi/api/quota", params={"access_tokens": token})
        total, used = positive(quota["total"]), quota["used"]
        require(type(used) is int and 0 <= used <= total)
        eligible = self.approved(subject)
        return CapacityEvidence(owner, cid, "terabox", subject, total - used, self.limit,
                                processing_limit(), min(self.limit, self.remaining() // 2),
                                datetime.now(timezone.utc), eligible, eligible)

    def remaining(self):
        with self.connect() as db, db.cursor() as cur:
            cur.execute("""SELECT bytes_used FROM mobster_terabox_traffic
                           WHERE utc_day=(now() AT TIME ZONE 'UTC')::date""")
            row = cur.fetchone()
        return max(0, self.budget - (row[0] if row else 0))

    def charge(self, amount):
        # Commit before provider I/O, including failed transfers. Shared by all workers.
        if positive(amount) > self.budget:
            raise MultipartUnavailable("relay limit reached")
        with self.connect() as db, db.cursor() as cur:
            cur.execute("""INSERT INTO mobster_terabox_traffic AS t VALUES
                ((now() AT TIME ZONE 'UTC')::date,%s)
                ON CONFLICT (utc_day) DO UPDATE SET bytes_used=t.bytes_used+excluded.bytes_used
                WHERE t.bytes_used<=%s""", (amount, self.budget - amount))
            if cur.rowcount != 1:
                raise MultipartUnavailable("relay limit reached")

    def disconnect(self, owner, cid):
        return disconnect_local(self.connect, owner, cid)

    def action(self, owner, action, payload):
        owner = _owner(owner)
        if action == "connect":
            require(payload == {})
            return self.start(owner)
        if action in {"poll", "cancel"}:
            require(set(payload) == {"attemptId"})
            return self.poll(owner, _owner(payload["attemptId"]), action == "cancel")
        require(set(payload) == {"connectionId"})
        cid = _owner(payload["connectionId"])
        if action == "disconnect":
            return self.disconnect(owner, cid)
        require(action == "preflight")
        evidence = self.capacity(owner, cid)
        from .creator_upload_policy import connection_limit
        limit = connection_limit(self.connect, evidence, evidence.provider, evidence.provider_subject)
        return {"availableBytes": evidence.available_bytes, "effectiveUploadLimitBytes": limit,
                "publicUploadAvailable": limit > 0}


def configure_terabox(api, cloud=None):
    from .creator_catalogue_delivery import CreatorCatalogueDelivery
    from .creator_multipart_service import CreatorMultipartService
    from .creator_publication import CreatorPublicationService
    from .terabox_transfer import Transfer

    cloud = cloud or TeraBox.configured(api.connection_factory)
    api.terabox = cloud
    if not cloud or not cloud.accounts:
        return

    # Keep independently verified providers available when TeraBox is enabled.
    existing = api.creator_multipart_service
    publisher = api.creator_publication_service
    if getattr(existing, "terabox", None) is cloud:
        return
    previous_capacity = existing.verify_capacity if existing else None
    previous_resolve = existing.resolve if existing else None
    previous_ready = (publisher.delivery_ready
                      if publisher and publisher.multipart is existing else None)
    store = existing.store if existing else cloud.store

    def capacity(owner, cid):
        provider, _, _ = store.read_authorization(owner, cid)
        if provider == "terabox":
            return cloud.capacity(owner, cid)
        if previous_capacity is None:
            raise MultipartUnavailable("provider capacity unavailable")
        return previous_capacity(owner, cid)

    def resolve(storage, owner, cid, **expected):
        if expected["expected_provider"] == "terabox":
            return Transfer(cloud, owner, cid, **expected)
        if previous_resolve is None:
            raise MultipartUnavailable("provider transfer unavailable")
        return previous_resolve(storage, owner, cid, **expected)

    def available(transfer, target, version):
        if target.provider == "terabox":
            return isinstance(transfer, Transfer) and version.isdigit()
        return previous_ready is not None and previous_ready(transfer, target, version) is True

    service = existing or CreatorMultipartService(api.connection_factory, store, capacity, resolver=resolve)
    service.verify_capacity = capacity
    service.resolve = resolve
    service.terabox = cloud
    api.creator_multipart_service = service
    if publisher and publisher.multipart is service:
        publisher.delivery_ready = available
    else:
        api.creator_publication_service = CreatorPublicationService(service,
            lambda db: api.repository_factory(db, api.cursor_secret), available)
    delivery = api.media_delivery
    if not isinstance(delivery, CreatorCatalogueDelivery) or delivery.multipart is not service:
        api.media_delivery = CreatorCatalogueDelivery(delivery, service)
