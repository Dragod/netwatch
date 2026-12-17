"""The settings: the defaults below, with netwatch.config.json (else netwatch.config.example.json)
laid over them, and the places the environment may move. A home writes only what is its own:
its provider, its plan, its router, a DNS server of its own if it has one."""
import json
import os
import re
from copy import deepcopy
from pathlib import Path

DEFAULTS = {
    # Who provides the line. `name` is said wherever the pages speak of the line ("TIM's line",
    # "the message for TIM"). `country` "IT" adds AGCOM's MisuraInternet beside the message.
    # `connection` "pppoe" lets the message say that a new public IP is a new PPPoE session.
    # `letterLanguage` "it" or "en": the language of the message to the provider. `bras`: what
    # the router's log names at each drop (optional, for the message).
    "isp": {"name": "TIM", "country": "IT", "connection": "pppoe", "letterLanguage": "it", "bras": ""},
    # What the contract promises, in Mbit/s.
    "plan": {"name": "FTTH 1 Gbit", "downMbps": 1000, "upMbps": 300},
    # The home's router: pinged every second (an outage while it answers is the line's), asked
    # DNS questions, and named in the message (`model`, optional).
    "router": {"name": "Router", "address": "192.168.1.1", "model": ""},
    # A DNS server of the home's own (Pi-hole, AdGuard, Technitium...): {"name", "address"}, or
    # null. It is pinged like the router and asked the same DNS question as the others.
    "dnsServer": None,
    # Pinged every second: an outage is every one of them silent for `outageAfterSec`.
    "internetTargets": [
        {"id": "cloudflare", "name": "Cloudflare 1.1.1.1", "host": "1.1.1.1"},
        {"id": "google", "name": "Google 8.8.8.8", "host": "8.8.8.8"},
        {"id": "quad9", "name": "Quad9 9.9.9.9", "host": "9.9.9.9"},
    ],
    "dataDir": "data",
    "keepDays": 90,
    "reportFile": "report.html",
    "pingTimeoutMs": 1000,
    "outageAfterSec": 4,
    "tcp": {"everySec": 10, "timeoutMs": 5000, "slowMs": 1000, "targets": [
        {"id": "cloudflare", "host": "1.1.1.1", "port": 443},
        {"id": "google", "host": "8.8.8.8", "port": 443},
        {"id": "quad9", "host": "9.9.9.9", "port": 443},
    ]},
    # The servers asked: the home's own DNS server, the router, then these.
    "dns": {"everySec": 30, "timeoutMs": 3000, "name": "www.google.com", "servers": [{"id": "cloudflare", "ip": "1.1.1.1"}]},
    "http": {"everySec": 60, "timeoutMs": 20000, "urls": [
        {"id": "cloudflare", "url": "https://www.cloudflare.com/cdn-cgi/trace"},
        {"id": "google", "url": "https://www.google.com/generate_204"},
    ]},
    # `everyMin` 0 turns the speed tests off (a metered line). Each test moves about 165 MB:
    # some 4 GB a day at 60, 16 GB at 15. A server refuses a line that asks too often (429), and
    # the next of `servers` able to does that part instead: `down` is a download's address, with
    # `{bytes}` or `{mb}` for its size or else a large file asked for its first bytes; `up`, where
    # an upload is sent (none: that server only downloads); `upChunkBytes`, the most it takes at once;
    # `maxStreams`, how many transfers at once it allows one line (more are refused).
    "speed": {
        "everyMin": 60, "firstAfterMin": 2, "maxSec": 30,
        "singleBytes": 25000000, "parallelStreams": 4, "parallelBytes": 25000000, "uploadStreams": 4, "uploadBytes": 10000000,
        "servers": [
            {"id": "cloudflare", "name": "Cloudflare", "down": "https://speed.cloudflare.com/__down?bytes={bytes}",
             "up": "https://speed.cloudflare.com/__up"},
            # A public LibreSpeed server (librespeed.org lists others): downloads and uploads, 4 MB at a time.
            {"id": "clouvider", "name": "Clouvider (Frankfurt)", "down": "https://fra.speedtest.clouvider.net/backend/garbage.php?ckSize={mb}",
             "up": "https://fra.speedtest.clouvider.net/backend/empty.php", "upChunkBytes": 4000000},
            {"id": "hetzner", "name": "Hetzner (Falkenstein)", "down": "https://fsn1-speed.hetzner.com/1GB.bin", "up": None,
             "maxStreams": 2},
        ],
    },
    "system": {"everyMin": 5},
    "traceroute": {"host": "1.1.1.1", "maxHops": 8, "waitMs": 800},
    "report": {"everyMin": 10, "days": 7},
    # `everySec` 0 turns the check of the public IP off.
    "publicIp": {"everySec": 30, "url": "https://1.1.1.1/cdn-cgi/trace", "timeoutMs": 5000},
}


class ConfigError(ValueError):
    """What is wrong with the settings, said so that whoever wrote them can put it right."""


def merged(base, over):
    """`over` laid on `base`: objects key by key, anything else (a list, a number, null) whole."""
    if not isinstance(base, dict) or not isinstance(over, dict):
        return deepcopy(over)
    out = deepcopy(base)
    for k, v in over.items():
        out[k] = merged(base.get(k), v) if isinstance(base.get(k), dict) and isinstance(v, dict) else deepcopy(v)
    return out


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "dns"


def _need(ok, where, what):
    if not ok:
        raise ConfigError(f"{where} {what}")


def checked(cfg: dict) -> dict:
    """The settings, checked: whatever a home is likely to get wrong is said by its key."""
    isp, plan, router, own = cfg["isp"], cfg["plan"], cfg["router"], cfg["dnsServer"]
    _need(isinstance(isp.get("name"), str) and isp["name"].strip(), "isp.name", "must be the provider's name, such as \"TIM\".")
    _need(isp.get("letterLanguage") in ("it", "en"), "isp.letterLanguage", "must be \"it\" or \"en\".")
    _need(isp.get("connection") in ("pppoe", "other"), "isp.connection", "must be \"pppoe\" or \"other\".")
    for k in ("downMbps", "upMbps"):
        v = plan.get(k)
        _need(isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0, f"plan.{k}", "must be a number above 0 (Mbit/s).")
    _need(isinstance(router.get("address"), str) and router["address"].strip(), "router.address", "must be the router's address, such as \"192.168.1.1\".")
    if own is not None:
        _need(isinstance(own, dict) and isinstance(own.get("address"), str) and own["address"].strip(),
              "dnsServer", "must be null, or {\"name\": ..., \"address\": ...} with the server's address.")
    for k in ("speed", "publicIp"):
        v = cfg[k]["everyMin" if k == "speed" else "everySec"]
        _need(isinstance(v, (int, float)) and not isinstance(v, bool) and v >= 0, f"{k}.{'everyMin' if k == 'speed' else 'everySec'}", "must be 0 (off) or more.")
    _need(isinstance(cfg["internetTargets"], list) and cfg["internetTargets"], "internetTargets", "must list at least one address on the internet.")
    _speed_servers(cfg["speed"])
    return cfg


def _speed_servers(speed: dict) -> None:
    for old in ("downloadUrl", "uploadUrl"):
        _need(old not in speed, f"speed.{old}", "is no longer read: list the servers in speed.servers instead (see the README).")
    servers = speed.get("servers")
    _need(isinstance(servers, list) and servers, "speed.servers", "must list at least one server to test against.")
    ids = set()
    for i, s in enumerate(servers):
        where = f"speed.servers[{i}]"
        _need(isinstance(s, dict) and isinstance(s.get("id"), str) and s["id"].strip(), where, "must be {\"id\": ..., \"name\": ..., \"down\": ..., \"up\": ...}.")
        _need(s["id"] not in ids, f"{where}.id", f"\"{s['id']}\" is given twice.")
        ids.add(s["id"])
        for k in ("down", "up"):
            v = s.get(k)
            _need(v is None or (isinstance(v, str) and v.startswith(("https://", "http://"))), f"{where}.{k}", "must be an http(s) address, or null.")
        _need(s.get("down") or s.get("up"), where, "must have a \"down\" address, an \"up\" one, or both.")
        for k, what in (("upChunkBytes", "a number of bytes above 0"), ("maxStreams", "a number of transfers above 0")):
            c = s.get(k)
            _need(c is None or (isinstance(c, int) and not isinstance(c, bool) and c > 0), f"{where}.{k}", f"must be {what}, or left out.")


def derived(cfg: dict) -> dict:
    """The lists the probes go by, made from the home's own keys: what is pinged, what is asked DNS."""
    router, own = cfg["router"], cfg["dnsServer"]
    if "pingTargets" not in cfg:
        lan = [{"id": "router", "name": router.get("name") or "Router", "host": router["address"], "kind": "lan"}]
        if own:
            lan.append({"id": "dnsserver", "name": own.get("name") or "DNS", "host": own["address"], "kind": "lan"})
        cfg["pingTargets"] = lan + [{**t, "kind": "internet"} for t in cfg["internetTargets"]]
    servers = [s for s in cfg["dns"]["servers"] if s["id"] != "router"]
    mine = [{"id": _slug(own.get("name") or "dns"), "ip": own["address"]}] if own else []
    cfg["dns"]["servers"] = mine + [{"id": "router", "ip": router["address"]}] + servers
    return cfg


def of(own: dict) -> dict:
    """The settings a home wrote, made whole: laid over the defaults, checked, the lists made."""
    _need(isinstance(own, dict), "The settings", "must be one JSON object.")
    return derived(checked(merged(DEFAULTS, own)))


def load() -> dict:
    """The config, its `dataDir` made whole (NETWATCH_DATA wins), and `db`, the database
    (NETWATCH_DB, else beside the data)."""
    here = Path(__file__).resolve().parents[1]
    # netwatch.config.json is the home's own and is never committed; the example is what a fresh clone runs with.
    own = here / "netwatch.config.json"
    path = Path(os.environ.get("NETWATCH_CONFIG") or (own if own.exists() else here / "netwatch.config.example.json"))
    try:
        cfg = of(json.loads(path.read_text(encoding="utf-8-sig")))
    except json.JSONDecodeError as err:
        raise ConfigError(f"{path.name} is not valid JSON: line {err.lineno}, column {err.colno}: {err.msg}.") from None
    except ConfigError as err:
        raise ConfigError(f"{path.name}: {err}") from None
    cfg["dataDir"] = os.environ.get("NETWATCH_DATA") or str((path.parent / cfg["dataDir"]).resolve())
    cfg["db"] = os.environ.get("NETWATCH_DB") or str(Path(cfg["dataDir"]) / "netwatch-live.db")
    return cfg


def shown(cfg: dict) -> dict:
    """What the pages are told of the home's settings: the provider and the plan, no address."""
    isp = cfg["isp"]
    return {"isp": {k: isp[k] for k in ("name", "country", "letterLanguage")}, "plan": cfg["plan"],
            "speedEveryMin": cfg["speed"]["everyMin"], "publicIpEverySec": cfg["publicIp"]["everySec"],
            "speedServers": {s["id"]: s.get("name") or s["id"] for s in cfg["speed"]["servers"]}}
