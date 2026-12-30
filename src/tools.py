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


def encode(value):
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False).encode()


def error(code, message):
    return dict(ok=False, error=dict(code=code, message=message))


def validate(value, spec, field="arguments"):
    kind = spec["type"]
    if kind == "object":
        props = spec["properties"]
        if (isinstance(value, dict) and value.keys() <= props.keys()
                and set(spec.get("required", [])) <= value.keys()):
            for key, child in value.items():
                validate(child, props[key], key)
            return
    elif kind == "string":
        if (isinstance(value, str) and value.strip() and len(value) <= spec.get("maxLength", 100)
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


def public(row):
    blind = row["vote"] is None
    result = dict(id=row["id"], suite_id=row["suite_id"], prompt=row["prompt"], blind=blind)
    if not blind:
        result["vote"] = row["vote"]
    for key in ("a", "b"):
        side = json.loads(row[key])
        result[key] = dict(response=side["response"]) if blind else side
    return result


def markdown(rows):
    lines = ["# Rocko Model Arena", "", "| Model | Elo | Games | Wins | Ties | tok/s | ms | Privacy |",
             "| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |"]
    for r in rows:
        name = re.sub(r"([^\w ])", lambda m: f"&#{ord(m[0])};", r["model"])
        privacy = "$0.00 Local" if r["local"] else "Remote / mixed"
        lines.append(f"| {name} | {r['elo']} | {r['games']} | {r['wins']} | {r['ties']} | "
                     f"{r['tps']} | {r['latency_ms']} | {privacy} |")
    return "\n".join(lines) + "\n"


def page(rows, total, render):
    rendered = render(rows)
    while rows and len(encode({"ok": True, "total": total, **rendered})) > 34500:
        rows.pop()
        rendered = render(rows)
    return dict(total=total, **rendered)


def execute(db, name, args):
    offset = args.get("offset", 0)
    if name == "arena_overview":
        n, voted = db.execute("SELECT count(*),count(vote) FROM matches").fetchone()
        return dict(matchups=n, voted=voted, blind=n-voted,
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
        return page(board[offset:offset+50], len(board), render)

    mid = args.get("matchup_id")
    if name == "matchup_delete":
        if not db.execute("DELETE FROM matches WHERE id=?", (mid,)).rowcount:
            raise ValueError("Matchup not found.")
        return dict(deleted=mid)
    if name == "matchup_record":
        a, b = dict(args["a"]), dict(args["b"])
        for side in (a, b):
            side["model"] = side["model"].strip()
        if a["model"].casefold() == b["model"].casefold():
            raise ValueError("Choose two different models.")
        if secrets.randbits(1):
            a, b = b, a
        cursor = db.execute("""INSERT INTO matches(suite_id,prompt,a,b)
            SELECT id,prompt,?,? FROM suites WHERE id=?""",
            (json.dumps(a), json.dumps(b), args["suite_id"]))
        if not cursor.rowcount:
            raise ValueError("Suite not found.")
        mid = cursor.lastrowid
    elif name == "matchup_vote":
        if not db.execute("""UPDATE matches SET vote=?,
                sequence=(SELECT coalesce(max(sequence),0)+1 FROM matches)
                WHERE id=? AND vote IS NULL""", (args["vote"], mid)).rowcount:
            raise ValueError("Matchup missing or already judged.")
    else:
        raise ValueError("Unsupported tool.")
    row = db.execute("SELECT * FROM matches WHERE id=?", (mid,)).fetchone()
    if name == "matchup_record":
        revealed = dict(row, vote="tie")
        if len(encode(public(revealed))) > 33000:
            raise ValueError("Shorten responses to fit the bridge.")
    return dict(matchup=public(row))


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
