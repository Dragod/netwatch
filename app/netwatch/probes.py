"""The probes: an ICMP echo (icmplib, from an unprivileged socket), a TCP connection, a DNS
question to one server (dnspython), and an HTTPS request on a connection of its own, timed
step by step (aiohttp). Each answers what it measured or why it could not, never raises."""
import asyncio
import errno
import time

import aiohttp
import dns.asyncresolver
import dns.exception
import dns.resolver
from icmplib import ICMPLibError, async_ping


def _ms(t0: float) -> float:
    return round((time.perf_counter() - t0) * 1000, 1)


def _why(err: BaseException) -> str:
    """A failure as a short word: the errno's name where there is one."""
    if isinstance(err, (asyncio.TimeoutError, TimeoutError)):
        return "timeout"
    code = getattr(err, "errno", None) or getattr(getattr(err, "os_error", None), "errno", None)
    if code and code in errno.errorcode:
        return errno.errorcode[code]
    return type(err).__name__


async def ping(host: str, timeout_s: float) -> tuple[float, str | None]:
    """One echo: the round trip in ms, or -1 and why when none came back."""
    try:
        h = await async_ping(host, count=1, timeout=timeout_s, privileged=False)
    except ICMPLibError as err:
        return -1, type(err).__name__
    if h.packets_received:
        return round(h.rtts[0], 1), None
    return -1, None


async def tcp_connect(host: str, port: int, timeout_ms: int) -> tuple[float | None, str | None]:
    """Opens a TCP connection and closes it: the ms to connect, or why not."""
    t0 = time.perf_counter()
    try:
        _, writer = await asyncio.wait_for(asyncio.open_connection(host, port), timeout_ms / 1000)
    except Exception as err:  # noqa: BLE001 - any failure is a measurement
        return None, _why(err)
    ms = _ms(t0)
    writer.close()
    try:
        await writer.wait_closed()
    except Exception:  # noqa: BLE001
        pass
    return ms, None


async def dns_lookup(server: str, name: str, timeout_ms: int) -> tuple[float | None, str | None]:
    """Asks one DNS server for a name's address, nothing cached: the ms, or why not."""
    r = dns.asyncresolver.Resolver(configure=False)
    r.nameservers = [server]
    r.lifetime = timeout_ms / 1000
    t0 = time.perf_counter()
    try:
        await r.resolve(name, "A")
    except dns.exception.Timeout:
        return None, "timeout"
    except dns.resolver.NXDOMAIN:
        return None, "nxdomain"
    except dns.resolver.NoNameservers:
        return None, "servfail"
    except Exception as err:  # noqa: BLE001
        return None, type(err).__name__
    return _ms(t0), None


async def https_timed(url: str, timeout_ms: int) -> dict:
    """One HTTPS GET on a connection of its own: the ms from the start to the name looked
    up, connected and encrypted (aiohttp does the two in one step), the first byte, the end."""
    at = {}

    def mark(name):
        async def cb(session, ctx, params):
            at.setdefault(name, time.perf_counter())
        return cb

    trace = aiohttp.TraceConfig()
    trace.on_dns_resolvehost_end.append(mark("dns"))
    trace.on_connection_create_end.append(mark("connect"))
    t0 = time.perf_counter()
    rel = lambda k: round((at[k] - t0) * 1000) if k in at else None  # noqa: E731
    connector = aiohttp.TCPConnector(force_close=True, use_dns_cache=False)
    status, error = None, None
    try:
        async with aiohttp.ClientSession(connector=connector, trace_configs=[trace],
                                         timeout=aiohttp.ClientTimeout(total=timeout_ms / 1000),
                                         headers={"user-agent": "netwatch"}) as session:
            async with session.get(url, allow_redirects=False) as res:
                at["ttfb"] = time.perf_counter()
                await res.read()
                at["end"] = time.perf_counter()
                status = res.status
    except Exception as err:  # noqa: BLE001
        at.setdefault("end", time.perf_counter())
        error = _why(err)
    return {"status": status, "dns": rel("dns"), "connect": rel("connect"), "tls": None,
            "ttfb": rel("ttfb"), "total": rel("end"), "error": error}


def ip_of_trace(text: str) -> str | None:
    """The address in Cloudflare's trace (its line "ip=..."), or None."""
    for line in text.splitlines():
        if line.startswith("ip="):
            return line[3:].strip() or None
    return None


async def public_ip(url: str, timeout_ms: int) -> tuple[str | None, str | None]:
    """The address the internet sees this line as: a new one means the provider started the
    connection again (PPPoE gives a new one at each session). The address, or None and why."""
    try:
        timeout = aiohttp.ClientTimeout(total=timeout_ms / 1000)
        async with aiohttp.ClientSession(timeout=timeout, headers={"user-agent": "netwatch"}) as session:
            async with session.get(url, allow_redirects=False) as res:
                if res.status != 200:
                    return None, f"http {res.status}"
                ip = ip_of_trace(await res.text())
                return (ip, None) if ip else (None, "no address")
    except Exception as err:  # noqa: BLE001 - any failure is a measurement
        return None, _why(err)
