"""Private arena history. Vote sequence determines replay order."""
import json
import math
import sqlite3
from pathlib import Path

RUBRIC_TAGS = ("accuracy", "reasoning", "code", "clarity", "concise", "style")
WILSON_Z = 1.959963984540054


def connect(data_dir, read_only=False):
    root = Path(data_dir or Path.home() / ".rocko-model-arena")
    path = root / "arena.sqlite3"
    for suffix in ("", "-wal", "-shm", "-journal"):
        if path.with_name(path.name + suffix).is_symlink():
            raise OSError("Arena storage must not follow symbolic links.")
    if read_only:
        db = None
        if path.exists():
            db = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
            # A rolled-back first write can leave a valid SQLite file with no schema.
            try:
                empty = db.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone() is None
            except sqlite3.Error:
                db.close()
                raise
            if empty:
                db.close()
                db = None
        if db is None:
            # Fresh install before first data.write tool: serve deterministic in-memory starter preview.
            db = sqlite3.connect(":memory:")
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            initialize(db)
            db.commit()
            return db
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
    version = db.execute("PRAGMA user_version").fetchone()[0]
    if version >= 2:
        return
    if version == 0:
        db.execute("CREATE TABLE suites(id INTEGER PRIMARY KEY, name TEXT UNIQUE, prompt TEXT)")
        db.execute("""CREATE TABLE matches(
            id INTEGER PRIMARY KEY AUTOINCREMENT, suite_id INTEGER REFERENCES suites(id),
            prompt TEXT, a TEXT, b TEXT, vote TEXT, sequence INTEGER UNIQUE,
            rubric_tags TEXT, note TEXT)""")
        for index, (name, prompt, a, b, vote, tags) in enumerate(examples(), 1):
            db.execute("INSERT INTO suites VALUES(?,?,?)", (index, name, prompt))
            db.execute(
                "INSERT INTO matches(id,suite_id,prompt,a,b,vote,sequence,rubric_tags,note) VALUES(?,?,?,?,?,?,?,?,?)",
                (index, index, prompt, json.dumps(a), json.dumps(b), vote,
                 index if vote else None, json.dumps(tags) if tags else None, None),
            )
    elif version == 1:
        cols = {row[1] for row in db.execute("PRAGMA table_info(matches)").fetchall()}
        if "rubric_tags" not in cols:
            db.execute("ALTER TABLE matches ADD COLUMN rubric_tags TEXT")
        if "note" not in cols:
            db.execute("ALTER TABLE matches ADD COLUMN note TEXT")
    db.execute("PRAGMA user_version=2")


def examples():
    def model(name, speed, ms, family, cost):
        def answer(response):
            return dict(model=name, response=response, local=name.startswith("Local "),
                        tps=speed, latency_ms=ms, family=family, cost_per_1k_tok=cost)
        return answer

    astra = model("Codex GPT-6.3-Astra", 126, 380, "GPT-6", 0.008)
    neon = model("Antigravity Gemini Neon", 143, 410, "Gemini", 0.005)
    qwen = model("Local Qwen4-35B-A3B RTX 3090", 76, 118, "Qwen4", 0.0)
    muse = model("Local Muse-Glimmer-1.5-30B RTX 3090", 33, 194, "Muse", 0.0)
    sonnet = model("Claude Sonnet", 92, 560, "Claude", 0.009)
    grok = model("Grok 4.6", 118, 490, "Grok", 0.006)
    yield ("Python • Streams", "Return the first unique strings in input order from a Python iterable. Explain memory use.",
           astra("def unique(items):\n    seen = set()\n    for item in items:\n        if item not in seen:\n            seen.add(item)\n            yield item\n\nStreams immediately. Memory grows with the distinct strings."),
           neon("def unique(items):\n    return list(dict.fromkeys(items))\n\nInsertion order keeps first occurrences. Both containers scale with the distinct strings."), "a", ["code", "clarity"])
    yield ("Systems • Capacity", "A 30B model uses 4-bit weights. Will it fit on a 24 GiB GPU with 8 GiB of KV cache?",
           qwen("Raw weights take 15 GB, about 14 GiB. With cache that leaves roughly 2 GiB for scales, buffers and runtime. Profile peak allocation before committing."),
           muse("The weights take 15 GB. Adding 8 GB brings us to 23 GB, so it should fit comfortably."), "a", ["accuracy", "reasoning"])
    yield ("Editorial • Field notes", "Write a two-sentence opening for a radio documentary on a lighthouse keeper’s last shift.",
           sonnet("At six, Mara turns the key for the last time. Tomorrow a sensor will decide when the coast goes dark."),
           grok("Listen for the click beneath the gulls. That’s the sound of forty winters ending at North Point."), "tie", ["style", "concise"])
    yield ("Operations • Incident brief", "Write a public status update under 50 words. Checkout failures began at 14:05 UTC. A rollback is underway. Next update at 14:30 UTC. Avoid speculation.",
           neon("Since 14:05 UTC, some customers haven’t been able to complete checkout. We’re rolling back the latest change and will share an update by 14:30 UTC."),
           qwen("Checkout failures began at 14:05 UTC. Our team is rolling back a deployment. We’ll post the next update at 14:30 UTC, even if the issue is still open."), None, [])


def wilson_interval(wins, ties, games):
    if games <= 0:
        return 0.0, 0.0, 0.0
    p = max(0.0, min(1.0, (wins + 0.5 * ties) / games))
    z2 = WILSON_Z * WILSON_Z
    denom = 1.0 + z2 / games
    center = (p + z2 / (2.0 * games)) / denom
    margin = (WILSON_Z / denom) * math.sqrt((p * (1.0 - p) + z2 / (4.0 * games)) / games)
    return round(p, 4), round(max(0.0, center - margin), 4), round(min(1.0, center + margin), 4)


def compute_efficiency_score(mean_tps, mean_latency_ms):
    if mean_tps <= 0:
        return 0.0
    latency_s = max(0.05, mean_latency_ms / 1000.0)
    return round(mean_tps / latency_s, 2)


def leaderboard(db):
    stats = {}
    meta = {}
    for row in db.execute("SELECT a,b,vote FROM matches WHERE vote IS NOT NULL ORDER BY sequence"):
        pair = []
        for key in ("a", "b"):
            side = json.loads(row[key])
            name = side["model"].strip()
            canonical = name.casefold()
            item = stats.setdefault(canonical, dict(model=name, elo=1500.0, games=0, wins=0,
                                                    ties=0, local=True, tps=0.0, latency_ms=0.0))
            extra = meta.setdefault(canonical, dict(family="", cost_sum=0.0, cost_count=0))
            item["games"] += 1
            item["wins"] += int(row["vote"] == key)
            item["ties"] += int(row["vote"] == "tie")
            item["local"] &= bool(side["local"])
            for field in ("tps", "latency_ms"):
                item[field] += float(side[field])
            fam = (side.get("family") or "").strip() if isinstance(side.get("family"), str) else ""
            if fam and not extra["family"]:
                extra["family"] = fam
            cost = side.get("cost_per_1k_tok")
            if isinstance(cost, (int, float)) and not isinstance(cost, bool) and math.isfinite(cost):
                extra["cost_sum"] += float(cost)
                extra["cost_count"] += 1
            pair.append(item)
        a, b = pair
        expected = 1 / (1 + 10 ** ((b["elo"] - a["elo"]) / 400))
        delta = 32 * ({"a": 1, "b": 0, "tie": 0.5}[row["vote"]] - expected)
        a["elo"] += delta
        b["elo"] -= delta
    out = []
    for canonical, item in stats.items():
        games = item["games"]
        item["elo"] = round(item["elo"], 2)
        item["losses"] = games - item["wins"] - item["ties"]
        for field in ("tps", "latency_ms"):
            item[field] = round(item[field] / games, 2)
        win_rate, ci_low, ci_high = wilson_interval(item["wins"], item["ties"], games)
        item["win_rate"] = win_rate
        item["ci_low"] = ci_low
        item["ci_high"] = ci_high
        item["efficiency_score"] = compute_efficiency_score(item["tps"], item["latency_ms"])
        extra = meta[canonical]
        if extra["family"]:
            item["family"] = extra["family"]
        if extra["cost_count"] > 0:
            item["cost_per_1k_tok"] = round(extra["cost_sum"] / extra["cost_count"], 6)
        out.append(item)
    return sorted(out, key=lambda item: (-item["elo"], item["model"]))


def head_to_head(db, *, model_filter=None, rubric_tag=None):
    board = leaderboard(db)
    rank_index = {entry["model"].casefold(): idx for idx, entry in enumerate(board)}
    canonical_name = {entry["model"].casefold(): entry["model"] for entry in board}

    cols = {row[1] for row in db.execute("PRAGMA table_info(matches)").fetchall()}
    has_rubric = "rubric_tags" in cols
    query = ("SELECT a,b,vote,rubric_tags FROM matches WHERE vote IS NOT NULL ORDER BY sequence"
             if has_rubric else "SELECT a,b,vote FROM matches WHERE vote IS NOT NULL ORDER BY sequence")

    target = model_filter.strip().casefold() if isinstance(model_filter, str) and model_filter.strip() else None
    counts = {}
    seen_models = set()
    matched = 0

    for row in db.execute(query):
        if rubric_tag is not None:
            raw_tags = row["rubric_tags"] if has_rubric else None
            try:
                tags = json.loads(raw_tags) if raw_tags else []
            except (TypeError, ValueError):
                tags = []
            if not isinstance(tags, list) or rubric_tag not in tags:
                continue
        sa = json.loads(row["a"])
        sb = json.loads(row["b"])
        na, nb = sa["model"].strip(), sb["model"].strip()
        ca, cb = na.casefold(), nb.casefold()
        canonical_name.setdefault(ca, na)
        canonical_name.setdefault(cb, nb)
        if target is not None and target not in (ca, cb):
            continue
        matched += 1
        seen_models.add(ca)
        seen_models.add(cb)
        vote = row["vote"]
        if target is not None:
            first, second = (target, cb if ca == target else ca)
            first_is_a = ca == target
        else:
            ra = rank_index.get(ca, 10**9)
            rb = rank_index.get(cb, 10**9)
            if (ra, canonical_name[ca]) <= (rb, canonical_name[cb]):
                first, second, first_is_a = ca, cb, True
            else:
                first, second, first_is_a = cb, ca, False
        rec = counts.setdefault((first, second), [0, 0, 0, 0])  # games, a_wins, b_wins, ties
        rec[0] += 1
        if vote == "tie":
            rec[3] += 1
        elif (vote == "a" and first_is_a) or (vote == "b" and not first_is_a):
            rec[1] += 1
        else:
            rec[2] += 1

    ordered_models = [
        canonical_name[c]
        for c in sorted(seen_models, key=lambda c: (rank_index.get(c, 10**9), canonical_name[c]))
    ]
    pairs = []
    for (c1, c2), (games, w1, w2, ties) in counts.items():
        pairs.append(dict(
            model_a=canonical_name[c1],
            model_b=canonical_name[c2],
            games=games,
            a_wins=w1,
            b_wins=w2,
            ties=ties,
            a_win_rate=round((w1 + 0.5 * ties) / games, 4),
        ))
    pairs.sort(key=lambda item: (-item["games"], -item["a_win_rate"], item["model_a"], item["model_b"]))
    return ordered_models, pairs, matched
