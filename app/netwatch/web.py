"""The live page and the report, over HTTP (aiohttp):
  /          the live page            /events      its stream (server-sent events)
  /report    the report of the days   /api/report  its numbers (?days=1, 7 or 30)
  /api/live  all the live page knows  /healthz     "ok"
Everything a page needs is served from here, fonts included: a page opened while the line
is down still draws."""
import asyncio
import ipaddress
import json
import os
import time
from pathlib import Path

from aiohttp import web

from .compress import encoded

STATIC = Path(__file__).resolve().parents[1] / "static"
DAYS_OFFERED = (1, 7, 30)
REPORT_FRESH_SEC = 600

HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    # Carbon Charts sets style attributes as it draws: styles may be inline, scripts never.
    "Content-Security-Policy": "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
                               "font-src 'self'; connect-src 'self'; object-src 'none'; form-action 'none'; "
                               "frame-ancestors 'none'; base-uri 'none'",
    "X-Frame-Options": "DENY",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), usb=(), payment=()",
}


def host_allowed(host: str | None, names: set[str]) -> bool:
    """Whether a request's Host is one the pages answer to: an IP address, localhost, or a name
    of NETWATCH_HOSTS. Anything else is a web page that pointed a name of its own at this machine
    (DNS rebinding) to read what the pages say: the public IP, the router, the line."""
    if not host:
        return False
    host = host.strip().lower()
    name = host[1:host.index("]")] if host.startswith("[") and "]" in host else host.rsplit(":", 1)[0] if host.count(":") == 1 else host
    if name in ("localhost", *names):
        return True
    try:
        ipaddress.ip_address(name)
        return True
    except ValueError:
        return False


HOSTS = {h.strip().lower() for h in os.environ.get("NETWATCH_HOSTS", "").split(",") if h.strip()}


@web.middleware
async def _host(request, handler):
    if not host_allowed(request.headers.get("Host"), HOSTS):
        return web.Response(status=421, text="netwatch does not answer to this address. Open it as localhost or by "
                                             "its IP address, or add the name to NETWATCH_HOSTS in .env.")
    return await handler(request)


@web.middleware
async def _headers(request, handler):
    res = await handler(request)
    if res.prepared:  # the stream, which said its headers itself
        return res
    res.headers.update(HEADERS)
    res.headers["Cache-Control"] = _kept(request.path)
    return res


def _kept(path: str) -> str:
    """Fonts are kept a week; the pages, scripts and styles are asked again each time (an ETag
    makes that a 304); data is never kept."""
    if path.startswith("/static/vendor/plex/"):
        return "public, max-age=604800"
    if path.startswith("/static/") or path in ("/", "/report"):
        return "no-cache"
    return "no-store"


async def serve(hub, cfg, port, report_job):
    """Starts the server; returns its runner, which `cleanup()` stops."""
    data_dir = Path(cfg["dataDir"])
    locks = {d: asyncio.Lock() for d in DAYS_OFFERED}

    async def live_page(request):
        return web.FileResponse(STATIC / "live.html")

    async def report_page(request):
        return web.FileResponse(STATIC / "report.html")

    async def live_json(request):
        snap = hub.snapshot()  # on the loop, which owns what it copies

        def make():  # off the loop: the pings' timing waits for no JSON and no compression
            return encoded(json.dumps(snap, separators=(",", ":")).encode(), request.headers.get("Accept-Encoding", ""))
        body, coding = await asyncio.to_thread(make)
        res = web.Response(body=body, content_type="application/json", headers={"Vary": "Accept-Encoding"})
        if coding:
            res.headers["Content-Encoding"] = coding
        return res

    async def healthz(request):
        return web.Response(text="ok\n")

    async def events(request):
        res = web.StreamResponse(headers={**HEADERS, "Content-Type": "text/event-stream", "Cache-Control": "no-store"})
        await res.prepare(request)
        q = hub.attach()
        try:
            await res.write(b"retry: 3000\n\n")
            while True:
                try:
                    msg = await asyncio.wait_for(q.get(), 15)
                except asyncio.TimeoutError:
                    if q not in hub.clients:
                        break  # let go for being too far behind: the browser starts again
                    await res.write(b": beat\n\n")
                    continue
                await res.write(msg.encode())
        except (ConnectionResetError, asyncio.CancelledError):
            pass
        finally:
            hub.detach(q)
        return res

    async def report(request):
        try:
            days = int(request.query.get("days", cfg["report"]["days"]))
        except ValueError:
            raise web.HTTPBadRequest(text="days: 1, 7 or 30") from None
        if days not in DAYS_OFFERED:
            raise web.HTTPBadRequest(text="days: 1, 7 or 30")
        path = data_dir / f"report-{days}.json"
        async with locks[days]:
            missing = not path.exists() or not path.with_name(path.name + ".br").exists()  # .br: a report of an older version
            if missing or time.time() - path.stat().st_mtime > REPORT_FRESH_SEC:
                await report_job(days)
        if not path.exists():
            raise web.HTTPServiceUnavailable(text="No data yet: the first pings are on their way.")
        return web.FileResponse(path, headers={"Content-Type": "application/json"})

    app = web.Application(middlewares=[_host, _headers])
    app.add_routes([
        web.get("/", live_page),
        web.get("/report", report_page),
        web.get("/events", events),
        web.get("/api/live", live_json),
        web.get("/api/report", report),
        web.get("/healthz", healthz),
        web.static("/static", STATIC),
    ])
    # A stream is open for as long as its page: it is not waited for when the server stops.
    runner = web.AppRunner(app, access_log=None, shutdown_timeout=0.5)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", port).start()
    return runner
