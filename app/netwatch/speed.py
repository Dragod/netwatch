"""How fast the line is, every so often: one download alone, several at once (what the line
carries in all), and several uploads at once. Each part has a deadline; what arrived by then is
counted, so a stalled line gives a low number rather than none. The servers are a list tried in
order: a part a server refuses (too many tests, 429) is done by the next one able to, and the one
that refused is left alone for as long as it asked. A server that cannot be reached is no reason
to try another: that is the line, and it is what is measured."""
import asyncio
import math
import time

import aiohttp

from .probes import _why


class Refused(Exception):
    """The server answered, and not with the bytes: its status, and how long it asks us to wait."""

    def __init__(self, status: int, retry_after: float | None):
        super().__init__(f"http {status}")
        self.retry_after = retry_after


def _refused(res) -> Refused:
    try:
        wait = float(res.headers.get("retry-after", ""))
    except ValueError:
        wait = None
    return Refused(res.status, wait)


def first_wait(now_ms: int, last_ms: int | None, every_sec: float, first_after_sec: float) -> float:
    """Seconds before the first test after a start: never sooner than `every_sec` after the last
    one saved, so that restarts do not add tests (tests close together get the address refused)."""
    if last_ms is None:
        return first_after_sec
    return max(first_after_sec, every_sec - (now_ms - last_ms) / 1000)


async def _together(count: int, max_sec: float, one) -> dict:
    """Runs `count` transfers at once within `max_sec`: the bytes and seconds of them all."""
    got = [0] * count
    errors = set()
    rest = [0.0]
    refused_by = [False]
    start_ts = int(time.time() * 1000)
    t0 = time.perf_counter()
    connector = aiohttp.TCPConnector(limit=count, force_close=True)
    async with aiohttp.ClientSession(connector=connector, headers={"user-agent": "netwatch"}) as session:
        async def run(i):
            try:
                await one(session, i, got)
            except Refused as err:
                errors.add(str(err))
                refused_by[0] = True
                rest[0] = max(rest[0], err.retry_after or 0.0)
            except Exception as err:  # noqa: BLE001
                errors.add(_why(err))

        tasks = [asyncio.create_task(run(i)) for i in range(count)]
        _, pending = await asyncio.wait(tasks, timeout=max_sec)
        for t in pending:
            t.cancel()
            errors.add("deadline")
        await asyncio.gather(*pending, return_exceptions=True)
    seconds = time.perf_counter() - t0
    total = sum(got)
    return {"streams": count, "bytes": total, "seconds": seconds, "mbps": total * 8 / seconds / 1e6,
            "startTs": start_ts, "endTs": int(time.time() * 1000), "error": " ".join(sorted(errors)),
            "retryAfter": rest[0] or None, "refused": refused_by[0]}


# How long a server that refused is left alone when it does not say (no Retry-After).
REST_SEC = 3600


def download_url(template: str, size: int) -> tuple[str, dict]:
    """The address of a download of `size` bytes and its headers: `{bytes}` or `{mb}` (MiB, up)
    in the address say the size; an address with neither is a file, asked for its first bytes."""
    if "{bytes}" in template or "{mb}" in template:
        return template.replace("{bytes}", str(size)).replace("{mb}", str(math.ceil(size / 1048576))), {}
    return template, {"range": f"bytes=0-{size - 1}"}


def able(servers: list[dict], part: str, rests: dict, now: int, streams: int = 1) -> list[dict]:
    """The servers that can do a part ("down" or "up") with so many streams at once, in order,
    less those resting until later."""
    return [s for s in servers if s.get(part) and streams <= (s.get("maxStreams") or streams) and (rests.get(s["id"]) or 0) <= now]


async def speed_test(cfg: dict, on_phase=lambda phase: None, rests: dict | None = None) -> tuple[list[dict], list[dict]]:
    """One speed test: its three parts in turn, each a row with the server that did it; and the
    refusals met, {server, until}. `rests` (server id: until when it is left alone) is read and
    kept up to date, so that a server that refused one part is not asked for the next."""
    rests = {} if rests is None else rests
    servers = cfg["servers"]

    def download(server, size):
        url, headers = download_url(server["down"], size)

        async def one(session, i, got):
            async with session.get(url, headers=headers) as res:
                if res.status not in (200, 206):
                    raise _refused(res)
                async for chunk in res.content.iter_chunked(1 << 16):
                    got[i] += min(len(chunk), size - got[i])
                    if got[i] >= size:
                        break  # a file larger than asked for: enough
        return one

    def upload(server):
        whole = cfg["uploadBytes"]
        piece = min(whole, server.get("upChunkBytes") or whole)
        body = b"\x07" * piece

        async def one(session, i, got):
            while got[i] < whole:  # a server that takes only so much at once is sent several
                n = min(piece, whole - got[i])
                async with session.post(server["up"], data=body[:n], headers={"content-type": "application/octet-stream"}) as res:
                    await res.read()
                    if res.status != 200:
                        raise _refused(res)
                    got[i] += n
        return one

    refusals = []

    async def part(kind, direction, streams, make):
        tried = None
        for server in able(servers, direction, rests, int(time.time() * 1000), streams):
            tried = {**await _together(streams, cfg["maxSec"], make(server)), "server": server["id"]}
            if not tried["refused"]:
                return tried
            until = int(time.time() * 1000) + int((tried["retryAfter"] or REST_SEC) * 1000)
            rests[server["id"]] = until
            refusals.append({"server": server["id"], "until": until, "seconds": int(tried["retryAfter"] or REST_SEC)})
        if tried:
            return {**tried, "kind": kind}
        now = int(time.time() * 1000)  # every server able to is resting: nothing asked
        return {"kind": kind, "streams": streams, "bytes": 0, "seconds": 0.0, "mbps": 0.0, "startTs": now, "endTs": now,
                "error": "every server resting", "retryAfter": None, "refused": False, "server": None}

    n, u = cfg["parallelStreams"], cfg["uploadStreams"]
    on_phase("downloading, one stream")
    single = await part("down-1", "down", 1, lambda s: download(s, cfg["singleBytes"]))
    on_phase(f"downloading, {n} at once")
    parallel = await part(f"down-{n}", "down", n, lambda s: download(s, cfg["parallelBytes"]))
    on_phase(f"uploading, {u} at once")
    up = await part(f"up-{u}", "up", u, upload)
    return [{**single, "kind": "down-1"}, {**parallel, "kind": f"down-{n}"}, {**up, "kind": f"up-{u}"}], refusals
