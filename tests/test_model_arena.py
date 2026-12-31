import json
import re
import subprocess
import sys
from pathlib import Path
from contextlib import closing

import unittest
from tempfile import TemporaryDirectory

from src import main, store

ROOT = Path(__file__).resolve().parents[1]


class TestArena(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.tmp_path = Path(directory.name)

    def call(self, tool, **args):
        result = main.invoke(tool, args, data_dir=self.tmp_path)
        self.assertTrue(result["ok"], result)
        return result

    def test_contract(self):
        manifest = json.loads((ROOT / "rocko-app.json").read_text())
        assert manifest["schema_version"] == 1
        assert manifest["tier"] == 2
        assert manifest["isolate_from_shared"] is True
        assert manifest["permissions"] == ["data.read", "data.write"]
        assert manifest["python"] == dict(version="3.14.7", entrypoint="src/main.py", requirements=[], allow_source_builds=False)
        assert len(manifest["description"]) <= 160
        names = set()

        def check(schema):
            if schema["type"] == "object":
                assert schema["additionalProperties"] is False
                for child in schema["properties"].values():
                    check(child)

        for tool in manifest["tools"]:
            check(tool["input_schema"])
            names.add(tool["name"])
        assert len(names) == len(manifest["tools"]) == 11
        assert names == set(re.findall(r"^## (\w+)$", (ROOT / "docs/SKILL.md").read_text("utf8"), re.M))
        assert names == set(main.TOOLS)

    def test_seed(self):
        call, tmp_path = self.call, self.tmp_path
        assert call("arena_overview") == dict(ok=True, suites=4, matchups=4, voted=3, blind=1)
        with closing(store.connect(tmp_path)) as db:
            for key, expected in [("busy_timeout", 30000), ("foreign_keys", 1), ("journal_mode", "wal")]:
                assert db.execute("PRAGMA " + key).fetchone()[0] == expected
        board = call("leaderboard_get")["leaderboard"]
        assert [r["elo"] for r in board] == [1516, 1516, 1500, 1500, 1484, 1484]
        assert len({r["model"] for r in board}) == 6
        m = call("matchup_list")["matchups"][0]
        assert m["blind"] and set(m["a"]) == set(m["b"]) == {"response"}
        result = call("matchup_vote", matchup_id=m["id"], vote="b")["matchup"]
        assert not result["blind"] and result["b"]["model"]
        assert not main.invoke("matchup_vote", dict(matchup_id=m["id"], vote="a"), data_dir=tmp_path)["ok"]
        assert call("leaderboard_get")["leaderboard"] != board
        call("matchup_delete", matchup_id=m["id"])
        assert call("leaderboard_get")["leaderboard"] == board
        for mid in range(1, 4):
            call("matchup_delete", matchup_id=mid)
        assert call("arena_overview")["matchups"] == 0
        assert call("leaderboard_get")["leaderboard"] == []

    def test_run(self):
        call = self.call
        sid = call("suite_save", name="Test", prompt="Original")["suite"]["id"]
        side = dict(model="Alpha", response="a", local=True, tps=32, latency_ms=98)
        m = call("matchup_record", suite_id=sid, a=side, b=dict(side, model="Beta", response="b"))["matchup"]
        assert "Alpha" not in str(m) and "Beta" not in str(m)
        call("suite_save", name="Test", prompt="Updated")
        assert call("suite_list")["suites"][0]["prompt"] == "Updated"
        voted = call("matchup_vote", matchup_id=m["id"], vote="tie")["matchup"]
        assert voted["prompt"] == "Original"
        assert voted["a"]["response"] == m["a"]["response"]
        board = call("leaderboard_get")["leaderboard"]
        assert json.loads(call("scorecard_export", format="json")["content"]) == board
        md = call("scorecard_export", format="markdown")["content"]
        assert "| Alpha | 1500" in md and "$0.00 Local" in md

    def check_invalid_vote(self, args):
        result = main.invoke("matchup_vote", args, data_dir=self.tmp_path)
        self.assertFalse(result["ok"], result)

    def test_boolean_id(self):
        self.check_invalid_vote(dict(matchup_id=True, vote="tie"))

    def test_unknown_vote(self):
        self.check_invalid_vote(dict(matchup_id=4, vote="x"))

    def test_extra_property(self):
        self.check_invalid_vote(dict(matchup_id=4, vote="a", extra=0))

    def test_missing_fields(self):
        self.check_invalid_vote({})

    def test_string_id(self):
        self.check_invalid_vote(dict(matchup_id="4", vote="b"))

    def test_read_only_fresh_install_preview(self):
        res = main.invoke("arena_overview", {}, context={"data_dir": str(self.tmp_path), "read_only": True})
        assert res == dict(ok=True, suites=4, matchups=4, voted=3, blind=1)
        assert not (self.tmp_path / "arena.sqlite3").exists()

    def test_cli(self):
        call, tmp_path = self.call, self.tmp_path
        for n in range(10):
            call("suite_save", name=str(n), prompt="🌊"*2000)
        requests = [dict(request_id="r", tool="suite_list", data_dir=str(tmp_path/"ignored")),
                    dict(name="arena_overview", input={})]
        result = subprocess.run([sys.executable, str(ROOT/"src/main.py"), "--data-dir", str(tmp_path)],
                                input="\n".join(map(json.dumps, requests)).encode(),
                                capture_output=True, timeout=15, check=True)
        lines = result.stdout.splitlines(keepends=True)
        assert max(map(len, lines)) <= 36000
        page, counts = map(json.loads, lines)
        assert page["request_id"] == "r"
        assert 0 < len(page["result"]["suites"]) < counts["suites"] == 14
        assert not (tmp_path/"ignored").exists()
