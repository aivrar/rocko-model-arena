---
name: rocko-model-arena
description: "Co-drive offline blind A/B AI evaluations with rubric tags, Elo + 95% Wilson CI leaderboards, head-to-head matrices, atomic batch import, and Markdown/JSON scorecards."
---

# Rocko Model Arena — Agent Co-Drive Skill (`rocko-model-arena`)

This operational skill teaches any Agent Rocko role (Master Rocko, orchestrators, workers, and reviewers) how to co-drive **`rocko-model-arena`** (`v0.2.0`) alongside a human evaluator in the Canvas UI.

## Core Rules: Preserve Blind Integrity & Drive via Typed Tools

1. **Never fabricate human preference votes.** Record candidate responses with `matchup_record` or `batch_import`, present the shuffled blind cards (`a` and `b`) to the human, and cast `matchup_vote` **only** after the human explicitly chooses a verdict (`a`, `b`, or `tie`) and optional rubric criteria.
2. **Strip authorship leaks before recording.** Remove model self-identifications ("As an AI built by..."), provider headers, and formatting signatures from `response` text before calling `matchup_record` or `batch_import`.
3. **All storage is private local SQLite (`arena.sqlite3`).** Zero network calls, zero third-party packages, and zero credentials are used. Read-only fresh installs serve a deterministic in-memory 4-matchup starter preview without touching disk.
4. **Stay inside closed schemas and bridge budgets.** Every tool accepts a closed JSON object (`additionalProperties: false`) and caps responses under 34,500 bytes (host limit 36,000 bytes). Paginate list/matrix/export tools using zero-based `offset`.

## Tool Side-Effect Matrix

| Tool | Permissions | Read-Only | SQLite Tables Touched | Blind / Rating Impact | Paging / Cap |
| --- | --- | --- | --- | --- | --- |
| `arena_overview` | `data.read` | Yes | Reads `suites`, `matches` | None | Single object |
| `suite_list` | `data.read` | Yes | Reads `suites` | None | `offset`, <= 50/page |
| `suite_save` | `data.read`, `data.write` | No | Upserts `suites` by unique `name` | Future runs only (existing matchups keep snapshot prompt) | Single suite |
| `matchup_list` | `data.read` | Yes | Reads `matches` | Hides model/metrics while `blind: true` | `offset`, <= 50/page |
| `matchup_record` | `data.read`, `data.write` | No | Inserts `matches` (random A/B shuffle) | Adds 1 blind matchup; no Elo change until voted | Revealed JSON <= 33 KB |
| `matchup_vote` | `data.read`, `data.write` | No | Updates `matches` (`vote`, `rubric_tags`, `note`, `sequence`) | **Final & irreversible**; reveals both models and updates Elo + H2H | Single matchup |
| `matchup_delete` | `data.read`, `data.write` | No | Deletes row from `matches` | Permanently removes matchup; Elo & H2H replay without it | Single ID |
| `leaderboard_get` | `data.read` | Yes | Reads voted `matches` | Replays Elo (`1500`, `K=32`), 95% Wilson CI, efficiency score | `offset`, <= 50/page |
| `scorecard_export` | `data.read` | Yes | Reads voted `matches` | Exports Markdown table or JSON array matching `leaderboard_get` | `offset`, <= 50/page |
| `head_to_head` | `data.read` | Yes | Reads voted `matches` | Pairwise W/L/T matrix; optional `model` & `rubric_tag` filters | `offset`, <= 50/page |
| `batch_import` | `data.read`, `data.write` | No | Atomic upsert `suites` + shuffled insert `matches` | Adds up to 100 blind items in one transaction (all-or-nothing) | `len(suites)+len(matchups) <= 100` |

## Recommended Co-Drive Workflow

1. **Inspect Arena State**
   - Call `arena_overview` `{}` to check counts of `suites`, `matchups`, `voted`, and `blind`.
   - Call `suite_list` `{}` to reuse existing evaluation prompts before creating duplicates.

2. **Author Prompt Suites or Batch-Import an Eval Bundle**
   - For a single prompt: call `suite_save` with `name` (`<= 80` chars) and `prompt` (`<= 2000` chars).
   - For multi-prompt benchmark runs: call `batch_import` with `suites` and/or `matchups` (combined count `<= 100`). Matchups in the same batch may reference suites created earlier in the same call via `suite_name`. Every imported matchup is cryptographically shuffled (`secrets.randbits(1)`) and enters the Blind Arena unvoted.
   - Supply measured `tps`, `latency_ms`, `local`, and optional `family` + `cost_per_1k_tok` metadata accurately — the arena does not execute models itself.

3. **Present Blind Cards & Collect Human Verdict**
   - Call `matchup_list` `{}` (unvoted blind matchups always sort first).
   - Present `a.response` and `b.response` to the human without guessing authorship. In the Canvas UI, the human can toggle unique-word diff highlights, click rubric pills (`accuracy`, `reasoning`, `code`, `clarity`, `concise`, `style`), add a note, and vote with keyboard shortcuts (`1` Vote A, `2` Vote B, `T` Tie).
   - When the human confirms their choice in chat, call `matchup_vote` with `matchup_id`, `vote`, optional `rubric_tags`, and optional `note`.

4. **Analyze Rankings, Confidence Intervals & Head-to-Head Matchups**
   - Call `leaderboard_get` `{}` to inspect Elo, `games`, `wins`, `losses`, `ties`, `win_rate`, 95% Wilson CI (`ci_low`, `ci_high`), mean `tps`, mean `latency_ms`, `efficiency_score` (`mean_tps / max(0.05, mean_latency_ms / 1000)`), `local`, and optional `family`/`cost_per_1k_tok`.
   - Do not declare a winner statistically significant when 95% Wilson CIs overlap heavily on low `games` counts; collect more blind runs first.
   - Call `head_to_head` `{}` (or filter by `model` or `rubric_tag`, e.g. `{"rubric_tag": "code"}`) to spot pairwise dominance or rubric-specific strengths (e.g. a local model beating a frontier model on `concise` or `code` despite lower aggregate Elo).

5. **Export & Share Reproducible Scorecards**
   - Call `scorecard_export` with `{"format": "markdown"}` or `{"format": "json"}`, paging with `offset` until `offset >= total`.
   - Only call `matchup_delete` when the user explicitly requests removing a corrupted or starter matchup.

## Role-Specific Guidance

- **Orchestrators:** Use `arena_overview`, `leaderboard_get`, and `head_to_head` to plan which model pairs lack coverage (high CI width or zero pairwise games). Delegate response collection to workers, then queue blind matchups atomically via `batch_import` for human review.
- **Workers:** Collect outputs cleanly, strip model signatures, attach truthful `tps`, `latency_ms`, `local`, `family`, and `cost_per_1k_tok`, and record matchups with `matchup_record` or `batch_import`. Never call `matchup_vote` or `matchup_delete` autonomously without explicit human approval.
- **Reviewers:** Strictly read-only inspection is fully supported using `arena_overview`, `suite_list`, `matchup_list`, `leaderboard_get`, `head_to_head`, and `scorecard_export` (all `data.read` only; safe in `read_only: true` sessions). Audit sample sizes (`games`), Wilson CI overlap (`ci_low`–`ci_high`), case-folded model naming consistency, and rubric-tag breakdowns before approving model selection decisions.

## Distilled Engineering Lessons

- **Bridge Envelope Budget:** Pagination must budget the **entire** serialized response envelope `{"ok": true, "total": ..., ...}` under 34,500 bytes (not only the inner array), or boundary payloads around 34,495 bytes will trigger host truncation errors.
- **Case-Insensitive Model Aggregation:** Replay Elo and head-to-head stats keyed by `model.strip().casefold()` while preserving the first-seen display casing so mixed-case entries never split a model across duplicate 1500 baselines.
- **Backward-Compatible SQLite Migrations:** Bump `PRAGMA user_version` with idempotent `ALTER TABLE` guards for existing `v1` databases, and guard column reads in `public()` and `head_to_head()` so `read_only=True` sessions can still inspect unmigrated `v1` SQLite files cleanly.
- **Zero-Inline CSP Discipline:** Keep the Canvas UI strictly CSP-clean (`script-src 'self'; style-src 'self'`), build all DOM nodes with `textContent` (never `innerHTML`), and ignore keyboard vote shortcuts while focus is inside form inputs or on non-blind matchups.

## Tool Reference

Every tool accepts one closed JSON object (`additionalProperties: false`). Optional keys are marked with `?` (omit `?` on the wire). Paged tools accept zero-based `offset`; increment `offset` by returned item count (or `count` on export) until reaching `total`.

## arena_overview
Pass `{}` for counts of `suites`, `matchups`, `voted`, and `blind`.

## suite_list
Pass `{offset?: integer 0..1000000000}` for saved prompt suites (`id`, `name`, `prompt`), newest IDs first.

## suite_save
Pass `{name: string <= 80, prompt: string <= 2000}`. Saving an existing `name` updates its prompt for future runs without altering historical matchup prompts. Returns `suite`.

## matchup_list
Pass `{offset?: integer 0..1000000000}` for matchups sorted with unvoted blind matchups first. While `blind: true`, `a` and `b` expose only `response`. Once voted, full model metadata, `vote`, optional `rubric_tags`, and optional `note` are returned.

## matchup_record
Pass `{suite_id: integer >= 1, a: RunSide, b: RunSide}` where each `RunSide` is:
```json
{"model":"Model Name","response":"Sanitized answer","local":true,"tps":76,"latency_ms":118,"family":"Qwen4","cost_per_1k_tok":0}
```
`family` (`<= 60` chars) and `cost_per_1k_tok` (`0..1000`) are optional. Both models must differ case-insensitively. Returns the cryptographically shuffled blind `matchup`.

## matchup_vote
Pass `{matchup_id: integer >= 1, vote: "a"|"b"|"tie", rubric_tags?: ["accuracy"|"reasoning"|"code"|"clarity"|"concise"|"style"] <= 6, note?: string <= 500}`. Only valid once per matchup. Reveals both sides and commits the vote into chronological Elo and head-to-head replay order.

## matchup_delete
Only on explicit user request, pass `{matchup_id: integer >= 1}`. Permanently removes the matchup; future Elo and head-to-head calculations replay without it.

## leaderboard_get
Pass `{offset?: integer 0..1000000000}` for models ranked by descending Elo (`1500` start, `K=32`), including `games`, `wins`, `losses`, `ties`, `win_rate`, 95% Wilson CI (`ci_low`, `ci_high`), mean `tps`, mean `latency_ms`, `efficiency_score`, `local`, and optional `family` and mean `cost_per_1k_tok`.

## scorecard_export
Pass `{format?: "markdown"|"json", offset?: integer 0..1000000000}` (default `"markdown"`). Returns `format`, `content`, `count`, and `total`. JSON pages contain leaderboard entry arrays; Markdown pages render a 4-line header followed by ranked rows.

## head_to_head
Pass `{model?: string <= 100, rubric_tag?: "accuracy"|"reasoning"|"code"|"clarity"|"concise"|"style", offset?: integer 0..1000000000}`. Returns `models`, pairwise `pairs` (`model_a`, `model_b`, `games`, `a_wins`, `b_wins`, `ties`, `a_win_rate`), `total`, and `total_matchups`. When `model` is specified, pairs are oriented with that model as `model_a`.

## batch_import
Pass `{suites?: [{name, prompt}], matchups?: [{suite_id?, suite_name?, a: RunSide, b: RunSide}]}` with `1 <= len(suites) + len(matchups) <= 100`. Executes atomically: upserts `suites` first, resolves each matchup by `suite_id` or `suite_name` (including newly imported suites), shuffles `a`/`b` blindly, and returns `suites_imported`, `matchups_imported`, `suite_ids`, and `matchup_ids`. Any validation error rolls back the entire batch.
