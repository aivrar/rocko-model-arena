# Rocko Model Arena

A zero-dependency Rocko Canvas app for comparing two saved model responses. Python 3.11+ and SQLite 3.35+ via the standard library (`requirements: []`). No third-party package installation, GPU, network or model credentials required at runtime.

Open the root manifest in Rocko and launch the Canvas view. The first normal call initializes a private arena.sqlite3 in the app data directory. Four fictional starter comparisons demonstrate the workflow. Their metrics and judgments are illustrative. Delete them individually for a clean experiment. Emptying the arena preserves suites and does not restore the samples.

1. In Prompt Suites & New Run, save a named prompt. Collect outputs separately, strip identifying text and enter both responses and measured metrics.
2. Judge shuffled cards in Blind Arena. Highlighting marks whitespace-delimited words absent from the other card. Vote once to reveal identities. Text itself can still give away authorship.
3. Inspect Elo Leaderboard or export a scorecard. Each model starts at 1500. In vote order, add 32 times actual minus expected score using a 400-point logistic scale. A tie scores 0.5. Ratings replay from surviving votes on each read.
4. Download Markdown or JSON, or copy the preview if the host disables downloads.

The local badge reflects supplied metadata and assumes zero provider fees. Database contents are plain text. Limit access to the data directory. Blind presentation is for judging, not access control.

## Offline CLI

    echo '{"request_id":"demo","tool":"arena_overview","arguments":{}}' | python src/main.py --data-dir /tmp/arena-demo

Use a disposable directory for experiments. The CLI accepts JSON or NDJSON up to 4 MiB, with a 36,000-byte response limit per request. See [tool guide](docs/SKILL.md) for paging and examples. Suite prompts allow 2000 characters and responses 7000 each, subject to combined encoded size.

## Tests

Run all nine cases offline from the repository root with the Python standard library.

    python -m unittest discover -s tests -p test_model_arena.py -v

CI runs unittest on Python 3.11 and 3.14, then installs pytest 9 and repeats the suite. For an offline runner, provision pytest and its dependencies in the test image before isolation. Verify with `python -m pytest --version` using the same interpreter as the test command. If this reports `No module named pytest`, Python exits before loading any project tests.

    python -m pytest -q tests/test_model_arena.py

MIT © 2026 aivrar
