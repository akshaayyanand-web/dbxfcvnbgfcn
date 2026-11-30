# Real order-flow round 2 (Binance futures aggTrades, aggressor side per trade; minute x price-bin footprint from fp2_build.py). Rules fixed before running.
# Long logic; shorts mirrored.  Bars: 1m / 5m / 15m.  Entry next bar open; one position at a time.  R = (move - cost) / initial risk.
#  H1 absorption (A1 replication): new 20-bar low; seller volume in the bottom 3 bins >= 3x its 1-day median and >= 25% of the bar; close in upper half.
#                 stop 0.25 ATR beyond the extreme; exit after 2 h.
#  H2 stacked buy imbalance -> continuation: >= 3 consecutive bins where ask-side volume >= 3x bid-side volume one bin lower (ATAS diagonal), bar closes up;
#                 stop 0.25 ATR under the stack's lowest bin; exit after 2 h.
#  H3 stacked-imbalance retest: within 24 bars price trades back into the stack's lowest bin and the bar closes above it -> long; stop 0.25 ATR under; 2 h.
#  H4f whale prints follow: bar's large-trade net (big buy - big sell) z > 3 (vs 1 day) -> follow; stop 1 ATR; exit after 1 h.   H4r: fade the same.
#  H5 selling climax (exhaustion): new 20-bar low; bar delta z < -3 (vs 1 day); close in upper half -> long; stop 0.25 ATR under the low; 2 h.
#  H6 volume accepted then rejected at the low: new 20-bar low; bar POC in the bottom 20% of its range; close in upper half -> long; 0.25 ATR; 2 h.
#  H7 breakout with real delta: close above the prior 24 h high and bar delta z > 2 -> follow; stop 1 ATR; exit 4 h.   H7c control: same breakouts, any delta.
#  H8 CVD divergence: new 48-bar low but the UTC-day CVD is above its value at the previous 48-bar low -> long; stop 0.25 ATR under the low; 2 h.
# Costs 0 / 0.01% / 0.02% round trip. Random-direction baseline at the same entries and stop distances (20 runs, gross).
# Year 1 = Nov 2024 - Oct 2025, year 2 = Nov 2025 - Oct 2026.
import glob, sys, numpy as np, pandas as pd
from multiprocessing import Pool
BINS = {"BTCUSDT": 10.0, "ETHUSDT": 1.0}
def load(sym):
    fs = sorted(glob.glob(f"fp2/{sym}-*.pkl")); bars, lev = [], []
    for f in fs: x = pd.read_pickle(f, compression="gzip"); bars.append(x["bars"]); lev.append(x["levels"])
    return pd.concat(bars), pd.concat(lev, ignore_index=True)
def build(bars, lev, tf, bin_):
    g = (bars.index.to_numpy() // tf).astype(np.int64)
    B = bars.groupby(g).agg(o=("o", "first"), h=("h", "max"), l=("l", "min"), c=("c", "last"), big_buy=("big_buy", "sum"), big_sell=("big_sell", "sum"))
    lv = lev.assign(bar=(lev.m.to_numpy() // tf).astype(np.int64)).groupby(["bar", "lv"], sort=True)[["b", "s"]].sum().reset_index()
    vol = lv.groupby("bar")[["b", "s"]].sum(); B["buy"] = vol.b; B["sell"] = vol.s
    lv["tot"] = lv.b + lv.s; lv["rlo"] = lv.groupby("bar").cumcount(); lv["rhi"] = lv.groupby("bar").cumcount(ascending=False)
    lo = lv[lv.rlo < 3].groupby("bar")[["b", "s"]].sum(); hi = lv[lv.rhi < 3].groupby("bar")[["b", "s"]].sum()
    B["lo_sell"], B["lo_buy"], B["hi_buy"], B["hi_sell"] = lo.s, lo.b, hi.b, hi.s
    poc = lv.loc[lv.groupby("bar").tot.idxmax()].set_index("bar").lv; B["poc"] = poc + bin_ / 2
    # stacked diagonal imbalances
    same = (lv.bar == lv.bar.shift(1)) & (np.isclose(lv.lv - lv.lv.shift(1), bin_))
    s_below = np.where(same, lv.s.shift(1), 0.0); b_above = np.where((lv.bar == lv.bar.shift(-1)) & np.isclose(lv.lv.shift(-1) - lv.lv, bin_), lv.b.shift(-1), 0.0)
    mv = lv.groupby("bar").tot.transform("median")
    bi = (lv.b >= 3 * s_below) & (lv.b >= 0.5 * mv) & (lv.b > 0); si = (lv.s >= 3 * b_above) & (lv.s >= 0.5 * mv) & (lv.s > 0)
    for nm, flag in (("buy", bi), ("sell", si)):
        run_id = ((~flag) | (lv.bar != lv.bar.shift(1))).cumsum(); run = flag.groupby(run_id).transform("sum").where(flag, 0)
        t = lv.assign(run=run.to_numpy()); best = t[t.run >= 3].groupby("bar").agg(n=("run", "max"), lo=("lv", "min"), hi=("lv", "max"))
        B[f"stack_{nm}"] = best.n; B[f"stack_{nm}_lo"] = best.lo; B[f"stack_{nm}_hi"] = best.hi + bin_
    B.index = pd.to_datetime(B.index.to_numpy() * tf * 60, unit="s", utc=True); return B.sort_index()
def signals(B, tf):
    O, H, L, C = (B[c].to_numpy(float) for c in ("o", "h", "l", "c")); N = len(C); V = (B.buy + B.sell).to_numpy(); D = (B.buy - B.sell).to_numpy()
    pc = np.r_[C[0], C[:-1]]; A = pd.Series(np.maximum(H - L, np.maximum(abs(H - pc), abs(L - pc)))).ewm(alpha=1 / 14, adjust=False).mean().to_numpy()
    nday = int(1440 / tf); med = lambda x: pd.Series(x).rolling(nday, min_periods=nday // 2).median().shift(1).to_numpy()
    z = lambda x: ((pd.Series(x) - pd.Series(x).rolling(nday, min_periods=nday // 2).mean().shift(1)) / pd.Series(x).rolling(nday, min_periods=nday // 2).std().shift(1)).to_numpy()
    rng = np.maximum(H - L, 1e-9); up = (C - L) >= .5 * rng; dn = (H - C) >= .5 * rng
    nlo = L < pd.Series(L).rolling(20).min().shift(1).to_numpy(); nhi = H > pd.Series(H).rolling(20).max().shift(1).to_numpy()
    f = lambda c: np.nan_to_num(B[c].to_numpy(float)); ls, lb, hb, hs = f("lo_sell"), f("lo_buy"), f("hi_buy"), f("hi_sell")
    hold2 = max(int(120 / tf), 2); hold1 = max(int(60 / tf), 1); hold4 = max(int(240 / tf), 2); S = {}
    def ev(longm, shortm, stopL, stopS, hold): return dict(L=np.nan_to_num(longm).astype(bool), S=np.nan_to_num(shortm).astype(bool), sL=stopL, sS=stopS, hold=hold)
    S["H1 absorption"] = ev(nlo & (ls >= 3 * med(ls)) & (ls >= .25 * V) & up, nhi & (hb >= 3 * med(hb)) & (hb >= .25 * V) & dn, L - .25 * A, H + .25 * A, hold2)
    sb, sbl = f("stack_buy"), B.stack_buy_lo.to_numpy(float); ss_, ssh = f("stack_sell"), B.stack_sell_hi.to_numpy(float)
    S["H2 stacked imbalance continuation"] = ev((sb >= 3) & (C > O), (ss_ >= 3) & (C < O), sbl - .25 * A, ssh + .25 * A, hold2)
    rl = np.zeros(N, bool); rs = np.zeros(N, bool); zl = np.full(N, np.nan); zs = np.full(N, np.nan); actL = []; actS = []
    for k in range(N):
        actL = [(p, b) for p, b in actL if k - b <= 24 and C[k] >= p]; actS = [(p, b) for p, b in actS if k - b <= 24 and C[k] <= p]
        for p, b in actL:
            if k > b and L[k] <= p < C[k]: rl[k] = True; zl[k] = p; break
        for p, b in actS:
            if k > b and H[k] >= p > C[k]: rs[k] = True; zs[k] = p; break
        if sb[k] >= 3 and C[k] > O[k]: actL.append((sbl[k], k))
        if ss_[k] >= 3 and C[k] < O[k]: actS.append((ssh[k], k))
    S["H3 stacked imbalance retest"] = ev(rl, rs, np.minimum(zl, L) - .25 * A, np.maximum(zs, H) + .25 * A, hold2)
    wz = z(f("big_buy") - f("big_sell"))
    S["H4f whale prints follow"] = ev(wz > 3, wz < -3, C - A, C + A, hold1); S["H4r whale prints fade"] = ev(wz < -3, wz > 3, C - A, C + A, hold1)
    dz = z(D); S["H5 selling/buying climax"] = ev(nlo & (dz < -3) & up, nhi & (dz > 3) & dn, L - .25 * A, H + .25 * A, hold2)
    poc = np.clip(B.poc.to_numpy(float), L, H); S["H6 POC at extreme rejected"] = ev(nlo & (poc <= L + .2 * rng) & up, nhi & (poc >= H - .2 * rng) & dn, L - .25 * A, H + .25 * A, hold2)
    h24 = pd.Series(H).rolling(nday).max().shift(1).to_numpy(); l24 = pd.Series(L).rolling(nday).min().shift(1).to_numpy()
    bo, bd = (C > h24) & (pc <= h24), (C < l24) & (pc >= l24)
    S["H7 breakout + real delta"] = ev(bo & (dz > 2), bd & (dz < -2), C - A, C + A, hold4); S["H7c breakout control (any delta)"] = ev(bo, bd, C - A, C + A, hold4)
    day = B.index.floor("1D"); cvd = pd.Series(D, B.index).groupby(day).cumsum().to_numpy()
    l48 = pd.Series(L).rolling(48).min().shift(1).to_numpy(); h48 = pd.Series(H).rolling(48).max().shift(1).to_numpy()
    lastL = np.full(N, np.nan); lastH = np.full(N, np.nan); cl = np.nan; ch = np.nan; dl = np.zeros(N, bool); dh = np.zeros(N, bool)
    for k in range(N):
        if L[k] < l48[k]:
            if np.isfinite(cl) and cvd[k] > cl and day[k] == day[k - 1]: dl[k] = up[k]
            cl = cvd[k]
        if H[k] > h48[k]:
            if np.isfinite(ch) and cvd[k] < ch and day[k] == day[k - 1]: dh[k] = dn[k]
            ch = cvd[k]
        if k and day[k] != day[k - 1]: cl = ch = np.nan
    S["H8 real CVD divergence"] = ev(dl, dh, L - .25 * A, H + .25 * A, hold2)
    return O, H, L, C, A, S
def sim(O, H, L, C, T, e_, rand=None):
    out = []; busy = -1; N = len(C)
    for k in np.where(e_["L"] | e_["S"])[0]:
        if k <= busy or k + e_["hold"] + 1 >= N: continue
        d = 1 if e_["L"][k] else -1; stop = e_["sL"][k] if d > 0 else e_["sS"][k]; e = O[k + 1]
        if not np.isfinite(stop): continue
        risk = d * (e - stop)
        if risk <= 0: continue
        if rand is not None: d = 1 if rand.random() < .5 else -1; stop = e - d * risk
        x = None
        for q in range(k + 1, k + 1 + e_["hold"]):
            if (d > 0 and L[q] <= stop) or (d < 0 and H[q] >= stop): x = stop if q == k + 1 else (min(O[q], stop) if d > 0 else max(O[q], stop)); break
        if x is None: q = k + e_["hold"]; x = C[q]
        out.append((T[k], d * (x - e) / risk, e / risk)); busy = q
    return pd.DataFrame(out, columns=["t", "gR", "pxR"])
def run(job):
    sym, tf = job; bars, lev = load(sym); B = build(bars, lev, tf, BINS[sym]); O, H, L, C, A, S = signals(B, tf); T = B.index; rows = []
    SPLIT = pd.Timestamp("2025-11-01", tz="UTC"); tt = lambda v: round(v.mean() / v.std(ddof=1) * np.sqrt(len(v)), 2) if len(v) > 2 else np.nan
    for nm, e_ in S.items():
        if tf == 1 and not nm.startswith("H1"): continue
        D = sim(O, H, L, C, T, e_)
        if len(D) < 30: rows.append(dict(sym=sym[:3], tf=f"{tf}m", rule=nm, trades=len(D))); continue
        r = dict(sym=sym[:3], tf=f"{tf}m", rule=nm, trades=len(D), per_day=round(len(D) / 730, 2), stop_pct=round(100 / D.pxR.median(), 3))
        for c in (0, .0001, .0002):
            R = D.gR - c * D.pxR; r[f"R@{c*100:.2f}%"] = round(R.mean(), 3)
            if c == 0: r["t_gross"] = tt(R); r["y1_gross"] = round(R[D.t < SPLIT].mean(), 3); r["y2_gross"] = round(R[D.t >= SPLIT].mean(), 3)
            if c == .0001: r["t_y1@.01"] = tt(R[D.t < SPLIT]); r["t_y2@.01"] = tt(R[D.t >= SPLIT])
        rnd = [sim(O, H, L, C, T, e_, rand=np.random.default_rng(s)).gR.mean() for s in range(20)]; r["beats_random"] = round(100 * np.mean(np.array(rnd) < D.gR.mean()))
        rows.append(r); print(r, flush=True); D.to_pickle(f"ofl_{sym[:3]}_{tf}_{nm.split()[0]}.pkl")
    return rows
if __name__ == "__main__":
    jobs = [(s, tf) for s in ("BTCUSDT", "ETHUSDT") for tf in (5, 15, 1)]
    with Pool(3) as p: res = p.map(run, jobs, chunksize=1)
    R = pd.DataFrame([r for o in res for r in o]); R.to_csv("ofl.csv", index=False); pd.set_option("display.width", 260); pd.set_option("display.max_rows", 100)
    print(R.to_string(index=False))
    R["ok"] = (R["t_y1@.01"] >= 2) & (R["t_y2@.01"] >= 1.5) & (R.beats_random >= 95); print("\nPASS (after 0.01% costs: year-1 t>=2, year-2 t>=1.5, beats random):"); print(R[R.ok].to_string(index=False) if R.ok.any() else "none")
