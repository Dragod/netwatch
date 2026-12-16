"""Tells, second by second, whether the internet answers: an outage is every internet
target silent for `after_sec` seconds. Whether the router answered meanwhile says whose it
is: past the router (the line) or this machine's own link. A tick that comes long after the
one before (the machine slept) is a gap in what was watched, never an outage."""


class OutageWatch:
    def __init__(self, targets, after_sec, on_open=None, on_close=None, on_gap=None):
        self.internet = [t["id"] for t in targets if t["kind"] == "internet"]
        self.lan = [t["id"] for t in targets if t["kind"] == "lan"]
        self.after_ms = after_sec * 1000
        self.last_ok = {}
        self.last_seen = {}
        self.open = None
        self.last_tick = None
        self.on_open, self.on_close, self.on_gap = on_open, on_close, on_gap

    def result(self, target, ts, rtt):
        """A probe's result: `rtt` -1 is a loss."""
        self.last_seen[target] = ts
        if rtt >= 0:
            self.last_ok[target] = ts
            if self.open and target in self.internet:
                self._close(ts)

    def tick(self, now):
        """Called every second."""
        if self.last_tick is not None and now - self.last_tick > 15000:
            # Asleep: nothing was watched, so nothing is known of it.
            if self.open:
                self._close(self.last_tick, cut_short=True)
            if self.on_gap:
                self.on_gap({"from": self.last_tick, "to": now})
            self.last_ok.clear()
            self.last_seen.clear()
        self.last_tick = now
        if self.open:
            return
        if any(t not in self.last_seen for t in self.internet):
            return  # still starting
        last_internet = max(self.last_ok.get(t, 0) for t in self.internet)
        if now - last_internet < self.after_ms:
            return
        # Every target must have reported a loss since: silence of the probes themselves is no outage.
        if not all(self.last_seen.get(t, 0) > last_internet for t in self.internet):
            return
        router_ok = not self.lan or any(now - self.last_ok.get(t, 0) < self.after_ms for t in self.lan)
        self.open = {"start": last_internet or now, "kind": "line" if router_ok else "local"}
        if self.on_open:
            self.on_open(self.open)

    def _close(self, end, cut_short=False):
        o, self.open = self.open, None
        if self.on_close:
            self.on_close({**o, "end": end, "seconds": round((end - o["start"]) / 100) / 10, "cutShort": cut_short})
