# Out-of-sample confirmation on ETH (never used to find anything): A1 absorption and O6 (A1 + selling climax), rules copied unchanged from fptest/fpmore,
# built from the ETH full-detail footprint (fp2/, $1 bins = about the same share of price as BTC's $10 bins). 5-min bars, stop 0.25 ATR, exit 2 h.
import numpy as np, pandas as pd, sys
sys.argv = ["x"]; src = open("ofl.py").read(); exec(src[:src.index("def signals(")])
bars, lev = load("ETHUSDT"); B = build(bars, lev, 5, 1.0)
O, H, L, C = (B[c].to_numpy(float) for c in ("o", "h", "l", "c")); T = B.index; N = len(C); V = (B.buy + B.sell).to_numpy(); D = (B.buy - B.sell).to_numpy()
pc = np.r_[C[0], C[:-1]]; A = pd.Series(np.maximum(H - L, np.maximum(abs(H - pc), abs(L - pc)))).ewm(alpha=1 / 14, adjust=False).mean().to_numpy()
med = lambda x: pd.Series(x).rolling(288, min_periods=144).median().shift(1).to_numpy()
rng = np.maximum(H - L, 1e-9); up = (C - L) >= .5 * rng; dn = (H - C) >= .5 * rng
nlo = L < pd.Series(L).rolling(20).min().shift(1).to_numpy(); nhi = H > pd.Series(H).rolling(20).max().shift(1).to_numpy()
ls, hb = np.nan_to_num(B.lo_sell.to_numpy(float)), np.nan_to_num(B.hi_buy.to_numpy(float))
a1L = nlo & (ls >= 3 * med(ls)) & (ls >= .25 * V) & up; a1S = nhi & (hb >= 3 * med(hb)) & (hb >= .25 * V) & dn
s = pd.Series(D); dz = ((s - s.rolling(288, min_periods=144).mean().shift(1)) / s.rolling(288, min_periods=144).std().shift(1)).to_numpy()
SPLIT = pd.Timestamp("2025-11-01", tz="UTC"); tt = lambda v: round(v.mean() / v.std(ddof=1) * np.sqrt(len(v)), 2) if len(v) > 2 else np.nan; rows = []
for nm, sl, ss in (("A1 absorption (ETH)", a1L, a1S), ("O6 A1 + climax (ETH)", a1L & (dz < -2), a1S & (dz > 2)), ("A1 in US hours (ETH)", a1L & ((T.hour * 60 + T.minute >= 810) & (T.hour * 60 + T.minute < 1200)), a1S & ((T.hour * 60 + T.minute >= 810) & (T.hour * 60 + T.minute < 1200)))):
    out = []; busy = -1
    for k in np.where(sl | ss)[0]:
        if k <= busy or k + 25 >= N or not np.isfinite(A[k]): continue
        d = 1 if sl[k] else -1; e = O[k + 1]; stop = (L[k] - .25 * A[k]) if d > 0 else (H[k] + .25 * A[k]); risk = d * (e - stop); x = None
        for q in range(k + 1, k + 25):
            if (d > 0 and L[q] <= stop) or (d < 0 and H[q] >= stop): x = stop if q == k + 1 else (min(O[q], stop) if d > 0 else max(O[q], stop)); break
        if x is None: q = k + 24; x = C[q]
        out.append((T[k], d * (x - e) / risk, e / risk)); busy = q
    Dd = pd.DataFrame(out, columns=["t", "gR", "pxR"]); r = dict(rule=nm, trades=len(Dd), stop_pct=round(100 / Dd.pxR.median(), 3))
    for c in (0, .0001, .0002):
        R = Dd.gR - c * Dd.pxR; r[f"R@{c*100:.2f}%"] = round(R.mean(), 3)
        if c == 0: r.update(t_gross=tt(R), y1_gross=round(R[Dd.t < SPLIT].mean(), 3), y2_gross=round(R[Dd.t >= SPLIT].mean(), 3))
    rows.append(r)
R = pd.DataFrame(rows); pd.set_option("display.width", 250); print(R.to_string(index=False)); R.to_csv("ethconfirm.csv", index=False)
