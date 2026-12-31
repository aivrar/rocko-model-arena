import json
import math
import re
import sqlite3
import shutil
import subprocess
import unittest
from contextlib import closing
from unittest.mock import patch
from pathlib import Path
from tempfile import TemporaryDirectory

from src import main, store, tools

ROOT = Path(__file__).resolve().parents[1]


class TestArenaV020(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.tmp_path = Path(directory.name)

    def call(self, tool, **args):
        result = main.invoke(tool, args, data_dir=self.tmp_path)
        self.assertTrue(result["ok"], result)
        return result

    def clear_starter_matches(self):
        for matchup in self.call("matchup_list")["matchups"]:
            self.call("matchup_delete", matchup_id=matchup["id"])

    def test_rubric_tags_note_and_run_metadata(self):
        self.clear_starter_matches()
        sid = self.call("suite_save", name="Code Review", prompt="Find the off-by-one bug.")["suite"]["id"]
        side_a = dict(
            model="Qwen4-Local",
            response="Fix range(len(xs) - 1).",
            local=True,
            tps=84.5,
            latency_ms=110.0,
            family="Qwen4",
            cost_per_1k_tok=0.0,
        )
        side_b = dict(
            model="Frontier-Cloud",
            response="Loop looks okay.",
            local=False,
            tps=120.0,
            latency_ms=420.0,
            family="Frontier",
            cost_per_1k_tok=0.012,
        )
        rec = self.call("matchup_record", suite_id=sid, a=side_a, b=side_b)["matchup"]
        self.assertTrue(rec["blind"])
        self.assertEqual(set(rec["a"]), {"response"})
        self.assertEqual(set(rec["b"]), {"response"})

        # Invalid rubric tag rejected
        bad = main.invoke(
            "matchup_vote",
            dict(matchup_id=rec["id"], vote="a", rubric_tags=["made_up_tag"]),
            data_dir=self.tmp_path,
        )
        self.assertFalse(bad["ok"])

        # Duplicate rubric tags normalized to canonical order; note trimmed
        winner = "a" if rec["a"]["response"].startswith("Fix") else "b"
        voted = self.call(
            "matchup_vote",
            matchup_id=rec["id"],
            vote=winner,
            rubric_tags=["code", "accuracy", "code"],
            note="  Spotted the exact boundary bug.  ",
        )["matchup"]
        self.assertFalse(voted["blind"])
        self.assertEqual(voted["rubric_tags"], ["accuracy", "code"])
        self.assertEqual(voted["note"], "Spotted the exact boundary bug.")
        win_side = voted[winner]
        self.assertEqual(win_side["family"], "Qwen4")
        self.assertEqual(win_side["cost_per_1k_tok"], 0.0)

        board = self.call("leaderboard_get")["leaderboard"]
        by_name = {r["model"]: r for r in board}
        q = by_name["Qwen4-Local"]
        f = by_name["Frontier-Cloud"]
        self.assertEqual(q["family"], "Qwen4")
        self.assertEqual(q["cost_per_1k_tok"], 0.0)
        self.assertEqual(f["family"], "Frontier")
        self.assertEqual(f["cost_per_1k_tok"], 0.012)

    def test_wilson_ci_and_efficiency_score(self):
        self.clear_starter_matches()
        sid = self.call("suite_save", name="Math", prompt="Solve 2x+3=7.")["suite"]["id"]

        def play(winner, tps_a=100.0, lat_a=200.0):
            sa = dict(model="FastModel", response="x=2", local=True, tps=tps_a, latency_ms=lat_a)
            sb = dict(model="SlowModel", response="x=3", local=False, tps=50.0, latency_ms=1000.0)
            m = self.call("matchup_record", suite_id=sid, a=sa, b=sb)["matchup"]
            if winner == "tie":
                v = "tie"
            elif winner == "fast":
                v = "a" if m["a"]["response"] == "x=2" else "b"
            else:
                v = "b" if m["a"]["response"] == "x=2" else "a"
            self.call("matchup_vote", matchup_id=m["id"], vote=v)

        play("fast", 100.0, 200.0)
        play("fast", 100.0, 200.0)
        play("tie", 100.0, 200.0)
        play("slow", 100.0, 200.0)

        board = self.call("leaderboard_get")["leaderboard"]
        by_name = {r["model"]: r for r in board}
        fast = by_name["FastModel"]
        slow = by_name["SlowModel"]

        # FastModel: 2 wins, 1 loss, 1 tie out of 4 -> p = 2.5 / 4 = 0.625
        self.assertEqual(fast["games"], 4)
        self.assertEqual(fast["wins"], 2)
        self.assertEqual(fast["losses"], 1)
        self.assertEqual(fast["ties"], 1)
        self.assertAlmostEqual(fast["win_rate"], 0.625, places=4)

        z = store.WILSON_Z
        n = 4
        p = 0.625
        denom = 1 + z * z / n
        center = (p + z * z / (2 * n)) / denom
        half = (z / denom) * math.sqrt((p * (1 - p) + z * z / (4 * n)) / n)
        self.assertAlmostEqual(fast["ci_low"], round(center - half, 4), places=4)
        self.assertAlmostEqual(fast["ci_high"], round(center + half, 4), places=4)
        self.assertLessEqual(0.0, fast["ci_low"])
        self.assertLessEqual(fast["ci_low"], fast["win_rate"])
        self.assertLessEqual(fast["win_rate"], fast["ci_high"])
        self.assertLessEqual(fast["ci_high"], 1.0)

        # Efficiency score: 100 tok/s / 0.2s = 500.0; 50 tok/s / 1.0s = 50.0
        self.assertEqual(fast["efficiency_score"], 500.0)
        self.assertEqual(slow["efficiency_score"], 50.0)
        # Floor behavior at 0 ms latency and 0 tps
        self.assertEqual(store.compute_efficiency_score(100.0, 0.0), 2000.0)
        self.assertEqual(store.compute_efficiency_score(0.0, 100.0), 0.0)

        # Markdown export includes 95% CI and efficiency columns
        md = self.call("scorecard_export", format="markdown")["content"]
        self.assertIn("95% Win CI", md)
        self.assertIn("500.0", md)

    def test_head_to_head_matrix_and_filters(self):
        self.clear_starter_matches()
        sid = self.call("suite_save", name="H2H", prompt="Compare answers")["suite"]["id"]

        def run(ma, mb, winner, tags):
            m = self.call(
                "matchup_record",
                suite_id=sid,
                a=dict(model=ma, response="first", local=True, tps=60, latency_ms=150),
                b=dict(model=mb, response="second", local=True, tps=60, latency_ms=150),
            )["matchup"]
            if winner == "tie":
                vote = "tie"
            elif winner == "first":
                vote = "a" if m["a"]["response"] == "first" else "b"
            else:
                vote = "b" if m["a"]["response"] == "first" else "a"
            self.call("matchup_vote", matchup_id=m["id"], vote=vote, rubric_tags=tags)

        run("Alpha", "Beta", "first", ["code", "accuracy"])
        run("alpha", "BETA", "first", ["code"])
        run("Alpha", "Beta", "tie", ["clarity"])
        run("Beta", "Gamma", "first", ["reasoning"])

        res = self.call("head_to_head")
        self.assertEqual(res["total_matchups"], 4)
        self.assertEqual(res["total"], 2)
        self.assertEqual(set(res["models"]), {"Alpha", "Beta", "Gamma"})
        ab = next(p for p in res["pairs"] if {p["model_a"], p["model_b"]} == {"Alpha", "Beta"})
        self.assertEqual(ab["games"], 3)
        self.assertEqual(ab["model_a"], "Alpha")
        self.assertEqual(ab["a_wins"], 2)
        self.assertEqual(ab["b_wins"], 0)
        self.assertEqual(ab["ties"], 1)
        self.assertAlmostEqual(ab["a_win_rate"], round(2.5 / 3, 4), places=4)

        # Model filter orients requested model as model_a
        beta_only = self.call("head_to_head", model="beta")
        self.assertEqual(beta_only["total"], 2)
        for pair in beta_only["pairs"]:
            self.assertEqual(pair["model_a"], "Beta")

        # Rubric tag filter
        code_only = self.call("head_to_head", rubric_tag="code")
        self.assertEqual(code_only["rubric_tag"], "code")
        self.assertEqual(code_only["total_matchups"], 2)
        self.assertEqual(code_only["total"], 1)
        self.assertEqual(code_only["pairs"][0]["a_wins"], 2)

        # Works in read_only mode
        ro = main.invoke("head_to_head", {}, context={"data_dir": str(self.tmp_path), "read_only": True})
        self.assertTrue(ro["ok"], ro)
        self.assertEqual(ro["total_matchups"], 4)

    def test_batch_import_success_and_atomic_validation(self):
        self.clear_starter_matches()
        res = self.call(
            "batch_import",
            suites=[
                {"name": "Batch SQL", "prompt": "Write a recursive CTE."},
                {"name": "Batch Regex", "prompt": "Match ISO-8601 dates."},
            ],
            matchups=[
                {
                    "suite_name": "Batch SQL",
                    "a": {"model": "ModelX", "response": "WITH RECURSIVE...", "local": True, "tps": 90, "latency_ms": 120, "family": "LocalX"},
                    "b": {"model": "ModelY", "response": "SELECT * FROM...", "local": False, "tps": 130, "latency_ms": 380, "cost_per_1k_tok": 0.004},
                },
                {
                    "suite_name": "Batch Regex",
                    "a": {"model": "ModelX", "response": r"^\d{4}-\d{2}-\d{2}$", "local": True, "tps": 92, "latency_ms": 115},
                    "b": {"model": "ModelZ", "response": r"[0-9]+", "local": False, "tps": 110, "latency_ms": 300},
                },
            ],
        )
        self.assertEqual(res["suites_imported"], 2)
        self.assertEqual(res["matchups_imported"], 2)
        self.assertEqual(len(res["suite_ids"]), 2)
        self.assertEqual(len(res["matchup_ids"]), 2)

        # Imported matchups enter blind
        listed = self.call("matchup_list")["matchups"]
        self.assertEqual(len(listed), 2)
        for m in listed:
            self.assertTrue(m["blind"])
            self.assertEqual(set(m["a"]), {"response"})

        # Empty batch rejected
        empty = main.invoke("batch_import", {}, data_dir=self.tmp_path)
        self.assertFalse(empty["ok"])

        # > 100 combined items rejected atomically
        too_many_suites = [{"name": f"S{i}", "prompt": f"Prompt {i}"} for i in range(60)]
        too_many_matches = [
            {
                "suite_name": "Batch SQL",
                "a": {"model": "A", "response": "1", "local": True, "tps": 10, "latency_ms": 10},
                "b": {"model": "B", "response": "2", "local": True, "tps": 10, "latency_ms": 10},
            }
            for _ in range(41)
        ]
        capped = main.invoke(
            "batch_import",
            {"suites": too_many_suites, "matchups": too_many_matches},
            data_dir=self.tmp_path,
        )
        self.assertFalse(capped["ok"])
        self.assertIn("100", capped["error"]["message"])

        # Atomic rollback on bad matchup (same model): new suite must NOT persist!
        before_suites = self.call("arena_overview")["suites"]
        bad_batch = main.invoke(
            "batch_import",
            {
                "suites": [{"name": "ShouldRollback", "prompt": "Never saved"}],
                "matchups": [{
                    "suite_name": "ShouldRollback",
                    "a": {"model": "Same", "response": "1", "local": True, "tps": 10, "latency_ms": 10},
                    "b": {"model": "same", "response": "2", "local": True, "tps": 10, "latency_ms": 10},
                }],
            },
            data_dir=self.tmp_path,
        )
        self.assertFalse(bad_batch["ok"])
        self.assertEqual(self.call("arena_overview")["suites"], before_suites)

        # Read-only session rejects batch_import
        ro = main.invoke(
            "batch_import",
            {"suites": [{"name": "RO", "prompt": "No"}]},
            context={"data_dir": str(self.tmp_path), "read_only": True},
        )
        self.assertFalse(ro["ok"])
        self.assertEqual(ro["error"]["code"], "data.read_only")

    def test_v1_database_migration_and_readonly_compat(self):
        # Create a legacy v0.1.1 SQLite DB (user_version=1, no rubric_tags/note columns)
        db_file = self.tmp_path / "arena.sqlite3"
        con = sqlite3.connect(db_file)
        try:
            con.execute("CREATE TABLE suites(id INTEGER PRIMARY KEY, name TEXT UNIQUE, prompt TEXT)")
            con.execute("""CREATE TABLE matches(
                id INTEGER PRIMARY KEY AUTOINCREMENT, suite_id INTEGER REFERENCES suites(id),
                prompt TEXT, a TEXT, b TEXT, vote TEXT, sequence INTEGER UNIQUE)""")
            con.execute("INSERT INTO suites VALUES(1, 'Legacy', 'Legacy prompt')")
            sa = json.dumps({"model": "OldA", "response": "RA", "local": True, "tps": 40, "latency_ms": 200})
            sb = json.dumps({"model": "OldB", "response": "RB", "local": False, "tps": 80, "latency_ms": 400})
            con.execute("INSERT INTO matches VALUES(1, 1, 'Legacy prompt', ?, ?, 'a', 1)", (sa, sb))
            con.execute("PRAGMA user_version=1")
            con.commit()
        finally:
            con.close()

        # Read-only read on unmigrated v1 DB must work cleanly
        ro_h2h = main.invoke("head_to_head", {}, context={"data_dir": str(self.tmp_path), "read_only": True})
        self.assertTrue(ro_h2h["ok"], ro_h2h)
        self.assertEqual(ro_h2h["total_matchups"], 1)
        ro_list = main.invoke("matchup_list", {}, context={"data_dir": str(self.tmp_path), "read_only": True})
        self.assertTrue(ro_list["ok"], ro_list)

        # Normal write call migrates cleanly to user_version=2
        sid = self.call("suite_save", name="NewSuite", prompt="New prompt")["suite"]["id"]
        m = self.call(
            "matchup_record",
            suite_id=sid,
            a=dict(model="OldA", response="1", local=True, tps=50, latency_ms=100),
            b=dict(model="OldB", response="2", local=False, tps=60, latency_ms=200),
        )["matchup"]
        voted = self.call("matchup_vote", matchup_id=m["id"], vote="a", rubric_tags=["clarity"], note="clean")["matchup"]
        self.assertEqual(voted["rubric_tags"], ["clarity"])
        self.assertEqual(voted["note"], "clean")
        with closing(sqlite3.connect(db_file)) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 2)
            self.assertEqual(db.execute("SELECT vote,sequence,rubric_tags,note FROM matches WHERE id=1").fetchone(),
                             ("a", 1, None, None))

    def test_wilson_boundaries(self):
        self.assertEqual(store.wilson_interval(0, 0, 0), (0, 0, 0))
        self.assertEqual(store.wilson_interval(0, 0, 1), (0, 0, 0.7935))
        self.assertEqual(store.wilson_interval(1, 0, 1), (1, 0.2065, 1))
        self.assertEqual(store.wilson_interval(0, 4, 4), (0.5, 0.15, 0.85))

    def test_matrix_byte_limited_pages_cover_all_ties(self):
        def side(i):
            return json.dumps(dict(model=f"{i:03}" + "\U0001f30a" * 97, response="x",
                                   local=True, tps=1, latency_ms=1))

        with closing(store.connect(self.tmp_path)) as db, db:
            store.initialize(db)
            db.execute("DELETE FROM matches")
            db.executemany("INSERT INTO matches(a,b,vote,sequence) VALUES(?,?,'tie',?)",
                           [(side(i), side(i + 1), i) for i in range(60)])
        pairs = []
        while len(pairs) < 60:
            page = self.call("head_to_head", offset=len(pairs))
            self.assertEqual(page["total"], 60)
            self.assertTrue(0 < len(page["pairs"]) < 50)
            self.assertLessEqual(len(tools.encode(page)), 34500)
            for pair in page["pairs"]:
                self.assertEqual(pair["a_win_rate"], 0.5)
                self.assertIn(pair["model_a"], page["models"])
                self.assertIn(pair["model_b"], page["models"])
                pairs.append((pair["model_a"], pair["model_b"]))
        self.assertEqual(len(set(pairs)), 60)

    def test_failed_first_batch_preserves_preview_and_rolls_back_prior_rows(self):
        ctx = dict(read_only=True, data_dir=str(self.tmp_path))
        before = main.invoke("arena_overview", {}, context=ctx)
        side = dict(model="A", response="ok", local=True, tps=1, latency_ms=1)
        match = dict(suite_name="New", a=side, b=dict(side, model="B"))
        batch = dict(suites=[dict(name="New", prompt="Test")],
                     matchups=[match, dict(match, suite_id=1)])
        self.assertFalse(main.invoke("batch_import", batch, data_dir=self.tmp_path)["ok"])
        self.assertEqual(main.invoke("arena_overview", {}, context=ctx), before)
        self.assertEqual(self.call("arena_overview"), before)
        batch["suites"][0]["name"] = self.call("suite_list")["suites"][0]["name"]
        match["suite_name"] = batch["suites"][0]["name"]
        original = self.call("suite_list")
        self.assertFalse(main.invoke("batch_import", batch, data_dir=self.tmp_path)["ok"])
        self.assertEqual(self.call("suite_list"), original)
        self.assertEqual(self.call("arena_overview"), before)

    def test_vote_cannot_make_matchup_unpageable(self):
        sid = self.call("suite_save", name="Large", prompt="x")["suite"]["id"]
        side = dict(model="A", response="\x01" * 2700, local=True, tps=1, latency_ms=1)
        m = self.call("matchup_record", suite_id=sid, a=side, b=dict(side, model="B"))["matchup"]
        args = dict(matchup_id=m["id"], vote="tie", note="x")
        revealed = dict(m, blind=False, vote="tie", a=side, b=dict(side, model="B"), note="")
        room = 34500 - len(tools.encode(dict(ok=True, matchup=revealed)))
        args["note"] = "\x01" * (room // 6) + "x" * (room % 6)
        self.assertLessEqual(len(args["note"]), 500)
        result = main.invoke("matchup_vote", args, data_dir=self.tmp_path)
        self.assertIn("note", result["error"]["message"])
        self.call("matchup_vote", matchup_id=m["id"], vote="tie", note="short")
        self.assertEqual(self.call("matchup_list", offset=1)["matchups"][0]["note"], "short")

    def test_storage_rejects_linked_database_and_sidecars(self):
        for suffix in ("", "-wal", "-shm", "-journal"):
            name = "arena.sqlite3" + suffix
            with patch.object(Path, "is_symlink", lambda p: p.name == name):
                for ro in (True, False):
                    with self.assertRaises(OSError):
                        store.connect(self.tmp_path, read_only=ro)

    def test_matrix_ignores_non_array_rubric_json(self):
        self.call("arena_overview")
        with closing(sqlite3.connect(self.tmp_path / "arena.sqlite3")) as db, db:
            db.execute("UPDATE matches SET rubric_tags='null' WHERE id=1")
            db.execute("""UPDATE matches SET rubric_tags='"code"' WHERE id=2""")
        self.assertEqual(self.call("head_to_head", rubric_tag="code")["total"], 0)

    @unittest.skipUnless(shutil.which("node"), "Node is required for UI checks")
    def test_matrix_pages_and_vote_controls(self):
        subprocess.run(["node", "tests/arena_ui.cjs"], cwd=ROOT, check=True, timeout=10)

    def test_ui_csp_and_v020_features(self):
        html = (ROOT / "ui" / "index.html").read_text("utf8")
        js = (ROOT / "ui" / "app.js").read_text("utf8")
        css = (ROOT / "ui" / "styles.css").read_text("utf8")
        self.assertIn("Content-Security-Policy", html)
        self.assertNotRegex(html, r"\bstyle\s*=")
        self.assertNotRegex(html, r"\bon[a-z]+\s*=")
        self.assertNotIn("innerHTML", js)
        self.assertIn("Head-to-Head Matrix", html)
        self.assertIn("suite-filter", html)
        self.assertIn("head_to_head", js)
        self.assertIn("batch_import", js)
        self.assertIn("rubric_tags", js)
        self.assertIn("tabular-nums", css)


if __name__ == "__main__":
    unittest.main()
