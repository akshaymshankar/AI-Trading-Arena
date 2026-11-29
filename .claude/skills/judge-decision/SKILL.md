---
name: judge-decision
description: >-
  The judge between the bull and bear cases. Scores the same evidence for both
  sides with one fixed, symmetric formula, throws out claims that cite no data,
  and gives one call: BUY, SELL or NO ACTION, with the score that produced it.
  Use when the decision-maker agent has both cases, or when the user says
  "judge AAPL", "bull or bear?", "who wins, bulls or bears". Paper trading
  education only; not investment advice.
argument-hint: "<evidence.json> or <US ticker>"
---

# judge-decision

You judge the evidence, not the writing. A long, confident case scores the
same as a short, timid one. The call comes from `judge.py`, which treats both
sides the same: a chart and the same chart upside down get equal and opposite
scores (`tests/test_judge.py` proves it).

## Step 1: score

From the project folder (Windows: `.venv\Scripts\python.exe`, Mac and Linux:
`.venv/bin/python`). If there is no evidence file yet, make one first, in a scratch or
temporary folder, never in the project folder:

```bash
.venv/Scripts/python.exe .claude/skills/judge-decision/judge.py evidence AAPL --region US --out <scratch folder>/evidence-AAPL.json
.venv/Scripts/python.exe .claude/skills/judge-decision/judge.py score <scratch folder>/evidence-AAPL.json
```

The score output includes `what_changes_it`: the rule nearest to changing the call, with the number it needs.

## Step 2: how the score works

Eleven signals, each from -1 (bear) to +1 (bull), times its weight (15 in all):

| signal | weight | signal | weight |
| --- | --- | --- | --- |
| price vs 50-day average | 2.0 | today's move x volume | 1.0 |
| price vs 200-day average | 1.5 | price vs VWAP | 1.0 |
| 20-day vs 50-day average | 1.5 | 9-bar vs 21-bar (5-minute) | 1.0 |
| 20-day change | 1.5 | market regime (US) | 1.5 |
| 20-day change vs the index | 1.5 | news tilt (US, weak) | 0.5 |
| 14-day RSI (counts less past 70 or 30, against past about 83 or 17) | 1.0 | | |

Changes are measured as log changes, so a 10 % rise and the fall that undoes it count the same.
Bull points add up the positive parts, bear points the negative parts.
`net` = (bull - bear) / the weight that had data.

| call | when |
| --- | --- |
| **BUY** | net +0.25 or more, and bull points at least 1.5 x bear points |
| **SELL** | net -0.25 or less, and bear points at least 1.5 x bull points |
| **NO ACTION** | anything else, or any veto below |

When one side has 0 points, the 1.5 x rule is met by any positive score for the other side; the net rule still
applies.

Vetoes, always NO ACTION: less than 60 % of the evidence available; average
daily range over 6 %; prices stale while the market is open.

## Step 3: check the cases

For each numbered claim in the bull and bear cases:

- Keep it if its field and value match the evidence file.
- Mark it **thrown out** if it cites no field, a wrong value, or something not
  in the file.

The checked cases explain the call. They never change the score.

## Step 4: the verdict

```
VERDICT  <symbol>: BUY | SELL | NO ACTION   (paper trading, education only)
Score: bull <points>  bear <points>  net <net>  coverage <%>  confidence <0-1>
Decided by: <the 2 or 3 signals with the largest points, with their values>
Bull case: <n> claims kept, <n> thrown out (<why>)
Bear case: <n> claims kept, <n> thrown out (<why>)
Vetoes: <none | the veto>
Changes the call: <from what_changes_it>
```

You may lower a call to NO ACTION, and say why, if you find a problem the
formula cannot see (for example an earnings report today, or an evidence file
whose `at` time is more than an hour old while the market is open: make a new one). You may never raise it, and never turn BUY into SELL or
SELL into BUY.

## What SELL means here

SELL means the evidence favours the bears: close a paper long, or don't open
one. A new paper short also needs the `short-seller` rules (a bear market and a
stop). In India the data is more than 30 days old, so every call there is
practice on a past session.

## What it never does

- Never changes the formula or the thresholds to reach a call.
- Never treats a call as advice, never trades, never connects to a broker.
- Never calls simulated results real returns. Not investment advice.
