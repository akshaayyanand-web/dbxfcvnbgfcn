# Vol-surface signals for BTC, built from Deribit option trades (history API) and DVOL. Rules fixed before running.
# Daily at 00:00 UTC, from the previous 24 h of option trades: pick the expiry closest to 30 days (20-45 days, most trades), fit SABR (beta = 1) to
# trade IVs (k = ln(K / index)); keep alpha-ATM IV, rho (skew), nu (vol of vol). VRP = DVOL - realised vol of the last 7 days (annualised %).
#  V1 variance risk premium: VRP z (vs 90 days) >= +1 -> long BTC; <= -1 -> short
#  V2 SABR skew, contrarian: rho z <= -1.5 (puts unusually rich, fear) -> long; >= +1.5 (calls rich, greed) -> short
#  V3 SABR vol-of-vol: does nu add to DVOL in forecasting tomorrow's realised volatility? (regression, year 1 fit / year 2 check)
# Trades: enter at the 00:00 open, hold 1 day and 3 days, stop 2 daily ATR. Costs 0 / 0.02% / 0.09% (The5ers CFD). Year 1 Nov24-Oct25, year 2 Nov25-Oct26.
import glob, numpy as np, pandas as pd, sys
from multiprocessing import Pool
from sabr import hagan, fit
MON = {m: i for i, m in enumerate(["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"], 1)}
def day_fit(f):
    d = pd.read_pickle(f)
    if len(d) < 50: return None
    d = d[d.iv.notna() & (d.iv > 0)]; p = d.inst.str.split("-", expand=True)
    ex = pd.to_datetime(p[1], format="%d%b%y", errors="coerce").dt.tz_localize("UTC") + pd.Timedelta(hours=8); ts = pd.to_datetime(d.ts, unit="ms", utc=True)
    d = d.assign(K=pd.to_numeric(p[2], errors="coerce"), T=(ex - ts).dt.total_seconds() / (365 * 86400), exp=ex); d = d[(d["T"] > 20 / 365) & (d["T"] < 45 / 365)]
    if d.empty: return None
    e = d.groupby("exp").size().idxmax(); g = d[d.exp == e]; F = g.idx.median(); g = g[np.abs(np.log(g.K / F)) < 0.5]
    if len(g) < 15 or g.K.nunique() < 5: return None
    gg = g.groupby("K").iv.median()                                                        # one IV per strike (median of the day's trades)
    (a, r, n), err = fit(F, gg.index.to_numpy(float), float(g["T"].median()), gg.to_numpy() / 100)
    day = pd.Timestamp(f.split("BTC-opt-")[1][:10], tz="UTC") + pd.Timedelta(days=1)          # known at the NEXT 00:00
    return dict(day=day, atm=a, rho=r, nu=n, err=err, n=len(g))
if __name__ == "__main__":
    fs = sorted(glob.glob("deribit/BTC-opt-*.pkl"))
    with Pool(4) as p: res = [x for x in p.map(day_fit, fs, chunksize=8) if x]
    S = pd.DataFrame(res).set_index("day").sort_index(); S = S[S.err < .05]; print("SABR daily fits:", len(S), S.index[0].date(), "->", S.index[-1].date()); print(S.describe().round(3).to_string())
    sys.argv = ["x"]; src = open("ofl.py").read(); exec(src[:src.index("def build(")])
    bars, _ = load("BTCUSDT"); b = bars.copy(); b.index = pd.to_datetime(b.index.to_numpy() * 60, unit="s", utc=True); b = b[~b.index.duplicated()].sort_index()
    D = pd.DataFrame({"o": b.o.resample("1D").first(), "h": b.h.resample("1D").max(), "l": b.l.resample("1D").min(), "c": b.c.resample("1D").last()}).dropna()
    r5 = np.log(b.c.resample("5min").last().dropna()).diff().dropna(); rvd = r5.groupby(r5.index.floor("1D")).apply(lambda x: np.sqrt((x ** 2).sum() * 365)) * 100   # daily realised vol, annualised %
    dv = pd.read_pickle("dvol.pkl").c; dv0 = dv.reindex(D.index, method="ffill")                     # DVOL at 00:00 (start of the day = known)
    rv7 = rvd.rolling(7).mean().shift(1).reindex(D.index)                                              # realised vol of the 7 days BEFORE the day
    X = pd.DataFrame({"vrp": dv0 - rv7, "dvol": dv0, "rv_today": rvd.reindex(D.index)}).join(S[["atm", "rho", "nu"]], how="left")
    z = lambda s: (s - s.rolling(90, min_periods=45).mean().shift(1)) / s.rolling(90, min_periods=45).std().shift(1)
    X["vrp_z"], X["rho_z"], X["nu_z"] = z(X.vrp), z(X.rho), z(X.nu)
    o, h, l, c = (D[x].to_numpy() for x in "ohlc"); N = len(c); pc = np.r_[c[0], c[:-1]]; atr = pd.Series(np.maximum(h - l, np.maximum(abs(h - pc), abs(l - pc)))).rolling(14).mean().shift(1).to_numpy()
    SP = pd.Timestamp("2025-11-01", tz="UTC"); tt = lambda v: round(v.mean() / v.std(ddof=1) * np.sqrt(len(v)), 2) if len(v) > 2 else np.nan; rows = []
    def trade(dirs, hold):
        out = []; busy = -1
        for k in range(N - hold):
            if k <= busy or dirs[k] == 0 or not np.isfinite(atr[k]): continue
            d = dirs[k]; e = o[k]; stop = e - d * 2 * atr[k]; x = None
            for q in range(k, k + hold):
                if (d > 0 and l[q] <= stop) or (d < 0 and h[q] >= stop): x = stop; break
            if x is None: q = k + hold - 1; x = c[q]
            out.append((D.index[k], d * (x - e) / (2 * atr[k]), e / (2 * atr[k]))); busy = q
        return pd.DataFrame(out, columns=["t", "gR", "pxR"])
    def rec(name, dirs, hold, rand=False):
        Dd = trade(dirs, hold); r = dict(test=name, hold=f"{hold}d", trades=len(Dd))
        if len(Dd) >= 15:
            for cst in (0, .0002, .0009): R = Dd.gR - cst * Dd.pxR; r[f"R@{cst*100:.2f}%"] = round(R.mean(), 3)
            R = Dd.gR; r.update(t=tt(R), y1=round(R[Dd.t < SP].mean(), 3), y2=round(R[Dd.t >= SP].mean(), 3), n_y1=int((Dd.t < SP).sum()))
            rr = [trade(np.where(dirs != 0, np.random.default_rng(s).choice([-1, 1], N), 0), hold).gR.mean() for s in range(40)]; r["beats_random"] = round(100 * np.mean(np.array(rr) < R.mean()))
        rows.append(r)
    v1 = np.where(X.vrp_z >= 1, 1, np.where(X.vrp_z <= -1, -1, 0)); v2 = np.where(X.rho_z <= -1.5, 1, np.where(X.rho_z >= 1.5, -1, 0))
    for hold in (1, 3):
        rec("V1 variance risk premium (DVOL - RV7) z>=1 long / <=-1 short", v1, hold); rec("V2 SABR skew contrarian (rho z<=-1.5 long / >=1.5 short)", v2, hold)
        rec("   baseline: always long", np.ones(N, int), hold)
    R = pd.DataFrame(rows); pd.set_option("display.width", 230); print(R.to_string(index=False)); R.to_csv("volsig.csv", index=False)
    # V3 volatility forecasting: tomorrow's realised vol on today's DVOL, + SABR nu and rho
    Y = X.assign(rv_next=X.rv_today.shift(-1)).dropna(subset=["dvol", "nu", "rho", "rv_next", "rv_today"])
    for nm, cols in (("DVOL only", ["dvol"]), ("DVOL + today's RV", ["dvol", "rv_today"]), ("DVOL + today's RV + SABR nu + rho", ["dvol", "rv_today", "nu", "rho"])):
        tr = Y.index < SP; A1 = np.c_[np.ones(tr.sum()), Y.loc[tr, cols]]; beta = np.linalg.lstsq(A1, Y.rv_next[tr], rcond=None)[0]
        pred = np.c_[np.ones((~tr).sum()), Y.loc[~tr, cols]] @ beta; act = Y.rv_next[~tr]; r2 = 1 - ((act - pred) ** 2).sum() / ((act - act.mean()) ** 2).sum()
        print(f"V3 vol forecast, year-2 out-of-sample R^2 with {nm}: {r2:.3f}")
    S.to_csv("sabr_daily.csv")
