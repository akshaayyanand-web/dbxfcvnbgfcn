# ATAS absorption strategy (research / demo only)

`AbsorptionReversal.cs` is an ATAS chart strategy that trades heavy absorption read from ATAS's real footprint.

**Long:** the bar makes a new 20-bar low. Sellers hit the bid hard in the bottom 4 ticks: at least 3x the usual amount and at least 25% of the bar's volume. The bar still closes in its upper half. **Short:** the mirror image at the high.

## What the test on real order flow showed

Data: Binance BTCUSDT futures, every trade with its aggressor side, 5-minute footprint, Nov 2024 – Oct 2026.
Script: `tools/cook10_footprint_absorption.py`. Results: `research/results/cook10/fptest*.csv`.

| Version (stop 0.25 ATR beyond the extreme, exit after 2h) | Avg per trade | Nov 24 – Oct 25 | Nov 25 – Oct 26 |
|---|---|---|---|
| Before costs | **+0.25R** (score 2.66, 909 trades, 8 of 9 quarters positive) | +0.28R | +0.22R |
| 0.01% round-trip cost (CME futures-like) | +0.12R (score 1.3, not proven) | +0.14R | +0.10R |
| 0.02% cost | −0.01R | | |
| 0.09% cost (The5ers BTCUSD CFD) | −0.89R | | |
| Control: same setup without the order-flow condition, before costs | +0.08R | | |

- Real absorption carries direction information that the candle alone doesn't. It's about +0.17R per trade better than the control.
- The stops are tiny (about 0.09% of price), so costs decide everything. The strategy can only work on **futures with very low costs**. It is hopeless on CFDs (The5ers MT5) and on Binance taker fees.
- The test was on BTC. **NQ, ES and GC footprints may behave differently.** Test in ATAS Market Replay on your market before risking anything.
- The ATAS candle-shape "absorption" indicators tested earlier (JOAT, LunqFX, Zeiierman, etc.) had no edge at all. Only the real footprint version shows one.

## How to use it

1. Build it as a .NET class library in Visual Studio. Reference `ATAS.Indicators.dll`, `ATAS.Strategies.dll` and `ATAS.DataFeedsCore.dll` from the ATAS install folder. The file was written without the SDK, so fix any member names the compiler flags.
2. Copy the DLL to `Documents\ATAS\Strategies` and restart ATAS.
3. Open a 5-minute chart of the futures contract and add the strategy. Settings: contracts, stop, time exit, session hours (exchange time) and max trades per day.
4. **Run it in Market Replay for several months of data, then on sim.** Keep it only if it's positive after commissions and slippage on your market.
5. It can't trade your The5ers MT5 account. ATAS connects to futures brokers and data feeds (Rithmic, CQG and others).
