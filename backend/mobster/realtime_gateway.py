"""ASGI WebSocket gateway for committed account invalidations.

One LISTEN connection per process, bounded DB executor, one outstanding batch
per socket. Only native access-token digests are retained after admission.
"""
import asyncio
import hashlib
import json
import logging
import os
import random
import re
from concurrent.futures import ThreadPoolExecutor
from collections import defaultdict
from .realtime_events import account_uuid, cursor_value, enabled, replay
from .realtime_producers import drain
from .realtime_followers import drain_followers
from .publication_notifications import drain_publication_notices
from .live_notifications import drain_live_notices
from . import realtime_scopes as scopes
from . import realtime_presence as presence

LOG=logging.getLogger(__name__)
PATH="/v1/realtime"
MAX_CONNECTIONS=128  # transport capacity per process, not an account/session limit


def credentials(scope, origins):
    headers=scope.get("headers",[])
    auth=[v for k,v in headers if k.lower()==b"authorization"]
    origin=[v for k,v in headers if k.lower()==b"origin"]
    if scope.get("query_string") or len(auth)!=1 or len(origin)>1:
        raise PermissionError("invalid connection credentials")
    if origin and origin[0].decode("ascii") not in origins:
        raise PermissionError("origin denied")
    if len(auth[0])>2060:
        raise PermissionError("invalid token")
    match=re.fullmatch(rb"Bearer ([!-~]{32,2048})",auth[0],re.IGNORECASE)
    if not match:
        raise PermissionError("invalid token")
    return hashlib.sha256(match.group(1)).digest()


def parse_object(message):
    if message.get("type")=="websocket.disconnect":
        raise EOFError()
    raw=message.get("text")
    if message.get("type")!="websocket.receive" or not isinstance(raw,str) or len(raw)>1024:
        raise ValueError("invalid frame")
    def pairs(items):
        result={}
        for key,value in items:
            if key in result:
                raise ValueError("duplicate frame field")
            result[key]=value
        return result
    value=json.loads(raw,object_pairs_hook=pairs)
    if not isinstance(value,dict):
        raise ValueError("invalid frame")
    return value


def parse_frame(message, kind):
    value=parse_object(message)
    if set(value)!={"type","cursor"} or value["type"]!=kind:
        raise ValueError("unexpected frame")
    cursor=value["cursor"]
    if kind=="resume" and cursor is None:
        return None
    return str(cursor_value(cursor))


def parse_resume(message):
    value=parse_object(message)
    if set(value) not in ({"type","cursor"},{"type","cursor","scopes"}) or value["type"]!="resume":
        raise ValueError("invalid resume")
    cursor=None if value["cursor"] is None else str(cursor_value(value["cursor"]))
    subscriptions=scopes.parse_scopes(value.get("scopes",[]))
    return cursor,subscriptions


def parse_scope_ack(message, expected_scope, revision):
    value=parse_object(message)
    if (set(value)!={"type","scope","revision"} or value["type"]!="ack_scope"
        or value["scope"]!=scopes.public_scope(expected_scope) or value["revision"]!=revision):
        raise ValueError("incorrect scope acknowledgment")


def authorized_replay(connect,digest,expected_owner,cursor):
    """Recheck native credential on each delivery; no writes to last_used_at."""
    db=connect()
    try:
        with db.cursor() as cur:
            cur.execute("SET TRANSACTION READ ONLY")
            cur.execute("SET LOCAL statement_timeout='3000ms'")
            cur.execute("""SELECT s.account_id FROM fluxhub_auth_session s
                JOIN fluxhub_account a ON a.account_id=s.account_id
                WHERE s.access_token_sha256=%s AND s.revoked_at IS NULL
                AND s.access_expires_at>now() AND a.account_status='active'
                AND mobster_consumer_session_assured(s.account_id,s.consumer_factor_id)""",(digest,))
            row=cur.fetchone()
        if not row:
            raise PermissionError("credential expired or revoked")
        owner=account_uuid(row[0])
        if expected_owner is not None and owner!=expected_owner:
            raise PermissionError("account changed")
        batch=replay(db,owner,cursor)
        db.rollback()
        return owner,batch
    finally:
        db.close()


class Gateway:
    def __init__(self,connect,listen_dsn,origins=()):
        self.connect=connect
        self.listen_dsn=listen_dsn
        self.origins=frozenset(origins)
        self.subscribers=defaultdict(set)
        self.scope_subscribers=defaultdict(set)
        self.connections=0
        self.listener=None
        self.drainer=None
        self.pending_wakeup=asyncio.Event()
        self.listening=False
        self.executor=None
        self.provider_executor=None
        self.admission_tokens=32.0
        self.admission_at=None

    def wake(self,owner=None):
        groups=self.subscribers.values() if owner is None else (self.subscribers.get(owner,()),)
        for group in groups:
            for signal in group:
                signal.set()

    async def listen(self):
        import psycopg
        delay=1
        while True:
            try:
                async with await psycopg.AsyncConnection.connect(
                    self.listen_dsn,autocommit=True,connect_timeout=10
                ) as db:
                    await db.execute("LISTEN mobster_realtime_account")
                    await db.execute("LISTEN mobster_realtime_pending")
                    await db.execute("LISTEN mobster_realtime_scope")
                    self.listening=True
                    self.wake()
                    for group in self.scope_subscribers.values():
                        for dirty,signal in group:
                            dirty.set()
                            signal.set()
                    self.pending_wakeup.set()
                    delay=1
                    async for notice in db.notifies():
                        if notice.channel == 'mobster_realtime_pending':
                            self.pending_wakeup.set()
                            continue
                        if notice.channel=='mobster_realtime_scope':
                            for dirty,signal in self.scope_subscribers.get(notice.payload,()):
                                dirty.set()
                                signal.set()
                            continue
                        try:
                            self.wake(account_uuid(notice.payload))
                        except ValueError:
                            continue
                    raise RuntimeError("listener ended")
            except asyncio.CancelledError:
                raise
            except Exception:
                # Never log DSNs, credentials or account routing identifiers.
                LOG.warning("Realtime listener disconnected")
            finally:
                self.listening=False
            await asyncio.sleep(delay+random.random())
            delay=min(delay*2,30)

    async def drain_pending(self):
        next_cleanup=0.0
        while True:
            try:
                # NOTIFY is the normal path. Periodic repair handles a missed
                # signal, a crashed drainer, or pre-existing committed backlog.
                try:
                    await asyncio.wait_for(self.pending_wakeup.wait(),30)
                except asyncio.TimeoutError:
                    pass
                self.pending_wakeup.clear()
                if not self.listening:
                    continue
                await asyncio.sleep(.15)
                now=asyncio.get_running_loop().time()
                if presence.enabled() and now>=next_cleanup:
                    next_cleanup=now+60
                    try:
                        await asyncio.get_running_loop().run_in_executor(self.executor,presence.cleanup,self.connect)
                    except Exception:
                        LOG.warning("Realtime presence cleanup unavailable")
                # Bounded fan-out shares the existing relay; do not hold a
                # publishing request open for its follower population.
                try:
                    for _ in range(4):
                        processed=await asyncio.get_running_loop().run_in_executor(
                            self.executor,drain_followers,self.connect)
                        if not processed:
                            break
                    else:
                        self.pending_wakeup.set()
                except Exception:
                    LOG.warning("Realtime follower relay unavailable")
                try:
                    for _ in range(4):
                        processed=await asyncio.get_running_loop().run_in_executor(
                            self.executor,drain_publication_notices,self.connect)
                        if not processed:
                            break
                    else:
                        self.pending_wakeup.set()
                except Exception:
                    LOG.warning("Publication notification relay unavailable")
                try:
                    for _ in range(4):
                        processed=await asyncio.get_running_loop().run_in_executor(
                            self.executor,drain_live_notices,self.connect)
                        if not processed:
                            break
                    else:
                        self.pending_wakeup.set()
                except Exception:
                    LOG.warning("Live notification relay unavailable")
                for _ in range(8):
                    count=await asyncio.get_running_loop().run_in_executor(
                        self.executor,drain,self.connect)
                    if count<256:
                        break
                    await asyncio.sleep(.05)
                else:
                    self.pending_wakeup.set()
            except asyncio.CancelledError:
                raise
            except Exception:
                LOG.warning("Realtime producer relay unavailable")
                await asyncio.sleep(5)

    async def start(self):
        self.executor=ThreadPoolExecutor(max_workers=4,thread_name_prefix="realtime-db")
        self.provider_executor=ThreadPoolExecutor(max_workers=2,thread_name_prefix="realtime-provider")
        if enabled() and self.listen_dsn:
            self.listener=asyncio.create_task(self.listen())
            self.drainer=asyncio.create_task(self.drain_pending())

    async def stop(self):
        tasks=[task for task in (self.listener,self.drainer) if task is not None]
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks,return_exceptions=True)
        if self.executor:
            self.executor.shutdown(wait=False,cancel_futures=True)
        if self.provider_executor:
            self.provider_executor.shutdown(wait=False,cancel_futures=True)
        self.listening=False

    def admit(self):
        now=asyncio.get_running_loop().time()
        if self.admission_at is not None:
            self.admission_tokens=min(32.0,self.admission_tokens+(now-self.admission_at)*4)
        self.admission_at=now
        if self.connections>=MAX_CONNECTIONS or self.admission_tokens<1:
            return False
        self.admission_tokens-=1
        self.connections+=1
        return True

    async def read(self,digest,owner,cursor):
        return await asyncio.get_running_loop().run_in_executor(
            self.executor,authorized_replay,self.connect,digest,owner,cursor)

    @staticmethod
    async def send_frame(send,batch):
        await asyncio.wait_for(send({"type":"websocket.send","text":json.dumps(
            {"type":"events",**batch},separators=(",",":"))}),10)

    async def scope_read(self,digest,owner,subscription):
        executor=self.provider_executor if subscription[0]=='external_pulse' else self.executor
        return await asyncio.get_running_loop().run_in_executor(
            executor,scopes.authorized_scope,self.connect,digest,owner,subscription)

    async def socket(self,scope,receive,send):
        owner=None
        signal=asyncio.Event()
        admitted=False
        pending=None
        code=1000
        subscriptions=[]
        scope_state={}
        try:
            first=await asyncio.wait_for(receive(),5)
            if first.get("type")!="websocket.connect":
                return
            if scope.get("path")!=PATH or not enabled() or not self.listening or self.executor is None:
                code=1013
                return
            digest=credentials(scope,self.origins)
            if not self.admit():
                code=1013
                return
            admitted=True
            # Authenticate before accepting. Initial query does not expose data.
            owner,_=await self.read(digest,None,None)
            self.subscribers[owner].add(signal)
            await asyncio.wait_for(send({"type":"websocket.accept"}),5)
            cursor,subscriptions=parse_resume(await asyncio.wait_for(receive(),10))
            if subscriptions and not scopes.enabled():
                code=1013
                return
            for sub in subscriptions:
                dirty=asyncio.Event()
                scope_state[sub]={"dirty":dirty,"due":0.0,"last":-1.0,"revision":None}
                if sub[0] not in {"pulse","external_pulse"}:
                    for key in scopes.scope_keys(sub):
                        self.scope_subscribers[key].add((dirty,signal))
            while True:
                signal.clear()
                _,batch=await self.read(digest,owner,cursor)
                if batch["reset"] or batch["events"]:
                    await self.send_frame(send,batch)
                    acknowledged=parse_frame(await asyncio.wait_for(receive(),30),"ack")
                    if acknowledged!=batch["cursor"]:
                        raise ValueError("incorrect acknowledgment")
                    cursor=acknowledged
                    if batch["reset"] or any(e["topic"] in {"library","relationships","content","comments"} for e in batch["events"]):
                        for sub,state in scope_state.items():
                            if sub[0]=="reactions":
                                state["dirty"].set()
                clock=asyncio.get_running_loop().time
                for sub,state in scope_state.items():
                    now=clock()
                    if now<state["due"] and (not state["dirty"].is_set() or now-state["last"]<1):
                        continue
                    state["dirty"].clear()
                    snapshot=await self.scope_read(digest,owner,sub)
                    stamp=scopes.revision(snapshot)
                    state["last"]=clock()
                    state["due"]=state["last"]+scopes.PERIODS[sub[0]]
                    if stamp!=state["revision"]:
                        await asyncio.wait_for(send({"type":"websocket.send","text":json.dumps(
                            {"type":"scope","scope":scopes.public_scope(sub),"revision":stamp,**snapshot},
                            separators=(",",":"))}),10)
                        parse_scope_ack(await asyncio.wait_for(receive(),30),sub,stamp)
                        state["revision"]=stamp
                if batch["hasMore"] or signal.is_set():
                    continue
                timeout=45+random.random()*15
                for state in scope_state.values():
                    deadline=state["due"]
                    if state["dirty"].is_set():
                        deadline=min(deadline,state["last"]+1)
                    timeout=min(timeout,max(0,deadline-clock()))
                # Idle: either a committed NOTIFY or periodic repair/revocation
                # check. No steady-state per-second HTTP polling or busy loop.
                if pending is None:
                    pending=asyncio.create_task(receive())
                wake=asyncio.create_task(signal.wait())
                try:
                    done,_=await asyncio.wait({pending,wake},timeout=timeout,
                                              return_when=asyncio.FIRST_COMPLETED)
                    if pending in done:
                        message=pending.result()
                        pending=None
                        if message.get("type")=="websocket.disconnect":
                            raise EOFError()
                        raise ValueError("unexpected idle frame")
                finally:
                    wake.cancel()
                    await asyncio.gather(wake,return_exceptions=True)
                # Cancel the outstanding receive before entering the batch ACK
                # phase only if it has not delivered a frame. A completed
                # unsolicited frame is handled rather than discarded.
                if pending is not None:
                    pending.cancel()
                    result=await asyncio.gather(pending,return_exceptions=True)
                    pending=None
                    if isinstance(result[0],dict):
                        if result[0].get("type")=="websocket.disconnect":
                            raise EOFError()
                        raise ValueError("unexpected idle frame")
                await asyncio.sleep(.15)  # coalesce rapid invalidations
        except EOFError:
            return
        except PermissionError:
            code=4401
        except (ValueError,UnicodeError):
            code=4400
        except asyncio.TimeoutError:
            code=1013
        except asyncio.CancelledError:
            raise
        except Exception:
            LOG.warning("Realtime socket unavailable")
            code=1013
        finally:
            if pending:
                pending.cancel()
                await asyncio.gather(pending,return_exceptions=True)
            if owner is not None:
                group=self.subscribers.get(owner)
                if group is not None:
                    group.discard(signal)
                    if not group:
                        self.subscribers.pop(owner,None)
            for sub,state in scope_state.items():
                for key in scopes.scope_keys(sub):
                    group=self.scope_subscribers.get(key)
                    if group is not None:
                        group.discard((state["dirty"],signal))
                        if not group:
                            self.scope_subscribers.pop(key,None)
            if admitted:
                self.connections-=1
            try:
                await asyncio.wait_for(send({"type":"websocket.close","code":code}),2)
            except Exception:
                pass
