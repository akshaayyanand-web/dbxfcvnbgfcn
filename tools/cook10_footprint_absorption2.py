# Follow-up on fptest.py: A1 / A3 vs control C0 with GROSS (no cost), 0.01% (NQ futures-like), 0.02%; stop 0.25 / 1.0 ATR beyond the extreme; exits 2R / 2h / 4h.
import numpy as np, pandas as pd
src = open("fptest.py").read(); exec(src[:src.index("def trades(")])
def trades(sl, ss, cost, tgt, hold, stopx):
    out = []; busy = -1
    for k in np.where(sl | ss)[0]:
        if k <= busy or k + hold + 1 >= N or not np.isfinite(A[k]): continue
        d = 1 if sl[k] else -1; e = O[k + 1]; stop = (L[k] - stopx * A[k]) if d > 0 else (H[k] + stopx * A[k]); risk = d * (e - stop)
        if risk <= 0: continue
        tp = e + d * tgt * risk if tgt else None; x = None
        for q in range(k + 1, k + 1 + hold):
            if (d > 0 and L[q] <= stop) or (d < 0 and H[q] >= stop): x = stop if q == k + 1 else (min(O[q], stop) if d > 0 else max(O[q], stop)); break
            if tp is not None and q > k + 1 and ((d > 0 and H[q] >= tp) or (d < 0 and L[q] <= tp)): x = tp; break
        if x is None: q = k + hold; x = C[q]
        out.append((T[k], d * (x - e) / risk, e / risk)); busy = q
    return pd.DataFrame(out, columns=["t", "gR", "px_per_R"])
SPLIT = pd.Timestamp("2025-11-01", tz="UTC"); rows = []
for nm in ("A1 heavy selling absorbed", "A3 bid imbalance absorbed", "C0 control: new low + close upper half"):
    sl, ss = (np.nan_to_num(x).astype(bool) for x in S[nm])
    for stopx in (0.25, 1.0):
        for tgt, hold, xl in ((2.0, 24, "2R/2h"), (0, 24, "time 2h"), (0, 48, "time 4h")):
            D = trades(sl, ss, 0, tgt, hold, stopx); r = {}
            for c in (0, .0001, .0002):
                R = D.gR - c * D.px_per_R; r[f"avgR@{c*100:.2f}%"] = round(R.mean(), 3); r[f"y1@{c*100:.2f}%"] = round(R[D.t < SPLIT].mean(), 3); r[f"y2@{c*100:.2f}%"] = round(R[D.t >= SPLIT].mean(), 3)
            rows.append(dict(rule=nm[:24], stop=f"{stopx} ATR", exit=xl, trades=len(D), cost_in_R_at_0p01=round(.0001 * D.px_per_R.mean(), 3), **r)); print(rows[-1], flush=True)
R = pd.DataFrame(rows); pd.set_option("display.width", 260); print(R.to_string(index=False)); R.to_csv("fptest2.csv", index=False)
