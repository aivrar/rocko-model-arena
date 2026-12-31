"""Validate against the manifest before opening a transaction."""
import json
import math
import re
import secrets
import sqlite3
from contextlib import closing
from pathlib import Path

if __package__:
    from . import store
else:
    import store

MANIFEST = json.loads((Path(__file__).resolve().parents[1] / "rocko-app.json").read_text("utf8"))
TOOLS = {t["name"]: t for t in MANIFEST["tools"]}
_OPTIONAL_EMPTY_STRINGS = frozenset({"note", "family"})


def encode(value):
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False).encode()


def error(code, message):
    return dict(ok=False, error=dict(code=code, message=message))


def validate(value, spec, field="arguments", *, allow_empty=False):
    kind = spec["type"]
    if kind == "object":
        props = spec["properties"]
        if (isinstance(value, dict) and value.keys() <= props.keys()
                and set(spec.get("required", [])) <= value.keys()):
            for key, child in value.items():
                validate(child, props[key], key, allow_empty=(key in _OPTIONAL_EMPTY_STRINGS))
            return
    elif kind == "array":
        if isinstance(value, list) and len(value) <= spec.get("maxItems", 256):
            item_spec = spec.get("items")
            if item_spec is not None:
                for idx, child in enumerate(value):
                    validate(child, item_spec, f"{field}[{idx}]")
            return
    elif kind == "string":
        if (isinstance(value, str) and (allow_empty or value.strip())
                and len(value) <= spec.get("maxLength", 100)
                and value in spec.get("enum", [value]) and "\0" not in value):
            value.encode()
            return
    elif kind == "boolean":
        if type(value) is bool:
            return
    elif type(value) in ((int,) if kind == "integer" else (int, float)):
        if spec["minimum"] <= value <= spec["maximum"] and math.isfinite(value):
            return
    raise ValueError(f"Invalid {field}. Check required fields, types and limits.")


def _normalize_side(raw):
    side = dict(raw)
    side["model"] = side["model"].strip()
    if "family" in side:
        fam = side["family"].strip()
        if fam:
            side["family"] = fam
        else:
            side.pop("family", None)
    if "cost_per_1k_tok" in side:
        side["cost_per_1k_tok"] = round(float(side["cost_per_1k_tok"]), 6)
    return side


def _normalize_rubric_tags(tags):
    if not tags:
        return []
    seen = set(tags)
    return [tag for tag in store.RUBRIC_TAGS if tag in seen]


def public(row):
    blind = row["vote"] is None
    result = dict(id=row["id"], suite_id=row["suite_id"], prompt=row["prompt"], blind=blind)
    if not blind:
        result["vote"] = row["vote"]
        row_keys = set(row.keys()) if hasattr(row, "keys") else set()
        if "rubric_tags" in row_keys and row["rubric_tags"]:
            try:
                tags = json.loads(row["rubric_tags"])
                if isinstance(tags, list) and tags:
                    result["rubric_tags"] = tags
            except (TypeError, ValueError):
                pass
        if "note" in row_keys and row["note"]:
            result["note"] = row["note"]
    for key in ("a", "b"):
        side = json.loads(row[key])
        result[key] = dict(response=side["response"]) if blind else side
    return result


def markdown(rows):
    lines = [
        "# Rocko Model Arena",
        "",
        "| Model | Elo | 95% Win CI | Games | Wins | Ties | tok/s | ms | Eff | Privacy |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |",
    ]
    for r in rows:
        name = re.sub(r"([^\w ])", lambda m: f"&#{ord(m[0])};", r["model"])
        privacy = "$0.00 Local" if r["local"] else "Remote / mixed"
        ci = f"{r['ci_low'] * 100:.1f}%-{r['ci_high'] * 100:.1f}%"
        lines.append(
            f"| {name} | {r['elo']} | {ci} | {r['games']} | {r['wins']} | {r['ties']} | "
            f"{r['tps']} | {r['latency_ms']} | {r['efficiency_score']} | {privacy} |"
        )
    return "\n".join(lines) + "\n"


def page(rows, total, render):
    rendered = render(rows)
    while rows and len(encode({"ok": True, "total": total, **rendered})) > 34500:
        rows.pop()
        rendered = render(rows)
    return dict(total=total, **rendered)


def _insert_matchup(db, suite_id, raw_a, raw_b):
    a, b = _normalize_side(raw_a), _normalize_side(raw_b)
    if a["model"].casefold() == b["model"].casefold():
        raise ValueError("Choose two different models.")
    if secrets.randbits(1):
        a, b = b, a
    cursor = db.execute(
        """INSERT INTO matches(suite_id,prompt,a,b)
            SELECT id,prompt,?,? FROM suites WHERE id=?""",
        (json.dumps(a), json.dumps(b), suite_id),
    )
    if not cursor.rowcount:
        raise ValueError("Suite not found.")
    mid = cursor.lastrowid
    row = db.execute("SELECT * FROM matches WHERE id=?", (mid,)).fetchone()
    revealed = dict(row, vote="tie")
    if len(encode(public(revealed))) > 33000:
        raise ValueError("Shorten responses to fit the bridge.")
    return row


def execute(db, name, args):
    offset = args.get("offset", 0)
    if name == "arena_overview":
        n, voted = db.execute("SELECT count(*),count(vote) FROM matches").fetchone()
        return dict(matchups=n, voted=voted, blind=n - voted,
                    suites=db.execute("SELECT count(*) FROM suites").fetchone()[0])
    if name == "suite_save":
        return dict(suite=dict(db.execute("""INSERT INTO suites(name,prompt) VALUES(?,?)
            ON CONFLICT(name) DO UPDATE SET prompt=excluded.prompt RETURNING *""",
            (args["name"].strip(), args["prompt"])).fetchone()))
    if name in ("suite_list", "matchup_list"):
        if name == "suite_list":
            table, order, convert, key = "suites", "id DESC", dict, "suites"
        else:
            table, order, convert, key = "matches", "vote IS NULL DESC,id DESC", public, "matchups"
        total = db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
        rows = db.execute(f"SELECT * FROM {table} ORDER BY {order} LIMIT 50 OFFSET ?", (offset,))
        return page(list(map(convert, rows)), total, lambda items: {key: items})
    if name in ("leaderboard_get", "scorecard_export"):
        board = store.leaderboard(db)

        def render(items):
            if name == "leaderboard_get":
                return dict(leaderboard=items)
            fmt = args.get("format", "markdown")
            content = markdown(items) if fmt == "markdown" else json.dumps(items, ensure_ascii=False, indent=2)
            return dict(format=fmt, count=len(items), content=content)
        return page(board[offset:offset + 50], len(board), render)

    if name == "head_to_head":
        rubric_tag = args.get("rubric_tag")
        models, pairs, total_matchups = store.head_to_head(
            db, model_filter=args.get("model"), rubric_tag=rubric_tag
        )
        base_extra = dict(total_matchups=total_matchups)
        if rubric_tag is not None:
            base_extra["rubric_tag"] = rubric_tag

        def render_h2h(items):
            active = {p["model_a"] for p in items} | {p["model_b"] for p in items}
            shown_models = [m for m in models if m in active] if len(models) > 50 else models
            return dict(models=shown_models, pairs=items, **base_extra)

        return page(pairs[offset:offset + 50], len(pairs), render_h2h)

    if name == "batch_import":
        suites_in = args.get("suites") or []
        matchups_in = args.get("matchups") or []
        total_items = len(suites_in) + len(matchups_in)
        if total_items == 0:
            raise ValueError("Provide at least one suite or matchup to import.")
        if total_items > 100:
            raise ValueError("Batch import is capped at 100 total items per call.")
        suite_ids = []
        suite_by_name = {}
        for item in suites_in:
            row = db.execute(
                """INSERT INTO suites(name,prompt) VALUES(?,?)
                   ON CONFLICT(name) DO UPDATE SET prompt=excluded.prompt RETURNING *""",
                (item["name"].strip(), item["prompt"]),
            ).fetchone()
            suite_ids.append(row["id"])
            suite_by_name[row["name"]] = row["id"]
        matchup_ids = []
        for idx, item in enumerate(matchups_in, 1):
            sid = item.get("suite_id")
            sname = item.get("suite_name")
            if sname is not None:
                sname = sname.strip()
                resolved = suite_by_name.get(sname)
                if resolved is None:
                    found = db.execute("SELECT id FROM suites WHERE name=?", (sname,)).fetchone()
                    if found is None:
                        raise ValueError(f"Matchup {idx}: suite_name '{sname}' not found.")
                    resolved = found["id"]
                if sid is not None and sid != resolved:
                    raise ValueError(f"Matchup {idx}: suite_id and suite_name refer to different suites.")
                sid = resolved
            if sid is None:
                raise ValueError(f"Matchup {idx}: provide suite_id or suite_name.")
            row = _insert_matchup(db, sid, item["a"], item["b"])
            matchup_ids.append(row["id"])
        return dict(
            suites_imported=len(suite_ids),
            matchups_imported=len(matchup_ids),
            suite_ids=suite_ids,
            matchup_ids=matchup_ids,
        )

    mid = args.get("matchup_id")
    if name == "matchup_delete":
        if not db.execute("DELETE FROM matches WHERE id=?", (mid,)).rowcount:
            raise ValueError("Matchup not found.")
        return dict(deleted=mid)
    if name == "matchup_record":
        row = _insert_matchup(db, args["suite_id"], args["a"], args["b"])
        return dict(matchup=public(row))
    if name == "matchup_vote":
        tags = _normalize_rubric_tags(args.get("rubric_tags"))
        note_raw = args.get("note")
        note = note_raw.strip() if isinstance(note_raw, str) and note_raw.strip() else None
        if not db.execute(
            """UPDATE matches SET vote=?, rubric_tags=?, note=?,
                sequence=(SELECT coalesce(max(sequence),0)+1 FROM matches)
                WHERE id=? AND vote IS NULL""",
            (args["vote"], json.dumps(tags) if tags else None, note, mid),
        ).rowcount:
            raise ValueError("Matchup missing or already judged.")
        row = db.execute("SELECT * FROM matches WHERE id=?", (mid,)).fetchone()
        matchup = public(row)
        # A final vote must still fit on a one-row list page as history grows.
        if len(encode(dict(ok=True, total=2**63 - 1, matchups=[matchup]))) > 34500:
            raise ValueError("Shorten the judge note to fit the bridge.")
        return dict(matchup=matchup)
    raise ValueError("Unsupported tool.")


def dispatch_tool(tool_name, arguments=None, *, data_dir=None, read_only=False, default_actor=None):
    if not isinstance(tool_name, str) or tool_name not in TOOLS:
        return error("tool.unknown", "Unknown arena tool.")
    tool = TOOLS[tool_name]
    if read_only and "data.write" in tool["permissions"]:
        return error("data.read_only", "Read-only session.")
    try:
        args = {} if arguments is None else arguments
        validate(args, tool["input_schema"])
        with closing(store.connect(data_dir, read_only)) as db, db:
            db.execute("BEGIN" if read_only else "BEGIN IMMEDIATE")
            if not read_only:
                store.initialize(db)
            result = dict(ok=True, **execute(db, tool_name, args))
            if len(encode(result)) > 34500:
                raise ValueError("Result exceeds bridge budget.")
            return result
    except UnicodeError:
        return error("request.invalid", "Invalid Unicode.")
    except ValueError as exc:
        return error("request.invalid", str(exc))
    except (sqlite3.Error, OSError, TypeError):
        return error("data.unavailable", "Cannot access arena storage.")
