"""Where every measurement goes: one SQLite database (WAL), a table for each kind of
measurement and one for what happened (events). The monitor writes through `Store`, whose
thread commits once a second, so that no write ever holds up the pings' timing; readers
(the report, the live page's start) open connections of their own, which WAL lets read while
the writer writes. A ping with no answer is a NULL round trip."""
import json
import os
import queue
import sqlite3
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS ping   (ts INTEGER NOT NULL, target TEXT NOT NULL, rtt_ms REAL);
CREATE TABLE IF NOT EXISTS tcp    (ts INTEGER NOT NULL, target TEXT NOT NULL, connect_ms REAL, error TEXT);
CREATE TABLE IF NOT EXISTS dns    (ts INTEGER NOT NULL, server TEXT NOT NULL, ms REAL, error TEXT);
CREATE TABLE IF NOT EXISTS http   (ts INTEGER NOT NULL, target TEXT NOT NULL, status INTEGER, dns_ms REAL, connect_ms REAL,
                                   tls_ms REAL, ttfb_ms REAL, total_ms REAL, error TEXT);
CREATE TABLE IF NOT EXISTS speed  (ts INTEGER NOT NULL, kind TEXT NOT NULL, streams INTEGER, bytes INTEGER, seconds REAL,
                                   mbps REAL, start_ts INTEGER, end_ts INTEGER, error TEXT);
CREATE TABLE IF NOT EXISTS system (ts INTEGER NOT NULL, adapter TEXT, status TEXT, rx_mbps REAL, tx_mbps REAL,
                                   signal_pct REAL, ssid TEXT, band TEXT, channel TEXT);
CREATE TABLE IF NOT EXISTS events (ts INTEGER NOT NULL, type TEXT NOT NULL, data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS imported (day TEXT PRIMARY KEY, at INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS ping_ts   ON ping(ts);
CREATE INDEX IF NOT EXISTS tcp_ts    ON tcp(ts);
CREATE INDEX IF NOT EXISTS dns_ts    ON dns(ts);
CREATE INDEX IF NOT EXISTS http_ts   ON http(ts);
CREATE INDEX IF NOT EXISTS speed_ts  ON speed(ts);
CREATE INDEX IF NOT EXISTS system_ts ON system(ts);
CREATE INDEX IF NOT EXISTS events_ts ON events(ts);
"""

# The columns of each table after `ts`, in the order a row is given.
COLUMNS = {
    "ping": ("target", "rtt_ms"),
    "tcp": ("target", "connect_ms", "error"),
    "dns": ("server", "ms", "error"),
    "http": ("target", "status", "dns_ms", "connect_ms", "tls_ms", "ttfb_ms", "total_ms", "error"),
    "speed": ("kind", "streams", "bytes", "seconds", "mbps", "start_ts", "end_ts", "error", "server"),
    "system": ("adapter", "status", "rx_mbps", "tx_mbps", "signal_pct", "ssid", "band", "channel"),
}
TABLES = tuple(COLUMNS) + ("events",)
# Columns added after a table was first made: added to a database that lacks them, and left
# empty in what was written before (the speed tests were all Cloudflare's then).
ADDED = {"speed": ("server",)}


def now_ms() -> int:
    return int(time.time() * 1000)


def day_of(ms: float) -> str:
    """The local date of a moment: 2026-12-16."""
    return datetime.fromtimestamp(ms / 1000).strftime("%Y-%m-%d")


def cell(text):
    """A short text for an error column, or None."""
    return (str(text)[:120] or None) if text else None


def connect(path: str, readonly: bool = False) -> sqlite3.Connection:
    """A connection to the database, made ready: WAL, the schema, a wait for a lock."""
    if readonly:
        con = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=30)
    else:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        con = sqlite3.connect(path, timeout=30, check_same_thread=False)
        con.execute("PRAGMA journal_mode=WAL")
        con.execute("PRAGMA synchronous=NORMAL")
        con.execute("PRAGMA temp_store=FILE")  # a copy's sorting on disk, never in memory
        con.executescript(SCHEMA)
        for table, cols in ADDED.items():
            have = {r[1] for r in con.execute(f"PRAGMA table_info({table})")}  # noqa: S608 - names are ours
            for col in cols:
                if col not in have:
                    con.execute(f"ALTER TABLE {table} ADD COLUMN {col} TEXT")  # noqa: S608 - names are ours
            con.commit()
    con.execute("PRAGMA busy_timeout=30000")
    return con


def _insert(table):
    cols = ("ts",) + COLUMNS[table]
    return f"INSERT INTO {table} ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})"  # noqa: S608 - names are ours


class Store:
    """What the monitor writes with: rows and events, queued and committed once a second
    by a thread of their own."""

    def __init__(self, path: str):
        self.path = path
        self.q: queue.Queue = queue.Queue()
        self.con = connect(path)
        self.thread = threading.Thread(target=self._write, name="netwatch-db", daemon=True)
        self.thread.start()

    def row(self, kind: str, ts: int, values: list) -> None:
        values = [None if v == "" else v for v in values]
        values += [None] * (len(COLUMNS[kind]) - len(values))  # a column added since, not given: empty
        self.q.put((_insert(kind), (ts, *values)))

    def event(self, ts: int, type_: str, **data) -> None:
        self.q.put(("INSERT INTO events (ts, type, data) VALUES (?, ?, ?)", (ts, type_, json.dumps(data))))

    def call(self, fn) -> None:
        """Runs `fn(connection)` in the writer's turn: the import, the clearing out, the copy."""
        self.q.put((fn, None))

    def flush(self, timeout: float = 60) -> None:
        """Waits until everything given so far is committed."""
        done = threading.Event()
        self.call(lambda con: done.set())
        done.wait(timeout)

    def _write(self):
        stop = False
        while not stop:
            batch = [self.q.get()]
            deadline = time.monotonic() + 1.0
            while batch[-1] is not None and time.monotonic() < deadline:
                try:
                    batch.append(self.q.get(timeout=max(0.0, deadline - time.monotonic())))
                except queue.Empty:
                    break
            for item in batch:
                if item is None:
                    stop = True
                    continue
                sql, args = item
                try:
                    if callable(sql):
                        self.con.commit()
                        sql(self.con)
                    else:
                        self.con.execute(sql, args)
                except Exception as err:  # noqa: BLE001 - one bad write never stops the writer
                    print(f"netwatch db: {err!r}", file=sys.stderr)
            try:
                self.con.commit()
            except sqlite3.Error as err:
                print(f"netwatch db: commit: {err!r}", file=sys.stderr)
        self.con.close()

    def close(self) -> None:
        self.q.put(None)
        self.thread.join(timeout=10)


# ---- Reading ----

RESTART_MOST_MS = 5 * 60000  # a monitor away for longer was off, and not restarting


def not_running(last_ping, start):
    """The stretch between the last ping one process sent and the start of the next, however
    the first one ended."""
    return {"from": last_ping, "to": start, "why": "restart" if start - last_ping <= RESTART_MOST_MS else "off"}


class Source:
    """The data of a period, read from the database in the shapes the report counts with:
    a ping with no answer as -1, an empty column as ""."""

    def __init__(self, path: str, from_ms: int, to_ms: int):
        self.con = connect(path, readonly=True)
        self.from_ms, self.to_ms = from_ms, to_ms
        first = self.con.execute("SELECT min(ts) FROM ping WHERE ts >= ? AND ts < ?", (from_ms, to_ms)).fetchone()[0]
        self.days = []
        if first is not None:
            d = datetime.fromtimestamp(first / 1000).replace(hour=0, minute=0, second=0, microsecond=0)
            while d.timestamp() * 1000 < to_ms:
                self.days.append(d.strftime("%Y-%m-%d"))
                d = datetime.fromtimestamp(d.timestamp() + 36 * 3600).replace(hour=0)  # the next day, DST or not

    def rows(self, kind):
        cols = ("ts",) + COLUMNS[kind]
        sql = f"SELECT {','.join(cols)} FROM {kind} WHERE ts >= ? AND ts < ? ORDER BY ts"  # noqa: S608 - names are ours
        for r in self.con.execute(sql, (self.from_ms, self.to_ms)):
            if kind == "ping":
                yield (r[0], r[1], -1 if r[2] is None else r[2])
            else:
                yield tuple("" if v is None else v for v in r)

    def events(self):
        out = []
        for ts, type_, data in self.con.execute("SELECT ts, type, data FROM events WHERE ts >= ? AND ts < ? ORDER BY ts, rowid", (self.from_ms, self.to_ms)):
            e = json.loads(data)
            e.update(ts=ts, type=type_)
            out.append(e)
        return out

    def minutes(self, targets):
        """Each minute's pings to `targets`, counted by the database: (minute, sent, lost)."""
        marks = ",".join("?" * len(targets))
        return self.con.execute(
            f"SELECT ts / 60000 * 60000 AS m, count(*), sum(rtt_ms IS NULL) FROM ping "  # noqa: S608 - marks only
            f"WHERE ts >= ? AND ts < ? AND target IN ({marks}) GROUP BY m ORDER BY m", (self.from_ms, self.to_ms, *targets))

    def first_ping(self, ever=False):
        """When the period's first ping was sent, or the first there is; None without one."""
        return self.con.execute("SELECT min(ts) FROM ping WHERE ts >= ?", (0 if ever else self.from_ms,)).fetchone()[0]

    def last_ping(self, before=None):
        """When the last ping before a moment (or of all) was sent; None without one."""
        return self.con.execute("SELECT max(ts) FROM ping WHERE ts < ?", (before or self.to_ms,)).fetchone()[0]

    def unwatched(self):
        """The stretches nothing was measured: {from, to, why}, oldest first, `why` being that
        the monitor was restarting ("restart") or off ("off"), or the computer asleep ("sleep")."""
        out = []
        for e in self.events():
            if e["type"] == "gap" and e.get("from"):
                out.append({"from": e["from"], "to": e["to"], "why": "sleep"})
            elif e["type"] == "monitor-start":
                before = self.last_ping(e["ts"])
                if before and before >= self.from_ms and e["ts"] - before > 1500:  # less than that missed no ping
                    out.append(not_running(before, e["ts"]))
        return sorted(out, key=lambda g: g["from"])

    def last_outage(self):
        """The newest outage that ended, however long ago: its start, end, seconds and kind."""
        row = self.con.execute("SELECT data FROM events WHERE type = 'outage' ORDER BY ts DESC LIMIT 1").fetchone()
        e = json.loads(row[0]) if row else None
        return e and {k: e.get(k) for k in ("start", "end", "seconds", "kind")}

    def last_event(self, type_):
        """The newest event of a type, however long ago, with its `ts`; or None."""
        row = self.con.execute("SELECT ts, data FROM events WHERE type = ? ORDER BY ts DESC LIMIT 1", (type_,)).fetchone()
        return row and {**json.loads(row[1]), "ts": row[0]}

    def speed_rests(self):
        """Each speed server's newest wait asked for, {server id: until}, however long ago; one
        written before the servers had ids was Cloudflare's."""
        out = {}
        for (data,) in self.con.execute("SELECT data FROM events WHERE type = 'speed-rest' ORDER BY ts, rowid"):
            e = json.loads(data)
            out[e.get("server") or "cloudflare"] = e.get("until") or 0
        return out

    def close(self):
        self.con.close()


def period(days: int, now: int | None = None) -> tuple[int, int]:
    """From local midnight `days - 1` days ago to now."""
    now = now or now_ms()
    start = datetime.fromtimestamp(now / 1000).replace(hour=0, minute=0, second=0, microsecond=0)
    start = datetime.fromtimestamp(start.timestamp() - (days - 1) * 86400).replace(hour=0, minute=0, second=0, microsecond=0)
    return int(start.timestamp() * 1000), now + 1


# ---- Upkeep: done in the writer's turn ----

def import_csv(con: sqlite3.Connection, data_dir: str) -> int:
    """The day folders the earlier versions wrote (CSV and events.jsonl), each read in once."""
    done = {d for (d,) in con.execute("SELECT day FROM imported")}
    count = 0
    for folder in sorted(Path(data_dir).glob("????-??-??")):
        if not folder.is_dir() or folder.name in done:
            continue
        for kind, cols in COLUMNS.items():
            f = folder / f"{kind}.csv"
            if not f.exists():
                continue
            rows = []
            with open(f, encoding="utf-8", errors="replace") as fh:
                next(fh, None)
                for line in fh:
                    cells = line.rstrip("\r\n").split(",")
                    if len(cells) < len(cols) + 1 - len(ADDED.get(kind, ())):
                        continue
                    vals = [None if c == "" else c for c in cells[: len(cols) + 1]]
                    vals += [None] * (len(cols) + 1 - len(vals))  # a column added since: empty
                    if kind == "ping" and vals[2] is not None and float(vals[2]) < 0:
                        vals[2] = None
                    rows.append(vals)
            con.executemany(_insert(kind), rows)
            count += len(rows)
        f = folder / "events.jsonl"
        if f.exists():
            evs = []
            for line in f.read_text(encoding="utf-8", errors="replace").splitlines():
                try:
                    e = json.loads(line)
                except ValueError:
                    continue
                ts, type_ = e.pop("ts", None), e.pop("type", None)
                e.pop("iso", None)
                if ts is not None and type_:
                    evs.append((ts, type_, json.dumps(e)))
            con.executemany("INSERT INTO events (ts, type, data) VALUES (?, ?, ?)", evs)
            count += len(evs)
        con.execute("INSERT INTO imported (day, at) VALUES (?, ?)", (folder.name, now_ms()))
        con.commit()
    return count


def clear_older(con: sqlite3.Connection, keep_days: int) -> None:
    """What is older than `keep_days`, gone."""
    before = now_ms() - keep_days * 86400000
    for t in TABLES:
        con.execute(f"DELETE FROM {t} WHERE ts < ?", (before,))  # noqa: S608 - names are ours
    con.commit()


def copy_to(con: sqlite3.Connection, target: str) -> None:
    """A whole copy of the database at `target`, written beside and then moved: for Windows
    to open, outside the volume the database lives in."""
    tmp = f"{target}.tmp"
    if os.path.exists(tmp):
        os.remove(tmp)
    con.commit()
    con.execute("VACUUM INTO ?", (tmp,))
    os.replace(tmp, target)
