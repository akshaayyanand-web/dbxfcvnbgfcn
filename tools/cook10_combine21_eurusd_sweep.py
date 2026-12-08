# Run from the scratchpad (needs combine.py, blueprint.py, planfit.py, hd/). Edge haircut h applies to the book AND the sweep.
# 21-EA book (as in combine21b: 19 EAs scaled for the 2 dips, multiplier 0.55) + EUR/USD 1m Asian sweep -> range mid (zero-cost prop firm).
import sys, numpy as np, pandas as pd
src = open("combine.py").read(); exec(src[:src.index("rows = [run(m, h)")])
r19 = pd.read_csv("/home/user/dbxfcvnbgfcn/research/results/cook10/export/pack21_risk_table.csv").set_index("EA").risk_per_trade_pct_of_balance / 100
base = r19.drop(["Open_Fade_1m_SPX", "NQ_Open_Fade_1m"]).sum(); scale = (base + 0.9) / base
book = pack.copy(); wbook = wpack.copy()
# ---- sweep trades (functions from the scalp test)
_g = {"__file__": "/home/user/dbxfcvnbgfcn/tools/x.py", "__name__": "lib"}; sys.argv = ["x", "hd"]
exec(open("/home/user/dbxfcvnbgfcn/tools/cook10_scalp_setups4.py").read().rsplit('\nif __name__ == "__main__":', 1)[0], _g)
d = _g["load"]("EURUSD", "Europe/London"); A = _g["atr"](d).to_numpy(); inwin = _g["window"](d, "EURUSD"); O, H, L, C = (d[k].to_numpy() for k in "ohlc")
mins = d.index.hour * 60 + d.index.minute; dayk = d.index.normalize()
gg = pd.DataFrame({"h": np.where(mins < 420, H, np.nan), "l": np.where(mins < 420, L, np.nan)}, d.index).groupby(dayk)
rh = gg.h.transform("max").to_numpy(); rl = gg.l.transform("min").to_numpy()
sw = ((mins >= 420) & (mins < 600)) | ((mins >= 810) & (mins < 960))
hh = pd.Series(np.where(sw, H, np.nan), d.index).groupby(dayk).cummax().to_numpy(); ll = pd.Series(np.where(sw, L, np.nan), d.index).groupby(dayk).cummin().to_numpy()
Sh = sw & (H > rh) & (C < rh) & (C > rl); Lg = sw & (L < rl) & (C > rl) & (C < rh)
sig = np.where(Sh & ~Lg, -1, np.where(Lg & ~Sh, 1, 0)); stop = np.where(sig < 0, hh + .1 * A, ll - .1 * A); mid = (rh + rl) / 2
T = _g["sim"](d, sig, stop, lambda k, s, e, r: mid[k] if s * (mid[k] - e) >= r else None, 60, 0.0, sw | inwin, True)
T["day"] = T.t.dt.tz_localize(None).dt.normalize()
print(f"sweep trades {len(T)}, gross {T.gR.mean():+.3f}R, with 0.2 pip slip {(T.gR - T.cR).mean():+.3f}R" if False else f"sweep trades {len(T)}  gross {T.gR.mean():+.3f}R")
px = d.c.reindex(T.t).to_numpy(); risk_px = (T.gR * 0 + 1)  # placeholder
# cost in R for a given round-trip % cost: need entry/risk ratio -> recompute from the sim (cR=0 there); approximate with price / stop distance
Tsim = _g["sim"](d, sig, stop, lambda k, s, e, r: mid[k] if s * (mid[k] - e) >= r else None, 60, 1.0, sw | inwin, True)   # cR = 1.0 x price/risk
T["pxR"] = Tsim.cR.to_numpy()
def sleeve(risk_pct, slip_pct, h):
    R = T.gR - slip_pct / 100 * T.pxR
    if h < 1: R = R - (1 - h) * R.mean()
    s = (R * risk_pct).groupby(T.day).sum()
    worst = (R * risk_pct).groupby(T.day).apply(lambda x: min(0, x.cumsum().min()))
    return s.reindex(days).fillna(0), worst.reindex(days).fillna(0)
def run2(m, h, srisk, slip):
    X = m * scale * (book - (1 - h) * book.mean()); dbook = X.sum(axis=1).to_numpy()
    wb = (m * scale * wbook).to_numpy() - (1 - h) * m * scale * book.mean().sum()
    s, ws = sleeve(srisk, slip, h) if srisk > 0 else (pd.Series(0.0, days), pd.Series(0.0, days))
    dd_ = dbook + s.to_numpy(); w = np.minimum(wb, 0) + ws.to_numpy()
    eq = np.cumsum(dd_); peak = np.maximum.accumulate(eq); prev = np.r_[0, eq[:-1]]; prevpk = np.r_[0, peak[:-1]]
    mdd = min((eq - peak).min(), (prev + w - prevpk).min())
    starts = np.where((days >= "2020-09-01") & (days <= "2025-09-30"))[0][::5]; res = []
    for i in starts:
        def phase(i, tgt):
            bal = 0.0
            for j in range(i, min(i + 260, len(dd_))):
                if min(w[j], dd_[j]) <= -5 or bal + min(w[j], dd_[j]) <= -10: return "fail", j
                bal += dd_[j]
                if bal >= tgt: return "pass", j
            return "open", j
        a, j = phase(i, 8.0)
        if a == "pass": b, k = phase(j + 1, 5.0); res.append((b, k - i))
        else: res.append((a, j - i))
    o = np.array([r[0] for r in res]); dys = np.array([r[1] for r in res])
    yrs = (days[-1] - days[0]).days / 365
    ym = pd.Series(dd_, days).groupby(days.year).sum()
    return dict(edge=f"{int(100*h)}%", book_mult=m, sweep_risk=srisk, sweep_slip_pip=0.2 if slip else 0.0, ret_yr=round(dd_.sum() / yrs, 1),
                max_DD=round(mdd, 1), worst_day=round(min(dd_.min(), w.min()), 2), pass_pct=round(100 * np.mean(o == "pass")), fail_pct=round(100 * np.mean(o == "fail")),
                median_days=round(np.median(dys[o == "pass"]) * 7 / 5) if (o == "pass").any() else np.nan, worst_year=round(ym.min(), 1),
                corr=round(pd.Series(dbook, days).corr(s), 2) if srisk else np.nan)
rows = []
for h in (1.0, 0.5):
    rows.append(run2(0.55, h, 0, 0))
    for slip in (0.0, 0.0018):                 # 0 and ~0.2 pip round trip (0.0018% of price)
        for sr in (0.15, 0.25, 0.35):
            rows.append(run2(0.55, h, sr, slip))
    for m, sr in ((0.5, 0.25), (0.45, 0.35)):
        rows.append(run2(m, h, sr, 0.0))
Rr = pd.DataFrame(rows); pd.set_option("display.width", 250); print(Rr.to_string(index=False))
Rr.to_csv("/home/user/dbxfcvnbgfcn/research/results/cook10/combine21_eurusd_sweep.csv", index=False)
