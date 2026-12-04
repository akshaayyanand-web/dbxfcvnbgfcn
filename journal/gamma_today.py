"""Daily gamma regime for the S&P / Nasdaq session (SqueezeMetrics' free DIX/GEX file). Standard library only.
Run before the NY open:  python gamma_today.py
GEX is ranked against the previous 252 trading days. Tested 2011-2026 on the S&P cash session (research/results/cook10/gex_check.txt):
the day after a low-GEX reading (bottom 20%) had ~43% wider ranges (1.12 vs 0.78 ATR) and closed outside its first-hour range more often
(68% vs 61%) than the day after a high-GEX reading. It describes the TYPE of day, not its direction.
"""
import csv, io, urllib.request
URL = "https://squeezemetrics.com/monitor/static/DIX.csv"
raw = urllib.request.urlopen(urllib.request.Request(URL, headers={"User-Agent": "Mozilla/5.0"}), timeout=30).read().decode()
rows = list(csv.DictReader(io.StringIO(raw))); gex = [float(r["gex"]) for r in rows]; last = rows[-1]
hist = gex[-253:-1]; pct = sum(g < gex[-1] for g in hist) / len(hist)
if pct <= 0.2: regime, plan = "LOW gamma (bottom 20%)", "wide, trend-prone day: favour DELTA SURGE continuation; expect bigger ranges; fewer fades"
elif pct >= 0.8: regime, plan = "HIGH gamma (top 20%)", "narrow, mean-reverting day: favour FAILED AUCTION fades at PDH/PDL/VAH/VAL; expect small ranges"
else: regime, plan = "MIDDLE", "normal day: both setups allowed, standard size"
print(f"SqueezeMetrics data for {last['date']}: S&P {float(last['price']):.2f} | GEX ${gex[-1]/1e9:.2f}bn (percentile {100*pct:.0f}% of the last year) | DIX {float(last['dix']):.3f}")
print(f"Regime: {regime} -> {plan}")
print("Log it in the 'gamma' column of trades.csv: low = 'neg', high = 'pos', middle = 'mid'.")
