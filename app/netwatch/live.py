"""What the live page shows, kept in memory as it happens: every probe of the last hour, the
share of pings lost in each minute of the last 24 hours, the outage open now and those of the
last 24 hours, the newest of each other probe, the speed test running now and every one of the
last 24 hours, and a feed of what happened. A browser reads all of it at
/api/live, and hears on the stream (server-sent events) a hello as it connects, then every
second what is new."""
import asyncio
import json
from collections import deque
from pathlib import Path

from .db import Source, not_running, now_ms

FEED_KEPT = 60
MIN = 60000
DAY_MS = 24 * 60 * MIN  # the stretch the live page draws: its line, its outages, its speed tests
QUEUE_MOST = 120  # a browser this far behind is let go; it reconnects and starts again


class LiveHub:
    def __init__(self, targets, plan, tcp_slow_ms, keep_sec=3600, site=None):
        self.targets = [{"id": t["id"], "name": t["name"], "kind": t["kind"]} for t in targets]
        self.keep_ms = keep_sec * 1000
        self.plan = plan
        self.site = site or {}  # the provider and what is switched off: config.shown
        self.tcp_slow_ms = tcp_slow_ms
        self.pings = {t["id"]: deque() for t in self.targets}  # id -> (ts, rtt)
        self.fresh = []
        self.outage = None
        self.outages = []  # those that ended in the last 24 hours, oldest first
        self.last_outage = None  # the newest that ended, however long ago
        self.measured_from = now_ms()  # the first ping of the last 24 hours
        self.watching_since = self.measured_from  # the first ping there is
        self.internet = {t["id"] for t in self.targets if t["kind"] == "internet"}
        self.unwatched = []  # {from, to, why}: see Source.unwatched
        self.last_ping = None  # the newest ping the process before this one sent
        self.minutes = {}  # minute -> [sent, lost] of the pings to the internet, oldest first
        self.probes = {"tcp": {}, "dns": {}, "http": {}}
        self.tcp_recent = deque()
        self.speed = {"phase": None, "last": None, "rests": {}}  # rests: server id -> until when it asked us to wait
        self.speeds = deque()  # every test of the last 24 hours: {ts, down, single, up, error}
        self.ip = {"now": None, "since": None}  # the public address, and since when it is the same
        self.ip_changes = []  # the new addresses of the last 24 hours: {ts, ip, previous, whileOff}
        self.ip_read = False  # whether this process has read the address yet
        self.feed = deque(maxlen=FEED_KEPT)
        self.clients: set[asyncio.Queue] = set()

    # ---- what the monitor tells it ----
    def ping(self, id_, ts, rtt):
        q = self.pings.get(id_)
        if q is None:
            return
        q.append((ts, rtt))
        while q and q[0][0] < ts - self.keep_ms:
            q.popleft()
        self.fresh.append([id_, ts, rtt])
        if id_ in self.internet:
            self._count(ts // MIN * MIN, 1, rtt < 0)

    def _count(self, minute, sent, lost):
        c = self.minutes.setdefault(minute, [0, 0])
        c[0] += sent
        c[1] += lost
        while len(self.minutes) > DAY_MS // MIN + 2:
            del self.minutes[next(iter(self.minutes))]

    def started(self, ts):
        """The monitor is running again: what lies between the last ping it sent and now is its
        own doing, and says nothing of the line."""
        if self.last_ping and self.last_ping > ts - DAY_MS:
            self.unwatched.append(not_running(self.last_ping, ts))
        self.note(ts, "monitor-start")

    def asleep(self, start, end):
        """The computer slept: nothing was watched meanwhile."""
        self.unwatched.append({"from": start, "to": end, "why": "sleep"})
        self.note(end, "gap", seconds=round((end - start) / 1000))

    def public_ip(self, ts, ip):
        """The address the internet sees, read now. A new one is the provider connecting the line again:
        returns it to be written down (with no `previous` the first time there is one at all), or
        None when it is the same. Found by the first reading after a start, it changed while the
        monitor was not running: when exactly is not known (`whileOff`)."""
        first, self.ip_read = not self.ip_read, True
        previous = self.ip["now"]
        if ip == previous:
            return None
        self.ip = {"now": ip, "since": ts}
        change = {"ip": ip, "previous": previous, "whileOff": first and previous is not None}
        if previous is not None:
            self.ip_changes.append({"ts": ts, **change})
        self.note(ts, "ip", **change)
        return change

    def outage_opened(self, o):
        self.outage = o
        self.note(o["start"], "outage-start", kind=o["kind"])

    def outage_closed(self, o):
        self.outage = None
        self.last_outage = {k: o[k] for k in ("start", "end", "seconds", "kind")}
        self.outages.append(self.last_outage)
        self._let_go(o["end"])
        self.note(o["end"], "outage", start=o["start"], seconds=o["seconds"], kind=o["kind"], cutShort=o.get("cutShort", False))

    def probe(self, kind, id_, ts, ms, error):
        self.probes[kind][id_] = {"ts": ts, "ms": ms, "error": error}
        if kind == "tcp":
            self.tcp_recent.append((ts, ms))
            while self.tcp_recent and self.tcp_recent[0][0] < ts - 600000:
                self.tcp_recent.popleft()

    def speed_phase(self, phase):
        self.speed["phase"] = phase
        self._send("speed", self.speed)

    def speed_rest(self, server, until):
        """A speed server refused us and asked to wait until `until` (None: it no longer does)."""
        rests = {k: v for k, v in self.speed["rests"].items() if k != server}
        if until:
            rests[server] = until
        self.speed = {**self.speed, "rests": rests}
        self._send("speed", self.speed)

    def speed_done(self, ts, result):
        test = {"ts": ts, **result}
        self.speed = {**self.speed, "phase": None, "last": test}
        self.speeds.append(test)
        while self.speeds and self.speeds[0]["ts"] < ts - DAY_MS:
            self.speeds.popleft()
        self._send("speed", self.speed)
        self.note(ts, "speed", **result)

    def note(self, ts, type_, **data):
        """A line of the feed, sent at once."""
        entry = {"ts": ts, "type": type_, **data}
        self.feed.append(entry)
        self._send("feed", entry)

    # ---- what the browsers get ----
    def snapshot(self):
        now = now_ms()
        self._let_go(now)
        return {
            "now": now, "keepMs": self.keep_ms, "targets": self.targets, "plan": self.plan, "site": self.site,
            "tcpSlowMs": self.tcp_slow_ms, "pings": {k: list(v) for k, v in self.pings.items()},
            "outage": self.outage, "outages": self.outages, "probes": self.probes, "measuredFrom": self.measured_from,
            "lastOutage": self.last_outage, "watchingSince": self.watching_since, "day": self._day(now),
            "unwatched": self.unwatched,
            "tcpRecent": list(self.tcp_recent), "speed": self.speed, "speeds": list(self.speeds), "ip": self.ip, "ipChanges": self.ip_changes, "feed": list(self.feed),
        }

    def _day(self, now):
        """The last 24 hours by the minute, up to the last whole one: the percentage of pings to
        the internet lost, None where none was sent."""
        end = now // MIN * MIN
        start = end - DAY_MS
        counted = (self.minutes.get(m) for m in range(start, end, MIN))
        return {"from": start, "lost": [round(100 * c[1] / c[0]) if c else None for c in counted]}

    def attach(self) -> asyncio.Queue:
        q = asyncio.Queue(maxsize=QUEUE_MOST)
        q.put_nowait(_message("hello", {"now": now_ms()}))
        self.clients.add(q)
        return q

    def detach(self, q):
        self.clients.discard(q)

    async def run(self):
        """Every second, the probes since the last tick and what stands now."""
        while True:
            await asyncio.sleep(1)
            self._let_go(now_ms())
            pings, self.fresh = self.fresh, []
            self._send("tick", {"now": now_ms(), "pings": pings, "outage": self.outage, "outages": self.outages,
                                "probes": self.probes, "tcpRecent": list(self.tcp_recent)})

    def seed(self, db_path, now=None):
        """What was written before this process started: the last hour of pings, and the last
        24 hours of everything else the page draws."""
        now = now or now_ms()
        if not Path(db_path).exists():
            return
        src = Source(db_path, now - self.keep_ms, now + 1)
        try:
            for ts, id_, rtt in src.rows("ping"):
                if id_ in self.pings:
                    self.pings[id_].append((int(ts), float(rtt)))
        finally:
            src.close()
        src = Source(db_path, now - DAY_MS, now + 1)
        try:
            self._seed_day(src)
            last = src.last_event("ip")
            if last:
                self.ip = {"now": last["ip"], "since": last["ts"]}
        finally:
            src.close()

    def _seed_day(self, src):
        for minute, sent, lost in src.minutes(sorted(self.internet)):
            self._count(minute, sent, lost)
        self.measured_from = min(self.measured_from, src.first_ping() or self.measured_from)
        self.watching_since = min(self.watching_since, src.first_ping(ever=True) or self.watching_since)
        self.last_outage = src.last_outage()
        self.unwatched, self.last_ping = src.unwatched(), src.last_ping()
        for e in src.events():
            if e.get("type") == "outage":
                self.outages.append({k: e.get(k) for k in ("start", "end", "seconds", "kind")})
                self.feed.append({"ts": e["end"], "type": "outage", "start": e["start"], "seconds": e["seconds"],
                                  "kind": e["kind"], "cutShort": e.get("cutShort", False)})
            elif e.get("type") == "ip" and e.get("previous"):
                self.ip_changes.append({k: e.get(k) for k in ("ts", "ip", "previous", "whileOff")})
            elif e.get("type") in ("monitor-start", "gap"):
                self.feed.append({"ts": e["ts"], "type": e["type"], "seconds": e.get("seconds")})
        self.speeds = deque(speed_tests(src.rows("speed")))
        if self.speeds:
            self.speed["last"] = self.speeds[-1]
        # A wait asked for outlives a restart.
        self.speed["rests"] = {k: v for k, v in src.speed_rests().items() if v > now_ms()}

    def _let_go(self, now):
        """What is now more than 24 hours old goes from what the page is given."""
        while self.outages and self.outages[0]["end"] < now - DAY_MS:
            self.outages.pop(0)
        while self.unwatched and self.unwatched[0]["to"] < now - DAY_MS:
            self.unwatched.pop(0)
        while self.ip_changes and self.ip_changes[0]["ts"] < now - DAY_MS:
            self.ip_changes.pop(0)
        self.measured_from = max(self.measured_from, now - DAY_MS)

    def _send(self, event, data):
        msg = _message(event, data)
        for q in list(self.clients):
            try:
                q.put_nowait(msg)
            except asyncio.QueueFull:
                # Too far behind: its stream ends once drained, and the browser starts again.
                self.clients.discard(q)


def speed_tests(rows) -> list[dict]:
    """The rows of the speed table as tests, oldest first: each begins with its download alone
    (`down-1`), then the downloads at once and the uploads, and is dated as `speed_done` dates
    it, by the downloads at once. A test cut short keeps what it measured; `by` says which server
    did each part (None: one written before there were several)."""
    tests = []
    for ts, kind, _s, _b, _sec, mbps, _start, _end, error, *rest in rows:
        if kind == "down-1" or not tests:
            tests.append({"ts": int(ts), "down": None, "single": None, "up": None, "error": None, "by": {}})
        test = tests[-1]
        value = round(float(mbps), 1) if mbps not in ("", None) else None
        if kind == "down-1":
            test["single"] = value
        elif kind.startswith("down-"):
            test["ts"], test["down"] = int(ts), value
        elif kind.startswith("up-"):
            test["up"] = value
        part = "single" if kind == "down-1" else "down" if kind.startswith("down-") else "up"
        test["by"][part] = (rest[0] or None) if rest else None
        if error:
            test["error"] = " ".join(x for x in (test["error"], error) if x)
    return tests


def _message(event, data) -> str:
    return f"event: {event}\ndata: {json.dumps(data, separators=(',', ':'))}\n\n"
