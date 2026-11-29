"""The decision-maker's judge: fair to both sides, and careful. Offline: python -m unittest discover tests"""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKILL = ROOT / ".claude/skills/judge-decision/judge.py"
spec = importlib.util.spec_from_file_location("judge", SKILL)
judge = importlib.util.module_from_spec(spec)
spec.loader.exec_module(judge)


def series(daily_pct: float, n: int = 260, start: float = 100.0, wobble: float = 0.4):
    """Daily bars drifting by daily_pct a day, with a small zig-zag so RSI is not extreme."""
    t0 = datetime(2025, 9, 1, tzinfo=timezone.utc)
    bars, p = [], start
    for k in range(n):
        p *= 1 + daily_pct / 100 + (wobble / 100 if k % 2 else -wobble / 100)
        bars.append({"time": int((t0 + timedelta(days=k)).timestamp()), "open": p, "high": p * 1.01, "low": p * 0.99,
                     "close": p, "volume": 1_000_000 * (1.6 if k == n - 1 else 1)})
    return bars


def mirror(bars):
    """The same chart upside down: every move reversed."""
    out, p = [], bars[0]["close"]
    for a, b in zip(bars, bars[1:]):
        p *= a["close"] / b["close"]
        out.append({**b, "open": p, "high": p * 1.01, "low": p * 0.99, "close": p})
    return [{**bars[0]}] + out


def evidence(daily, index, intraday_up: bool | None = True, regime=None, tilt=None):
    ev = {"symbol": "TEST", "region": "US", "practice_data": False, "daily": judge._daily_facts(daily), "intraday": {}}
    ev["daily"]["index_ret_20d_pct"] = round((index[-1]["close"] / index[-21]["close"] - 1) * 100, 2)
    if intraday_up is not None:
        k = 1 if intraday_up else -1
        ev["intraday"] = {"price": 100 + k * 0.4, "vwap": 100.0, "sma9": 100 + k * 0.2, "sma21": 100.0, "bars_today": 40}
    if regime is not None:
        ev["regime"] = {"label": "x", "score": regime, "why": ""}
    if tilt is not None:
        ev["news"] = {"tilt": tilt, "headlines": []}
    return ev


class NoBias(unittest.TestCase):
    def test_a_chart_and_its_mirror_score_equal_and_opposite(self):
        for drift in (0.3, 0.15, -0.2):
            up, flat = series(drift), series(0.0)
            a = judge.score(evidence(up, flat, True, 30, 0.4))
            b = judge.score(evidence(mirror(up), mirror(flat), False, -30, -0.4))
            # moving averages of a mirrored chart are not exact mirrors, so allow a tenth of a point out of 15
            self.assertAlmostEqual(a["bull_points"], b["bear_points"], delta=0.1)
            self.assertAlmostEqual(a["bear_points"], b["bull_points"], delta=0.1)
            self.assertAlmostEqual(a["net"], -b["net"], delta=0.01)
            self.assertEqual({"BUY": "SELL", "SELL": "BUY", "NO ACTION": "NO ACTION"}[a["call"]], b["call"])

    def test_every_signal_can_point_both_ways_by_the_same_amount(self):
        self.assertEqual(sorted(judge.signals({})), sorted(k for k, _, _ in judge.SIGNALS))
        self.assertAlmostEqual(judge.TOTAL, sum(w for _, w, _ in judge.SIGNALS))

    def test_the_written_cases_cannot_change_the_score(self):
        ev = evidence(series(0.3), series(0.0), True, 30)
        loud = {**ev, "bull_case": "MASSIVE BUY!!! " * 50, "bear_case": "certain crash"}
        self.assertEqual(judge.score(ev), judge.score(loud))


class Calls(unittest.TestCase):
    def test_clear_uptrend_is_a_buy_and_clear_downtrend_a_sell(self):
        self.assertEqual(judge.score(evidence(series(0.3), series(0.0), True, 30, 0.3))["call"], "BUY")
        self.assertEqual(judge.score(evidence(mirror(series(0.3)), series(0.0), False, -30, -0.3))["call"], "SELL")

    def test_mixed_evidence_is_no_action(self):
        # a gentle uptrend on the daily chart, but a falling day, a bearish market and bad news
        for drift in (0.05, 0.1):
            r = judge.score(evidence(series(drift), series(0.0), False, -50, -1))
            self.assertEqual(r["call"], "NO ACTION", drift)
            self.assertGreater(r["bull_points"] * r["bear_points"], 0)

    def test_a_strong_trend_still_wins_over_one_bad_day(self):
        self.assertEqual(judge.score(evidence(series(0.3), series(0.0), False, -40, -0.8))["call"], "BUY")

    def test_flat_is_no_action(self):
        self.assertEqual(judge.score(evidence(series(0.0), series(0.0), None))["call"], "NO ACTION")

    def test_missing_evidence_is_no_action(self):
        r = judge.score({"symbol": "X", "daily": {}, "intraday": {}})
        self.assertEqual((r["call"], r["coverage"]), ("NO ACTION", 0))
        self.assertTrue(r["vetoes"])

    def test_too_volatile_is_no_action(self):
        ev = evidence(series(0.3), series(0.0), True, 30)
        ev["daily"]["atr_pct"] = 9
        self.assertEqual(judge.score(ev)["call"], "NO ACTION")

    def test_stale_prices_while_open_is_no_action(self):
        ev = evidence(series(0.3), series(0.0), True, 30)
        ev["intraday"].update(market_open=True, quote_time=(datetime.now(timezone.utc) - timedelta(hours=2)).isoformat())
        self.assertEqual(judge.score(ev)["call"], "NO ACTION")
        ev["intraday"]["market_open"] = False
        self.assertEqual(judge.score(ev)["call"], "BUY")

    def test_stretched_rsi_counts_less_then_against_and_mirrors_exactly(self):
        f = judge.rsi_signal
        self.assertEqual((f(50), f(70), f(30)), (0, 1, -1))
        self.assertLess(f(80), f(70))
        self.assertEqual(f(95), -0.5)
        for r in range(0, 101):
            self.assertAlmostEqual(f(r), -f(100 - r), places=9)
        for a, b in zip(range(60, 100), range(61, 101)):  # no sudden jumps
            self.assertLess(abs(f(a) - f(b)), 0.1)

    def test_a_rise_and_the_fall_that_undoes_it_score_the_same(self):
        up = judge.signals({"daily": {"ret_20d_pct": 25.0, "index_ret_20d_pct": 0.0}})
        down = judge.signals({"daily": {"ret_20d_pct": -20.0, "index_ret_20d_pct": 0.0}})
        self.assertAlmostEqual(up["momentum_20d"], -down["momentum_20d"])
        self.assertAlmostEqual(up["relative_20d"], -down["relative_20d"])

    def test_every_call_says_what_would_change_it(self):
        for ev in (evidence(series(0.3), series(0.0), True, 30), evidence(mirror(series(0.3)), series(0.0), False, -30),
                   evidence(series(0.0), series(0.0), None), {"daily": {}, "intraday": {}}):
            r = judge.score(ev)
            self.assertTrue(r["what_changes_it"], r["call"])
        self.assertIn("NO ACTION", judge.score(evidence(series(0.3), series(0.0), True, 30))["what_changes_it"])

    def test_skill_examples_never_write_into_the_project(self):
        for name in ("bullish-call", "bearish-call", "judge-decision"):
            text = (ROOT / f".claude/skills/{name}/SKILL.md").read_text(encoding="utf-8")
            self.assertNotIn("--out evidence-", text, name)

    def test_india_practice_works_without_news_or_regime(self):
        ev = evidence(series(0.3), series(0.0), True)
        ev.update(region="IN", practice_data=True)
        r = judge.score(ev)
        self.assertEqual(r["call"], "BUY")
        self.assertTrue(r["practice_data"])


class Files(unittest.TestCase):
    def test_skills_and_agent_exist_and_name_each_other(self):
        agent = (ROOT / ".claude/agents/decision-maker.md").read_text(encoding="utf-8")
        for name in ("bullish-call", "bearish-call", "judge-decision"):
            text = (ROOT / f".claude/skills/{name}/SKILL.md").read_text(encoding="utf-8")
            self.assertTrue(text.startswith(f"---\nname: {name}\n"), name)
            self.assertIn(name, agent)
            self.assertIn("judge.py", text)
            self.assertIn("not investment advice", text.lower())
        self.assertIn("tools: Bash, Read, Grep", agent)

    def test_score_runs_from_the_command_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "ev.json"
            f.write_text(json.dumps(evidence(series(0.3), series(0.0), True, 30)), encoding="utf-8")
            r = subprocess.run([sys.executable, str(SKILL), "score", str(f)], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["call"], "BUY")


if __name__ == "__main__":
    unittest.main()
