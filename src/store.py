"""Private arena history. Vote sequence determines replay order."""
import json
import sqlite3
from pathlib import Path


def connect(data_dir, read_only=False):
    root = Path(data_dir or Path.home() / ".rocko-model-arena")
    path = root / "arena.sqlite3"
    if read_only:
        if not path.exists():
            # Fresh install before first data.write tool: serve deterministic in-memory starter preview.
            db = sqlite3.connect(":memory:")
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            initialize(db)
            db.commit()
            return db
        db = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
    else:
        root.mkdir(parents=True, exist_ok=True, mode=0o700)
        db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA busy_timeout=30000")
    db.execute("PRAGMA foreign_keys=ON")
    if not read_only:
        db.execute("PRAGMA journal_mode=WAL")
    return db


def initialize(db):
    if db.execute("PRAGMA user_version").fetchone()[0]:
        return
    db.execute("CREATE TABLE suites(id INTEGER PRIMARY KEY, name TEXT UNIQUE, prompt TEXT)")
    db.execute("""CREATE TABLE matches(
        id INTEGER PRIMARY KEY AUTOINCREMENT, suite_id INTEGER REFERENCES suites(id),
        prompt TEXT, a TEXT, b TEXT, vote TEXT, sequence INTEGER UNIQUE)""")
    for index, (name, prompt, a, b, vote) in enumerate(examples(), 1):
        db.execute("INSERT INTO suites VALUES(?,?,?)", (index, name, prompt))
        db.execute("INSERT INTO matches VALUES(?,?,?,?,?,?,?)",
                   (index, index, prompt, json.dumps(a), json.dumps(b), vote, index if vote else None))
    db.execute("PRAGMA user_version=1")


def examples():
    def model(name, speed, ms):
        def answer(response):
            return dict(model=name, response=response, local=name.startswith("Local "),
                        tps=speed, latency_ms=ms)
        return answer

    astra = model("Codex GPT-6.3-Astra", 126, 380)
    neon = model("Antigravity Gemini Neon", 143, 410)
    qwen = model("Local Qwen4-35B-A3B RTX 3090", 76, 118)
    muse = model("Local Muse-Glimmer-1.5-30B RTX 3090", 33, 194)
    sonnet = model("Claude Sonnet", 92, 560)
    grok = model("Grok 4.6", 118, 490)
    yield ("Python • Streams", "Return the first unique strings in input order from a Python iterable. Explain memory use.",
           astra("def unique(items):\n    seen = set()\n    for item in items:\n        if item not in seen:\n            seen.add(item)\n            yield item\n\nStreams immediately. Memory grows with the distinct strings."),
           neon("def unique(items):\n    return list(dict.fromkeys(items))\n\nInsertion order keeps first occurrences. Both containers scale with the distinct strings."), "a")
    yield ("Systems • Capacity", "A 30B model uses 4-bit weights. Will it fit on a 24 GiB GPU with 8 GiB of KV cache?",
           qwen("Raw weights take 15 GB, about 14 GiB. With cache that leaves roughly 2 GiB for scales, buffers and runtime. Profile peak allocation before committing."),
           muse("The weights take 15 GB. Adding 8 GB brings us to 23 GB, so it should fit comfortably."), "a")
    yield ("Editorial • Field notes", "Write a two-sentence opening for a radio documentary on a lighthouse keeper’s last shift.",
           sonnet("At six, Mara turns the key for the last time. Tomorrow a sensor will decide when the coast goes dark."),
           grok("Listen for the click beneath the gulls. That’s the sound of forty winters ending at North Point."), "tie")
    yield ("Operations • Incident brief", "Write a public status update under 50 words. Checkout failures began at 14:05 UTC. A rollback is underway. Next update at 14:30 UTC. Avoid speculation.",
           neon("Since 14:05 UTC, some customers haven’t been able to complete checkout. We’re rolling back the latest change and will share an update by 14:30 UTC."),
           qwen("Checkout failures began at 14:05 UTC. Our team is rolling back a deployment. We’ll post the next update at 14:30 UTC, even if the issue is still open."), None)


def leaderboard(db):
    stats = {}
    for row in db.execute("SELECT a,b,vote FROM matches WHERE vote IS NOT NULL ORDER BY sequence"):
        pair = []
        for key in ("a", "b"):
            side = json.loads(row[key])
            name = side["model"].strip()
            canonical = name.casefold()
            item = stats.setdefault(canonical, dict(model=name, elo=1500., games=0, wins=0,
                                                    ties=0, local=True, tps=0, latency_ms=0))
            item["games"] += 1
            item["wins"] += row["vote"] == key
            item["ties"] += row["vote"] == "tie"
            item["local"] &= side["local"]
            for field in ("tps", "latency_ms"):
                item[field] += side[field]
            pair.append(item)
        a, b = pair
        expected = 1 / (1 + 10 ** ((b["elo"] - a["elo"]) / 400))
        delta = 32 * ({"a": 1, "b": 0, "tie": .5}[row["vote"]] - expected)
        a["elo"] += delta
        b["elo"] -= delta
    for item in stats.values():
        item["elo"] = round(item["elo"], 2)
        for field in ("tps", "latency_ms"):
            item[field] = round(item[field] / item["games"], 2)
    return sorted(stats.values(), key=lambda item: (-item["elo"], item["model"]))
