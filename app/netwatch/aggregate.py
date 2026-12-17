"""What the report shows, worked out from the rows: per minute, per quarter hour, per hour,
the outages, the speed tests and the totals. Pure: rows in, numbers out."""
from datetime import datetime

from .db import now_ms

MIN = 60000
QUARTER = 15 * MIN
HOUR = 60 * MIN


def quantile(xs, q):
    if not xs:
        return None
    s = sorted(xs)
    i = (len(s) - 1) * q
    lo = int(i)
    return s[lo] + (s[min(lo + 1, len(s) - 1)] - s[lo]) * (i - lo)


def median(xs):
    return quantile(xs, 0.5)


def r1(n):
    return None if n is None else round(n * 10) / 10


def _num(s):
    return None if s in ("", None) else float(s)


def _local_hour(t):
    """The start of the local hour of a moment, and that hour (0-23)."""
    d = datetime.fromtimestamp(t / 1000).replace(minute=0, second=0, microsecond=0)
    return int(d.timestamp() * 1000), d.hour


def _quarter(t):
    d = datetime.fromtimestamp(t / 1000)
    d = d.replace(minute=d.minute // 15 * 15, second=0, microsecond=0)
    return int(d.timestamp() * 1000)


def _spread(a, b, size_of):
    """The seconds of [a, b) in each bucket: (bucket start, seconds) pairs."""
    out, t = [], a
    while t < b:
        start, end = size_of(t)
        until = min(b, end)
        out.append((start, (until - t) / 1000))
        t = until
    return out


def worst_hours(by_hour, most=3):
    """The hours of the day that together hold at least half of the time without internet, the
    worst first; none when it takes more than `most` of them, for then no hour stands out."""
    hours = sorted((h for h in by_hour if h["seconds"] > 0), key=lambda h: -h["seconds"])
    half, held = sum(h["seconds"] for h in hours) / 2, 0
    for i, h in enumerate(hours[:most]):
        held += h["seconds"]
        if held >= half:
            return [x["hour"] for x in hours[:i + 1]]
    return []


def aggregate(cfg, src, now=None):
    """`src` is a `db.Source`: the rows and events of the period, and its days."""
    now = now or now_ms()
    targets = cfg["pingTargets"]
    internet = [t["id"] for t in targets if t["kind"] == "internet"]
    internet_set = set(internet)
    lan = [t["id"] for t in targets if t["kind"] == "lan"]

    # Ping, per minute and target: [sent, lost, rtts].
    per_minute = {}
    for ts, target, rtt, *_ in src.rows("ping"):
        m = int(ts) // MIN * MIN
        row = per_minute.get(m)
        if row is None:
            row = per_minute[m] = {}
        c = row.get(target)
        if c is None:
            c = row[target] = [0, 0, []]
        c[0] += 1
        v = float(rtt)
        if v < 0:
            c[1] += 1
        else:
            c[2].append(v)
    minutes = sorted(per_minute)
    first = minutes[0] if minutes else now
    last_minute = minutes[-1] if minutes else now

    # Events: outages, the traceroute of each, and the gaps.
    evs = src.events()
    traces = {e["start"]: e for e in evs if e.get("type") == "traceroute"}
    closed = [e for e in evs if e.get("type") == "outage"]
    closed_starts = {e["start"] for e in closed}
    outages = [{"start": o["start"], "end": o["end"], "seconds": o["seconds"], "kind": o["kind"], "cutShort": bool(o.get("cutShort"))} for o in closed]
    for o in (e for e in evs if e.get("type") == "outage-start"):
        if o["start"] not in closed_starts:
            outages.append({"start": o["start"], "end": None, "seconds": round((last_minute + MIN - o["start"]) / 1000), "kind": o["kind"], "ongoing": True})
    outages.sort(key=lambda o: o["start"])
    for o in outages:
        t = traces.get(o["start"])
        if t:
            o["trace"] = [{"hop": h["hop"], "addr": h["addr"], "ok": any(x is not None for x in h["times"]),
                           "ms": median([x for x in h["times"] if x is not None])} for h in t.get("hops", [])]
    line_outages = [o for o in outages if o["kind"] == "line"]
    gaps = [{"from": g["from"], "to": g["to"], "seconds": g["seconds"]} for g in evs if g.get("type") == "gap"]
    # Each new public address: the provider connected the line again (the first one ever is no change).
    ip_changes = [{"ts": e["ts"], "ip": e["ip"], "previous": e["previous"], "whileOff": bool(e.get("whileOff"))}
                  for e in evs if e.get("type") == "ip" and e.get("previous")]
    unwatched = src.unwatched()
    restarts = [g for g in unwatched if g["why"] == "restart"]

    # The last 24 hours, minute by minute.
    last24 = []
    m = (now - 24 * HOUR) // MIN * MIN
    while m <= now:
        row = per_minute.get(m) or {}
        point = {"t": m}
        i_sent = i_lost = 0
        for t in targets:
            c = row.get(t["id"])
            point[t["id"]] = {"loss": r1(c[1] / c[0] * 100), "p50": r1(median(c[2])), "max": max(c[2]) if c[2] else None} if c else None
            if c and t["id"] in internet_set:
                i_sent += c[0]
                i_lost += c[1]
        point["internetLoss"] = r1(i_lost / i_sent * 100) if i_sent else None
        last24.append(point)
        m += MIN

    # Every quarter hour: internet loss, home network loss, seconds of outage.
    quarters = {}
    for m in minutes:
        q = quarters.setdefault(_quarter(m), [0, 0, 0.0, 0, 0])
        for id_, v in per_minute[m].items():
            if id_ in internet_set:
                q[0] += v[0]
                q[1] += v[1]
            elif id_ in lan:
                q[3] += v[0]
                q[4] += v[1]
    end_of = lambda o: o["end"] if o["end"] is not None else last_minute + MIN  # noqa: E731
    for o in line_outages:
        for q, s in _spread(o["start"], end_of(o), lambda t: (_quarter(t), _quarter(t) + QUARTER)):
            quarters.setdefault(q, [0, 0, 0.0, 0, 0])[2] += s
    heat = []
    for day in src.days:
        y, mo, d = map(int, day.split("-"))
        cells = []
        for i in range(96):
            q = int(datetime(y, mo, d, i // 4, (i % 4) * 15).timestamp() * 1000)
            c = quarters.get(q)
            cells.append([r1(c[1] / c[0] * 100), round(c[2]), r1(c[4] / c[3] * 100) if c[3] else None] if c and c[0] else None)
        heat.append({"day": day, "start": int(datetime(y, mo, d).timestamp() * 1000), "cells": cells})

    # Downtime by hour of the day.
    by_hour = [{"hour": h, "seconds": 0.0, "outages": 0} for h in range(24)]
    hour_bucket = lambda t: (_local_hour(t)[0], _local_hour(t)[0] + HOUR)  # noqa: E731
    for o in line_outages:
        by_hour[_local_hour(o["start"])[1]]["outages"] += 1
        for h, s in _spread(o["start"], end_of(o), hour_bucket):
            by_hour[datetime.fromtimestamp(h / 1000).hour]["seconds"] += s

    # New connections, per hour: how many were slow or failed.
    slow_ms = cfg["tcp"]["slowMs"]
    tcp_hours, tcp_all = {}, [0, 0, 0, []]
    for ts, _t, ms, error, *_ in src.rows("tcp"):
        h = _local_hour(int(ts))[0]
        c = tcp_hours.setdefault(h, [0, 0, 0, []])
        for x in (c, tcp_all):
            x[0] += 1
            if error or ms == "":
                x[1] += 1
            else:
                x[3].append(float(ms))
                if float(ms) > slow_ms:
                    x[2] += 1
    tcp_series = [{"t": t, "n": c[0], "failed": c[1], "slow": c[2], "bad": r1((c[1] + c[2]) / c[0] * 100), "p50": r1(median(c[3]))}
                  for t, c in sorted(tcp_hours.items())]

    # HTTPS per hour, DNS in all.
    http_hours = {}
    for ts, _t, status, _d, _c, _tl, _tt, total, error, *_ in src.rows("http"):
        c = http_hours.setdefault(_local_hour(int(ts))[0], [0, 0, []])
        c[0] += 1
        if error or not status:
            c[1] += 1
        elif total:
            c[2].append(float(total))
    http_series = [{"t": t, "n": c[0], "failed": c[1], "p50": r1(median(c[2])), "p90": r1(quantile(c[2], 0.9))} for t, c in sorted(http_hours.items())]
    dns_all = {}
    for _ts, server, ms, error, *_ in src.rows("dns"):
        c = dns_all.setdefault(server, [0, 0, []])
        c[0] += 1
        if error or ms == "":
            c[1] += 1
        else:
            c[2].append(float(ms))

    # Speed tests, each with the response time to the internet while it ran and before.
    first_internet = internet[0] if internet else None

    def rtt_in(a, b):
        xs, m = [], a // MIN * MIN
        while m <= b:
            c = (per_minute.get(m) or {}).get(first_internet)
            if c:
                xs.extend(c[2])
            m += MIN
        return r1(median(xs))

    speeds = []
    for ts, kind, streams, bytes_, seconds, mbps, start_ts, end_ts, error, *rest in src.rows("speed"):
        a, b = int(start_ts), int(end_ts)
        speeds.append({"t": int(ts), "kind": kind, "streams": int(streams), "bytes": int(bytes_), "seconds": _num(seconds),
                       "mbps": _num(mbps), "error": error, "server": (rest[0] or None) if rest else None,
                       "loadedRtt": rtt_in(a, b), "idleRtt": rtt_in(a - 5 * MIN, a - MIN)})
    systems = [{"t": int(r[0]), "adapter": r[1], "status": r[2], "rx": _num(r[3]), "tx": _num(r[4]), "signal": _num(r[5]),
                "ssid": r[6], "band": r[7], "channel": r[8]} for r in src.rows("system") if len(r) >= 9]

    # Totals.
    monitored_sec = sum(60 for m in minutes if any(i in per_minute[m] for i in lan)) if lan else len(minutes) * 60

    def loss_of(ids):
        s = lost = 0
        for m in minutes:
            for id_, v in per_minute[m].items():
                if id_ in ids:
                    s += v[0]
                    lost += v[1]
        return lost / s * 100 if s else None

    def rtts_of(id_):
        return [x for m in minutes for x in (per_minute[m].get(id_) or (0, 0, []))[2]]

    down_sec = sum(o["seconds"] for o in line_outages)
    longest = max(line_outages, key=lambda o: o["seconds"], default=None)
    n, u = cfg["speed"]["parallelStreams"], cfg["speed"]["uploadStreams"]
    pick = lambda kind: [s["mbps"] for s in speeds if s["kind"] == kind and s["mbps"]]  # noqa: E731 - 0: a part that failed
    worst = worst_hours(by_hour)
    cf = rtts_of(first_internet)
    down, up = pick(f"down-{n}"), pick(f"up-{u}")
    return {
        "generatedAt": now, "from": first, "to": last_minute + MIN, "plan": cfg["plan"], "isp": cfg.get("isp", {}), "router": {"model": cfg.get("router", {}).get("model", "")},
        "targets": [{"id": t["id"], "name": t["name"], "host": t["host"], "kind": t["kind"]} for t in targets],
        "slowMs": slow_ms,
        "summary": {
            "monitoredHours": r1(monitored_sec / 3600),
            "availability": r1(100 - down_sec / monitored_sec * 100) if monitored_sec else None,
            "outages": len(line_outages),
            "localOutages": sum(1 for o in outages if o["kind"] == "local"),
            "downMinutes": r1(down_sec / 60),
            "longestSec": longest["seconds"] if longest else None,
            "longestAt": longest["start"] if longest else None,
            "medianOutageSec": r1(median([o["seconds"] for o in line_outages])),
            "internetLoss": r1(loss_of(internet_set)),
            "routerLoss": r1(loss_of(set(lan))),
            "rttP50": r1(median(cf)), "rttP95": r1(quantile(cf, 0.95)),
            "routerRttP50": r1(median([x for i in lan for x in rtts_of(i)])),
            "tcpBadPct": r1((tcp_all[1] + tcp_all[2]) / tcp_all[0] * 100) if tcp_all[0] else None,
            "tcpFailedPct": r1(tcp_all[1] / tcp_all[0] * 100) if tcp_all[0] else None,
            "tcpP50": r1(median(tcp_all[3])),
            "downMedian": r1(median(down)), "downBest": r1(max(down)) if down else None,
            "singleMedian": r1(median(pick("down-1"))),
            "upMedian": r1(median(up)), "upBest": r1(max(up)) if up else None,
            "speedTests": sum(1 for s in speeds if s["kind"] == "down-1"),
            "ipChanges": len(ip_changes),
            "worstHours": worst,
            "dns": {k: {"n": c[0], "failedPct": r1(c[1] / c[0] * 100), "p50": r1(median(c[2]))} for k, c in dns_all.items()},
        },
        "last24": last24, "heat": heat,
        "byHour": [{**h, "minutes": r1(h["seconds"] / 60)} for h in by_hour],
        "outages": outages, "gaps": gaps, "unwatched": unwatched, "ipChanges": ip_changes,
        "restarts": {"n": len(restarts), "seconds": round(sum(g["to"] - g["from"] for g in restarts) / 1000)},
        "speeds": speeds, "tcpSeries": tcp_series, "httpSeries": http_series,
        "systems": systems,
        "speedKinds": {"single": "down-1", "parallel": f"down-{n}", "up": f"up-{u}"},
    }
