# Zero-cost check of the Asian sweep & reversal setup from cook10_scalp_setups4.py (prop firm offering no spread / commission).
# Run from the scratchpad (needs hd/ HistData zips). Gross R by year, 2019-2026.
import sys, numpy as np, pandas as pd
sys.argv = ["x", "hd"]
src = open("/home/user/dbxfcvnbgfcn/tools/cook10_scalp_setups4.py").read().rsplit('\nif __name__ == "__main__":', 1)[0]
__file__ = "/home/user/dbxfcvnbgfcn/tools/x.py"; exec(src)
from multiprocessing import Pool
def go(sym):
    pair, tz, _ = MK[sym]; MK[sym] = (pair, tz, 0.0)
    out = []
    # reuse run() internals by calling it with cost 0 and capturing per-trade frames: re-implement minimal hook
    import types
    rows_holder = {}
    g = dict(globals()); 
    res = []
    m1 = load(pair, tz)
    for tfn, d in (("1m", m1), ("5m", rs(m1, "5min"))):
        A = atr(d).to_numpy(); inwin = window(d, sym); O, H, L, C = (d[k].to_numpy() for k in "ohlc")
        mins = d.index.hour * 60 + d.index.minute; dayk = d.index.normalize()
        rmask = (mins < 570) if sym == "NQ" else (mins < 420)
        gg = pd.DataFrame({"h": np.where(rmask, H, np.nan), "l": np.where(rmask, L, np.nan)}, d.index).groupby(dayk)
        rh = gg.h.transform("max").to_numpy(); rl = gg.l.transform("min").to_numpy()
        sw = ((mins >= 570) & (mins < 690)) if sym == "NQ" else (((mins >= 420) & (mins < 600)) | ((mins >= 810) & (mins < 960)))
        hh = pd.Series(np.where(sw, H, np.nan), d.index).groupby(dayk).cummax().to_numpy(); ll = pd.Series(np.where(sw, L, np.nan), d.index).groupby(dayk).cummin().to_numpy()
        Sh = sw & (H > rh) & (C < rh) & (C > rl); Lg = sw & (L < rl) & (C > rl) & (C < rh)
        sig = np.where(Sh & ~Lg, -1, np.where(Lg & ~Sh, 1, 0)); stop = np.where(sig < 0, hh + .1 * A, ll - .1 * A); mid = (rh + rl) / 2
        for nm, fn in (("range mid", lambda k, s, e, r: mid[k] if s * (mid[k] - e) >= r else None), ("2R", lambda k, s, e, r: e + s * 2 * r)):
            tr = sim(d, sig, stop, fn, 60, 0.0, sw | inwin, True)
            slip = 0.00002 * tr.t.map(lambda x: 1) * 0  # placeholder
            y = tr.groupby(tr.t.dt.year).gR.mean().round(2)
            # 1 tick-ish slippage on every exit: 0.002% of price, in R
            px = d.c.reindex(tr.t).to_numpy(); 
            res.append(dict(mkt=sym, tf=tfn, setup="Asian sweep -> " + nm, trades=len(tr), gross=round(tr.gR.mean(), 3),
                            y19_22=round(tr.gR[tr.t.dt.year < 2023].mean(), 3), y23_26=round(tr.gR[tr.t.dt.year >= 2023].mean(), 3),
                            pos_years=f"{(tr.groupby(tr.t.dt.year).gR.sum() > 0).sum()}/{tr.t.dt.year.nunique()}", by_year=" ".join(f"{k%100}:{v:+.2f}" for k, v in y.items())))
    return res
with Pool(4) as p: R = sum(p.map(go, list(MK)), [])
pd.set_option("display.width", 250); print(pd.DataFrame(R).to_string(index=False))
