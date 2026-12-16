"""A traceroute when the internet goes: where the path stops. The system's traceroute, by
UDP, which needs no privilege (icmplib's own needs root)."""
import asyncio
import re

HOP = re.compile(r"^\s*(\d+)\s+(.+)$")
TIME = re.compile(r"(<?\d+(?:\.\d+)?)\s*ms|\*")
IP = re.compile(r"(\d{1,3}(?:\.\d{1,3}){3})")


async def traceroute(host: str, max_hops: int, wait_ms: int) -> list[dict]:
    """Each hop's address, or "*" where none answered. In a container the first hops are
    Docker's own: four more to reach as far."""
    hops = max_hops + 4
    try:
        proc = await asyncio.create_subprocess_exec(
            "traceroute", "-n", "-q", "3", "-m", str(hops), "-w", str(max(1, wait_ms / 1000)), host,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        out, _ = await asyncio.wait_for(proc.communicate(), hops * 3 * wait_ms / 1000 + 10)
    except Exception:  # noqa: BLE001
        return []
    return read_trace(out.decode(errors="replace"))


def read_trace(out: str) -> list[dict]:
    hops = []
    for line in out.splitlines():
        m = HOP.match(line)
        if not m:
            continue
        times = [None if t.group(0) == "*" else float(t.group(1).lstrip("<")) for t in TIME.finditer(m.group(2))]
        ip = IP.search(m.group(2))
        hops.append({"hop": int(m.group(1)), "addr": ip.group(1) if ip else "*", "times": times})
    return hops
