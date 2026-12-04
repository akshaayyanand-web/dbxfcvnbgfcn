# Gold 55-day breakout, 2-ATR initial stop, 3-ATR trailing stop from the best close, 120-day max, CFD costs (0.012%) + swap 4%/yr. Trade-by-trade detail.
import numpy as np, pandas as pd, sys
sys.argv = ["x"]; src = open("fiveR.py").read(); exec(src[:src.index("def run(sym):")])
m = load_hd("XAUUSD"); b = rs(m, "1D", "XAU"); O, H, L, C = (b[c].to_numpy() for c in "ohlc"); A = atr(b); T = b.index; cost, swp = COST["XAU"], SWAP["XAU"]
h55 = pd.Series(H).rolling(55).max().shift(1).to_numpy(); l55 = pd.Series(L).rolling(55).min().shift(1).to_numpy()
rows = []; busy = -1
for k in np.where((C > h55) | (C < l55))[0]:
    if k <= busy or k + 1 >= len(C): continue
    d = 1 if C[k] > h55[k] else -1; e = O[k + 1]; risk = 2 * A[k]; st = e - d * risk; best = e; x = None; why = "time (120d)"
    for q in range(k + 1, min(k + 121, len(C))):
        if (d > 0 and L[q] <= st) or (d < 0 and H[q] >= st): x = st if q == k + 1 else (min(O[q], st) if d > 0 else max(O[q], st)); why = "trailing stop"; break
        best = max(best, C[q]) if d > 0 else min(best, C[q]); st = max(st, best - 3 * A[q]) if d > 0 else min(st, best + 3 * A[q])
    if x is None:
        q = min(k + 120, len(C) - 1); x = C[q]; why = "time (120d)" if q == k + 120 else "STILL OPEN (marked at last close)"
    days = (T[q] - T[k + 1]).days; R = (d * (x - e) - cost * e - swp / 365 * days * e) / risk
    rows.append(dict(entry=T[k + 1].date(), dir="LONG" if d > 0 else "SHORT", entry_px=round(e, 2), stop_dist=round(risk, 2), exit=T[q].date(), exit_px=round(x, 2), how=why, days=days, R=round(R, 2))); busy = q
D = pd.DataFrame(rows); D["exit"] = pd.to_datetime(D.exit); D["entry"] = pd.to_datetime(D.entry)
pd.set_option("display.width", 200); print("data:", T[0].date(), "->", T[-1].date())
print("\nALL YEARS, R by exit year:", D.groupby(D.exit.dt.year).R.agg(["count", "sum"]).round(2).T.to_string())
y = D[(D.exit >= "2026-01-01") | (D.entry >= "2026-01-01")]
print("\n2026 TRADES (exited in 2026 or still open):"); print(y.to_string(index=False))
tot = y.R.sum(); print(f"\n2026 total: {tot:+.2f}R from {len(y)} trades ({(y.R > 0).sum()} winners)")
for r in (0.5, 1.0, 2.0): print(f"  at {r}% risk per trade on $10,000: {tot * r:+.1f}%  =  ${tot * r * 100:+,.0f}   (simple, not compounded)")
D.to_csv("gold55_trades.csv", index=False)
