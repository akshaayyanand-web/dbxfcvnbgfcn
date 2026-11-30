# Absorption on a REAL footprint (Binance BTCUSDT futures aggTrades, aggressor side per trade; 5-min bars, $10 price bins). Rules fixed before running.
# Long side (shorts mirrored at the top with hi_buy / hi_sell):
#  A1 heavy selling absorbed  : new 20-bar low; seller-aggressor volume in the bottom 3 bins >= 3x its 1-day median and >= 25% of bar volume;
#                               bar still closes in its upper half (sellers hit the bid hard, price did not follow)
#  A2 delta divergence        : new 20-bar low; bar delta < 0 (net selling) but the bar closes green; volume >= 1.5x its 1-day median
#  A3 bid imbalance absorbed  : new 20-bar low; bottom-3-bin selling >= 3x bottom-3-bin buying and >= 3x its 1-day median; close in upper half
#  A4 = A1 at the previous UTC day's low (level context: within 0.25 ATR of it)
#  C0 control: new 20-bar low + close in upper half (no order-flow condition)      C1 control: C0 + volume >= 1.5x median (volume, no side info)
# Entry next bar open; stop 0.25 ATR beyond the signal bar's extreme; target 2R or 24-bar time exit. One position at a time.
# Costs: 0.02% round trip (CME-futures-like, what ATAS would trade) and 0.09% (The5ers BTCUSD CFD). Train Nov 2024 - Oct 2025, holdout Nov 2025 - Oct 2026.
import glob, numpy as np, pandas as pd
B = pd.concat([pd.read_pickle(f) for f in sorted(glob.glob("fp/BTCUSDT-*.pkl"))]).sort_index().astype(float); B = B[~B.index.duplicated()]
O, H, L, C = (B[c].to_numpy() for c in ("o", "h", "l", "c")); V = (B.buy + B.sell).to_numpy(); D = (B.buy - B.sell).to_numpy(); T = B.index; N = len(C)
pc = np.r_[C[0], C[:-1]]; A = pd.Series(np.maximum(H - L, np.maximum(abs(H - pc), abs(L - pc)))).ewm(alpha=1 / 14, adjust=False).mean().to_numpy()
med = lambda x: pd.Series(x).rolling(288, min_periods=144).median().shift(1).to_numpy()
rng = np.maximum(H - L, 1e-9); upper = (C - L) >= 0.5 * rng; lower = (H - C) >= 0.5 * rng
newlo = L < pd.Series(L).rolling(20).min().shift(1).to_numpy(); newhi = H > pd.Series(H).rolling(20).max().shift(1).to_numpy()
ls, lb, hb, hs = (B[c].to_numpy() for c in ("lo_sell", "lo_buy", "hi_buy", "hi_sell")); mls, mhb, mV = med(ls), med(hb), med(V)
day = T.floor("1D"); g = pd.DataFrame({"h": H, "l": L}, index=T).groupby(day).agg(h=("h", "max"), l=("l", "min")).shift(1)
pdl = g.l.reindex(day).to_numpy(); pdh = g.h.reindex(day).to_numpy()
S = {}
S["A1 heavy selling absorbed"] = (newlo & (ls >= 3 * mls) & (ls >= .25 * V) & upper, newhi & (hb >= 3 * mhb) & (hb >= .25 * V) & lower)
S["A2 delta divergence"] = (newlo & (D < 0) & (C > O) & (V >= 1.5 * mV), newhi & (D > 0) & (C < O) & (V >= 1.5 * mV))
S["A3 bid imbalance absorbed"] = (newlo & (ls >= 3 * lb) & (ls >= 3 * mls) & upper, newhi & (hb >= 3 * hs) & (hb >= 3 * mhb) & lower)
S["A4 A1 at previous-day low/high"] = (S["A1 heavy selling absorbed"][0] & (np.abs(L - pdl) <= .25 * A), S["A1 heavy selling absorbed"][1] & (np.abs(H - pdh) <= .25 * A))
S["C0 control: new low + close upper half"] = (newlo & upper, newhi & lower)
S["C1 control: C0 + high volume"] = (newlo & upper & (V >= 1.5 * mV), newhi & lower & (V >= 1.5 * mV))
def trades(sl, ss, cost, tgt=2.0, hold=24, rand=None):
    out = []; busy = -1; ks = np.where(sl | ss)[0]
    for k in ks:
        if k <= busy or k + hold + 1 >= N or not np.isfinite(A[k]): continue
        d = 1 if sl[k] else -1
        if rand is not None: d = 1 if rand.random() < .5 else -1
        e = O[k + 1]; stop = (L[k] - .25 * A[k]) if d > 0 else (H[k] + .25 * A[k])
        if rand is not None: stop = e - d * abs(e - ((L[k] - .25 * A[k]) if sl[k] else (H[k] + .25 * A[k])))
        risk = d * (e - stop)
        if risk <= 0: continue
        tp = e + d * tgt * risk if tgt else None; x = None
        for q in range(k + 1, k + 1 + hold):
            if (d > 0 and L[q] <= stop) or (d < 0 and H[q] >= stop): x = stop if q == k + 1 else (min(O[q], stop) if d > 0 else max(O[q], stop)); break
            if tp is not None and q > k + 1 and ((d > 0 and H[q] >= tp) or (d < 0 and L[q] <= tp)): x = tp; break
        if x is None: q = k + hold; x = C[q]
        out.append((T[k], (d * (x - e) - cost * e) / risk)); busy = q
    return pd.DataFrame(out, columns=["t", "R"])
SPLIT = pd.Timestamp("2025-11-01", tz="UTC"); tt = lambda v: round(v.mean() / v.std(ddof=1) * np.sqrt(len(v)), 2) if len(v) > 2 else np.nan; rows = []
print("bars:", N, T[0], "->", T[-1])
for nm, (sl, ss) in S.items():
    sl = np.nan_to_num(sl).astype(bool); ss = np.nan_to_num(ss).astype(bool)
    for cost, cl in ((.0002, "0.02% (futures)"), (.0009, "0.09% (The5ers CFD)")):
        for tgt, xl in ((2.0, "2R"), (0, "time 2h")):
            Dd = trades(sl, ss, cost, tgt)
            if len(Dd) < 20: rows.append(dict(rule=nm, cost=cl, exit=xl, trades=len(Dd))); continue
            a, h = Dd[Dd.t < SPLIT].R, Dd[Dd.t >= SPLIT].R
            rnd = [trades(sl, ss, cost, tgt, rand=np.random.default_rng(s)).R.mean() for s in range(20)] if cl.startswith("0.02") else [np.nan]
            rows.append(dict(rule=nm, cost=cl, exit=xl, trades=len(Dd), per_day=round(len(Dd) / ((T[-1] - T[0]).days), 2), win=round(100 * (Dd.R > 0).mean()), avgR=round(Dd.R.mean(), 3),
                             avgR_y1=round(a.mean(), 3), t_y1=tt(a), avgR_y2=round(h.mean(), 3), t_y2=tt(h), beats_random=round(100 * np.nanmean(np.array(rnd) < Dd.R.mean())) if np.isfinite(rnd[0]) else np.nan))
            print(rows[-1], flush=True)
R = pd.DataFrame(rows); pd.set_option("display.width", 250); print(R.to_string(index=False)); R.to_csv("fptest.csv", index=False)
