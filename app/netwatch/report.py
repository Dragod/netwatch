"""python -m netwatch.report [days]: the report's numbers from the database's last days,
written as data/report-<days>.json (and data/summary.json). Run as a process of its own, so
that its counting never holds up the pings' timing."""
import json
import os
import sys
from pathlib import Path

from .aggregate import aggregate
from .compress import beside
from .config import load
from .db import Source, period
from .letter import letter


def build(cfg, days):
    if not Path(cfg["db"]).exists():
        return None
    src = Source(cfg["db"], *period(days))
    try:
        if not src.days:
            return None
        data = aggregate(cfg, src)
    finally:
        src.close()
    data.update(dataDir=cfg["dataDir"], db=cfg["db"], days=days, outageAfterSec=cfg["outageAfterSec"],
                tcpEverySec=cfg["tcp"]["everySec"], speedEveryMin=cfg["speed"]["everyMin"],
                publicIpEverySec=cfg["publicIp"]["everySec"],
                speedServers={s["id"]: s.get("name") or s["id"] for s in cfg["speed"]["servers"]})
    data["letter"] = letter(data)
    return data


def write_json(path: Path, data) -> None:
    """Written beside and then moved, so nobody ever reads half of it; its .br and .gz first,
    which the server hands a browser in its place."""
    body = json.dumps(data, separators=(",", ":")).encode()
    beside(path, body, quality=9)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_bytes(body)
    os.replace(tmp, path)


def main():
    cfg = load()
    days = int(sys.argv[1]) if len(sys.argv) > 1 else cfg["report"]["days"]
    data = build(cfg, days)
    if data is None:
        print(f"No data yet in {cfg['db']}.", file=sys.stderr)
        sys.exit(1)
    out = Path(cfg["dataDir"])
    write_json(out / f"report-{days}.json", data)
    write_json(out / "summary.json", {k: data[k] for k in ("generatedAt", "from", "to", "summary", "outages")})
    print(f"Report written: {out / f'report-{days}.json'}")


if __name__ == "__main__":
    main()
