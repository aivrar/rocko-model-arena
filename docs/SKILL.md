# Rocko Model Arena

Use for offline human preference evaluation. Ask for the user's verdict before voting.
Use only approved saved responses. Remove model signatures from answers before submission.
Locality and performance are supplied by the recorder.

## arena_overview
Pass {} for suites, matchups, voted and blind counts.

## suite_list
Pass {} for suites with id, name and prompt, newest IDs first.

## suite_save
Pass {"name":"Copy","prompt":"Write a short invitation."}. Same name replaces the prompt for future runs. Returns suite.

## matchup_list
Pass {} for matchups, blind first. Use the displayed a and b responses for judgment.

## matchup_record
Use an existing suite_id and two distinct models. Provide tokens per second and latency in milliseconds.
Returns a shuffled blind matchup. For example

    {"suite_id":1,"a":{"model":"One","response":"First answer","local":true,"tps":40,"latency_ms":200},"b":{"model":"Two","response":"Second answer","local":false,"tps":50,"latency_ms":310}}

## matchup_vote
Pass {"matchup_id":4,"vote":"a"} with a, b or tie in displayed order. Final vote reveals matchup metadata.

## matchup_delete
Only on explicit request, pass {"matchup_id":4}. Removes the comparison permanently. Future ratings exclude its vote.

## leaderboard_get
Pass {} for leaderboard in descending Elo, with games, wins, ties, average tps and latency_ms. Local means all judged runs for that model were marked local.

## scorecard_export
Pass {"format":"json"} or {"format":"markdown"} (default). Read content as text. JSON pages contain arrays.

Both lists, rankings and export take optional zero-based integer offset. Add returned array length (count for export) until reaching total. Each page holds up to 50 entries within the response budget. On ok=false inspect error.message.
