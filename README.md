<div align="center">
  <a href="https://agentrocko.com/">
    <img src="docs/assets/hero.png" alt="Rocko Model Arena — Official Agent Rocko App" width="100%" />
  </a>

  <h1>Rocko Model Arena</h1>

  <p><strong>Zero-dependency blind side-by-side AI evaluation lab for Agent Rocko — shuffled response cards with unique-word diff highlights, deterministic local Elo leaderboards, latency &amp; tok/s tracking, and 1-click Markdown/JSON scorecard exports.</strong></p>

  <p>
    <a href="https://github.com/aivrar/rocko-model-arena/releases/latest"><img src="https://img.shields.io/github/v/release/aivrar/rocko-model-arena?style=flat-square&color=3159ff" alt="Latest Release" /></a>
    <a href="https://github.com/aivrar/AgentRocko"><img src="https://img.shields.io/badge/Agent%20Rocko-App%20v1.5-3159ff?style=flat-square" alt="Agent Rocko App" /></a>
    <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-22c55e?style=flat-square" alt="MIT License" /></a>
    <a href="https://github.com/aivrar/rocko-model-arena/wiki"><img src="https://img.shields.io/badge/docs-Wiki-0ea5e9?style=flat-square" alt="App Wiki" /></a>
  </p>

  <p>
    <a href="https://github.com/aivrar/AgentRocko"><strong>Agent Rocko Hub</strong></a> ·
    <a href="https://agentrocko.com/"><strong>Website</strong></a> ·
    <a href="https://agentrocko.com/manual/"><strong>User Manual</strong></a> ·
    <a href="https://github.com/aivrar/rocko-model-arena/wiki"><strong>App Wiki</strong></a> ·
    <a href="https://github.com/aivrar/rocko-model-arena/releases"><strong>Releases (<code>v0.2.1</code>)</strong></a> ·
    <a href="https://agentrocko.com/projects/#rocko-apps"><strong>All 22 Rocko Apps</strong></a>
  </p>
</div>

---

A zero-dependency Rocko Canvas app for comparing two saved model responses. Python 3.11+ and SQLite 3.35+ via the standard library (`requirements: []`). No third-party package installation, GPU, network or model credentials required at runtime.

Open the root manifest in Rocko and launch the Canvas view. The first normal call initializes a private `arena.sqlite3` in the app data directory. Four fictional starter comparisons demonstrate the workflow. Their metrics and judgments are illustrative. Delete them individually for a clean experiment. Emptying the arena preserves suites and does not restore the samples.

1. In **Prompt Suites & New Run**, save a named prompt. Collect outputs separately, strip identifying text and enter both responses and measured metrics.
2. Judge shuffled cards in **Blind Arena**. Highlighting marks whitespace-delimited words absent from the other card. Vote once to reveal identities. Text itself can still give away authorship.
3. Inspect **Elo Leaderboard** or export a scorecard. Each model starts at 1500. In vote order, add 32 times actual minus expected score using a 400-point logistic scale. A tie scores 0.5. Ratings replay from surviving votes on each read.
4. Download Markdown or JSON, or copy the preview if the host disables downloads.

The local badge reflects supplied metadata and assumes zero provider fees. Database contents are plain text. Limit access to the data directory. Blind presentation is for judging, not access control.

## Install in Agent Rocko

1. Download or launch [**Agent Rocko**](https://github.com/aivrar/AgentRocko/releases/latest) ([agentrocko.com](https://agentrocko.com/)).
2. Open **Apps → Discover**, search `rocko-model-arena` (or `topic:agent-rocko-app`), and click **Install**.
3. Click **Open in Canvas** to run blind A/B comparisons manually or co-driven with agents.

## Agent Tools Exposed

`arena_overview`, `suite_list`, `suite_save`, `matchup_list`, `matchup_record`, `matchup_vote`, `matchup_delete`, `leaderboard_get`, `scorecard_export`, `head_to_head`, `batch_import`. See [docs/SKILL.md](docs/SKILL.md) and the [App Wiki](https://github.com/aivrar/rocko-model-arena/wiki) for full usage details.

## Offline CLI

    echo '{"request_id":"demo","tool":"arena_overview","arguments":{}}' | python src/main.py --data-dir /tmp/arena-demo

Use a disposable directory for experiments. The CLI accepts JSON or NDJSON up to 4 MiB, with a 36,000-byte response limit per request. See [tool guide](docs/SKILL.md) for paging and examples. Suite prompts allow 2000 characters and responses 7000 each, subject to combined encoded size.

## Tests

Run all nine cases offline from the repository root with the Python standard library.

    python -m unittest discover -s tests -p test_model_arena.py -v

CI runs unittest on Python 3.11 and 3.14, then installs pytest 9 and repeats the suite. For an offline runner, provision pytest and its dependencies in the test image before isolation. Verify with `python -m pytest --version` using the same interpreter as the test command. If this reports `No module named pytest`, Python exits before loading any project tests.

    python -m pytest -q tests/test_model_arena.py

---

## Part of the Agent Rocko Ecosystem

This app is built for [**Agent Rocko**](https://github.com/aivrar/AgentRocko) — an open-source, MIT-licensed local-first multi-agent AI desktop workspace for Windows and Linux. Browse all 22 official apps in [**Rocko App Manager**](https://github.com/aivrar/rocko-app-manager) or install directly from **Apps → Discover** (`topic:agent-rocko-app`) and **Work → Role Packs** (`topic:agent-rocko-skill`).

> **Explore more:** [agentrocko.com](https://agentrocko.com/) · [User Manual](https://agentrocko.com/manual/) · [All Projects](https://agentrocko.com/projects/) · [Rocko Apps Guide](https://github.com/aivrar/AgentRocko/wiki/Rocko-Apps) · [Role & Skill Packs Guide](https://github.com/aivrar/AgentRocko/wiki/Role-and-Skill-Packs)

## License

MIT © 2026 aivrar — see [LICENSE](LICENSE).
