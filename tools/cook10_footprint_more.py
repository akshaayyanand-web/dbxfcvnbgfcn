# More real-order-flow ideas on the 5-min BTC footprint (fp/), all built around / compared with A1 absorption. Rules fixed before running.
# Common: entry next bar open (O2/O-confirm: the bar after confirmation), stop 0.25 ATR beyond the signal extreme, exit after 2 h (24 bars).
#  O1 A1 with trend      : A1 longs only when close > EMA(288) (24 h), shorts only below    O1x A1 against trend (the opposite)
#  O2 A1 + confirmation  : the NEXT bar closes above the absorption bar's high (trapped sellers) -> enter the bar after; stop under the absorption low
#  O3 A1 in US hours     : signal bar 13:30-20:00 UTC (NQ/ES cash session)                   O3x A1 outside US hours
#  O4 effort, no result  : new 20-bar low, volume >= 2x 1-day median, range <= 0.5 ATR (no side info)
#  O5 no supply          : new 20-bar low on volume <= 0.5x median, close in upper half
#  O6 A1 + climax        : A1 and bar delta z < -2 (selling climax absorbed)
import numpy as np, pandas as pd
src = open("fptest2.py").read(); exec(src[:src.index("SPLIT = ")])
SPLIT = pd.Timestamp("2025-11-01", tz="UTC"); tt = lambda v: round(v.mean() / v.std(ddof=1) * np.sqrt(len(v)), 2) if len(v) > 2 else np.nan
a1L, a1S = (np.nan_to_num(x).astype(bool) for x in S["A1 heavy selling absorbed"])
ema = pd.Series(C).ewm(span=288, adjust=False).mean().to_numpy(); hr = T.hour * 60 + T.minute; us = (hr >= 810) & (hr < 1200)
mVd = pd.Series(D); dz = ((mVd - mVd.rolling(288, min_periods=144).mean().shift(1)) / mVd.rolling(288, min_periods=144).std().shift(1)).to_numpy()
# O2: confirmation -> signal moves to bar k+1, stop stays at bar k's extreme
cL = np.zeros(N, bool); cS = np.zeros(N, bool); stL = np.full(N, np.nan); stS = np.full(N, np.nan)
for k in np.where(a1L)[0]:
    if k + 1 < N and C[k + 1] > H[k]: cL[k + 1] = True; stL[k + 1] = L[k] - .25 * A[k]
for k in np.where(a1S)[0]:
    if k + 1 < N and C[k + 1] < L[k]: cS[k + 1] = True; stS[k + 1] = H[k] + .25 * A[k]
X = {"A1 baseline (as before)": (a1L, a1S, None), "O1 A1 with trend": (a1L & (C > ema), a1S & (C < ema), None), "O1x A1 against trend": (a1L & (C < ema), a1S & (C > ema), None),
     "O2 A1 + confirmation bar": (cL, cS, (stL, stS)), "O3 A1 in US hours": (a1L & us, a1S & us, None), "O3x A1 outside US hours": (a1L & ~us, a1S & ~us, None),
     "O4 effort, no result": (newlo & (V >= 2 * mV) & ((H - L) <= .5 * A), newhi & (V >= 2 * mV) & ((H - L) <= .5 * A), None),
     "O5 no supply / no demand": (newlo & (V <= .5 * mV) & upper, newhi & (V <= .5 * mV) & lower, None), "O6 A1 + selling climax": (a1L & (dz < -2), a1S & (dz > 2), None)}
def tr2(sl, ss, stops):
    out = []; busy = -1
    for k in np.where(sl | ss)[0]:
        if k <= busy or k + 25 >= N or not np.isfinite(A[k]): continue
        d = 1 if sl[k] else -1; e = O[k + 1]
        stop = (stops[0][k] if d > 0 else stops[1][k]) if stops else ((L[k] - .25 * A[k]) if d > 0 else (H[k] + .25 * A[k]))
        risk = d * (e - stop)
        if not np.isfinite(risk) or risk <= 0: continue
        x = None
        for q in range(k + 1, k + 25):
            if (d > 0 and L[q] <= stop) or (d < 0 and H[q] >= stop): x = stop if q == k + 1 else (min(O[q], stop) if d > 0 else max(O[q], stop)); break
        if x is None: q = k + 24; x = C[q]
        out.append((T[k], d * (x - e) / risk, e / risk)); busy = q
    return pd.DataFrame(out, columns=["t", "gR", "pxR"])
rows = []
for nm, (sl, ss, stops) in X.items():
    Dd = tr2(np.nan_to_num(sl).astype(bool), np.nan_to_num(ss).astype(bool), stops)
    if len(Dd) < 30: rows.append(dict(rule=nm, trades=len(Dd))); continue
    r = dict(rule=nm, trades=len(Dd), stop_pct=round(100 / Dd.pxR.median(), 3))
    for c in (0, .0001, .0002):
        R = Dd.gR - c * Dd.pxR; r[f"R@{c*100:.2f}%"] = round(R.mean(), 3)
        if c == 0: r.update(t_gross=tt(R), y1_gross=round(R[Dd.t < SPLIT].mean(), 3), y2_gross=round(R[Dd.t >= SPLIT].mean(), 3))
        if c == .0001: r.update(t_y1=tt(R[Dd.t < SPLIT]), t_y2=tt(R[Dd.t >= SPLIT]))
    rows.append(r)
R = pd.DataFrame(rows); pd.set_option("display.width", 250); print(R.to_string(index=False)); R.to_csv("fpmore.csv", index=False)
