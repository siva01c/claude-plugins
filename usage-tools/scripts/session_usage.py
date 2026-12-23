#!/usr/bin/env python3
"""Tokens and API-equivalent cost of Claude Code sessions, per agent and subagent.

Claude Code keeps a transcript per session (`<projects>/<dir>/<session>.jsonl`, the main agent)
and one per subagent (`agent-*.jsonl` anywhere under `<session>/subagents/`, with a `.meta.json`
naming its type).
Every assistant message carries its `usage`, so tokens are exact; the price is computed from
model-prices.json (list prices: on a subscription it is a yardstick, not an invoice).

    session_usage.py hook                         SessionStart / Stop / SessionEnd hook (stdin JSON)
    session_usage.py report [--session ID | --transcript PATH] [--json]
    session_usage.py summary [--days N] [--json]  totals from the ledger, per day and agent

`hook` appends one JSON line per day, agent, model and speed to the ledger (ledger.jsonl in the state
directory). Only usage not recorded before is written: the ids of recorded messages and the usage recorded for
them are kept in seen.json (30 days) across sessions, so a resumed or forked session, whose
transcript repeats the earlier history, and a repeated hook never count twice, and a message read
while it was still being written gets the rest recorded later. Stop records at most every
CLAUDE_USAGE_INTERVAL_S seconds (default 120); SessionEnd always; SessionStart records the rest of
sessions that ended without a SessionEnd (a crash). The hook never fails a session: any problem
exits 0.

  CLAUDE_USAGE_DIR         state directory (default: ${CLAUDE_CONFIG_DIR:-~/.claude}/usage-tools)
  CLAUDE_USAGE_PRICES      path to your own price file (default: model-prices.json next to this)
  CLAUDE_USAGE_INTERVAL_S  seconds between two Stop recordings (default 120)
"""
from __future__ import annotations

import argparse
import functools
import glob
import json
import math
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

try:  # POSIX
    import fcntl
    msvcrt = None
except ImportError:  # Windows
    fcntl = None
    import msvcrt

HERE = Path(__file__).resolve().parent
PRICES_FILE = HERE / "model-prices.json"
TOKEN_KEYS = ("input_tokens", "output_tokens", "cache_read_input_tokens",
              "cache_creation_input_tokens")
ALL_KEYS = (*TOKEN_KEYS, "cache_write_1h_tokens")
DATED_RE = re.compile(r"-\d{8}$")
SEEN_TTL_S = 30 * 86400
LOCK_WAIT_S = 3.0
# SessionEnd runs while Claude Code is shutting down and may get far less than the hook's 10 s,
# so it only waits briefly for the lock; what it could not record is left to the next SessionStart.
SESSION_END_LOCK_WAIT_S = 0.5
SWEEP_BUDGET_S = 6.0  # well under the hook's 10 s timeout
STAMP_MAX_AGE_S = 7 * 86400
DEFAULT_INTERVAL_S = 120.0


def config_dir() -> Path:
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")


def state_dir() -> Path:
    return Path(os.environ.get("CLAUDE_USAGE_DIR") or config_dir() / "usage-tools")


def load_prices(path: Path | None = None) -> dict:
    path = path or Path(os.environ.get("CLAUDE_USAGE_PRICES") or PRICES_FILE)
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def price_for(model: str, prices: dict) -> dict | None:
    models = prices.get("models", {})
    return models.get(model) or models.get(DATED_RE.sub("", model))


def prompt_tokens(usage: dict) -> int:
    """The length of a message's prompt: all its input tokens, cache reads and writes included."""
    return sum(usage.get(k, 0) for k in ("input_tokens", "cache_read_input_tokens",
                                         "cache_creation_input_tokens"))


def rates_for(price: dict, usage: dict) -> dict:
    """The rates of one message: fast mode, the long-prompt tier, or the model's standard ones.

    `prompt_tokens` in the usage wins over the sum of its tokens: when only the growth of a
    message is priced, the tier still follows the whole prompt.
    """
    if usage.get("speed") == "fast" and "fast" in price:
        return price["fast"]
    tier = price.get("long_prompt")
    if tier and usage.get("prompt_tokens", prompt_tokens(usage)) > tier["over"]:
        return tier
    return price


def cost_usd(model: str, usage: dict, prices: dict) -> float | None:
    """API-equivalent cost of one message's usage, or None when the model has no price."""
    price = price_for(model, prices)
    if price is None:
        return None
    price = rates_for(price, usage)
    one_hour = usage.get("cache_write_1h_tokens", 0)
    five_min = max(usage.get("cache_creation_input_tokens", 0) - one_hour, 0)
    total = (usage.get("input_tokens", 0) * price["input"]
             + usage.get("output_tokens", 0) * price["output"]
             + usage.get("cache_read_input_tokens", 0) * price["cache_read"]
             + five_min * price["input"] * _multiplier(prices, "cache_write_5m_x")
             + one_hour * price["input"] * _multiplier(prices, "cache_write_1h_x"))
    return total * 1e-6


@functools.lru_cache(maxsize=1)
def _shipped_prices() -> dict:
    return load_prices(PRICES_FILE)


def _multiplier(prices: dict, key: str) -> float:
    """A cache-write multiplier; a custom price file that omits it gets the shipped file's value."""
    value = prices.get(key)
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else _shipped_prices()[key]


def _int(value: object) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else 0


def _epoch(value: object) -> float:
    """An ISO-8601 transcript timestamp as epoch seconds, 0 when missing or unreadable."""
    if not isinstance(value, str) or not value:
        return 0.0
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return 0.0
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.timestamp()


# --- reading the transcripts --------------------------------------------------------------------

def read_messages(path: Path) -> dict[str, dict]:
    """The assistant messages of one transcript: {message id: {model, speed, tokens..., 1h cache}}.

    Claude Code writes an assistant message once per content block, all with the same
    `message.id`; the largest value of every field per id is the message's real usage.
    """
    messages: dict[str, dict] = {}
    try:
        fh = open(path, encoding="utf-8", errors="replace")
    except OSError:
        return {}
    with fh:
        for line in fh:
            if '"assistant"' not in line:
                continue
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            message = entry.get("message") if isinstance(entry, dict) else None
            if not isinstance(message, dict) or entry.get("type") != "assistant":
                continue
            model, usage = message.get("model"), message.get("usage")
            msg_id = message.get("id") or entry.get("uuid")
            if (not isinstance(model, str) or model.startswith("<") or not isinstance(usage, dict)
                    or not isinstance(msg_id, str)):
                continue
            cache = usage.get("cache_creation")
            record = {key: _int(usage.get(key)) for key in TOKEN_KEYS}
            record["cache_write_1h_tokens"] = (
                _int(cache.get("ephemeral_1h_input_tokens")) if isinstance(cache, dict) else 0)
            seen = messages.setdefault(msg_id, {"model": model, "speed": "standard", "ts": 0.0,
                                                **{k: 0 for k in record}})
            seen["model"] = model
            if usage.get("speed") == "fast":
                seen["speed"] = "fast"
            seen["ts"] = max(seen["ts"], _epoch(entry.get("timestamp")))
            for k, v in record.items():
                seen[k] = max(seen[k], v)
    return messages


def subagent_files(transcript: Path) -> list[tuple[Path, dict]]:
    """Each subagent transcript of the session with its meta.json (agentType, ...).

    Agents of a workflow are nested deeper: `subagents/workflows/<run>/agent-*.jsonl`.
    """
    return [(path, _read_json(path.with_suffix(".meta.json"))) for path in subagent_paths(transcript)]


def subagent_paths(transcript: Path) -> list[Path]:
    return sorted((transcript.with_suffix("") / "subagents").rglob("agent-*.jsonl"))


def last_written(transcript: Path) -> float:
    """The newest mtime of the session's main and subagent transcripts."""
    return max(path.stat().st_mtime for path in (transcript, *subagent_paths(transcript)))


def collect(transcript: Path) -> list[dict]:
    """Every assistant message of the session with the agent that wrote it.

    A message is counted once, whichever file repeats it: the subagent files go first, so a
    message that a Claude Code version also copied into the main transcript stays the subagent's.
    """
    sources = []
    for path, meta in subagent_files(transcript):
        agent_type = str(meta.get("agentType") or "unknown")
        sources.append((f"subagent:{agent_type}", agent_type, path.stem.removeprefix("agent-"), path))
    sources.append(("main", "main", "", transcript))
    out, taken = [], set()
    for agent, agent_type, agent_id, path in sources:
        for msg_id, message in read_messages(path).items():
            if msg_id not in taken:
                taken.add(msg_id)
                out.append({"id": msg_id, "agent": agent, "agent_type": agent_type,
                            "agent_id": agent_id, **message})
    return out


def aggregate(messages: list[dict], prices: dict) -> list[dict]:
    """One row per (agent, model, speed): tokens, total_tokens and cost_usd (None = unpriced model).

    Every message is priced on its own, because its rates depend on the length of its prompt.
    """
    buckets: dict[tuple, dict] = {}
    for m in messages:
        key = (m["agent"], m["agent_id"], m["model"], m["speed"])
        row = buckets.setdefault(key, {"agent": m["agent"], "agent_type": m["agent_type"],
                                       "agent_id": m["agent_id"], "model": m["model"],
                                       "speed": m["speed"], **{k: 0 for k in ALL_KEYS},
                                       "cost_usd": 0.0})
        for k in ALL_KEYS:
            row[k] += m[k]
        cost = cost_usd(m["model"], m, prices)
        row["cost_usd"] = None if cost is None else row["cost_usd"] + cost
    rows = []
    for key in sorted(buckets, key=lambda k: (k[0] != "main", k)):
        row = buckets[key]
        row["total_tokens"] = sum(row[k] for k in TOKEN_KEYS)
        rows.append(row)
    return rows


def session_usage(transcript: Path, prices: dict) -> list[dict]:
    """The whole session: one row per (agent, model, speed)."""
    return aggregate(collect(transcript), prices)


# --- state: the recorded message ids, a stamp per session, one lock -----------------------------

def _read_json(path: Path) -> dict:
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data), encoding="utf-8")
    tmp.replace(path)


class locked:
    """Exclusive lock for read-state → record → save-state, so two hooks never record the same rows.

    `wait` seconds of patience (0 = give up at once); `held` says whether the lock was obtained.
    """

    def __init__(self, wait: float = 0.0):
        self.wait, self.fh, self.held = wait, None, False

    def __enter__(self):
        state_dir().mkdir(parents=True, exist_ok=True)
        self.fh = open(state_dir() / "lock", "a+")
        deadline = time.monotonic() + self.wait
        while True:
            try:
                self._lock()
                self.held = True
                break
            except OSError:
                if time.monotonic() >= deadline:
                    break
                time.sleep(0.1)
        return self

    def _lock(self) -> None:
        if fcntl is not None:
            fcntl.flock(self.fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        else:
            self.fh.seek(0)
            msvcrt.locking(self.fh.fileno(), msvcrt.LK_NBLCK, 1)

    def _unlock(self) -> None:
        if fcntl is not None:
            fcntl.flock(self.fh, fcntl.LOCK_UN)
        else:
            self.fh.seek(0)
            msvcrt.locking(self.fh.fileno(), msvcrt.LK_UNLCK, 1)

    def __exit__(self, *exc):
        if self.held:
            self._unlock()
        self.fh.close()


# --- recording ----------------------------------------------------------------------------------

def ledger_lines(rows: list[dict], session_id: str, project: str, ts: float) -> list[dict]:
    at = datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return [{"at": at, "session_id": session_id, "project": project, "agent": r["agent"],
             "agent_type": r["agent_type"], "agent_id": r["agent_id"], "model": r["model"],
             "speed": r["speed"], **{k: r[k] for k in ALL_KEYS}, "total_tokens": r["total_tokens"],
             "cost_usd": r["cost_usd"] or 0.0, "priced": r["cost_usd"] is not None}
            for r in rows]


def record(transcript: Path, session_id: str, project: str, prices: dict) -> int:
    """Record the messages not recorded before (any session). Returns the number of lines written.

    Call with the lock held. The lines and the seen.json update are committed together through
    a journal (see `commit`), so a hook killed half way is completed by the next one, never
    recorded twice.

    seen.json keeps, per message id, the usage already recorded ({"t": when, "u": [ALL_KEYS]}).
    A message read while it was still being written is recorded again later with only what it
    grew by. A message older than SEEN_TTL_S is skipped: its id may have expired from seen.json,
    so a resumed session's copied history would otherwise count twice.

    A line's `at` is the time of its messages, one line per UTC day they were written on.
    """
    now = time.time()
    recover()
    seen = {}
    for k, v in _read_json(state_dir() / "seen.json").items():
        if (isinstance(v, dict) and isinstance(v.get("t"), (int, float))
                and now - v["t"] < SEEN_TTL_S and isinstance(v.get("u"), list)
                and len(v["u"]) == len(ALL_KEYS)):
            seen[k] = v
    days: dict[int, list[dict]] = {}  # UTC day number → the unrecorded messages of that day
    totals = {}
    for m in collect(transcript):
        if m.get("ts") and now - m["ts"] >= SEEN_TTL_S:
            continue
        done = seen.get(m["id"])
        done_u = [_int(x) for x in done["u"]] if done else [0] * len(ALL_KEYS)
        delta = {k: max(m[k] - d, 0) for k, d in zip(ALL_KEYS, done_u)}
        if not any(delta.values()):
            continue
        ts = min(m["ts"] or now, now)
        days.setdefault(int(ts // 86400), []).append(
            {**m, **delta, "ts": ts, "prompt_tokens": prompt_tokens(m)})
        totals[m["id"]] = [max(m[k], d) for k, d in zip(ALL_KEYS, done_u)]
    lines = []
    for _, new in sorted(days.items()):
        rows = [r for r in aggregate(new, prices) if r["total_tokens"]]
        lines += ledger_lines(rows, session_id, project, max(m["ts"] for m in new))
    if not lines:
        return 0
    commit(lines, {msg_id: {"t": now, "u": usage} for msg_id, usage in totals.items()}, seen)
    return len(lines)


def commit(lines: list[dict], seen_update: dict, seen: dict) -> None:
    """Append `lines` to the ledger and merge `seen_update` into seen.json, all or nothing.

    Two files cannot change in one step, so the intent goes to pending.json first, with the size
    the ledger has now. `apply` is repeatable: it cuts the ledger back to that size before it
    appends, so a run killed at any point is finished by `recover` with every line there once.
    """
    ledger = state_dir() / "ledger.jsonl"
    journal = {"ledger_size": ledger.stat().st_size if ledger.exists() else 0,
               "lines": lines, "seen": seen_update}
    _write_json(pending_path(), journal)
    apply(journal, seen)
    pending_path().unlink()


def apply(journal: dict, seen: dict) -> None:
    # ASCII only (json escapes the rest): encoding cannot fail on a lone surrogate in a model
    # name or path, which would leave a journal that no run could ever apply. Built first, so a
    # journal that cannot be read changes nothing.
    payload = "".join(json.dumps(line) + "\n" for line in journal["lines"]).encode("ascii")
    ledger_size, seen_update = journal["ledger_size"], dict(journal["seen"])
    ledger = state_dir() / "ledger.jsonl"
    ledger.parent.mkdir(parents=True, exist_ok=True)
    ledger.touch()
    with open(ledger, "r+b") as fh:
        if fh.seek(0, os.SEEK_END) > ledger_size:
            fh.truncate(ledger_size)  # a half-done append of this journal
        fh.seek(0, os.SEEK_END)
        fh.write(payload)
    seen.update(seen_update)
    _write_json(state_dir() / "seen.json", seen)


def pending_path() -> Path:
    return state_dir() / "pending.json"


def recover() -> None:
    """Finish what a killed `commit` left behind. Call with the lock held."""
    path = pending_path()
    if not path.exists():
        return
    journal = _read_json(path)
    if valid_journal(journal):
        apply(journal, _read_json(state_dir() / "seen.json"))  # an OSError keeps it for the next try
    else:
        # Nothing this code wrote: it would block every later recording, so drop it.
        print("usage-tools: dropped an unusable journal", file=sys.stderr)
    path.unlink()


def valid_journal(journal: dict) -> bool:
    size = journal.get("ledger_size")
    return (isinstance(size, int) and not isinstance(size, bool) and size >= 0
            and isinstance(journal.get("lines"), list)
            and all(isinstance(line, dict) for line in journal["lines"])
            and isinstance(journal.get("seen"), dict))


def stamp_path(session_id: str) -> Path:
    return state_dir() / f"{session_id}.stamp"


def stop_interval() -> float:
    """CLAUDE_USAGE_INTERVAL_S, or the default when it is empty or not a usable number."""
    try:
        value = float(os.environ.get("CLAUDE_USAGE_INTERVAL_S", ""))
    except ValueError:
        return DEFAULT_INTERVAL_S
    return value if math.isfinite(value) and value >= 0 else DEFAULT_INTERVAL_S


def announce(session_id: str, transcript: str, project: str) -> None:
    """Stamp a starting session, so `sweep` finds it even if it dies before its first Stop.

    The transcript may not exist yet. The times of an earlier stamp (a resumed session) are kept.
    """
    path = stamp_path(session_id)
    stamp = {"at": 0, **_read_json(path), "transcript": transcript, "project": project}
    stamp.setdefault("born", time.time())  # when it ages from, if it never records
    _write_json(path, stamp)


def flush(session_id: str, transcript: Path, project: str, event: str) -> None:
    """What one hook call does for one session; `event` is SessionEnd or Stop.

    The stamp keeps two times: `tried`, the last attempt, which throttles Stop (a failing or slow
    recording is repeated once per interval, not once per turn), and `at`, the start of the last
    recording that succeeded, which tells `sweep` whether anything is left to record.
    """
    path = stamp_path(session_id)
    stamp = _read_json(path)
    last_try = float(stamp.get("tried", stamp.get("at", 0)))
    if event == "Stop" and time.time() - last_try < stop_interval():
        return
    wait = 0.0 if event == "Stop" else SESSION_END_LOCK_WAIT_S if event == "SessionEnd" else LOCK_WAIT_S
    with locked(wait=wait) as lock:
        if not lock.held:
            return
        record_stamped(path, transcript, session_id, project, load_prices())


def record_stamped(path: Path, transcript: Path, session_id: str, project: str, prices: dict) -> None:
    """Record one session and keep its stamp: `tried` before the attempt, `at` once it succeeded.

    Call with the lock held. An attempt that raises leaves `at` as it was, so `sweep` still sees
    what is left to record.
    """
    started = time.time()
    stamp = {"at": 0, "born": started, **_read_json(path), "tried": started,
             "transcript": str(transcript), "project": project}
    _write_json(path, stamp)
    record(transcript, session_id, project, prices)
    _write_json(path, {**stamp, "at": started})


def sweep(max_age_s: float = STAMP_MAX_AGE_S, budget_s: float = SWEEP_BUDGET_S,
          current: str = "") -> None:
    """Record the rest of earlier sessions that ended without a SessionEnd (a crash).

    Takes the lock once and stops after `budget_s` seconds, so the hook stays within its timeout;
    what is left waits for the next SessionStart. A stamp older than `max_age_s` is deleted once
    nothing is left to record for it (or its transcript is gone), and in any case when it is older
    than the seen window, because `record` skips messages that old anyway. A stamp is as old as
    its last successful recording or its start (`at`, `born`), never as its file, which every
    failed attempt rewrites: a session that keeps failing is retried on every sweep and still ages
    out. A stamp with neither (an earlier build) is deleted once nothing is left to record. A
    session that fails does not stop the others. The `current` session is never deleted (it may be
    a session resumed after a long pause) and goes last: if it is a fork, the history it copied
    belongs to the session that wrote it.
    """
    deadline = time.monotonic() + budget_s
    now = time.time()
    if not state_dir().is_dir():
        return
    todo = []
    for path in sorted(state_dir().glob("*.stamp"), key=lambda p: (p.stem == current, p)):
        try:
            stamp = _read_json(path)
            transcript = Path(str(stamp.get("transcript") or ""))
            pending = transcript.is_file() and last_written(transcript) > float(stamp.get("at", 0))
            alive = max(float(stamp.get("at") or 0), float(stamp.get("born") or 0))
            age = now - alive if alive else 0 if pending else math.inf
            if path.stem != current and (age > SEEN_TTL_S or (age > max_age_s and not pending)):
                path.unlink()
                continue
            if not pending:
                continue  # nothing written since the last recording
            todo.append((path, stamp, transcript))
        except (OSError, ValueError, TypeError) as exc:
            print(f"usage-tools: sweep {path.name}: {exc}", file=sys.stderr)
    if not todo:
        return
    try:
        with locked(wait=min(LOCK_WAIT_S, max(deadline - time.monotonic(), 0))) as lock:
            if not lock.held:
                return
            prices = load_prices()
            for path, stamp, transcript in todo:
                if time.monotonic() >= deadline:
                    break
                try:
                    record_stamped(path, transcript, path.name.removesuffix(".stamp"),
                                   str(stamp.get("project") or ""), prices)
                except Exception as exc:  # noqa: BLE001
                    print(f"usage-tools: sweep {path.name}: {exc}", file=sys.stderr)
    except Exception as exc:  # noqa: BLE001
        print(f"usage-tools: sweep: {exc}", file=sys.stderr)


def hook() -> int:
    try:
        event = json.load(sys.stdin)
        name = str(event.get("hook_event_name") or "SessionEnd")
        session_id = str(event.get("session_id") or "")
        transcript = Path(str(event.get("transcript_path") or ""))
        # The project root, not the cwd: the cwd follows every `cd` and would split one session.
        project = Path(os.environ.get("CLAUDE_PROJECT_DIR") or str(event.get("cwd") or "")).name
        if name == "SessionStart":
            if session_id and event.get("transcript_path"):
                announce(session_id, str(transcript), project)
            sweep(current=session_id)
        elif session_id and transcript.is_file():
            flush(session_id, transcript, project, name)
    except Exception as exc:  # noqa: BLE001 — bookkeeping must never fail a session
        print(f"usage-tools: {exc}", file=sys.stderr)
    return 0


# --- reports ------------------------------------------------------------------------------------

def find_transcript(session_id: str) -> Path | None:
    hits = glob.glob(str(config_dir() / "projects" / "*" / f"{session_id}.jsonl"))
    return Path(hits[0]) if hits else None


def summarize(rows: list[dict]) -> dict:
    """Totals per agent (main, subagent:<type>) and overall."""
    agents: dict[str, dict] = {}
    unpriced = sorted({r["model"] for r in rows if r["cost_usd"] is None})
    for row in rows:
        a = agents.setdefault(row["agent"], {"total_tokens": 0, "cost_usd": 0.0, "runs": set()})
        a["total_tokens"] += row["total_tokens"]
        a["cost_usd"] += row["cost_usd"] or 0.0
        if row["agent_id"]:
            a["runs"].add(row["agent_id"])
    for a in agents.values():
        a["runs"] = len(a["runs"]) or 1
    return {"agents": agents,
            "total_tokens": sum(a["total_tokens"] for a in agents.values()),
            "cost_usd": sum(a["cost_usd"] for a in agents.values()),
            "unpriced_models": unpriced}


def format_tokens(n: int) -> str:
    return f"{n / 1e6:.2f}M" if n >= 1e6 else f"{n / 1e3:.0f}k" if n >= 1e3 else str(n)


def unpriced_note(models: list[str]) -> str:
    return f" (no price for {', '.join(models)})" if models else ""


def summary_line(summary: dict) -> str:
    """One line: the total, then the split per agent."""
    parts = []
    for name, a in sorted(summary["agents"].items(), key=lambda kv: -kv[1]["cost_usd"]):
        runs = f" ×{a['runs']}" if name != "main" and a["runs"] > 1 else ""
        parts.append(f"{name}{runs} {a['cost_usd']:.2f} USD / {format_tokens(a['total_tokens'])}")
    return (f"Cost (API-equivalent): {summary['cost_usd']:.2f} USD, "
            f"{format_tokens(summary['total_tokens'])} tokens — " + "; ".join(parts)
            + unpriced_note(summary["unpriced_models"]))


def report(args: argparse.Namespace) -> int:
    session_id = args.session or os.environ.get("CLAUDE_CODE_SESSION_ID", "")
    transcript = Path(args.transcript) if args.transcript else (
        find_transcript(session_id) if session_id else None)
    if transcript is None or not transcript.is_file():
        print("no transcript: pass --session or --transcript", file=sys.stderr)
        return 1
    rows = session_usage(transcript, load_prices())
    summary = summarize(rows)
    if args.json:
        json.dump({"rows": rows, **summary}, sys.stdout, indent=2)
        print()
    else:
        print(summary_line(summary))
    return 0


def ledger_summary(days: int, now: float | None = None) -> dict:
    """Cost per day and per agent type over the last `days` calendar days (today included).

    Days are UTC days, and the cost is the one written when the usage was recorded: a price added
    later applies only to usage recorded after it.
    """
    cutoff = datetime.fromtimestamp((now or time.time()) - max(days - 1, 0) * 86400, timezone.utc).strftime("%Y-%m-%d")
    by_day: dict[str, dict] = {}
    by_agent: dict[str, float] = {}
    unpriced: set[str] = set()
    total = 0.0
    try:
        fh = open(state_dir() / "ledger.jsonl", encoding="utf-8")
    except OSError:
        return {"days": days, "total_cost_usd": 0.0, "by_day": {}, "by_agent": {},
                "unpriced_models": []}
    with fh:
        for raw in fh:
            try:
                line = json.loads(raw)
            except ValueError:
                continue
            if not isinstance(line, dict):
                continue
            day = str(line.get("at", ""))[:10]
            if day < cutoff:
                continue
            cost = float(line.get("cost_usd") or 0.0)
            d = by_day.setdefault(day, {"cost_usd": 0.0, "total_tokens": 0})
            d["cost_usd"] += cost
            d["total_tokens"] += int(line.get("total_tokens") or 0)
            by_agent[line.get("agent", "?")] = by_agent.get(line.get("agent", "?"), 0.0) + cost
            total += cost
            if line.get("priced") is False:
                unpriced.add(str(line.get("model", "?")))
    return {"days": days, "total_cost_usd": total, "by_day": dict(sorted(by_day.items())),
            "by_agent": dict(sorted(by_agent.items(), key=lambda kv: -kv[1])),
            "unpriced_models": sorted(unpriced)}


def summary_cmd(args: argparse.Namespace) -> int:
    data = ledger_summary(args.days)
    if args.json:
        json.dump(data, sys.stdout, indent=2)
        print()
        return 0
    print(f"Last {data['days']} days (UTC): {data['total_cost_usd']:.2f} USD (API-equivalent)"
          + unpriced_note(data["unpriced_models"]))
    for day, d in data["by_day"].items():
        print(f"  {day}  {d['cost_usd']:8.2f} USD  {format_tokens(d['total_tokens'])} tokens")
    for agent, cost in data["by_agent"].items():
        print(f"  {agent:<28} {cost:8.2f} USD")
    return 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("hook")
    rep = sub.add_parser("report")
    rep.add_argument("--session")
    rep.add_argument("--transcript")
    rep.add_argument("--json", action="store_true")
    summ = sub.add_parser("summary")
    summ.add_argument("--days", type=int, default=7)
    summ.add_argument("--json", action="store_true")
    args = parser.parse_args(argv[1:])
    try:  # a name with a lone surrogate must not make the report fail
        sys.stdout.reconfigure(errors="backslashreplace")
    except AttributeError:
        pass
    return {"hook": lambda _: hook(), "report": report, "summary": summary_cmd}[args.command](args)


if __name__ == "__main__":
    sys.exit(main(sys.argv))
