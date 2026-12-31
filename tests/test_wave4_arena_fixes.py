import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from src import main, tools

ROOT = Path(__file__).resolve().parents[1]


class TestWave4ArenaFixes(unittest.TestCase):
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

    def test_page_accounts_for_full_envelope_at_34495_byte_boundary(self):
        # Craft rows whose inner render(rows) is exactly 34,495 bytes (<= 34,500),
        # while the full dispatch_tool envelope {"ok": True, "total": total, ...}
        # exceeds 34,500 bytes by the ~22-byte envelope overhead.
        total = 50
        item_a = {"id": 1, "text": "a" * 30000}
        base_render = lambda items: {"items": items}
        filler_len = 34495 - len(tools.encode(base_render([item_a, {"id": 2, "text": ""}])))
        self.assertGreater(filler_len, 0)
        item_b = {"id": 2, "text": "b" * filler_len}
        rows = [item_a, item_b]

        self.assertEqual(len(tools.encode(base_render(rows))), 34495)
        self.assertGreater(
            len(tools.encode({"ok": True, "total": total, **base_render(rows)})),
            34500,
        )

        paged = tools.page(list(rows), total, base_render)
        full_envelope = {"ok": True, **paged}
        self.assertLessEqual(len(tools.encode(full_envelope)), 34500)
        self.assertEqual(paged["total"], total)
        self.assertEqual(paged["items"], [item_a])

    def test_suite_list_dispatch_survives_34495_byte_inner_payload_boundary(self):
        # Seed suites so that without envelope accounting, suite_list's inner
        # {"suites": [...]} payload lands at exactly 34,495 bytes (inside the
        # 22-byte window where dispatch_tool previously raised
        # "Result exceeds bridge budget.").
        starter = self.call("suite_list")
        rows = list(starter["suites"])
        i = 0
        while True:
            name = f"s{i:02d}"
            candidate = {"id": 5 + i, "name": name, "prompt": "x" * 1900}
            inner_size = len(tools.encode({"suites": [candidate] + rows}))
            if inner_size >= 34495:
                break
            res = self.call("suite_save", name=name, prompt="x" * 1900)
            rows.insert(0, res["suite"])
            i += 1

        # Add final calibrated suite so inner {"suites": rows} is exactly 34,495 bytes.
        final_name = f"s{i:02d}"
        empty_candidate = {"id": 5 + i, "name": final_name, "prompt": ""}
        remaining = 34495 - len(tools.encode({"suites": [empty_candidate] + rows}))
        self.assertGreater(remaining, 0)
        self.assertLessEqual(remaining, 2000)
        res = self.call("suite_save", name=final_name, prompt="z" * remaining)
        rows.insert(0, res["suite"])

        self.assertEqual(len(tools.encode({"suites": rows})), 34495)
        self.assertGreater(
            len(tools.encode({"ok": True, "total": len(rows), "suites": rows})),
            34500,
        )

        # Dispatching suite_list must succeed within the 34,500-byte budget
        # and paginate cleanly to return every suite.
        collected = []
        off = 0
        while True:
            resp = self.call("suite_list", offset=off)
            self.assertLessEqual(len(tools.encode(resp)), 34500)
            self.assertGreater(len(resp["suites"]), 0)
            collected.extend(resp["suites"])
            off += len(resp["suites"])
            if off >= resp["total"]:
                break

        self.assertEqual(len(collected), len(rows))
        self.assertEqual([s["id"] for s in collected], [s["id"] for s in rows])

    def test_leaderboard_aggregates_model_names_case_insensitively(self):
        self.clear_starter_matches()
        sid = self.call("suite_save", name="Case Suite", prompt="Compare two answers")["suite"]["id"]

        def record_and_vote(model_a, model_b, winner, *, local_a=True, tps_a=100, lat_a=200):
            side_a = dict(model=model_a, response="resp-first", local=local_a, tps=tps_a, latency_ms=lat_a)
            side_b = dict(model=model_b, response="resp-second", local=True, tps=50, latency_ms=400)
            matchup = self.call("matchup_record", suite_id=sid, a=side_a, b=side_b)["matchup"]
            if winner == "tie":
                vote = "tie"
            elif winner == "first":
                vote = "a" if matchup["a"]["response"] == "resp-first" else "b"
            else:
                vote = "b" if matchup["a"]["response"] == "resp-first" else "a"
            return self.call("matchup_vote", matchup_id=matchup["id"], vote=vote)["matchup"]

        # Three matches with mixed casing for the same two models:
        # 1) Alpha-One beats Beta-Two (both local)
        # 2) alpha-one beats BETA-TWO (alpha-one remote -> local should become False)
        # 3) ALPHA-ONE ties beta-two
        record_and_vote("Alpha-One", "Beta-Two", "first", local_a=True, tps_a=90, lat_a=150)
        record_and_vote("alpha-one", "BETA-TWO", "first", local_a=False, tps_a=120, lat_a=210)
        record_and_vote("ALPHA-ONE", "beta-two", "tie", local_a=True, tps_a=150, lat_a=240)

        # Verify matchup_record still rejects same-model case variants.
        dup = main.invoke(
            "matchup_record",
            {
                "suite_id": sid,
                "a": dict(model="Alpha-One", response="a", local=True, tps=10, latency_ms=10),
                "b": dict(model="alpha-one", response="b", local=True, tps=10, latency_ms=10),
            },
            data_dir=self.tmp_path,
        )
        self.assertFalse(dup["ok"])

        board = self.call("leaderboard_get")["leaderboard"]
        self.assertEqual(len(board), 2)

        # First-seen display casing is preserved.
        by_name = {entry["model"]: entry for entry in board}
        self.assertEqual(set(by_name), {"Alpha-One", "Beta-Two"})

        # Exact sequential Elo replay across all 3 games (not split across 1500 baselines).
        elo_a, elo_b = 1500.0, 1500.0
        for score in (1.0, 1.0, 0.5):
            expected = 1 / (1 + 10 ** ((elo_b - elo_a) / 400))
            delta = 32 * (score - expected)
            elo_a += delta
            elo_b -= delta

        alpha = by_name["Alpha-One"]
        beta = by_name["Beta-Two"]
        self.assertEqual(alpha["games"], 3)
        self.assertEqual(alpha["wins"], 2)
        self.assertEqual(alpha["ties"], 1)
        self.assertEqual(alpha["local"], False)
        self.assertEqual(alpha["tps"], 120.0)
        self.assertEqual(alpha["latency_ms"], 200.0)
        self.assertEqual(alpha["elo"], round(elo_a, 2))

        self.assertEqual(beta["games"], 3)
        self.assertEqual(beta["wins"], 0)
        self.assertEqual(beta["ties"], 1)
        self.assertEqual(beta["local"], True)
        self.assertEqual(beta["elo"], round(elo_b, 2))

        # Scorecard export reflects the unified case-insensitive entries.
        exported_json = json.loads(self.call("scorecard_export", format="json")["content"])
        self.assertEqual(exported_json, board)
        exported_md = self.call("scorecard_export", format="markdown")["content"]
        self.assertIn("| Alpha&#45;One |", exported_md)
        self.assertIn("| Beta&#45;Two |", exported_md)
        self.assertNotIn("alpha&#45;one", exported_md)
        self.assertNotIn("BETA&#45;TWO", exported_md)

    def test_version_bumped_to_0_2_1(self):
        manifest = json.loads((ROOT / "rocko-app.json").read_text("utf8"))
        self.assertEqual(manifest["version"], "0.2.1")
        html = (ROOT / "ui" / "index.html").read_text("utf8")
        self.assertIn("0.2.1", html)

    def test_nav_queues_pending_view_and_sets_aria_busy(self):
        import shutil
        import subprocess

        js = (ROOT / "ui" / "app.js").read_text("utf8")
        self.assertIn("let pendingView = null", js)
        self.assertIn("view.setAttribute('aria-busy', 'true')", js)
        self.assertIn("view.setAttribute('aria-busy', 'false')", js)
        self.assertIn("pendingView = panel", js)
        self.assertIn("const nextPanel = pendingView", js)
        node = shutil.which("node")
        if node:
            proc = subprocess.run(
                [node, str(ROOT / "tests" / "arena_ui.cjs")],
                cwd=str(ROOT),
                capture_output=True,
                text=True,
                timeout=20,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr or proc.stdout)


if __name__ == "__main__":
    unittest.main()
