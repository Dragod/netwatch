"""The settings: netwatch.config.json (else netwatch.config.example.json), with the places the
environment may move."""
import json
import os
from pathlib import Path


def load() -> dict:
    """The config, its `dataDir` made whole (NETWATCH_DATA wins), and `db`, the database
    (NETWATCH_DB, else beside the data)."""
    here = Path(__file__).resolve().parents[1]
    # netwatch.config.json is the home's own and is never committed; the example is what a fresh clone runs with.
    own = here / "netwatch.config.json"
    path = Path(os.environ.get("NETWATCH_CONFIG") or (own if own.exists() else here / "netwatch.config.example.json"))
    cfg = json.loads(path.read_text(encoding="utf-8-sig"))
    cfg["dataDir"] = os.environ.get("NETWATCH_DATA") or str((path.parent / cfg["dataDir"]).resolve())
    cfg["db"] = os.environ.get("NETWATCH_DB") or str(Path(cfg["dataDir"]) / "netwatch-live.db")
    return cfg
