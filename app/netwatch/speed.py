"""How fast the line is, every so often: one download alone, several at once (what the line
carries in all), and several uploads at once, to Cloudflare. Each part has a deadline; what
arrived by then is counted, so a stalled line gives a low number rather than none."""
import asyncio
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
    start_ts = int(time.time() * 1000)
    t0 = time.perf_counter()
    connector = aiohttp.TCPConnector(limit=count, force_close=True)
    async with aiohttp.ClientSession(connector=connector, headers={"user-agent": "netwatch"}) as session:
        async def run(i):
            try:
                await one(session, i, got)
            except Refused as err:
                errors.add(str(err))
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
            "retryAfter": rest[0] or None}


async def speed_test(cfg: dict, on_phase=lambda phase: None) -> list[dict]:
    """One speed test: its three parts in turn, each a row."""
    async def download(session, i, got, size):
        async with session.get(f"{cfg['downloadUrl']}{size}") as res:
            if res.status != 200:
                raise _refused(res)
            async for chunk in res.content.iter_chunked(1 << 16):
                got[i] += len(chunk)

    body = b"\x07" * cfg["uploadBytes"]

    async def upload(session, i, got):
        async with session.post(cfg["uploadUrl"], data=body, headers={"content-type": "application/octet-stream"}) as res:
            await res.read()
            if res.status != 200:
                raise _refused(res)
            got[i] = len(body)

    on_phase("downloading, one stream")
    single = await _together(1, cfg["maxSec"], lambda s, i, g: download(s, i, g, cfg["singleBytes"]))
    n = cfg["parallelStreams"]
    on_phase(f"downloading, {n} at once")
    parallel = await _together(n, cfg["maxSec"], lambda s, i, g: download(s, i, g, cfg["parallelBytes"]))
    u = cfg["uploadStreams"]
    on_phase(f"uploading, {u} at once")
    up = await _together(u, cfg["maxSec"], upload)
    return [{"kind": "down-1", **single}, {"kind": f"down-{n}", **parallel}, {"kind": f"up-{u}", **up}]
