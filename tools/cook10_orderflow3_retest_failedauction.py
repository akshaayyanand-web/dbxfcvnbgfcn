# Order-flow setups 2 and 3 from the user's explainer, on the real BTC/ETH footprint (5m and 15m). Rules fixed before running. Long logic; shorts mirrored.
# Levels: previous UTC day's high / low and VAH / VAL (70% volume profile from the footprint).
#  R1 breakout + retest, flow-confirmed: a bar closes above the level with delta z >= 2 (aggressive buyers sweep it); within the next 24 bars price
#     trades back to the level (low <= level + 0.1 ATR), closes above it, and the retest bar's delta is NOT strongly negative (z > -1)
#     -> long next bar; stop 0.25 ATR under the retest low; exits 2R or 2 h.
#  R1c control: same breakout (any delta) + same retest (any delta).
#  F1 failed auction / trapped buyers: a bar breaks above the level with delta z >= 2, and within 3 bars a bar closes back below the level
#     -> short next bar; stop 0.25 ATR above the highest high since the breakout; exits 2R or 2 h.
#  F1c control: same failed breakouts, any delta on the breakout bar.
# Costs 0 / 0.01% / 0.02% round trip. Year 1 Nov24-Oct25, year 2 Nov25-Oct26. Random-direction baseline (20 runs, gross).
import numpy as np, pandas as pd, sys
from multiprocessing import Pool
sys.argv = ["x"]; src = open("stack.py").read(); exec(src[:src.index("def run(job):")])
def run(job):
    sym, tf = job; bin_ = BINS[sym]; bars, lev = load(sym); B = build(bars, lev, tf, bin_)
    key = pd.Index(((B.index - pd.Timestamp("1970-01-01", tz="UTC")).total_seconds().to_numpy() // 60 // tf).astype(np.int64))
    P = daily_profile(lev, bin_); dk = key.to_numpy() * tf // 1440
    O, H, L, C = (B[c].to_numpy(float) for c in ("o", "h", "l", "c")); N = len(C); D = (B.buy - B.sell).to_numpy(float); T = B.index
    pc = np.r_[C[0], C[:-1]]; A = pd.Series(np.maximum(H - L, np.maximum(abs(H - pc), abs(L - pc)))).ewm(alpha=1 / 14, adjust=False).mean().to_numpy()
    nday = int(1440 / tf); s = pd.Series(D); dz = ((s - s.rolling(nday, min_periods=nday // 2).mean().shift(1)) / s.rolling(nday, min_periods=nday // 2).std().shift(1)).to_numpy()
    hold = int(120 / tf); rows = []; SPLIT = pd.Timestamp("2025-11-01", tz="UTC"); tt = lambda v: round(v.mean() / v.std(ddof=1) * np.sqrt(len(v)), 2) if len(v) > 2 else np.nan
    def setups(lvl_up, lvl_dn, flow):
        """returns entries: list of (k_signal, dir, stop) for R1 (flow True/False) and F1"""
        R, F = [], []
        for up, lv in ((1, lvl_up), (-1, lvl_dn)):
            x = up * np.r_[C]; hh = up * H if up > 0 else -L; ll = up * L if up > 0 else -H; lvv = up * lv; z = up * dz
            k = 1
            while k < N - 2:
                if np.isfinite(lvv[k]) and x[k] > lvv[k] and x[k - 1] <= lvv[k] and (z[k] >= 2 or not flow):
                    # failed auction: a close back below the level within 3 bars (uses only bars up to the signal bar j)
                    for j in range(k + 1, min(k + 4, N)):
                        if x[j] < lvv[k]:
                            top = hh[k:j + 1].max(); F.append((j, -up, up * (top + .25 * A[j]))); break
                    # retest: scan forward; a close back below the level ends the setup AT THAT BAR (no peeking at later bars)
                    for j in range(k + 1, min(k + 25, N)):
                        if x[j] < lvv[k]: break
                        if ll[j] <= lvv[k] + .1 * A[j] and (z[j] > -1 or not flow):
                            R.append((j, up, up * (ll[j] - .25 * A[j]))); break
                    k += 4; continue
                k += 1
        return R, F
    for lvname, (lu, ld) in (("prev-day high/low", (P.high.reindex(dk).to_numpy(), P.low.reindex(dk).to_numpy())), ("prev-day VAH/VAL", (P.vah.reindex(dk).to_numpy(), P.val.reindex(dk).to_numpy()))):
        Rf, Ff = setups(lu, ld, True); Rc, Fc = setups(lu, ld, False)
        for nm, ev in (("R1 breakout+retest, flow-confirmed", Rf), ("R1c retest control (any delta)", Rc), ("F1 failed auction, trapped aggressors", Ff), ("F1c failed breakout control (any delta)", Fc)):
            for tgt in (2.0, 0):
                def sim(rand=None):
                    out = []; busy = -1
                    for k, d, stop in sorted(ev):
                        if k <= busy or k + hold + 1 >= N: continue
                        e = O[k + 1]; risk = d * (e - stop)
                        if not np.isfinite(risk) or risk <= 0: continue
                        if rand is not None: d = 1 if rand.random() < .5 else -1; stop = e - d * risk
                        tp = e + d * tgt * risk if tgt else None; x = None
                        for q in range(k + 1, k + 1 + hold):
                            if (d > 0 and L[q] <= stop) or (d < 0 and H[q] >= stop): x = stop if q == k + 1 else (min(O[q], stop) if d > 0 else max(O[q], stop)); break
                            if tp is not None and q > k + 1 and ((d > 0 and H[q] >= tp) or (d < 0 and L[q] <= tp)): x = tp; break
                        if x is None: q = k + hold; x = C[q]
                        out.append((T[k], d * (x - e) / risk, e / risk)); busy = q
                    return pd.DataFrame(out, columns=["t", "gR", "pxR"])
                Dd = sim(); r = dict(sym=sym[:3], tf=f"{tf}m", level=lvname, rule=nm, exit="2R/2h" if tgt else "2h", trades=len(Dd))
                if len(Dd) >= 20:
                    r.update(stop_pct=round(100 / Dd.pxR.median(), 3), win=round(100 * (Dd.gR > 0).mean()))
                    for c in (0, .0001, .0002):
                        Rr = Dd.gR - c * Dd.pxR; r[f"R@{c*100:.2f}%"] = round(Rr.mean(), 3)
                        if c == 0: r.update(t_gross=tt(Rr), y1=round(Rr[Dd.t < SPLIT].mean(), 3), y2=round(Rr[Dd.t >= SPLIT].mean(), 3))
                    r["beats_random"] = round(100 * np.mean(np.array([sim(np.random.default_rng(s_)).gR.mean() for s_ in range(20)]) < Dd.gR.mean()))
                rows.append(r)
    print(sym, tf, "done", flush=True); return rows
if __name__ == "__main__":
    with Pool(4) as p: res = p.map(run, [(s, tf) for s in ("BTCUSDT", "ETHUSDT") for tf in (5, 15)], chunksize=1)
    R = pd.DataFrame([r for o in res for r in o]); R.to_csv("ofl3.csv", index=False); pd.set_option("display.width", 260); pd.set_option("display.max_rows", 200); print(R.to_string(index=False))
