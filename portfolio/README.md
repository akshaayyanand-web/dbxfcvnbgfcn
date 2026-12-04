# Core-satellite ETF book (40/40/20): month-end routine

This is the only allocation from the research that held up on 2011–2026 data. Over that period it made about **10.1% a year** with a worst drop of **−17%**, against the S&P's about 13.0% and −34%. Return per unit of risk was about the same: 0.76 against 0.72. It's a drawdown-reduction tool, not a way to beat the market. The evidence is in `research/results/cook10/blueprint_book.csv`.

## Once a month, on the last trading day
1. Run `python month_end_signals.py --hold CSPX=<usd> CNDX=<usd> IGLN=<usd> IB01=<usd>` with your current values from IBKR. It needs Python 3 and nothing else.
2. Check that the printed prices match IBKR.
3. Trade if any sleeve's holding changed, or at quarter-end. Otherwise you can skip while the biggest weight gap is under 5 points.
4. Place **limit orders at the mid-price** on the LSE USD lines (CSPX, CNDX, IGLN, IB01). London is open 12:00–20:30 UAE time in winter (11:00–19:30 in summer). Avoid the first and last 15 minutes.

## Rules
| Sleeve | Weight | Rule (checked at the month-end close) |
|---|---|---|
| 1 | 40% | CSPX if it closed above its 200-day SMA, else IB01 |
| 2 | 40% | Whichever of CNDX, CSPX or IGLN has the best 12-month return, if it beats IB01; else IB01 |
| 3 | 20% | IGLN if it closed above its 100-day SMA, else IB01 |

## Notes
- The tool uses Yahoo Finance prices, which are free and unofficial. Always check them against IBKR before trading.
- Irish UCITS funds still pay 15% US withholding on dividends inside the fund (about 0.2% a year on CSPX). They avoid the 30% rate and US estate tax.
- The alternative from the same research is **100% CSPX or VWRA held without timing rules**. Over 2011–2026 it made more money, with deeper drops along the way.
- This is a research tool, not financial advice.
