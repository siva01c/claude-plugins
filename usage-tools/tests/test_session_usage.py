"""Tests for session_usage.py.

    python3 -m unittest discover -s usage-tools/tests -v
"""
import importlib.util
import io
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "session_usage.py"
_spec = importlib.util.spec_from_file_location("session_usage", SCRIPT)
su = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(su)

PRICES = {"cache_write_5m_x": 1.25, "cache_write_1h_x": 2.0,
          "models": {"claude-opus-5-5": {"input": 4.0, "output": 20.0, "cache_read": 0.2},
                     "claude-haiku-5-5": {"input": 0.1, "output": 0.5, "cache_read": 0.01}}}
SESSION = "11111111-2222-3333-4444-555555555555"


def assistant(msg_id, model, **usage):
    return json.dumps({"type": "assistant", "isSidechain": False,
                       "message": {"id": msg_id, "model": model, "usage": usage}})


def write_session(root: Path, main_lines, subagents=(), session=SESSION):
    transcript = root / f"{session}.jsonl"
    transcript.write_text("\n".join(main_lines) + "\n", encoding="utf-8")
    for agent_id, agent_type, lines in subagents:
        d = root / session / "subagents"
        d.mkdir(parents=True, exist_ok=True)
        (d / f"agent-{agent_id}.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
        (d / f"agent-{agent_id}.meta.json").write_text(json.dumps({"agentType": agent_type}))
    return transcript


class TempCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)
        env = mock.patch.dict(os.environ, {"CLAUDE_USAGE_DIR": str(self.root / "state"),
                                           "CLAUDE_CONFIG_DIR": str(self.root / "cfg")})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("CLAUDE_PROJECT_DIR", None)


class ParseTest(TempCase):
    def test_message_written_per_block_counts_once_with_its_largest_usage(self):
        t = write_session(self.root, [
            assistant("m1", "claude-opus-5-5", input_tokens=10, output_tokens=5),
            assistant("m1", "claude-opus-5-5", input_tokens=10, output_tokens=40),
            assistant("m2", "claude-opus-5-5", input_tokens=1, output_tokens=2),
            "not json",
            assistant("m3", "<synthetic>", input_tokens=999),
        ])
        rows = su.session_usage(t, PRICES)
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]["input_tokens"], rows[0]["output_tokens"]), (11, 42))

    def test_main_agent_and_every_subagent_get_their_own_rows(self):
        t = write_session(self.root,
                          [assistant("m1", "claude-opus-5-5", input_tokens=100, output_tokens=10)],
                          [("a1", "web-fetch", [assistant("s1", "claude-haiku-5-5", input_tokens=50)]),
                           ("a2", "Explore", [assistant("s2", "claude-haiku-5-5", output_tokens=7)])])
        rows = su.session_usage(t, PRICES)
        self.assertEqual([(r["agent"], r["agent_id"], r["model"]) for r in rows],
                         [("main", "", "claude-opus-5-5"),
                          ("subagent:Explore", "a2", "claude-haiku-5-5"),
                          ("subagent:web-fetch", "a1", "claude-haiku-5-5")])

    def test_subagent_without_meta_is_unknown_not_a_crash(self):
        t = write_session(self.root, [assistant("m1", "claude-opus-5-5", input_tokens=1)],
                          [("a1", "x", [assistant("s1", "claude-opus-5-5", input_tokens=1)])])
        (self.root / SESSION / "subagents" / "agent-a1.meta.json").unlink()
        self.assertIn("subagent:unknown", [r["agent"] for r in su.session_usage(t, PRICES)])

    def test_a_message_copied_into_the_main_transcript_is_counted_once_for_the_subagent(self):
        t = write_session(self.root, [assistant("s1", "claude-haiku-5-5", input_tokens=50)],
                          [("a1", "web-fetch", [assistant("s1", "claude-haiku-5-5", input_tokens=50)])])
        rows = su.session_usage(t, PRICES)
        self.assertEqual([(r["agent"], r["input_tokens"]) for r in rows], [("subagent:web-fetch", 50)])

    def test_a_workflow_agent_nested_deeper_is_counted_with_its_type(self):
        t = write_session(self.root, [assistant("m1", "claude-opus-5-5", input_tokens=1)])
        run = self.root / SESSION / "subagents" / "workflows" / "wf_1"
        run.mkdir(parents=True)
        (run / "agent-w1.jsonl").write_text(assistant("w1", "claude-haiku-5-5", input_tokens=9) + "\n")
        (run / "agent-w1.meta.json").write_text(json.dumps({"agentType": "reviewer"}))
        (run / "journal.jsonl").write_text("{}\n")
        rows = su.session_usage(t, PRICES)
        self.assertEqual([(r["agent"], r["agent_id"], r["input_tokens"]) for r in rows],
                         [("main", "", 1), ("subagent:reviewer", "w1", 9)])

    def test_fast_and_standard_messages_get_their_own_rows_and_rates(self):
        t = write_session(self.root, [
            assistant("m1", "claude-opus-5-5", output_tokens=1_000_000, speed="standard"),
            assistant("m2", "claude-opus-5-5", output_tokens=1_000_000, speed="fast")])
        rows = su.session_usage(t, su.load_prices(su.PRICES_FILE))
        self.assertEqual({r["speed"]: round(r["cost_usd"], 6) for r in rows},
                         {"standard": 20.0, "fast": 40.0})

    def test_the_long_prompt_tier_applies_per_message_not_to_the_sum(self):
        prices = su.load_prices(su.PRICES_FILE)
        short = [assistant(f"m{i}", "claude-haiku-5-5", input_tokens=100_000) for i in range(3)]
        rows = su.session_usage(write_session(self.root, short), prices)
        self.assertAlmostEqual(rows[0]["cost_usd"], 0.03)
        long = [assistant("m1", "claude-haiku-5-5", input_tokens=50_000,
                          cache_read_input_tokens=100_000, output_tokens=1_000)]
        rows = su.session_usage(write_session(self.root, long), prices)
        self.assertAlmostEqual(rows[0]["cost_usd"], (50_000 * 0.5 + 100_000 * 0.05 + 1_000 * 2.5) / 1e6)


class CostTest(unittest.TestCase):
    def test_every_token_kind_has_its_price(self):
        usage = {"input_tokens": 1_000_000, "output_tokens": 1_000_000,
                 "cache_read_input_tokens": 1_000_000, "cache_creation_input_tokens": 2_000_000,
                 "cache_write_1h_tokens": 1_000_000}
        # 4 + 20 + 0.2 + 1M of 5m write (4*1.25) + 1M of 1h write (4*2)
        self.assertAlmostEqual(su.cost_usd("claude-opus-5-5", usage, PRICES), 37.2)

    def test_unknown_model_is_unpriced_and_a_dated_id_matches_its_base(self):
        self.assertIsNone(su.cost_usd("claude-future-9", {"input_tokens": 5}, PRICES))
        self.assertIsNotNone(su.cost_usd("claude-haiku-5-5-20260101", {"input_tokens": 5}, PRICES))

    def test_shipped_price_file_is_valid_and_covers_the_current_models(self):
        prices = su.load_prices()
        for model in ("claude-opus-5-6", "claude-sonnet-5-6", "claude-opus-5", "claude-sonnet-5",
                      "claude-fable-5", "claude-fable-5-1", "claude-haiku-4-5",
                      "claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5", "claude-fable-5-2"):
            price = su.price_for(model, prices)
            self.assertIsNotNone(price, model)
            for rates in (price, price.get("fast", price), price.get("long_prompt", price)):
                self.assertTrue({"input", "output", "cache_read"} <= set(rates), model)

    def test_a_fast_message_of_a_model_without_fast_rates_costs_the_standard_price(self):
        usage = {"output_tokens": 1_000_000, "speed": "fast"}
        self.assertAlmostEqual(su.cost_usd("claude-opus-5-5", usage, PRICES), 20.0)

    def test_a_price_file_without_cache_write_multipliers_gets_the_shipped_ones(self):
        own = {"models": PRICES["models"]}
        usage = {"cache_creation_input_tokens": 1_000_000, "cache_write_1h_tokens": 1_000_000}
        shipped = su.load_prices()
        expected = 4.0 * shipped["cache_write_1h_x"]
        self.assertAlmostEqual(su.cost_usd("claude-opus-5-5", usage, own), expected)

    def test_own_price_file_overrides_the_shipped_one(self):
        own = Path(tempfile.mkdtemp()) / "p.json"
        own.write_text(json.dumps({"models": {"m": {"input": 1, "output": 1, "cache_read": 1}}}))
        with mock.patch.dict(os.environ, {"CLAUDE_USAGE_PRICES": str(own)}):
            self.assertEqual(list(su.load_prices()["models"]), ["m"])


class RecordCase(TempCase):
    def setUp(self):
        super().setUp()
        self.transcript = write_session(
            self.root, [assistant("m1", "claude-opus-5-5", input_tokens=100, output_tokens=10)],
            [("a1", "web-fetch", [assistant("s1", "claude-haiku-5-5", input_tokens=50)])])
        patch = mock.patch.object(su, "load_prices", return_value=PRICES)
        patch.start()
        self.addCleanup(patch.stop)

    def hook(self, event_name, session=SESSION, transcript=None, cwd="/work/my-project"):
        event = {"session_id": session, "transcript_path": str(transcript or self.transcript),
                 "hook_event_name": event_name, "cwd": cwd}
        with mock.patch("sys.stdin", io.StringIO(json.dumps(event))):
            return su.hook()

    def ledger(self):
        path = self.root / "state" / "ledger.jsonl"
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    def append(self, msg_id, **usage):
        with open(self.transcript, "a", encoding="utf-8") as fh:
            fh.write(assistant(msg_id, "claude-opus-5-5", **usage) + "\n")


class LedgerTest(RecordCase):
    def test_a_line_per_agent_and_model_with_cost_and_project(self):
        self.assertEqual(self.hook("SessionEnd"), 0)
        lines = self.ledger()
        self.assertEqual(len(lines), 2)
        main = next(line for line in lines if line["agent"] == "main")
        self.assertEqual((main["session_id"], main["project"], main["priced"]),
                         (SESSION, "my-project", True))
        self.assertAlmostEqual(main["cost_usd"], (100 * 4 + 10 * 20) / 1e6, places=5)
        self.assertEqual(next(line for line in lines if line["agent_id"] == "a1")["agent"],
                         "subagent:web-fetch")

    def test_the_one_hour_cache_write_is_kept_so_a_line_can_be_repriced_exactly(self):
        self.append("m2", cache_creation_input_tokens=1000,
                    cache_creation={"ephemeral_1h_input_tokens": 400})
        self.hook("SessionEnd")
        main = next(line for line in self.ledger() if line["agent"] == "main")
        self.assertEqual((main["cache_creation_input_tokens"], main["cache_write_1h_tokens"]), (1000, 400))

    def test_repeat_writes_nothing_and_growth_only_the_new_messages(self):
        self.hook("SessionEnd")
        self.hook("SessionEnd")
        self.assertEqual(len(self.ledger()), 2)
        self.append("m2", output_tokens=30)
        self.hook("SessionEnd")
        lines = self.ledger()
        self.assertEqual(len(lines), 3)
        self.assertEqual((lines[-1]["output_tokens"], lines[-1]["input_tokens"]), (30, 0))

    def test_a_forked_session_with_a_copied_history_records_only_its_own_messages(self):
        self.hook("SessionEnd")
        fork_id = "99999999-0000-0000-0000-000000000000"
        fork = self.root / f"{fork_id}.jsonl"
        fork.write_text(self.transcript.read_text() + assistant("m9", "claude-opus-5-5", output_tokens=7) + "\n")
        self.hook("SessionEnd", session=fork_id, transcript=fork)
        last = self.ledger()[-1]
        self.assertEqual((len(self.ledger()), last["session_id"], last["output_tokens"]), (3, fork_id, 7))

    def test_messages_are_booked_on_the_day_they_were_written(self):
        written = time.time() - 3 * 86400
        with open(self.transcript, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({
                "type": "assistant", "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(written)),
                "message": {"id": "m0", "model": "claude-opus-5-5", "usage": {"output_tokens": 77}}}) + "\n")
        self.hook("SessionEnd")
        days = {line["output_tokens"]: line["at"][:10] for line in self.ledger() if line["agent"] == "main"}
        self.assertEqual(days[77], time.strftime("%Y-%m-%d", time.gmtime(written)))
        self.assertGreater(days[10], days[77])  # no timestamp: booked now

    def test_the_growth_of_a_message_keeps_the_tier_of_its_whole_prompt(self):
        prices = su.load_prices.return_value
        haiku = {**prices["models"]["claude-haiku-5-5"],
                 "long_prompt": {"over": 100_000, "input": 0.5, "output": 2.5, "cache_read": 0.05}}
        with mock.patch.dict(prices["models"], {"claude-haiku-5-5": haiku}):
            for output in (1_000, 3_000):
                with open(self.transcript, "a", encoding="utf-8") as fh:
                    fh.write(assistant("h1", "claude-haiku-5-5", input_tokens=150_000,
                                       output_tokens=output) + "\n")
                self.hook("SessionEnd")
        last = self.ledger()[-1]
        self.assertEqual((last["input_tokens"], last["output_tokens"]), (0, 2_000))
        self.assertAlmostEqual(last["cost_usd"], 2_000 * 2.5 / 1e6)

    def test_a_locked_state_makes_stop_skip_instead_of_wait(self):
        with su.locked():
            self.hook("Stop")
        self.assertEqual(self.ledger(), [])

    def test_garbage_input_and_a_missing_transcript_still_exit_zero(self):
        with mock.patch("sys.stdin", io.StringIO("not json")):
            self.assertEqual(su.hook(), 0)
        self.assertEqual(self.hook("SessionEnd", transcript=self.root / "nope.jsonl"), 0)
        self.assertEqual(self.ledger(), [])


class StopTest(RecordCase):
    def test_stop_within_the_interval_does_not_record_but_session_end_does(self):
        self.hook("Stop")
        self.assertEqual(len(self.ledger()), 2)
        self.append("m2", input_tokens=5)
        self.hook("Stop")
        self.assertEqual(len(self.ledger()), 2)
        self.hook("SessionEnd")
        self.assertEqual(len(self.ledger()), 3)

    def test_session_start_records_the_rest_of_a_crashed_session(self):
        self.hook("Stop")
        self.append("m2", output_tokens=11)  # written after the last recording, then the terminal died
        os.utime(self.transcript, (time.time() + 5, time.time() + 5))
        self.hook("SessionStart", session="aaaaaaaa-0000-0000-0000-000000000000")
        self.assertEqual((len(self.ledger()), self.ledger()[-1]["output_tokens"]), (3, 11))
        self.hook("SessionStart", session="aaaaaaaa-0000-0000-0000-000000000000")
        self.assertEqual(len(self.ledger()), 3)

    def test_a_failed_session_end_is_recorded_by_the_next_sweep(self):
        with mock.patch.object(su, "record", side_effect=OSError("disk full")):
            self.hook("SessionEnd")
        self.assertEqual(self.ledger(), [])
        self.hook("SessionStart", session="aaaaaaaa-0000-0000-0000-000000000000")
        self.assertEqual(len(self.ledger()), 2)

    def test_a_message_read_mid_write_gets_the_rest_recorded_later(self):
        self.append("m2", output_tokens=5)
        self.hook("SessionEnd")
        self.append("m2", output_tokens=45)  # the same message, finished
        self.hook("SessionEnd")
        lines = [line for line in self.ledger() if line["agent"] == "main"]
        self.assertEqual(sum(line["output_tokens"] for line in lines), 10 + 45)
        self.hook("SessionEnd")
        self.assertEqual(len([line for line in self.ledger() if line["agent"] == "main"]), len(lines))

    def test_messages_older_than_the_seen_ttl_are_not_recorded_again(self):
        old = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(time.time() - su.SEEN_TTL_S - 86400))
        with open(self.transcript, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"type": "assistant", "timestamp": old, "message": {
                "id": "old", "model": "claude-opus-5-5", "usage": {"output_tokens": 999}}}) + "\n")
        self.hook("SessionEnd")
        self.assertNotIn(999, [line["output_tokens"] for line in self.ledger()])

    def age_stamp(self, days, session=SESSION):
        """Make a session's stamp `days` old, its transcripts older still (nothing left to record)."""
        path = su.stamp_path(session)
        at = time.time() - days * 86400
        path.write_text(json.dumps({**json.loads(path.read_text()), "at": at, "born": at}))
        for transcript in (self.transcript, *self.root.glob(f"{session}/subagents/*.jsonl")):
            os.utime(transcript, (at - 60, at - 60))

    def test_sweep_deletes_stale_stamps(self):
        self.hook("Stop")
        self.age_stamp(su.STAMP_MAX_AGE_S / 86400 + 1)
        su.sweep()
        self.assertFalse(su.stamp_path(SESSION).exists())

    def test_a_stale_stamp_with_usage_left_is_recorded_before_it_is_deleted(self):
        self.hook("Stop")
        self.age_stamp(su.STAMP_MAX_AGE_S / 86400 + 3)
        self.append("m2", output_tokens=11)  # written after the stale recording
        su.sweep()
        self.assertEqual(self.ledger()[-1]["output_tokens"], 11)
        self.age_stamp(su.STAMP_MAX_AGE_S / 86400 + 3)
        su.sweep()  # nothing left now
        self.assertFalse(su.stamp_path(SESSION).exists())

    def test_the_stamp_of_a_session_resumed_after_a_long_pause_survives_its_own_start(self):
        self.hook("Stop")
        self.age_stamp(su.STAMP_MAX_AGE_S / 86400 + 3)
        self.hook("SessionStart")  # the same session id, resumed: sweeps with itself as current
        self.assertTrue(su.stamp_path(SESSION).exists())
        self.append("m2", output_tokens=11)  # then it dies before its first Stop
        os.utime(self.transcript, (time.time() + 5, time.time() + 5))
        self.hook("SessionStart", session="aaaaaaaa-0000-0000-0000-000000000000",
                  transcript=self.root / "other.jsonl")
        self.assertEqual(self.ledger()[-1]["output_tokens"], 11)

    def test_every_stamp_a_hook_creates_has_a_start_time_that_a_failure_does_not_move(self):
        su.announce(SESSION, str(self.transcript), "p")
        born = json.loads(su.stamp_path(SESSION).read_text())["born"]
        self.assertGreater(born, 0)
        other = "dddddddd-0000-0000-0000-000000000000"
        self.hook("Stop", session=other)  # no SessionStart before it: record_stamped makes the stamp
        stamp = su.stamp_path(other)
        first = json.loads(stamp.read_text())["born"]
        self.assertGreater(first, 0)
        with mock.patch.object(su, "record", side_effect=OSError("bad")), \
                mock.patch.dict(os.environ, {"CLAUDE_USAGE_INTERVAL_S": "0"}):
            self.hook("Stop", session=other)
        self.assertEqual(json.loads(stamp.read_text())["born"], first)

    def test_a_failing_session_with_a_stamp_made_by_record_stamped_ages_out(self):
        other = "dddddddd-0000-0000-0000-000000000000"
        with mock.patch.object(su, "record", side_effect=OSError("bad")):
            self.hook("Stop", session=other)
        stamp = su.stamp_path(other)
        data = json.loads(stamp.read_text())
        data["born"] = time.time() - su.SEEN_TTL_S - 60
        stamp.write_text(json.dumps(data))
        os.utime(stamp, None)  # the file itself is fresh: only its own times count
        with mock.patch.object(su, "record", side_effect=OSError("bad")):
            su.sweep()
        self.assertFalse(stamp.exists())

    def test_a_stamp_from_an_earlier_build_without_times_goes_once_nothing_is_left(self):
        stamp = su.stamp_path(SESSION)
        state = self.root / "state"
        state.mkdir()
        stamp.write_text(json.dumps({"transcript": str(self.transcript), "project": "p"}))
        os.utime(self.transcript, (time.time() - 3600, time.time() - 3600))
        for sub in self.root.glob(f"{SESSION}/subagents/*.jsonl"):
            os.utime(sub, (time.time() - 3600, time.time() - 3600))
        su.sweep()
        self.assertEqual(self.ledger()[-1]["session_id"], SESSION)  # at 0: there was usage left
        su.sweep()
        self.assertTrue(stamp.exists())  # now it has times of its own

    def test_a_stamp_older_than_the_seen_window_is_deleted_whatever_is_left(self):
        self.hook("Stop")
        self.age_stamp(su.SEEN_TTL_S / 86400 + 1)
        self.append("m2", output_tokens=11)
        su.sweep()
        self.assertFalse(su.stamp_path(SESSION).exists())

    def test_a_session_that_keeps_failing_does_not_block_the_others_and_ages_out(self):
        other = "aaaaaaaa-0000-0000-0000-000000000000"
        transcript = write_session(self.root, [assistant("o1", "claude-opus-5-5", output_tokens=7)],
                                   session=other)
        su.announce(other, str(transcript), "p")
        self.hook("Stop")
        self.append("m2", output_tokens=11)
        os.utime(self.transcript, (time.time() + 5, time.time() + 5))
        real = su.record

        def record(transcript, session_id, *args):
            if session_id == other:  # sorts first
                raise OSError("bad session")
            return real(transcript, session_id, *args)
        with mock.patch.object(su, "record", side_effect=record):
            su.sweep()
        self.assertEqual(self.ledger()[-1]["output_tokens"], 11)  # the other one still got through
        stamp = su.stamp_path(other)
        self.assertTrue(stamp.exists())
        data = json.loads(stamp.read_text())
        data["born"] = time.time() - su.SEEN_TTL_S - 60  # tried again and again since
        stamp.write_text(json.dumps(data))
        with mock.patch.object(su, "record", side_effect=record):
            su.sweep()
        self.assertFalse(stamp.exists())

    def test_sweep_sees_a_subagent_that_kept_writing_after_the_last_recording(self):
        self.hook("Stop")
        sub = self.root / SESSION / "subagents" / "agent-a1.jsonl"
        with open(sub, "a", encoding="utf-8") as fh:
            fh.write(assistant("s2", "claude-haiku-5-5", output_tokens=13) + "\n")
        os.utime(sub, (time.time() + 5, time.time() + 5))
        su.sweep()
        self.assertEqual((len(self.ledger()), self.ledger()[-1]["output_tokens"]), (3, 13))

    def test_a_session_that_dies_before_its_first_stop_is_recorded_by_the_next_start(self):
        text = self.transcript.read_text()
        self.transcript.unlink()  # a new session has no transcript yet
        self.hook("SessionStart")
        self.assertEqual(self.ledger(), [])
        self.transcript.write_text(text)
        self.hook("SessionStart", session="aaaaaaaa-0000-0000-0000-000000000000",
                  transcript=self.root / "other.jsonl")
        self.assertEqual({(line["session_id"], line["project"]) for line in self.ledger()},
                         {(SESSION, "my-project")})

    def test_session_start_keeps_the_times_of_an_earlier_stamp(self):
        self.hook("Stop")
        before = json.loads(su.stamp_path(SESSION).read_text())
        su.announce(SESSION, str(self.transcript), "my-project")
        self.assertEqual(json.loads(su.stamp_path(SESSION).read_text()), before)

    def test_a_starting_fork_leaves_the_copied_history_to_its_own_session(self):
        self.hook("Stop")
        self.append("m2", output_tokens=11)
        os.utime(self.transcript, (time.time() + 5, time.time() + 5))
        fork_id = "00000000-0000-0000-0000-000000000000"  # sorts before the original
        fork = self.root / f"{fork_id}.jsonl"
        fork.write_text(self.transcript.read_text())
        self.hook("SessionStart", session=fork_id, transcript=fork)
        self.assertEqual({line["session_id"] for line in self.ledger()}, {SESSION})

    def test_an_unusable_interval_falls_back_to_the_default(self):
        for value in ("", "2m", "nan", "inf", "-1"):
            with mock.patch.dict(os.environ, {"CLAUDE_USAGE_INTERVAL_S": value}):
                self.assertEqual(su.stop_interval(), su.DEFAULT_INTERVAL_S, value)
        with mock.patch.dict(os.environ, {"CLAUDE_USAGE_INTERVAL_S": "2m"}):
            self.hook("Stop")
        self.assertEqual(len(self.ledger()), 2)

    def test_the_project_is_the_project_root_not_the_directory_the_session_moved_to(self):
        with mock.patch.dict(os.environ, {"CLAUDE_PROJECT_DIR": "/work/shop"}):
            self.hook("SessionEnd", cwd="/work/shop/web/modules")
        self.assertEqual({line["project"] for line in self.ledger()}, {"shop"})

    def test_a_hook_killed_after_the_ledger_is_completed_not_repeated(self):
        real = su._write_json

        def die_on_seen(path, data):
            if Path(path).name == "seen.json":
                raise OSError("killed")
            real(path, data)
        with mock.patch.object(su, "_write_json", side_effect=die_on_seen):
            self.hook("Stop")
        self.assertEqual(len(self.ledger()), 2)  # appended, seen.json not saved
        self.append("m2", output_tokens=30)  # the session goes on
        self.hook("SessionEnd")
        lines = self.ledger()
        self.assertEqual(sum(line["output_tokens"] for line in lines if line["agent"] == "main"), 10 + 30)
        self.assertEqual(len(lines), 3)
        self.assertFalse((self.root / "state" / "pending.json").exists())
        self.assertAlmostEqual(su.ledger_summary(7)["total_cost_usd"],
                               sum(line["cost_usd"] for line in lines))

    def test_a_hook_killed_before_the_ledger_is_completed_by_the_next_one(self):
        with mock.patch.object(su, "apply", side_effect=OSError("killed")):
            self.hook("Stop")
        self.assertEqual(self.ledger(), [])
        self.assertTrue((self.root / "state" / "pending.json").exists())
        self.hook("SessionEnd")
        self.assertEqual(len(self.ledger()), 2)
        self.assertFalse((self.root / "state" / "pending.json").exists())

    def test_a_torn_append_is_cut_back_before_the_journal_is_replayed(self):
        with mock.patch.object(su, "apply", side_effect=OSError("killed")):
            self.hook("Stop")
        ledger = self.root / "state" / "ledger.jsonl"
        ledger.write_text('{"half a li')  # the append that was under way
        journal = json.loads((self.root / "state" / "pending.json").read_text())
        journal["ledger_size"] = 0
        (self.root / "state" / "pending.json").write_text(json.dumps(journal))
        self.hook("SessionEnd")
        self.assertEqual(len(self.ledger()), 2)

    def test_a_lone_surrogate_in_a_name_does_not_poison_the_journal(self):
        broken = write_session(self.root, [assistant("m1", "claude-opus-5-5\ud800", output_tokens=3)],
                               session="cccccccc-0000-0000-0000-000000000000")
        self.hook("SessionEnd", session="cccccccc-0000-0000-0000-000000000000", transcript=broken)
        self.assertFalse((self.root / "state" / "pending.json").exists())
        self.assertIn("claude-opus-5-5\ud800", [line["model"] for line in self.ledger()])
        self.hook("SessionEnd")  # later recordings are not blocked
        self.assertEqual(len(self.ledger()), 3)

    def test_a_journal_that_cannot_be_applied_is_dropped_not_kept_for_ever(self):
        state = self.root / "state"
        state.mkdir()
        (state / "ledger.jsonl").write_text('{"keep": 1}\n')
        for journal in ({"ledger_size": 0, "lines": [{"a": 1}], "seen": 5},
                        {"ledger_size": "x", "lines": [], "seen": {}},
                        {"lines": [], "seen": {}},
                        {"ledger_size": 0, "lines": 5, "seen": {}}):
            (state / "pending.json").write_text(json.dumps(journal))
            su.recover()
            self.assertFalse((state / "pending.json").exists())
        self.assertEqual((state / "ledger.jsonl").read_text(), '{"keep": 1}\n')  # nothing was cut
        self.hook("SessionEnd")
        self.assertEqual(len(self.ledger()), 3)

    def test_a_journal_with_values_no_commit_writes_is_dropped_whatever_error_it_would_raise(self):
        state = self.root / "state"
        state.mkdir()
        (state / "ledger.jsonl").write_text('{"keep": 1}\n' * 3)
        for size in (-1, True, 2.5, "7", None):
            (state / "pending.json").write_text(
                json.dumps({"ledger_size": size, "lines": [{"x": 1}], "seen": {}}))
            su.recover()
            self.assertFalse((state / "pending.json").exists(), size)
        self.assertEqual((state / "ledger.jsonl").read_text(), '{"keep": 1}\n' * 3)

    def test_the_text_summary_survives_a_lone_surrogate_in_a_model_name(self):
        broken = write_session(self.root, [assistant("m1", "claude-opus-5-5\ud800", output_tokens=3)],
                               session="cccccccc-0000-0000-0000-000000000000")
        self.hook("SessionEnd", session="cccccccc-0000-0000-0000-000000000000", transcript=broken)
        raw = io.BytesIO()
        out = io.TextIOWrapper(raw, encoding="utf-8")
        with mock.patch("sys.stdout", out):
            self.assertEqual(su.main(["x", "summary"]), 0)
            out.flush()
        self.assertIn(b"claude-opus-5-5\\ud800", raw.getvalue())

    def test_a_corrupt_journal_is_dropped_and_recording_goes_on(self):
        state = self.root / "state"
        state.mkdir()
        (state / "pending.json").write_text("{not json")
        self.hook("SessionEnd")
        self.assertEqual(len(self.ledger()), 2)
        self.assertFalse((state / "pending.json").exists())

    def test_sweep_stops_at_its_time_budget(self):
        self.hook("Stop")
        self.append("m2", output_tokens=11)
        os.utime(self.transcript, (time.time() + 5, time.time() + 5))
        su.sweep(budget_s=0)
        self.assertEqual(len(self.ledger()), 2)


class LockTest(RecordCase):
    def test_session_end_gives_up_on_a_held_lock_quickly_and_the_sweep_records_it_later(self):
        su.announce(SESSION, str(self.transcript), "my-project")
        with mock.patch.object(su, "SESSION_END_LOCK_WAIT_S", 0.05), \
                mock.patch.object(su, "LOCK_WAIT_S", 5.0):
            with su.locked() as held:
                self.assertTrue(held.held)
                started = time.monotonic()
                self.hook("SessionEnd")
                self.assertLess(time.monotonic() - started, 2.0)
        self.assertEqual(self.ledger(), [])
        self.hook("SessionStart", session="aaaaaaaa-0000-0000-0000-000000000000",
                  transcript=self.root / "other.jsonl")
        self.assertEqual({line["session_id"] for line in self.ledger()}, {SESSION})
        self.assertEqual(len(self.ledger()), 2)


class FailureTest(RecordCase):
    def failing(self):
        calls = []

        def down(*args, **kwargs):
            calls.append(1)
            raise OSError("disk full")
        return calls, mock.patch.object(su, "record", side_effect=down)

    def test_a_failing_recording_is_repeated_once_per_interval_not_once_per_turn(self):
        calls, patch = self.failing()
        with patch:
            for _ in range(3):
                self.hook("Stop")
        self.assertEqual(len(calls), 1)

    def test_a_failing_session_in_the_sweep_does_not_keep_the_others_from_being_recorded(self):
        sessions = []
        for n in range(3):
            session = f"bbbbbbbb-0000-0000-0000-00000000000{n}"
            transcript = write_session(self.root, [assistant(f"x{n}", "claude-opus-5-5", output_tokens=5)],
                                       session=session)
            su.announce(session, str(transcript), "p")
            sessions.append(session)
        real = su.record

        def record(transcript, session_id, *args):
            if session_id == sessions[0]:
                raise OSError("disk full")
            return real(transcript, session_id, *args)
        with mock.patch.object(su, "record", side_effect=record):
            su.sweep()
        self.assertEqual({line["session_id"] for line in self.ledger()}, set(sessions[1:]))



class ReportTest(RecordCase):
    def test_line_names_total_and_each_agent_and_flags_unpriced_models(self):
        rows = [
            {"agent": "main", "agent_id": "", "model": "claude-opus-5-5", "total_tokens": 2_000_000,
             "cost_usd": 1.5},
            {"agent": "subagent:Explore", "agent_id": "a", "model": "claude-haiku-5-5",
             "total_tokens": 40_000, "cost_usd": 0.01},
            {"agent": "subagent:Explore", "agent_id": "b", "model": "claude-future-9",
             "total_tokens": 1_000, "cost_usd": None},
        ]
        line = su.summary_line(su.summarize(rows))
        self.assertIn("1.51 USD", line)
        self.assertIn("main 1.50 USD / 2.00M", line)
        self.assertIn("subagent:Explore ×2 0.01 USD / 41k", line)
        self.assertIn("no price for claude-future-9", line)

    def test_report_reads_a_transcript_and_summary_reads_the_ledger(self):
        out = io.StringIO()
        with mock.patch("sys.stdout", out):
            code = su.main(["x", "report", "--transcript", str(self.transcript)])
        self.assertEqual(code, 0)
        self.assertIn("Cost (API-equivalent)", out.getvalue())
        self.hook("SessionEnd")
        data = su.ledger_summary(7)
        self.assertEqual(sorted(data["by_agent"]), ["main", "subagent:web-fetch"])
        self.assertGreater(data["total_cost_usd"], 0)

    def test_summary_names_the_unpriced_models_of_the_ledger(self):
        state = self.root / "state"
        state.mkdir()
        priced = {"at": "2026-12-22T10:00:00Z", "agent": "main", "model": "claude-opus-5-5",
                  "total_tokens": 1, "cost_usd": 1.0, "priced": True}
        lines = [priced, {**priced, "model": "claude-future-9", "cost_usd": 0.0, "priced": False}]
        (state / "ledger.jsonl").write_text("".join(json.dumps(line) + "\n" for line in lines))
        week = su.ledger_summary(7, su._epoch("2026-12-22T12:00:00Z"))
        self.assertEqual(week["unpriced_models"], ["claude-future-9"])
        out = io.StringIO()
        with mock.patch("sys.stdout", out), mock.patch.object(su, "ledger_summary", return_value=week):
            su.main(["x", "summary"])
        self.assertIn("no price for claude-future-9", out.getvalue())

    def test_summary_days_counts_today_and_the_days_before_it_and_no_more(self):
        state = self.root / "state"
        state.mkdir()
        base = {"agent": "main", "model": "claude-opus-5-5", "total_tokens": 1, "cost_usd": 1.0,
                "priced": True}
        days = ("2026-12-22", "2026-12-21", "2026-12-20")
        (state / "ledger.jsonl").write_text(
            "".join(json.dumps({**base, "at": f"{day}T10:00:00Z"}) + "\n" for day in days))
        now = su._epoch("2026-12-22T12:00:00Z")
        self.assertEqual(list(su.ledger_summary(1, now)["by_day"]), ["2026-12-22"])
        self.assertEqual(list(su.ledger_summary(2, now)["by_day"]), ["2026-12-21", "2026-12-22"])
        self.assertEqual(len(su.ledger_summary(3, now)["by_day"]), 3)

    def test_report_without_a_transcript_fails_clearly(self):
        with mock.patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": ""}), \
                mock.patch("sys.stderr", io.StringIO()):
            self.assertEqual(su.main(["x", "report"]), 1)


class PluginLayoutTest(unittest.TestCase):
    """The plugin must stay standalone: nothing from the repo it was written in."""

    def test_hooks_use_the_plugin_root_and_every_event_is_registered(self):
        hooks = json.loads((SCRIPT.parents[1] / "hooks" / "hooks.json").read_text())["hooks"]
        self.assertEqual(sorted(hooks), ["SessionEnd", "SessionStart", "Stop"])
        for groups in hooks.values():
            for group in groups:
                for hook in group["hooks"]:
                    self.assertIn("${CLAUDE_PLUGIN_ROOT}/scripts/session_usage.py", hook["command"])

    def test_plugin_files_carry_no_private_references(self):
        for path in SCRIPT.parents[1].rglob("*"):
            if path.is_file() and path.suffix in {".py", ".json", ".md"} and "tests" not in path.parts:
                text = path.read_text(encoding="utf-8")
                for needle in ("localhost:", "127.0.0.1", "/home/", "/Users/", "monorepo"):
                    self.assertNotIn(needle, text, f"{needle} in {path.name}")


if __name__ == "__main__":
    unittest.main()
