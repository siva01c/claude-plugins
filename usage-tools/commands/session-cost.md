---
description: Tokens and API-equivalent cost of this session, split into the main agent and every subagent
---

Run `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/session_usage.py" report` and show its line to the
user as printed. If the user asked for more than the current session (a week, a month), run
`python3 "${CLAUDE_PLUGIN_ROOT}/scripts/session_usage.py" summary --days <N>` instead. If the
report says a model has no price, say which one and that its cost is counted as 0.
