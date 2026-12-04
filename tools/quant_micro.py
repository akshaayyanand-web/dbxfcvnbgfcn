# Quantitative microstructure & stochastic dynamics on the real BTC/ETH perp tape (minute bars with aggressor buy/sell volume). Rules fixed before running.
#  M1 VPIN (Easley-Lopez de Prado-O'Hara): volume buckets of 1/50 of the trailing daily volume; VPIN = mean |buy-sell|/bucket over the last 50 buckets.
#     VPIN >= its trailing-30-day 95th percentile -> follow the last bucket's flow sign for 60 min; stop 1 ATR(15m-equivalent).
#  M2 Kyle's lambda: slope of 1-min returns on 1-min signed volume over the last 4 h. 15-min order-flow imbalance z >= 2 -> follow for 60 min,
#     separately when lambda is in its top third (illiquid: flow should move price) and bottom third (liquid).
#  M3 trade-intensity burst (Hawkes-style self-excitation): trade count in a minute z >= 4 -> M3f follow / M3r fade that minute's move, hold 30 min.
#  M4 stochastic-regime switch on 15m bars: variance ratio VR = var(4-bar returns)/(4 var(1-bar)) over the last 2 days (VR<1: mean reverting, >1: trending).
#     M4mr: price >= 2 sd from its 20-bar mean -> fade, only when VR < 0.9; control: always.   M4tr: close beyond the 20-bar range -> follow, only when VR > 1.1; control: always.
#     Exits 2 h, stop 1 ATR.   Costs 0 / 0.01% / 0.02%; year 1 Nov24-Oct25, year 2 Nov25-Oct26; random-direction baseline.
import numpy as np, pandas as pd, sys
from multiprocessing import Pool
sys.argv = ["x"]; src = open("ofl.py").read(); exec(src[:src.index("def signals(")])
def minute_frame(sym):
    bars, lev = load(sym); fl = lev.groupby("m")[["b", "s"]].sum(); M = bars.join(fl, how="left").fillna({"b": 0, "s": 0}).astype(float)
    M.index = pd.to_datetime(M.index.to_numpy() * 60, unit="s", utc=True); return M[~M.index.duplicated()].sort_index()
def simulate(O, H, L, C, T, ev, A, rand=None):
    out = []; busy = -1; N = len(C)
    for k, d, hold, stopx in ev:
        if k <= busy or k + hold + 1 >= N or not np.isfinite(A[k]) or A[k] <= 0: continue
        if rand is not None: d = 1 if rand.random() < .5 else -1
        e = O[k + 1]; risk = stopx * A[k]; stop = e - d * risk; x = None
        for q in range(k + 1, k + 1 + hold):
            if (d > 0 and L[q] <= stop) or (d < 0 and H[q] >= stop): x = stop if q == k + 1 else (min(O[q], stop) if d > 0 else max(O[q], stop)); break
        if x is None: q = k + hold; x = C[q]
        out.append((T[k], d * (x - e) / risk, e / risk)); busy = q
    return pd.DataFrame(out, columns=["t", "gR", "pxR"])
def stats(name, sym, frame, sim_fn, ev):
    D = sim_fn(ev); r = dict(sym=sym[:3], test=name, trades=len(D))
    if len(D) < 30: return r
    SP = pd.Timestamp("2025-11-01", tz="UTC"); tt = lambda v: round(v.mean() / v.std(ddof=1) * np.sqrt(len(v)), 2) if len(v) > 2 else np.nan
    for c in (0, .0001, .0002):
        R = D.gR - c * D.pxR; r[f"R@{c*100:.2f}%"] = round(R.mean(), 3)
        if c == 0: r.update(t_gross=tt(R), y1=round(R[D.t < SP].mean(), 3), y2=round(R[D.t >= SP].mean(), 3))
    r["beats_random"] = round(100 * np.mean(np.array([sim_fn(ev, np.random.default_rng(s)).gR.mean() for s in range(20)]) < D.gR.mean())); print(r, flush=True); return r
def run(sym):
    M = minute_frame(sym); O, H, L, C = (M[c].to_numpy() for c in ("o", "h", "l", "c")); T = M.index; N = len(C); q = (M.b - M.s).to_numpy(); v = (M.b + M.s).to_numpy()
    pc = np.r_[C[0], C[:-1]]; tr = np.maximum(H - L, np.maximum(abs(H - pc), abs(L - pc))); A = pd.Series(tr).rolling(15 * 14, min_periods=60).mean().to_numpy() * np.sqrt(15)  # ~15m ATR
    sim = lambda ev, rand=None: simulate(O, H, L, C, T, ev, A, rand); rows = []
    # M1 VPIN
    dv = pd.Series(v).rolling(1440, min_periods=720).sum().shift(1).to_numpy() / 50; vp = np.full(N, np.nan); sgn = np.zeros(N); cum = 0.0; imb = 0.0; buckets = []
    for k in range(N):
        if not np.isfinite(dv[k]) or dv[k] <= 0: continue
        cum += v[k]; imb += q[k]
        if cum >= dv[k]:
            buckets.append(abs(imb) / cum); sgn[k] = np.sign(imb); cum = 0.0; imb = 0.0
            if len(buckets) >= 50: vp[k] = np.mean(buckets[-50:])
    vq = pd.Series(vp).ffill().rolling(43200, min_periods=10000).quantile(.95).shift(1).to_numpy()
    ev = [(k, int(sgn[k]), 60, 1.0) for k in np.where((vp >= vq) & (sgn != 0))[0]]; rows.append(stats("M1 VPIN >= 95th pct -> follow bucket flow, 60m", sym, M, sim, ev))
    # M2 Kyle lambda + OFI
    r1 = np.r_[0, np.diff(np.log(C))]; s = pd.Series
    lam = (s(r1).rolling(240).cov(s(q)) / s(q).rolling(240).var()).shift(1).to_numpy(); lt = s(lam).rolling(43200, min_periods=10000)
    lo3, hi3 = lt.quantile(1 / 3).shift(1).to_numpy(), lt.quantile(2 / 3).shift(1).to_numpy()
    ofi = s(q).rolling(15).sum(); oz = ((ofi - ofi.rolling(1440, min_periods=720).mean().shift(1)) / ofi.rolling(1440, min_periods=720).std().shift(1)).to_numpy()
    sig = np.abs(oz) >= 2; sig[1:] &= ~sig[:-1]
    for lab, m in (("top third (illiquid)", lam >= hi3), ("bottom third (liquid)", lam <= lo3)):
        ev = [(k, int(np.sign(oz[k])), 60, 1.0) for k in np.where(sig & m)[0]]; rows.append(stats(f"M2 OFI z>=2 follow, Kyle lambda {lab}", sym, M, sim, ev))
    # M3 intensity burst
    n = M.n.to_numpy(); nz = ((s(n) - s(n).rolling(1440, min_periods=720).mean().shift(1)) / s(n).rolling(1440, min_periods=720).std().shift(1)).to_numpy(); mv = np.sign(C - O)
    b = (nz >= 4) & (mv != 0)
    rows.append(stats("M3f trade-intensity burst z>=4 -> follow, 30m", sym, M, sim, [(k, int(mv[k]), 30, 1.0) for k in np.where(b)[0]]))
    rows.append(stats("M3r trade-intensity burst z>=4 -> fade, 30m", sym, M, sim, [(k, -int(mv[k]), 30, 1.0) for k in np.where(b)[0]]))
    # M4 regime switch on 15m bars
    B = M.resample("15min").agg({"o": "first", "h": "max", "l": "min", "c": "last"}).dropna(); o2, h2, l2, c2 = (B[c].to_numpy() for c in ("o", "h", "l", "c")); T2 = B.index
    pc2 = np.r_[c2[0], c2[:-1]]; A2 = pd.Series(np.maximum(h2 - l2, np.maximum(abs(h2 - pc2), abs(l2 - pc2)))).ewm(alpha=1 / 14, adjust=False).mean().to_numpy()
    lr = pd.Series(np.r_[0, np.diff(np.log(c2))]); VR = (lr.rolling(4).sum().rolling(192).var() / (4 * lr.rolling(192).var())).shift(1).to_numpy()
    mu = pd.Series(c2).rolling(20).mean().to_numpy(); sd = pd.Series(c2).rolling(20).std().to_numpy(); z = (c2 - mu) / sd
    hh = pd.Series(h2).rolling(20).max().shift(1).to_numpy(); ll = pd.Series(l2).rolling(20).min().shift(1).to_numpy()
    sim2 = lambda ev, rand=None: simulate(o2, h2, l2, c2, T2, ev, A2, rand)
    mr = np.abs(z) >= 2; mr[1:] &= ~mr[:-1]; bo = (c2 > hh) | (c2 < ll); bo[1:] &= ~bo[:-1]
    rows.append(stats("M4mr fade 2sd, ONLY when VR<0.9 (mean-reverting regime)", sym, B, sim2, [(k, -int(np.sign(z[k])), 8, 1.0) for k in np.where(mr & (VR < .9))[0]]))
    rows.append(stats("M4mr control: fade 2sd always", sym, B, sim2, [(k, -int(np.sign(z[k])), 8, 1.0) for k in np.where(mr)[0]]))
    rows.append(stats("M4tr follow 20-bar breakout, ONLY when VR>1.1 (trending regime)", sym, B, sim2, [(k, 1 if c2[k] > hh[k] else -1, 8, 1.0) for k in np.where(bo & (VR > 1.1))[0]]))
    rows.append(stats("M4tr control: follow breakouts always", sym, B, sim2, [(k, 1 if c2[k] > hh[k] else -1, 8, 1.0) for k in np.where(bo)[0]]))
    return rows
if __name__ == "__main__":
    with Pool(2) as p: res = p.map(run, ["BTCUSDT", "ETHUSDT"])
    R = pd.DataFrame([r for o in res for r in o]); R.to_csv("micro.csv", index=False); pd.set_option("display.width", 250); print(R.to_string(index=False))
