"""The rules of netwatch, without a network: the outage watch, the traceroute reader, the
database, the report's counting from made-up rows, and the live hub."""
import asyncio
import json
import re
import sqlite3
from pathlib import Path
from datetime import datetime

from netwatch.aggregate import aggregate, worst_hours
from netwatch.live import LiveHub, speed_tests
from netwatch.outages import OutageWatch
from netwatch.db import Source, Store, connect, copy_to, day_of, import_csv, now_ms, period
from netwatch.letter import letter
from netwatch.config import ConfigError, of as config_of, shown
from netwatch.trace import read_trace
from netwatch.speed import download_url, first_wait, speed_test
from netwatch.probes import ip_of_trace

TARGETS = [
    {"id": "router", "name": "Router", "host": "192.168.0.1", "kind": "lan"},
    {"id": "cloudflare", "name": "Cloudflare", "host": "1.1.1.1", "kind": "internet"},
    {"id": "google", "name": "Google", "host": "8.8.8.8", "kind": "internet"},
]
CFG = {
    "pingTargets": TARGETS, "tcp": {"slowMs": 1000}, "plan": {"name": "Test", "downMbps": 1000, "upMbps": 300},
    "speed": {"parallelStreams": 4, "uploadStreams": 4},
}


def watch_of():
    seen = {"open": [], "close": [], "gap": []}
    w = OutageWatch(TARGETS, 4, seen["open"].append, seen["close"].append, seen["gap"].append)
    return w, seen


def feed(w, t0, seconds, internet_ok, router_ok=True):
    for i in range(seconds):
        t = t0 + i * 1000
        w.result("router", t, 3 if router_ok else -1)
        for id_ in ("cloudflare", "google"):
            w.result(id_, t, 40 if internet_ok else -1)
        w.tick(t)


def test_an_outage_opens_after_four_silent_seconds_and_closes_on_an_answer():
    w, seen = watch_of()
    feed(w, 0, 5, True)
    feed(w, 5000, 8, False)
    assert len(seen["open"]) == 1 and seen["open"][0]["kind"] == "line"
    feed(w, 13000, 2, True)
    assert len(seen["close"]) == 1
    assert seen["close"][0]["start"] == 4000 and seen["close"][0]["end"] == 13000


def test_three_silent_seconds_or_one_target_up_is_no_outage():
    w, seen = watch_of()
    feed(w, 0, 5, True)
    feed(w, 5000, 3, False)
    feed(w, 8000, 3, True)
    for i in range(10):  # only Google is lost
        t = 20000 + i * 1000
        w.result("cloudflare", t, 40)
        w.result("google", t, -1)
        w.result("router", t, 3)
        w.tick(t)
    assert seen["open"] == []


def test_without_the_router_it_is_the_home_network():
    w, seen = watch_of()
    feed(w, 0, 5, True)
    feed(w, 5000, 8, False, router_ok=False)
    assert seen["open"][0]["kind"] == "local"


def test_a_long_pause_is_a_gap_and_cuts_an_open_outage_short():
    w, seen = watch_of()
    feed(w, 0, 5, True)
    feed(w, 5000, 8, False)
    w.tick(60000)
    assert seen["gap"] == [{"from": 12000, "to": 60000}]
    assert seen["close"][0]["cutShort"] is True


def test_traceroute_lines_are_read_by_hop():
    out = " 1  172.17.0.1  0.045 ms  0.012 ms  0.010 ms\n 2  * * *\n 3  192.168.0.1  3.1 ms  2.9 ms *\n"
    assert read_trace(out) == [
        {"hop": 1, "addr": "172.17.0.1", "times": [0.045, 0.012, 0.01]},
        {"hop": 2, "addr": "*", "times": [None, None, None]},
        {"hop": 3, "addr": "192.168.0.1", "times": [3.1, 2.9, None]},
    ]


def test_the_database_keeps_rows_and_events_and_a_lost_ping_is_null(tmp_path):
    db = str(tmp_path / "n.db")
    s = Store(db)
    ts = int(datetime(2026, 12, 16, 20, 0).timestamp() * 1000)
    s.row("ping", ts, ["cloudflare", None])
    s.row("ping", ts + 1000, ["cloudflare", 41.5])
    s.row("tcp", ts, ["google", None, "timeout"])
    s.event(ts, "outage", start=ts, seconds=5.0)
    s.close()
    con = sqlite3.connect(db)
    assert con.execute("SELECT rtt_ms FROM ping ORDER BY ts").fetchall() == [(None,), (41.5,)]
    con.close()
    src = Source(db, *period(1, ts + 5000))
    assert list(src.rows("ping")) == [(ts, "cloudflare", -1), (ts + 1000, "cloudflare", 41.5)]
    assert list(src.rows("tcp")) == [(ts, "google", "", "timeout")]
    assert src.events() == [{"start": ts, "seconds": 5.0, "ts": ts, "type": "outage"}]
    assert src.days == ["2026-12-16"]
    src.close()


def test_the_csv_history_is_read_in_once_and_copied(tmp_path):
    folder = tmp_path / "data" / "2026-12-16"
    folder.mkdir(parents=True)
    (folder / "ping.csv").write_text("ts,target,rtt_ms\n1000,router,3.5\n2000,router,-1\n\n", encoding="utf-8")
    (folder / "tcp.csv").write_text("ts,target,connect_ms,error\n1000,google,,timeout\n", encoding="utf-8")
    (folder / "events.jsonl").write_text(json.dumps({"ts": 1500, "iso": "x", "type": "gap", "seconds": 3}) + "\n", encoding="utf-8")
    con = connect(str(tmp_path / "n.db"))
    assert import_csv(con, str(tmp_path / "data")) == 4
    assert import_csv(con, str(tmp_path / "data")) == 0  # once
    assert con.execute("SELECT ts, target, rtt_ms FROM ping ORDER BY ts").fetchall() == [(1000, "router", 3.5), (2000, "router", None)]
    assert con.execute("SELECT connect_ms, error FROM tcp").fetchall() == [(None, "timeout")]
    assert con.execute("SELECT type, data FROM events").fetchall() == [("gap", '{"seconds": 3}')]
    copy_to(con, str(tmp_path / "copy.db"))
    con.close()
    copy = sqlite3.connect(tmp_path / "copy.db")
    assert copy.execute("SELECT count(*) FROM ping").fetchone() == (2,)
    copy.close()


def test_the_report_counts_an_evening_outage(tmp_path):
    db = str(tmp_path / "n.db")
    s = Store(db)
    start = int(datetime(2026, 12, 15, 19, 58).timestamp() * 1000)
    down_from = int(datetime(2026, 12, 15, 20, 5).timestamp() * 1000)
    for i in range(15 * 60):
        t = start + i * 1000
        lost = down_from <= t < down_from + 60000
        s.row("ping", t, ["router", 3])
        s.row("ping", t, ["cloudflare", None if lost else 45])
        s.row("ping", t, ["google", None if lost else 50])
    s.event(down_from + 60000, "outage", start=down_from, end=down_from + 60000, seconds=60.0, kind="line")
    s.event(start, "ip", ip="79.1.1.1", previous=None, whileOff=False)  # the first one: no change
    s.event(down_from + 65000, "ip", ip="79.2.2.2", previous="79.1.1.1", whileOff=False)
    for kind, mbps in (("down-1", 110), ("down-4", 190), ("up-4", 80)):
        s.row("speed", start + 1000, [kind, 4, 1, 2, mbps, start + 1000, start + 3000, ""])
    s.close()
    now = start + 15 * 60000
    src = Source(db, *period(2, now))
    d = aggregate(CFG, src, now)
    src.close()
    S = d["summary"]
    assert S["outages"] == 1 and S["downMinutes"] == 1.0
    assert S["worstHours"] == [20]
    assert S["routerLoss"] == 0.0 and 6 < S["internetLoss"] < 7
    assert S["downMedian"] == 190 and S["upMedian"] == 80
    assert d["byHour"][20]["minutes"] == 1.0
    cell = d["heat"][-1]["cells"][20 * 4]  # 20:00-20:15
    assert cell[1] == 60
    assert S["ipChanges"] == 1 and d["ipChanges"][0]["ip"] == "79.2.2.2"
    said = re.sub(r"<[^>]+>", "", letter(d))
    assert "Sessione PPPoE riaperta una volta" in said and "alle 20:06" in said


def test_the_live_hub_says_everything_then_what_is_new(tmp_path):
    async def go():
        hub = LiveHub(TARGETS, CFG["plan"], 1000)
        q = hub.attach()
        first = q.get_nowait()
        assert first.startswith("event: hello")  # all it knows is read at /api/live
        hub.ping("cloudflare", 1000, 42.5)
        hub.note(1000, "monitor-start")
        msg = q.get_nowait()
        assert msg.startswith("event: feed")
        assert hub.snapshot()["pings"]["cloudflare"] == [(1000, 42.5)]
    asyncio.run(go())


def test_the_live_hub_starts_from_what_today_already_holds(tmp_path):
    db = str(tmp_path / "n.db")
    now = int(datetime(2026, 12, 16, 21, 0).timestamp() * 1000)
    s = Store(db)
    s.row("ping", now - 2000, ["cloudflare", None])
    s.row("ping", now - 1000, ["cloudflare", 40.0])
    s.row("ping", now - 2 * 3600 * 1000, ["cloudflare", 39.0])  # older than the hour kept
    s.event(now - 5000, "outage", start=now - 65000, end=now - 5000, seconds=60.0, kind="line")
    s.close()
    hub = LiveHub(TARGETS, CFG["plan"], 1000)
    hub.seed(db, now)
    assert list(hub.pings["cloudflare"]) == [(now - 2000, -1.0), (now - 1000, 40.0)]
    assert hub.outages == [{"start": now - 65000, "end": now - 5000, "seconds": 60.0, "kind": "line"}]
    assert hub.measured_from == now - 2 * 3600 * 1000  # today's first ping, older than the hour kept


def test_the_live_hub_counts_the_last_day_by_the_minute_and_keeps_its_outages(tmp_path):
    db = str(tmp_path / "n.db")
    now = now_ms() // 60000 * 60000 + 5000  # snapshot() goes by the clock
    s = Store(db)
    old = now - 3 * 86400000
    s.row("ping", old, ["cloudflare", 40])
    s.event(old + 60000, "outage", start=old, end=old + 60000, seconds=60.0, kind="line")
    for i in range(4):  # yesterday evening, one ping of four lost; the router is not counted
        s.row("ping", now - 20 * 3600000 + i, ["cloudflare", None if i == 0 else 40])
    s.row("ping", now - 20 * 3600000 + 5, ["router", None])
    s.close()
    hub = LiveHub(TARGETS, CFG["plan"], 1000)
    hub.seed(db, now)
    snap = hub.snapshot()
    assert snap["outages"] == [] and snap["lastOutage"]["start"] == old and snap["watchingSince"] == old
    assert len(snap["day"]["lost"]) == 1440
    at = (now - 20 * 3600000 - snap["day"]["from"]) // 60000
    assert snap["day"]["lost"][at] == 25 and snap["day"]["lost"][at + 1] is None


def test_a_restart_is_told_from_a_sleep_and_from_a_monitor_that_was_off(tmp_path):
    db = str(tmp_path / "n.db")
    t0 = int(datetime(2026, 12, 16, 12, 0).timestamp() * 1000)
    s = Store(db)
    s.event(t0, "monitor-start")  # the first start ever: nothing before it
    s.row("ping", t0 + 1000, ["cloudflare", 40])
    s.event(t0 + 4000, "monitor-start")  # 3 s after the last ping
    s.row("ping", t0 + 5000, ["cloudflare", 40])
    s.event(t0 + 6000, "monitor-start")  # at once: no ping was missed
    s.event(t0 + 100000, "gap", **{"from": t0 + 40000, "to": t0 + 100000, "seconds": 60})
    s.row("ping", t0 + 101000, ["cloudflare", 40])
    s.event(t0 + 3600000, "monitor-start")
    s.close()
    src = Source(db, t0, t0 + 4000000)
    said = src.unwatched()
    d = aggregate(CFG, src, t0 + 4000000)
    src.close()
    assert said == [{"from": t0 + 1000, "to": t0 + 4000, "why": "restart"}, {"from": t0 + 40000, "to": t0 + 100000, "why": "sleep"},
                    {"from": t0 + 101000, "to": t0 + 3600000, "why": "off"}]
    assert d["restarts"] == {"n": 1, "seconds": 3} and d["unwatched"] == said
    hub = LiveHub(TARGETS, CFG["plan"], 1000)
    hub.last_ping = t0
    hub.started(t0 + 2000)
    assert hub.unwatched == [{"from": t0, "to": t0 + 2000, "why": "restart"}]


def test_the_worst_hours_hold_half_of_the_time_without_internet():
    of = lambda **secs: [{"hour": h, "seconds": secs.get(f"h{h}", 0)} for h in range(24)]  # noqa: E731
    assert worst_hours(of(h20=600, h3=100, h4=90)) == [20]
    assert worst_hours(of(h20=100, h3=110)) == [3]
    assert worst_hours(of(h20=100, h3=90, h4=80, h9=10)) == [20, 3]
    assert worst_hours(of(**{f"h{h}": 60 for h in range(12)})) == []  # spread over the day: none stands out
    assert worst_hours(of()) == []


def test_the_message_for_tim_reads_as_it_is_meant(tmp_path):
    db = str(tmp_path / "n.db")
    t0 = int(datetime(2026, 12, 15, 20, 0).timestamp() * 1000)
    s = Store(db)
    for i in range(0, 1200):
        s.row("ping", t0 + i * 1000, ["router", 3])
        s.row("ping", t0 + i * 1000, ["cloudflare", 45])
    for a in (t0 + 60000, t0 + 600000):
        s.event(a + 75000, "outage", start=a, end=a + 75000, seconds=75.0, kind="line")
    for kind, mbps in (("down-4", 190), ("down-4", 0), ("down-4", 210), ("up-4", 80)):  # 0: a part that failed
        s.row("speed", t0, [kind, 4, 1, 2, mbps, t0, t0 + 1, "RuntimeError" if mbps == 0 else ""])
    s.close()
    src = Source(db, t0 - 1000, t0 + 1200000)
    d = aggregate(CFG, src, t0 + 1200000)
    src.close()
    assert d["summary"]["downMedian"] == 200
    said = re.sub(r"<[^>]+>", "", letter(d))
    assert "raccolti martedì 15 dicembre, dalle 20:00 alle 20:20" in said
    assert "2 disconnessioni, per un totale di 2 min 30 s senza internet" in said
    assert "si concentrano soprattutto tra le 20:00 e le 21:00" in said
    assert "martedì 15 dicembre, 20:10:00: 1 min 15 s" in said
    assert "sui 1000 previsti" in said
    # The same report for another provider, in English, with what its router's log names.
    d["isp"] = {"name": "Fastweb", "connection": "pppoe", "letterLanguage": "en", "bras": "bras-01"}
    d["router"] = {"model": "FRITZ!Box 7530"}
    said = re.sub(r"<[^>]+>", "", letter(d))
    assert "Hello, my Fastweb Test line keeps dropping" in said
    assert "recorded from Tuesday 15 December at 20:00" in said or "recorded on Tuesday 15 December, from 20:00 to 20:20" in said
    assert "2 drops, 2 min 30 s without internet in all" in said
    assert "most of them fall between 20:00 and 21:00" in said
    assert "router (FRITZ!Box 7530)" in said and "your BRAS (bras-01)" in said
    assert "TIM" not in said


def test_the_live_hub_keeps_every_speed_test_of_the_last_day(tmp_path):
    db = str(tmp_path / "n.db")
    now = int(datetime(2026, 12, 16, 21, 0).timestamp() * 1000)
    s = Store(db)
    s.row("ping", now - 1000, ["cloudflare", 40])
    # Three tests: one too old to keep, one from last night, one this evening cut short.
    for at, single, down, up in ((now - 25 * 3600000, 90, 180, 70), (now - 20 * 3600000, 110, 200, 95), (now - 600000, 60, None, 30)):
        s.row("speed", at, ["down-1", 1, 1, 1, single, at, at + 1, ""])
        s.row("speed", at + 30000, ["down-4", 4, 1, 1, down, at + 30000, at + 31000, "deadline" if down is None else ""])
        s.row("speed", at + 60000, ["up-4", 4, 1, 1, up, at + 60000, at + 61000, ""])
    s.close()
    hub = LiveHub(TARGETS, CFG["plan"], 1000)
    hub.seed(db, now)
    tests = hub.snapshot()["speeds"]
    assert [(x["single"], x["down"], x["up"]) for x in tests] == [(110, 200, 95), (60, None, 30)]
    assert tests[0]["ts"] == now - 20 * 3600000 + 30000  # dated by the downloads at once
    assert tests[1]["error"] == "deadline"
    assert hub.snapshot()["speed"]["last"] == tests[1]
    hub.speed_done(now + 5 * 3600000, {"down": 210.0, "single": 120.0, "up": 99.0, "error": None})
    kept = hub.snapshot()["speeds"]
    assert [x["down"] for x in kept] == [None, 210.0]  # last night's is now more than a day old


def test_speed_rows_without_a_download_alone_still_make_a_test():
    rows = [(5, "down-4", 4, 1, 1, 150.0, 5, 6, ""), (9, "up-4", 4, 1, 1, "", 9, 10, "http 500")]
    assert speed_tests(rows) == [{"ts": 5, "down": 150.0, "single": None, "up": None, "error": "http 500", "by": {"down": None, "up": None}}]
    # A row of now says which server measured it.
    rows = [(1, "down-1", 1, 1, 1, 90.0, 1, 2, "", "cloudflare"), (5, "down-4", 4, 1, 1, 150.0, 5, 6, "", "clouvider")]
    assert speed_tests(rows)[0]["by"] == {"single": "cloudflare", "down": "clouvider"}


def test_day_of_is_the_local_date():
    assert day_of(datetime(2026, 12, 16, 23, 59).timestamp() * 1000) == "2026-12-16"


STATIC = Path(__file__).resolve().parents[1] / "static"


def _keys(lang):
    text = (STATIC / "i18n.js").read_text(encoding="utf-8")
    block = re.search(rf"^  {lang}: {{\n(.*?)^  }},", text, re.M | re.S).group(1)
    return re.findall(r"^    (\w+): ", block, re.M)


def test_english_and_italian_have_the_same_words():
    en, it = _keys("en"), _keys("it")
    assert len(en) > 100 and len(en) == len(set(en))
    assert sorted(en) == sorted(it)


def test_every_word_the_pages_use_is_in_both_languages():
    en = set(_keys("en"))
    used = set()
    for name in ("common.js", "figures.js", "live.js", "report.js"):
        used |= set(re.findall(r"\bt\(\"(\w+)\"", (STATIC / name).read_text(encoding="utf-8")))
    for name in ("live.html", "report.html"):
        used |= set(re.findall(r'data-i18n(?:-aria)?="(\w+)"', (STATIC / name).read_text(encoding="utf-8")))
    used |= {"connecting", "live", "reconnecting", "upToDate", "notReachable", "themeSystem", "themeLight", "themeDark"}
    assert len(used) > 100
    assert sorted(used - en) == []


def test_a_file_is_compressed_beside_itself_and_a_body_by_what_is_accepted(tmp_path):
    import brotli
    import gzip
    from netwatch.compress import beside, encoded
    body = b'{"pings":' + b"[1797458720782,42.5]," * 2000 + b"0}"
    path = tmp_path / "report-7.json"
    beside(path, body)
    assert brotli.decompress((tmp_path / "report-7.json.br").read_bytes()) == body
    assert gzip.decompress((tmp_path / "report-7.json.gz").read_bytes()) == body
    br, coding = encoded(body, "gzip, deflate, br, zstd")
    assert coding == "br" and len(br) < len(body) / 10 and brotli.decompress(br) == body
    assert encoded(body, "gzip")[1] == "gzip"
    assert encoded(body, "") == (body, None)


def test_a_restart_does_not_test_speed_sooner_than_the_interval():
    now = 10_000_000
    assert first_wait(now, None, 900, 120) == 120  # nothing saved: soon after the start
    assert first_wait(now, now - 300_000, 900, 120) == 600  # tested 5 min ago: 10 more
    assert first_wait(now, now - 3_600_000, 900, 120) == 120  # long ago: soon after the start


def test_the_public_ip_is_read_from_cloudflares_trace():
    assert ip_of_trace("fl=1\nh=1.1.1.1\nip=79.12.34.56\nts=1\n") == "79.12.34.56"
    assert ip_of_trace("<html>no trace</html>") is None


def test_a_new_public_ip_is_a_session_started_again(tmp_path):
    db = str(tmp_path / "n.db")
    now = int(datetime(2026, 12, 16, 21, 0).timestamp() * 1000)
    s = Store(db)
    s.row("ping", now - 1000, ["cloudflare", 40])
    s.event(now - 3600000, "ip", ip="79.1.1.1", previous=None, whileOff=False)
    s.close()
    hub = LiveHub(TARGETS, CFG["plan"], 1000)
    hub.seed(db, now)
    assert hub.snapshot()["ip"] == {"now": "79.1.1.1", "since": now - 3600000}
    assert hub.public_ip(now, "79.1.1.1") is None  # the same after a restart: nothing to write
    change = hub.public_ip(now + 30000, "79.2.2.2")
    assert change == {"ip": "79.2.2.2", "previous": "79.1.1.1", "whileOff": False}
    assert hub.snapshot()["ipChanges"][-1]["ts"] == now + 30000
    # A process that finds another address at its first reading: it changed while off.
    other = LiveHub(TARGETS, CFG["plan"], 1000)
    other.seed(db, now)
    assert other.public_ip(now, "79.3.3.3")["whileOff"] is True
    # The very first address there is is no change.
    fresh = LiveHub(TARGETS, CFG["plan"], 1000)
    assert fresh.public_ip(now, "79.9.9.9") == {"ip": "79.9.9.9", "previous": None, "whileOff": False}
    assert fresh.snapshot()["ipChanges"] == []


def test_a_wait_a_server_asked_for_outlives_a_restart(tmp_path):
    db = str(tmp_path / "n.db")
    now = now_ms()
    s = Store(db)
    s.row("ping", now - 1000, ["cloudflare", 40])
    s.event(now - 90000, "speed-rest", until=now + 1800000, seconds=1860)  # written before servers had ids: Cloudflare's
    s.event(now - 60000, "speed-rest", server="clouvider", until=now + 600000, seconds=660)
    s.event(now - 50000, "speed-rest", server="hetzner", until=now - 1, seconds=1)  # over already
    s.close()
    hub = LiveHub(TARGETS, CFG["plan"], 1000)
    hub.seed(db, now)
    assert hub.snapshot()["speed"]["rests"] == {"cloudflare": now + 1800000, "clouvider": now + 600000}
    hub.speed_done(now, {"down": 200, "single": 100, "up": 150, "error": None})
    assert hub.snapshot()["speed"]["rests"]["cloudflare"] == now + 1800000  # a test's end keeps it
    hub.speed_rest("cloudflare", None)
    assert hub.snapshot()["speed"]["rests"] == {"clouvider": now + 600000}


def test_a_part_a_server_refuses_is_done_by_the_next_one_able_to():
    from aiohttp import web

    async def go():
        seen = []

        async def refuse(req):
            seen.append(("busy", req.method))
            return web.Response(status=429, headers={"retry-after": "120"})

        async def quiet(req):  # refuses without saying for how long
            seen.append(("quiet", req.method))
            return web.Response(status=503)

        async def file(req):  # a large file: asked for its first bytes
            seen.append(("file", req.headers.get("range")))
            return web.Response(status=206, body=b"x" * 3000)

        async def sized(req):
            seen.append(("sized", req.query.get("ckSize")))
            return web.Response(body=b"x" * (int(req.query["ckSize"]) * 1048576))

        async def sink(req):  # takes 4000 bytes at most at once
            body = await req.read()
            seen.append(("up", len(body)))
            return web.Response(status=413 if len(body) > 4000 else 200)

        app = web.Application()
        app.router.add_route("*", "/busy", refuse)
        app.router.add_get("/quiet", quiet)
        app.router.add_get("/file", file)
        app.router.add_get("/sized", sized)
        app.router.add_post("/up", sink)
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        base = f"http://127.0.0.1:{site._server.sockets[0].getsockname()[1]}"
        cfg = {"maxSec": 5, "singleBytes": 2000, "parallelStreams": 2, "parallelBytes": 2000, "uploadStreams": 2, "uploadBytes": 10000,
               "servers": [{"id": "busy", "down": f"{base}/busy", "up": f"{base}/busy"},
                           {"id": "pair", "down": f"{base}/quiet", "maxStreams": 1},  # never asked for two at once
                           {"id": "files", "down": f"{base}/file", "up": None},
                           {"id": "small", "down": f"{base}/sized?ckSize={{mb}}", "up": f"{base}/up", "upChunkBytes": 4000}]}
        rests = {}
        try:
            rows, refusals = await speed_test(cfg, rests=rests)
            # The next test asks nobody resting: the busy server is left alone for as long as it said.
            seen.clear()
            again, refused_again = await speed_test(cfg, rests=rests)
        finally:
            await runner.cleanup()
        return rows, refusals, rests, again, refused_again, seen

    rows, refusals, rests, again, refused_again, seen = asyncio.run(go())
    assert [(r["kind"], r["server"]) for r in rows] == [("down-1", "files"), ("down-2", "files"), ("up-2", "small")]
    assert [r["bytes"] for r in rows] == [2000, 4000, 20000]  # the file read no further than asked; uploads in pieces
    assert all(not r["refused"] for r in rows)
    assert [x["server"] for x in refusals] == ["busy", "pair"] and refusals[0]["seconds"] == 120
    assert refusals[1]["seconds"] == 3600  # it did not say how long: an hour
    assert rests["busy"] == refusals[0]["until"]
    assert [r["server"] for r in again] == ["files", "files", "small"] and refused_again == []
    assert not any(k in ("busy", "quiet") for k, _ in seen)  # neither resting server asked again


def test_a_download_says_its_size_or_asks_for_the_first_bytes():
    assert download_url("https://a/__down?bytes={bytes}", 25000000) == ("https://a/__down?bytes=25000000", {})
    assert download_url("https://a/garbage.php?ckSize={mb}", 25000000) == ("https://a/garbage.php?ckSize=24", {})
    assert download_url("https://a/1GB.bin", 1000) == ("https://a/1GB.bin", {"range": "bytes=0-999"})


def test_a_home_writes_only_what_is_its_own():
    cfg = config_of({"isp": {"name": "Vodafone"}, "plan": {"downMbps": 2500, "upMbps": 500}, "router": {"address": "10.0.0.1"}})
    assert cfg["isp"] == {"name": "Vodafone", "country": "IT", "connection": "pppoe", "letterLanguage": "it", "bras": ""}
    assert cfg["plan"]["name"] == "FTTH 1 Gbit" and cfg["plan"]["downMbps"] == 2500  # the rest from the defaults
    assert [t["host"] for t in cfg["pingTargets"]] == ["10.0.0.1", "1.1.1.1", "8.8.8.8", "9.9.9.9"]
    assert [t["kind"] for t in cfg["pingTargets"]] == ["lan", "internet", "internet", "internet"]
    assert cfg["dns"]["servers"] == [{"id": "router", "ip": "10.0.0.1"}, {"id": "cloudflare", "ip": "1.1.1.1"}]
    assert cfg["speed"]["everyMin"] == 60 and cfg["keepDays"] == 90
    # Its own DNS server is pinged like the router and asked first.
    own = config_of({"dnsServer": {"name": "Pi-hole", "address": "192.168.1.2"}})
    assert own["pingTargets"][1] == {"id": "dnsserver", "name": "Pi-hole", "host": "192.168.1.2", "kind": "lan"}
    assert own["dns"]["servers"][0] == {"id": "pi-hole", "ip": "192.168.1.2"}
    # The pages are told the provider and the plan, never an address.
    told = shown(own)
    assert "192.168" not in json.dumps(told) and told["isp"]["name"] == "TIM"


def test_settings_that_cannot_work_are_said_by_their_key():
    for wrong, key in (({"plan": {"downMbps": 0}}, "plan.downMbps"), ({"isp": {"letterLanguage": "fr"}}, "isp.letterLanguage"),
                       ({"router": {"address": ""}}, "router.address"), ({"dnsServer": {"name": "x"}}, "dnsServer"),
                       ({"speed": {"everyMin": -1}}, "speed.everyMin"), ({"isp": {"name": " "}}, "isp.name"),
                       ({"speed": {"downloadUrl": "https://x/"}}, "speed.downloadUrl"), ({"speed": {"servers": []}}, "speed.servers"),
                       ({"speed": {"servers": [{"id": "a", "down": "ftp://x"}]}}, "speed.servers[0].down"),
                       ({"speed": {"servers": [{"id": "a", "down": "https://x"}, {"id": "a", "up": "https://y"}]}}, "speed.servers[1].id")):
        try:
            config_of(wrong)
        except ConfigError as err:
            assert str(err).startswith(key), err
        else:
            raise AssertionError(f"{wrong} was taken")


def test_the_example_settings_run_as_they_are():
    example = json.loads((Path(__file__).resolve().parents[1] / "netwatch.config.example.json").read_text(encoding="utf-8"))
    cfg = config_of(example)
    assert cfg["router"]["address"] == "192.168.1.1" and cfg["dnsServer"] is None


def test_the_pages_answer_to_addresses_and_named_hosts_alone():
    from netwatch.web import host_allowed
    for ok in ("localhost:8095", "127.0.0.1:8095", "192.168.1.20:8095", "[::1]:8095", "LOCALHOST", "netwatch.lan:8095"):
        assert host_allowed(ok, {"netwatch.lan"}), ok
    for wrong in (None, "", "evil.example:8095", "127.0.0.1.nip.io:8095", "localhost.evil.example", "netwatch.lan.evil.example"):
        assert not host_allowed(wrong, {"netwatch.lan"}), wrong
