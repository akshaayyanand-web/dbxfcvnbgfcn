# "Heavy Absorption Stack" (user's guide) on the real BTC/ETH footprint (Binance aggTrades; no order book -> the DOM/iceberg reload check is NOT testable).
# Long (short mirrored):  L location  : bar low within 0.25 ATR of the previous UTC day's VAL, POC or low (70% volume profile from the footprint)
#                         N heavy node: the bar's largest single-bin volume is in its bottom 2 bins, >= 4x the bar's median bin volume, >= 60% bid-hit (sells)
#                         D delta trap: bar delta z <= -2 (vs the last day of bars)
#                         R rejection : close above the bar's VPOC and in the upper half of the bar
# Entry next bar open. Stops: TIGHT = 2 bins beyond the node (guide: 2-4 ticks) | ATR = 0.25 ATR beyond the bar extreme. Exits: 2R target or 1 h time exit.
# Ablations drop one component at a time. Costs 0 / 0.01% / 0.02% round trip. Year 1 Nov24-Oct25, year 2 Nov25-Oct26.
import numpy as np, pandas as pd, sys
from multiprocessing import Pool
sys.argv = ["x"]; src = open("ofl.py").read(); exec(src[:src.index("def signals(")])
def daily_profile(lev, bin_):
    d = lev.assign(day=lev.m // 1440).groupby(["day", "lv"])[["b", "s"]].sum(); d["t"] = d.b + d.s; rows = {}
    for day, g in d.groupby(level=0):
        lv = g.index.get_level_values(1).to_numpy(); t = g.t.to_numpy(); p = int(t.argmax()); i = j = p; s = t[p]; tot = t.sum()
        while s < .7 * tot and (i > 0 or j < len(t) - 1):
            up = t[j + 1] if j + 1 < len(t) else -1; dn = t[i - 1] if i > 0 else -1
            if up >= dn: j += 1; s += up
            else: i -= 1; s += dn
        rows[day + 1] = (lv[p] + bin_ / 2, lv[j] + bin_, lv[i], lv.min(), lv.max() + bin_)      # applies to the NEXT day
    return pd.DataFrame(rows, index=["poc", "vah", "val", "low", "high"]).T
def run(job):
    sym, tf = job; bin_ = BINS[sym]; bars, lev = load(sym); B = build(bars, lev, tf, bin_)
    lv = lev.assign(bar=(lev.m.to_numpy() // tf).astype(np.int64)).groupby(["bar", "lv"], sort=True)[["b", "s"]].sum().reset_index(); lv["t"] = lv.b + lv.s
    lv["rlo"] = lv.groupby("bar").cumcount(); lv["rhi"] = lv.groupby("bar").cumcount(ascending=False)
    mx = lv.loc[lv.groupby("bar").t.idxmax()].set_index("bar"); med = lv.groupby("bar").t.median()
    key = pd.Index(((B.index - pd.Timestamp("1970-01-01", tz="UTC")).total_seconds().to_numpy() // 60 // tf).astype(np.int64))
    for c, s_ in (("node_lv", mx.lv), ("node_t", mx.t), ("node_b", mx.b), ("node_s", mx.s), ("node_rlo", mx.rlo), ("node_rhi", mx.rhi), ("med_t", med)): B[c] = s_.reindex(key).to_numpy()
    P = daily_profile(lev, bin_); dk = key.to_numpy() * tf // 1440
    for c in ("poc", "val", "vah", "low", "high"): B["pd_" + c] = P[c].reindex(dk).to_numpy()
    O, H, L, C = (B[c].to_numpy(float) for c in ("o", "h", "l", "c")); N = len(C); D = (B.buy - B.sell).to_numpy(float); T = B.index
    pc = np.r_[C[0], C[:-1]]; A = pd.Series(np.maximum(H - L, np.maximum(abs(H - pc), abs(L - pc)))).ewm(alpha=1 / 14, adjust=False).mean().to_numpy()
    nday = int(1440 / tf); s = pd.Series(D); dz = ((s - s.rolling(nday, min_periods=nday // 2).mean().shift(1)) / s.rolling(nday, min_periods=nday // 2).std().shift(1)).to_numpy()
    rng = np.maximum(H - L, 1e-9); vpoc = np.clip(B.poc.to_numpy(float), L, H)
    g = lambda c: B[c].to_numpy(float)
    near = lambda x, lv: np.abs(x - lv) <= .25 * A
    locL = near(L, g("pd_val")) | near(L, g("pd_poc")) | near(L, g("pd_low")); locS = near(H, g("pd_vah")) | near(H, g("pd_poc")) | near(H, g("pd_high"))
    nodeL = (g("node_rlo") <= 1) & (g("node_t") >= 4 * g("med_t")) & (g("node_s") >= .6 * g("node_t"))
    nodeS = (g("node_rhi") <= 1) & (g("node_t") >= 4 * g("med_t")) & (g("node_b") >= .6 * g("node_t"))
    delL, delS = dz <= -2, dz >= 2
    rejL = (C > vpoc) & ((C - L) >= .5 * rng); rejS = (C < vpoc) & ((H - C) >= .5 * rng)
    nl = g("node_lv")
    comps = {"FULL STACK (L+N+D+R)": (locL & nodeL & delL & rejL, locS & nodeS & delS & rejS),
             "  without location": (nodeL & delL & rejL, nodeS & delS & rejS), "  without heavy node": (locL & delL & rejL, locS & delS & rejS),
             "  without delta trap": (locL & nodeL & rejL, locS & nodeS & rejS), "  without rejection close": (locL & nodeL & delL, locS & nodeS & delS),
             "  location + rejection only": (locL & rejL, locS & rejS)}
    SPLIT = pd.Timestamp("2025-11-01", tz="UTC"); tt = lambda v: round(v.mean() / v.std(ddof=1) * np.sqrt(len(v)), 2) if len(v) > 2 else np.nan; rows = []
    hold = int(60 / tf)
    for nm, (sl, ss) in comps.items():
        sl = np.nan_to_num(sl).astype(bool); ss = np.nan_to_num(ss).astype(bool)
        for stn in ("TIGHT 2 bins", "0.25 ATR"):
            for tgt in (2.0, 0):
                out = []; busy = -1
                for k in np.where(sl | ss)[0]:
                    if k <= busy or k + hold + 1 >= N or not np.isfinite(A[k]): continue
                    d = 1 if sl[k] else -1; e = O[k + 1]
                    if stn.startswith("TIGHT"): stop = (nl[k] - 2 * bin_) if d > 0 else (nl[k] + 3 * bin_)
                    else: stop = (L[k] - .25 * A[k]) if d > 0 else (H[k] + .25 * A[k])
                    risk = d * (e - stop)
                    if not np.isfinite(risk) or risk <= 0: continue
                    tp = e + d * tgt * risk if tgt else None; x = None
                    for q in range(k + 1, k + 1 + hold):
                        if (d > 0 and L[q] <= stop) or (d < 0 and H[q] >= stop): x = stop if q == k + 1 else (min(O[q], stop) if d > 0 else max(O[q], stop)); break
                        if tp is not None and q > k + 1 and ((d > 0 and H[q] >= tp) or (d < 0 and L[q] <= tp)): x = tp; break
                    if x is None: q = k + hold; x = C[q]
                    out.append((T[k], d * (x - e) / risk, e / risk)); busy = q
                Dd = pd.DataFrame(out, columns=["t", "gR", "pxR"])
                r = dict(sym=sym[:3], tf=f"{tf}m", rule=nm, stop=stn, exit="2R/1h" if tgt else "1h", trades=len(Dd))
                if len(Dd) >= 20:
                    r.update(stop_pct=round(100 / Dd.pxR.median(), 3), win=round(100 * (Dd.gR > 0).mean()))
                    for c in (0, .0001, .0002):
                        R = Dd.gR - c * Dd.pxR; r[f"R@{c*100:.2f}%"] = round(R.mean(), 3)
                        if c == 0: r.update(t_gross=tt(R), y1=round(R[Dd.t < SPLIT].mean(), 3), y2=round(R[Dd.t >= SPLIT].mean(), 3))
                rows.append(r)
    print(sym, tf, "done", flush=True); return rows
if __name__ == "__main__":
    with Pool(4) as p: res = p.map(run, [(s, tf) for s in ("BTCUSDT", "ETHUSDT") for tf in (1, 5)], chunksize=1)
    R = pd.DataFrame([r for o in res for r in o]); R.to_csv("stack.csv", index=False); pd.set_option("display.width", 250); pd.set_option("display.max_rows", 200); print(R.to_string(index=False))
