# BTC intraday order-flow playbook (user's guide), 15m and 30m, BTCUSDT perp footprint + Binance spot taker flow ("spot CVD") + perp open interest.
# Levels: previous UTC day's high/low (PDH/PDL) and VAH/VAL (70% footprint profile). Rules fixed before running; shorts at highs mirror longs at lows.
# Setup A - sweep & absorption reversal (short at a high):
#   A0 sweep: previous close below the level, bar trades above it and closes back below
#   A1 = A0 + absorption: top-3-bin aggressive buying >= 3x its 1-day median and bar delta > 0 (buyers hit it hard at the top and failed)
#   A2 = A1 + OI spiked on the sweep bar (OI change z >= 1) and spot delta <= 0 (spot did not confirm)
#   entry next bar open; stop 0.1 ATR above the sweep high; target the day's VWAP if it is >= 1R away, else 2R; time exit 4 h.
# Setup B - breakout & continuation (long through a high):
#   B0 compression (last 4 bars' average range <= 0.7 ATR, closes within 1 ATR under the level) then a close above the level;
#      enter on the first pullback within 8 bars that dips toward the breakout zone and closes back above it; stop 0.1 ATR under the zone
#   B1 = B0 with stacked buy imbalances (>= 3 rows) on the breakout bar and its POC above the previous bar's POC; zone = the stack's low
#   B2 = B1 + perp delta > 0, spot delta > 0 and OI rising on the breakout bar
#   exits: 2R target or 8 h; and a trailing variant (stop follows the lowest low of the last 4 bars), 8 h max.
# Each: all hours vs London (08:00-11:00 UTC) + New York (13:30-18:00 UTC) windows. Costs 0 / 0.01% / 0.02% / 0.09% (The5ers CFD).
import glob, zipfile, numpy as np, pandas as pd, sys
from multiprocessing import Pool
sys.argv = ["x"]; src = open("stack.py").read(); exec(src[:src.index("def run(job):")])
def spot_minutes():
    p = []
    for f in sorted(glob.glob("spotk/BTCUSDT-1m-*.zip")):
        with zipfile.ZipFile(f) as z: x = pd.read_csv(z.open(z.namelist()[0]), header=None, usecols=[0, 5, 9])
        x.columns = ["t", "v", "tb"]; x["t"] = np.where(x.t > 1e14, x.t // 1000, x.t); p.append(x)
    x = pd.concat(p).drop_duplicates("t"); return pd.Series((2 * x.tb - x.v).to_numpy(), index=(x.t // 60000).to_numpy())     # spot delta per minute
def oi_series():
    p = []
    for f in sorted(glob.glob("metrics_raw/BTCUSDT-metrics-*.zip")):
        try:
            with zipfile.ZipFile(f) as z: p.append(pd.read_csv(z.open(z.namelist()[0]), usecols=["create_time", "sum_open_interest"]))
        except Exception: pass
    d = pd.concat(p); t = pd.to_datetime(d.create_time, utc=True); s = pd.Series(pd.to_numeric(d.sum_open_interest, errors="coerce").to_numpy(), index=t).sort_index()
    return s[~s.index.duplicated()]
def run(tf):
    bars, lev = load("BTCUSDT"); B = build(bars, lev, tf, 10.0)
    key = ((B.index - pd.Timestamp("1970-01-01", tz="UTC")).total_seconds().to_numpy() // 60 // tf).astype(np.int64)
    P = daily_profile(lev, 10.0); dk = key * tf // 1440
    sd = spot_minutes(); B["spot_d"] = sd.groupby(sd.index // tf).sum().reindex(key).to_numpy()
    oi = oi_series(); close_t = B.index + pd.Timedelta(minutes=tf)
    oi_open = oi.reindex(B.index, method="ffill").to_numpy(); oi_close = oi.reindex(close_t, method="ffill").to_numpy(); B["doi"] = oi_close - oi_open
    vw = lev.assign(day=lev.m // 1440, pv=lev.lv * (lev.b + lev.s), v=lev.b + lev.s).groupby(["day", "m"])[["pv", "v"]].sum()
    vw = vw.groupby(level=0).cumsum(); vwap = (vw.pv / vw.v).droplevel(0); vwap.index = vwap.index.astype(np.int64)
    B["vwap"] = vwap.reindex(key * tf + tf - 1, method="ffill").to_numpy()
    O, H, L, C = (B[c].to_numpy(float) for c in ("o", "h", "l", "c")); N = len(C); D = (B.buy - B.sell).to_numpy(float); T = B.index
    pc = np.r_[C[0], C[:-1]]; A = pd.Series(np.maximum(H - L, np.maximum(abs(H - pc), abs(L - pc)))).ewm(alpha=1 / 14, adjust=False).mean().to_numpy()
    nday = int(1440 / tf); zf = lambda x: ((pd.Series(x) - pd.Series(x).rolling(nday, min_periods=nday // 2).mean().shift(1)) / pd.Series(x).rolling(nday, min_periods=nday // 2).std().shift(1)).to_numpy()
    medf = lambda x: pd.Series(x).rolling(nday, min_periods=nday // 2).median().shift(1).to_numpy()
    g = lambda c: np.nan_to_num(B[c].to_numpy(float), nan=np.nan)
    doi_z = zf(g("doi")); spot = g("spot_d"); hb, ls = np.nan_to_num(g("hi_buy")), np.nan_to_num(g("lo_sell"))
    hbm, lsm = medf(hb), medf(ls); poc = np.clip(g("poc"), L, H); vwp = g("vwap")
    sb, sbl, ss_, ssh = np.nan_to_num(g("stack_buy")), g("stack_buy_lo"), np.nan_to_num(g("stack_sell")), g("stack_sell_hi")
    hr = T.hour * 60 + T.minute; sess = ((hr >= 480) & (hr < 660)) | ((hr >= 810) & (hr < 1080))
    rngm = pd.Series(H - L).rolling(4).mean().shift(1).to_numpy()
    levels = {"PDH/PDL": (P.high.reindex(dk).to_numpy(), P.low.reindex(dk).to_numpy()), "VAH/VAL": (P.vah.reindex(dk).to_numpy(), P.val.reindex(dk).to_numpy())}
    def setupA(hi, lo, lvl):
        out = {0: [], 1: [], 2: []}
        for k in range(1, N - 1):
            if np.isfinite(hi[k]) and C[k - 1] < hi[k] and H[k] > hi[k] and C[k] < hi[k]:        # sweep of a high -> short
                stop = H[k] + .1 * A[k]; out[0].append((k, -1, stop))
                if hb[k] >= 3 * hbm[k] and D[k] > 0:
                    out[1].append((k, -1, stop))
                    if doi_z[k] >= 1 and spot[k] <= 0: out[2].append((k, -1, stop))
            if np.isfinite(lo[k]) and C[k - 1] > lo[k] and L[k] < lo[k] and C[k] > lo[k]:        # sweep of a low -> long
                stop = L[k] - .1 * A[k]; out[0].append((k, 1, stop))
                if ls[k] >= 3 * lsm[k] and D[k] < 0:
                    out[1].append((k, 1, stop))
                    if doi_z[k] >= 1 and spot[k] >= 0: out[2].append((k, 1, stop))
        return out
    def setupB(hi, lo):
        out = {0: [], 1: [], 2: []}
        for k in range(5, N - 9):
            for d, lv in ((1, hi[k]), (-1, lo[k])):
                if not np.isfinite(lv): continue
                x = d * C; comp = rngm[k] <= .7 * A[k] and np.all(np.abs(C[k - 4:k] - lv) <= A[k]) and np.all(d * (C[k - 4:k] - lv) <= 0)
                if not (comp and x[k] > d * lv): continue
                stk = (sb[k] >= 3 and np.isfinite(sbl[k])) if d > 0 else (ss_[k] >= 3 and np.isfinite(ssh[k])); pocup = d * (poc[k] - poc[k - 1]) > 0
                flow = d * D[k] > 0 and d * spot[k] > 0 and g("doi")[k] > 0
                for lvl_i, ok, zone in ((0, True, lv), (1, stk and pocup, (sbl[k] if d > 0 else ssh[k]) if stk else np.nan), (2, stk and pocup and flow, (sbl[k] if d > 0 else ssh[k]) if stk else np.nan)):
                    if not ok or not np.isfinite(zone): continue
                    for j in range(k + 1, k + 9):                                            # first pullback that holds the zone
                        if d * (C[j] - zone) < 0: break
                        if (L[j] <= C[k] if d > 0 else H[j] >= C[k]) and d * ((L[j] if d > 0 else H[j]) - zone) >= 0:
                            out[lvl_i].append((j, d, zone - d * .1 * A[j])); break
        return out
    def sim(ev, mode, maxh, rand=None):
        res = []; busy = -1
        for k, d, stop in sorted(ev):
            if k <= busy or k + maxh + 1 >= N: continue
            e = O[k + 1]; risk = d * (e - stop)
            if not np.isfinite(risk) or risk <= 0: continue
            if rand is not None: d = 1 if rand.random() < .5 else -1; stop = e - d * risk
            tp = None
            if mode == "vwap2R": tp = vwp[k] if (np.isfinite(vwp[k]) and d * (vwp[k] - e) >= risk) else e + 2 * d * risk
            elif mode == "2R": tp = e + 2 * d * risk
            x = None; st = stop
            for q in range(k + 1, k + 1 + maxh):
                if (d > 0 and L[q] <= st) or (d < 0 and H[q] >= st): x = st if q == k + 1 else (min(O[q], st) if d > 0 else max(O[q], st)); break
                if tp is not None and q > k + 1 and ((d > 0 and H[q] >= tp) or (d < 0 and L[q] <= tp)): x = tp; break
                if mode == "trail" and q >= k + 4: st = max(st, L[q - 3:q + 1].min()) if d > 0 else min(st, H[q - 3:q + 1].max())
            if x is None: q = k + maxh; x = C[q]
            res.append((T[k], d * (x - e) / risk, e / risk)); busy = q
        return pd.DataFrame(res, columns=["t", "gR", "pxR"])
    rows = []; SPLIT = pd.Timestamp("2025-11-01", tz="UTC"); tt = lambda v: round(v.mean() / v.std(ddof=1) * np.sqrt(len(v)), 2) if len(v) > 2 else np.nan
    h4, h8 = int(240 / tf), int(480 / tf)
    for lname, (hi, lo) in levels.items():
        SA = setupA(hi, lo, lname); SB = setupB(hi, lo)
        for nm, ev, modes in ((f"A{i} " + ["sweep", "+ absorption", "+ OI spike & spot fails"][i], SA[i], (("vwap2R", h4),)) for i in range(3)):
            pass
        jobs = [(f"A{i} " + ["sweep", "+ absorption", "+ OI spike & spot fails"][i], SA[i], [("vwap or 2R / 4h", "vwap2R", h4)]) for i in range(3)] + \
               [(f"B{i} " + ["compression breakout, pullback", "+ stacked imbalance & POC up", "+ perp & spot delta & OI up"][i], SB[i], [("2R / 8h", "2R", h8), ("trail / 8h", "trail", h8)]) for i in range(3)]
        for nm, ev, ms in jobs:
            for sname, mask in (("all hours", None), ("London+NY", sess)):
                ev2 = [e_ for e_ in ev if mask is None or mask[e_[0]]]
                for mlab, mode, mh in ms:
                    Dd = sim(ev2, mode, mh); r = dict(tf=f"{tf}m", level=lname, rule=nm, hours=sname, exit=mlab, trades=len(Dd))
                    if len(Dd) >= 20:
                        r.update(win=round(100 * (Dd.gR > 0).mean()), stop_pct=round(100 / Dd.pxR.median(), 3))
                        for c in (0, .0001, .0002, .0009):
                            R = Dd.gR - c * Dd.pxR; r[f"R@{c*100:.2f}%"] = round(R.mean(), 3)
                            if c == 0: r.update(t_gross=tt(R), y1=round(R[Dd.t < SPLIT].mean(), 3), y2=round(R[Dd.t >= SPLIT].mean(), 3))
                        r["beats_random"] = round(100 * np.mean(np.array([sim(ev2, mode, mh, np.random.default_rng(s)).gR.mean() for s in range(20)]) < Dd.gR.mean()))
                    rows.append(r)
    print(tf, "done", flush=True); return rows
if __name__ == "__main__":
    with Pool(2) as p: res = p.map(run, [15, 30])
    R = pd.DataFrame([r for o in res for r in o]); R.to_csv("btcplay.csv", index=False); pd.set_option("display.width", 270); pd.set_option("display.max_rows", 300); print(R.to_string(index=False))
