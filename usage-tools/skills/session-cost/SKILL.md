---
name: session-cost
description: >
  Use this skill when the user asks what a Claude Code session, task or subagent cost —
  "how many tokens did this use", "what did that cost", "cost per subagent", "how much did
  this week cost", "add the cost to the handoff note". It reports tokens and API-equivalent USD
  of the current session split into the main agent and every subagent, and totals from the
  ledger the usage-tools hooks keep.
---

# Session cost

The usage-tools hooks read every session's transcript and each subagent's transcript
(`agent-*.jsonl` under `<session>/subagents/`), price every message from
`scripts/model-prices.json` (fast mode and long prompts have their own rates) and append one line
per day, agent, model and speed to a ledger. Tokens are exact; the price is the API list
price, so on a subscription it is a yardstick for comparing work, not an invoice.

## The current session

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/session_usage.py" report
```

One line: the total, then the split per agent, for example
`Cost (API-equivalent): 2.41 USD, 10.25M tokens — main 1.90 USD / 8.1M; subagent:Explore ×2 0.51 USD / 2.1M`.
`--json` returns every row (agent, model, token kinds, cost). The command finds the transcript
through `CLAUDE_CODE_SESSION_ID`; pass `--session <id>` or `--transcript <path>` otherwise.

Put this line into a handoff note, a PR description or a work log when the user wants the cost
of a task. Quote it as printed: the numbers are the report's, not an estimate of yours.

## Over time

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/session_usage.py" summary --days 7
```

Cost and tokens per day and per agent over the last N days of the ledger
(`${CLAUDE_USAGE_DIR:-${CLAUDE_CONFIG_DIR:-~/.claude}/usage-tools}/ledger.jsonl`).

## Reading the numbers

- **Cache reads dominate a long session** in tokens, and are cheap per token; cost is the number
  to compare, tokens only say how much context was re-read.
- **A subagent is its own line**, keyed by its type (`subagent:Explore`) and id. A subagent
  running on a cheaper model shows that model's price.
- **`no price for <model>`** means the model is missing from `model-prices.json`: its tokens are
  counted, its cost is 0. Add it, or point `CLAUDE_USAGE_PRICES` at your own copy. A price added
  later applies to usage recorded after it; lines already in the ledger keep the cost they were
  written with.
- **`summary` days are UTC days**, so work done just after local midnight may sit on the day before.
- **A session in progress is partial**: the report reads the transcript as it is now.
- The ledger records a message once, even when a session is resumed or forked; the report always
  counts the whole transcript of the session it is asked about. Every ledger line has an `id`; a
  line written twice (a hook killed half way, a Loki push whose answer was lost) has the same id
  both times, and `summary` counts it once. Anyone reading the ledger or Loki directly should
  drop repeated ids too.
- **`SessionEnd` is best effort**: Claude Code may give it little time while it shuts down, so it
  only tries briefly, and whatever it missed is recorded by the next `SessionStart`.
- **`project`** is the base name of the project root (`CLAUDE_PROJECT_DIR`), not of the directory
  the session `cd`-ed into.

## Settings

| Variable | Meaning |
|---|---|
| `CLAUDE_USAGE_DIR` | state directory (default `${CLAUDE_CONFIG_DIR:-~/.claude}/usage-tools`) |
| `CLAUDE_USAGE_PRICES` | your own price file instead of the plugin's |
| `CLAUDE_USAGE_LOKI_URL` | also push every ledger line to Loki (`event_type=agent_usage`); unset = ledger only |
| `CLAUDE_USAGE_INTERVAL_S` | seconds between two `Stop` recordings (default 120) |
