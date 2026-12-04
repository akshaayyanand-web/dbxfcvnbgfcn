# Prop-firm plan: order flow + options context (NQ/ES micros)

The plan has three steps:
1. **Prove the setups in practice for free.**
2. **Buy evaluations only after a GO from the analyser.**
3. **Keep a fixed evaluation budget.**

Everything here is based on what held up in the research. Results and scripts are in `research/results/cook10/`.

## Tools in this repo
| File | What it does |
|---|---|
| `ATAS/FailedAuction.cs` | ATAS strategy for setup 1. Alert-only by default; set "Auto trade" to on to send orders. Run it in **Market Replay** on NQ/ES first: that's the real-NQ test |
| `ATAS/AbsorptionReversal.cs` | Absorption at new lows/highs. Use it as a **filter** (don't fade a level that is clearly being defended), not as a trigger |
| `journal/gamma_today.py` | Run before the NY open. It prints today's GEX regime from SqueezeMetrics' free data |
| `journal/trades_TEMPLATE.csv` | Copy it to `trades.csv` and log **every** trade, including replay and sim trades |
| `journal/analyze_journal.py` | `python analyze_journal.py trades.csv`: R per trade after commissions, results by setup, level, gamma, hour and mode, the GO/NO-GO check, and your odds of passing an evaluation |

## The two setups
**1. Failed auction / trapped aggressors.** This is the main setup. It leaned positive in 7 of 8 tested combinations and survived costs, but on crypto data, so it isn't proven on NQ yet.
- Levels: the previous session's high and low, and its value-area high and low.
- A 5-minute bar closes **beyond** a level with bar delta of **at least 2 standard deviations** in the breakout direction.
- Within 3 bars, a bar closes **back inside** the level. **Fade it** at the next bar.
- Stop 0.25 ATR beyond the extreme. Target 2R, or exit after 2 hours.

**2. Delta surge / VPIN follow.** This is the second setup. It was positive on BTC and ETH in both years.
- Unusually one-sided aggressive flow, roughly a 3-bar delta of at least 2.5 standard deviations.
- Trade **with** it for 30–60 minutes. Stop 1 ATR.

## Options context (gamma)
Run `gamma_today.py` before the open. In S&P data from 2011 to 2026:
- **Low-GEX days** (bottom 20% of the last year) had **ranges 43% wider** and more often closed outside their first-hour range. Favour setup 2, expect bigger moves, and be careful fading.
- **High-GEX days** (top 20%) were narrow and mean-reverting. Favour setup 1.
- GEX tells you the **type** of day, not its direction. Log it with every trade so the analyser can show whether it helps **your** results.

## Rules (for a $50K end-of-day account, $2,000 drawdown, $3,000 target)
- Trade **MNQ/MES** only, at **$150–200 risk per trade**. Never use the $500 "lottery" size: the simulation showed it gets you paid on only about 5% of attempts.
- **2 losses or −$400 in a day: stop.** Maximum 3 trades a day.
- Trade only **09:30–12:00 New York** (18:30–21:00 UAE time in winter, 17:30–20:00 in summer), and only the two setups.
- Firm choice: end-of-day drawdown (not intraday trailing), no activation fee, cheap evaluation, and a Rithmic or similar feed that works in ATAS.

## Path to a paid evaluation
1. **Weeks 1–4:** ATAS **Market Replay or sim only.** Log every trade.
2. Run `python analyze_journal.py trades.csv`. Buy evaluations **only on GO**: at least 50 practice trades, averaging **+0.20R or better after commissions**, with a worst losing streak of 6 or fewer. If it says NO-GO, look at which setup, level or gamma regime is losing, drop it, and practise another 4 weeks.
3. **Fixed budget:** for example, 3 evaluations. If they're used up, stop and review with the analyser. **Never reload after a fail.**
4. Keep logging during evaluations and funded trading (mode = eval or funded). If your live results fall well below your practice results, stop and review.

## Honest expectations
- No setup here is proven on NQ yet. Your replay log is the proof.
- Our best measured edges are about +0.03R to +0.16R per trade. At $150 risk, a $3,000 target needs about 20R, which means **weeks to months, not days**.
- Keep this separate from your savings. The IBKR portfolio in `portfolio/` is the main money plan.
