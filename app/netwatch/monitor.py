"""The monitor: every probe on its own schedule, each result written to the database (SQLite)
and handed to the live page; the outage watch; the report rebuilt every few minutes as a process of its own;
and the web server. What it measures, and how often, is config.py's defaults with
netwatch.config.json laid over them."""
import asyncio
import json
import os
import signal
import sys
from pathlib import Path

from . import probes
from .config import load, shown
from .live import LiveHub
from .outages import OutageWatch
from .speed import able, first_wait, speed_test
from .db import Store, cell, clear_older, connect, copy_to, import_csv, now_ms
from .trace import traceroute
from .web import serve


def _round(v):
    return None if v is None else round(v * 10) / 10


async def run():
    cfg = load()
    data_dir = Path(cfg["dataDir"])
    data_dir.mkdir(parents=True, exist_ok=True)
    # The day folders of CSV the earlier versions wrote, read in once, before anything else.
    con = connect(cfg["db"])
    brought = import_csv(con, str(data_dir))
    con.close()
    store = Store(cfg["db"])
    hub = LiveHub(cfg["pingTargets"], cfg["plan"], cfg["tcp"]["slowMs"], site=shown(cfg))
    hub.seed(cfg["db"])
    start = now_ms()
    store.event(start, "monitor-start", pid=os.getpid(), engine="python", store="sqlite", imported=brought,
                config={"targets": [t["host"] for t in cfg["pingTargets"]]})
    hub.started(start)
    state = {"outage": None}
    tasks = []

    def failed(probe, err, **more):
        store.event(now_ms(), "error", probe=probe, message=str(err)[:2000], **more)

    async def trace_now(o):
        hops = await traceroute(cfg["traceroute"]["host"], cfg["traceroute"]["maxHops"], cfg["traceroute"]["waitMs"])
        store.event(now_ms(), "traceroute", during="outage", start=o["start"], hops=hops)

    def opened(o):
        state["outage"] = o
        hub.outage_opened(o)
        store.event(now_ms(), "outage-start", start=o["start"], kind=o["kind"])
        tasks.append(asyncio.create_task(trace_now(o)))

    def closed(o):
        state["outage"] = None
        hub.outage_closed(o)
        store.event(o["end"], "outage", **o)

    def gap(g):
        seconds = round((g["to"] - g["from"]) / 1000)
        hub.asleep(g["from"], g["to"])
        store.event(g["to"], "gap", seconds=seconds, **g)

    watch = OutageWatch(cfg["pingTargets"], cfg["outageAfterSec"], opened, closed, gap)

    async def ping_loop(t):
        loop = asyncio.get_running_loop()
        said = None
        while True:
            t0 = loop.time()
            rtt, why = await probes.ping(t["host"], cfg["pingTimeoutMs"] / 1000)
            ts = now_ms()
            store.row("ping", ts, [t["id"], None if rtt < 0 else rtt])  # no answer: NULL
            hub.ping(t["id"], ts, rtt)
            watch.result(t["id"], ts, rtt)
            if why and why != said:
                failed("ping", why, target=t["id"])  # once for each new reason
            said = why
            await asyncio.sleep(max(0.0, 1.0 - (loop.time() - t0)))

    async def ticker():
        while True:
            await asyncio.sleep(1)
            watch.tick(now_ms())

    async def every(seconds, name, job, first_after=0.0):
        await asyncio.sleep(first_after)
        while True:
            t0 = asyncio.get_running_loop().time()
            try:
                await job()
            except Exception as err:  # noqa: BLE001 - a failed run is written down, the next kept
                failed(name, repr(err))
            await asyncio.sleep(max(1.0, seconds - (asyncio.get_running_loop().time() - t0)))

    async def tcp_job():
        async def one(t):
            ts = now_ms()
            ms, why = await probes.tcp_connect(t["host"], t["port"], cfg["tcp"]["timeoutMs"])
            store.row("tcp", ts, [t["id"], _round(ms), cell(why)])
            hub.probe("tcp", t["id"], ts, _round(ms), why)
        await asyncio.gather(*(one(t) for t in cfg["tcp"]["targets"]))

    async def dns_job():
        async def one(s):
            ts = now_ms()
            ms, why = await probes.dns_lookup(s["ip"], cfg["dns"]["name"], cfg["dns"]["timeoutMs"])
            store.row("dns", ts, [s["id"], _round(ms), cell(why)])
            hub.probe("dns", s["id"], ts, _round(ms), why)
        await asyncio.gather(*(one(s) for s in cfg["dns"]["servers"]))

    async def http_job():
        for u in cfg["http"]["urls"]:
            ts = now_ms()
            r = await probes.https_timed(u["url"], cfg["http"]["timeoutMs"])
            store.row("http", ts, [u["id"], r["status"], r["dns"], r["connect"], r["tls"], r["ttfb"], r["total"], cell(r["error"])])
            hub.probe("http", u["id"], ts, None if r["error"] else r["total"], r["error"])

    async def speed_job():
        if state["outage"]:
            return  # a test during an outage measures nothing, and would only add to it
        servers = cfg["speed"]["servers"]
        rests = {k: v for k, v in hub.speed["rests"].items() if v > now_ms()}
        for gone in set(hub.speed["rests"]) - set(rests):
            hub.speed_rest(gone, None)  # its wait is over
        if not able(servers, "down", rests, now_ms()) and not able(servers, "up", rests, now_ms()):
            return  # every server asked us to wait: a test now would only be refused again
        try:
            rows, refusals = await speed_test(cfg["speed"], hub.speed_phase, rests)
        finally:
            hub.speed_phase(None)
        for r in rows:
            store.row("speed", r["startTs"], [r["kind"], r["streams"], r["bytes"], _round(r["seconds"]), _round(r["mbps"]), r["startTs"], r["endTs"], cell(r["error"]), r["server"]])
        for x in refusals:
            store.event(now_ms(), "speed-rest", server=x["server"], until=x["until"], seconds=x["seconds"])  # kept, so a restart waits too
            hub.speed_rest(x["server"], x["until"])
        single, parallel, up = rows
        hub.speed_done(parallel["startTs"], {"down": _round(parallel["mbps"]), "single": _round(single["mbps"]), "up": _round(up["mbps"]),
                                             "by": {"single": single["server"], "down": parallel["server"], "up": up["server"]},
                                             "error": " ".join(x for x in (single["error"], parallel["error"], up["error"]) if x) or None})

    async def ip_job():
        # The address the internet sees: a new one is the line connected again, however short the drop.
        ip, _ = await probes.public_ip(cfg["publicIp"]["url"], cfg["publicIp"]["timeoutMs"])
        if ip:
            ts = now_ms()
            change = hub.public_ip(ts, ip)
            if change:
                store.event(ts, "ip", **change)

    async def report_job(days=None):
        days = days or cfg["report"]["days"]
        proc = await asyncio.create_subprocess_exec(sys.executable, "-m", "netwatch.report", str(days),
                                                    stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE)
        _, err = await proc.communicate()
        if proc.returncode:
            failed("report", err.decode(errors="replace"))

    async def upkeep_job():
        # What is older than keepDays goes; then a whole copy for Windows to open, beside the
        # data (the database itself lives in a volume of its own).
        def keep(con):
            clear_older(con, cfg.get("keepDays", 90))
            target = data_dir / "netwatch.db"
            if target.resolve() != Path(cfg["db"]).resolve():
                copy_to(con, str(target))
        store.call(keep)

    async def status_job():
        # What is happening now, for whoever looks (status.json beside the data).
        snap = {"now": now_ms(), "outage": hub.outage, "speed": hub.speed,
                "ping": {k: (list(v[-1]) if v else None) for k, v in hub.pings.items()}}
        (data_dir / "status.json").write_text(json.dumps(snap), encoding="utf-8")

    s = cfg["speed"]
    tasks += [asyncio.create_task(ping_loop(t)) for t in cfg["pingTargets"]]
    tasks += [
        asyncio.create_task(ticker()),
        asyncio.create_task(hub.run()),
        asyncio.create_task(every(cfg["tcp"]["everySec"], "tcp", tcp_job)),
        asyncio.create_task(every(cfg["dns"]["everySec"], "dns", dns_job, 3)),
        asyncio.create_task(every(cfg["http"]["everySec"], "http", http_job, 5)),
        asyncio.create_task(every(cfg["report"]["everyMin"] * 60, "report", report_job, 30)),
        asyncio.create_task(every(5, "status", status_job)),
        asyncio.create_task(every(24 * 3600, "upkeep", upkeep_job, 60)),
    ]
    if s["everyMin"] > 0:  # 0: no speed tests (a metered line)
        tasks.append(asyncio.create_task(every(s["everyMin"] * 60, "speed", speed_job,
                                               first_wait(now_ms(), hub.speeds[-1]["ts"] if hub.speeds else None, s["everyMin"] * 60, s["firstAfterMin"] * 60))))
    if cfg["publicIp"]["everySec"] > 0:  # 0: the public IP is not checked
        tasks.append(asyncio.create_task(every(cfg["publicIp"]["everySec"], "ip", ip_job, 2)))
    runner = await serve(hub, cfg, int(os.environ.get("NETWATCH_PORT", "8095")), report_job)

    stop = asyncio.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            asyncio.get_running_loop().add_signal_handler(sig, stop.set)
        except NotImplementedError:  # Windows
            pass
    await stop.wait()
    # The pings go on until the very end: a restart then hides as little of the line as it can.
    await runner.cleanup()
    store.event(now_ms(), "monitor-stop", why="signal")
    for t in tasks:
        t.cancel()
    store.close()
