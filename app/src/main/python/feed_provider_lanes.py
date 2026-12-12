"""Bounded, local provider continuation and in-flight work reuse.

No media grants, user profile, or search history stored in the broker.
Each opt-in feed generation owns its own independent provider positions.
"""
import json
import threading
import time
import uuid
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor

MAX_POSITION = 10000
MAX_LANES = 32


class LaneState:
    def __init__(self, raw, surface, query, start):
        self.surface, self.query = surface, query
        self.start = max(0, min(int(start), MAX_POSITION))
        self.epoch = int(time.time() // 1800)
        self.session = str(uuid.uuid4())
        self.positions = {}
        try:
            data = json.loads(raw)
            if (not isinstance(data, dict) or data.get("surface") != surface or
                    data.get("query") != query or data.get("v") != 1):
                return
            session = str(uuid.UUID(data["session"]))
            positions = data["positions"]
            epoch = data["epoch"]
            if (not isinstance(positions, dict) or len(positions) > MAX_LANES or
                    type(epoch) is not int or not self.epoch - 48 <= epoch <= self.epoch):
                return
            if not all(isinstance(k, str) and len(k) <= 100 and
                       type(v) is int and 0 <= v <= MAX_POSITION for k,v in positions.items()):
                return
            self.session, self.positions, self.epoch = session, dict(positions), epoch
            original = data.get("start")
            if type(original) is int and 0 <= original <= MAX_POSITION:
                self.start = original
        except (ValueError, TypeError, KeyError, AttributeError):
            pass

    def position(self, key):
        return self.positions.get(key, self.start)

    def advance(self, key, position):
        if self.position(key) == position and len(self.positions) < MAX_LANES:
            self.positions[key] = min(position + 1, MAX_POSITION)

    def export(self):
        return {"v":1,"surface":self.surface,"query":self.query,"session":self.session,
                "positions":self.positions,"epoch":self.epoch,"start":self.start}


class LaneBroker:
    """No unbounded queue: reuse slow futures and retain completed metadata briefly."""
    def __init__(self, workers=8, capacity=32, ttl=45, clock=time.monotonic):
        self.pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="mobster-lanes")
        self.workers, self.capacity, self.ttl, self.clock = workers, capacity, ttl, clock
        self.lock = threading.Lock()
        self.tasks = OrderedDict()

    def submit(self, key, fn, *args):
        with self.lock:
            now = self.clock()
            for old, (future, born) in list(self.tasks.items()):
                if future.done() and now - born > self.ttl:
                    self.tasks.pop(old, None)
            existing = self.tasks.get(key)
            if existing is not None:
                self.tasks.move_to_end(key)
                return existing[0]
            if sum(not f.done() for f, _ in self.tasks.values()) >= self.workers:
                return None
            while len(self.tasks) >= self.capacity:
                victim = next((k for k,(f,_) in self.tasks.items() if f.done()), None)
                if victim is None:
                    return None
                self.tasks.pop(victim, None)
            future = self.pool.submit(fn, *args)
            self.tasks[key] = (future, now)
            return future

    def consume(self, key, future):
        with self.lock:
            entry = self.tasks.get(key)
            if entry is not None and entry[0] is future and future.done():
                self.tasks.pop(key, None)
