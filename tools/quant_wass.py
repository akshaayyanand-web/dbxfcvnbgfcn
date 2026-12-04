# Optimal transport / Wasserstein-2 on BTC & ETH: each UTC day = the empirical distribution of its 288 five-minute log returns.
# In 1-D, W2 is the L2 distance between quantile functions and the W2 geodesic between two days is linear interpolation of their quantile functions.
#  W1 Wasserstein k-means regimes (Horvath-Issa-Muguruza 2021): k = 3 clusters of quantile functions, centroids fitted on year 1 only (= W2 barycenters);
#     year-2 days assigned with the fixed centroids. Does today's regime predict tomorrow's return or volatility? Trade: long next day only in the
#     regime(s) whose year-1 next-day mean was > 0 (and short where < 0); judged on year 2 only.
#  W2 geodesic-flow forecast: extend the geodesic from yesterday to today one more step, Q_hat(t+1) = Q(t) + lam (Q(t) - Q(t-1)), lam = 1 and 0.5.
#     (a) forecast skill for tomorrow's distribution (W2 error) and for tomorrow's volatility vs the naive "tomorrow = today";
#     (b) trade the sign of the forecast mean (next day, close-to-close, stop 2 daily ATR), vs naive momentum (sign of today's return).
# Costs 0 / 0.02% / 0.09% (The5ers CFD) per round trip. Year 1 Nov24-Oct25, year 2 Nov25-Oct26.
import numpy as np, pandas as pd, sys
sys.argv = ["x"]; src = open("ofl.py").read(); exec(src[:src.index("def build(")])
Q = np.linspace(0.01, 0.99, 99)
def daily(sym):
    bars, _ = load(sym); b = bars.copy(); b.index = pd.to_datetime(b.index.to_numpy() * 60, unit="s", utc=True); b = b[~b.index.duplicated()].sort_index()
    c5 = b.c.resample("5min").last().dropna(); r = np.log(c5).diff().dropna(); d = r.groupby(r.index.floor("1D"))
    qf = d.apply(lambda x: np.quantile(x, Q) if len(x) > 200 else np.full(len(Q), np.nan)); qf = pd.DataFrame(np.vstack(qf.to_numpy()), index=qf.index).dropna()
    D = b.resample("1D").agg({"o": ("o", "first"), "h": ("h", "max"), "l": ("l", "min"), "c": ("c", "last")}) if False else pd.DataFrame({"o": b.o.resample("1D").first(), "h": b.h.resample("1D").max(), "l": b.l.resample("1D").min(), "c": b.c.resample("1D").last()})
    return qf, D.reindex(qf.index)
def kmeans(X, k, seed=0, it=100):
    g = np.random.default_rng(seed); C = X[g.choice(len(X), k, replace=False)]
    for _ in range(it):
        lab = np.argmin(((X[:, None, :] - C[None]) ** 2).sum(-1), 1); C2 = np.array([X[lab == j].mean(0) if (lab == j).any() else C[j] for j in range(k)])
        if np.allclose(C2, C): break
        C = C2
    return C, lab
SP = pd.Timestamp("2025-11-01", tz="UTC"); tt = lambda v: round(v.mean() / v.std(ddof=1) * np.sqrt(len(v)), 2) if len(v) > 2 else np.nan; rows = []
for sym in ("BTCUSDT", "ETHUSDT"):
    qf, D = daily(sym); X = qf.to_numpy(); o, h, l, c = (D[x].to_numpy() for x in "ohlc"); idx = qf.index; N = len(X)
    nxt = np.r_[c[1:] / c[:-1] - 1, np.nan]                                               # tomorrow's close-to-close return (as of today's close)
    rv = np.sqrt((X ** 2).mean(1)); rv_n = np.r_[rv[1:], np.nan]
    pc = np.r_[c[0], c[:-1]]; atr = pd.Series(np.maximum(h - l, np.maximum(abs(h - pc), abs(l - pc)))).rolling(14).mean().to_numpy()
    tr = idx < SP
    # W1 regimes
    best = None
    for s in range(10):
        Cn, lab = kmeans(X[tr], 3, s); inertia = ((X[tr] - Cn[lab]) ** 2).sum()
        if best is None or inertia < best[0]: best = (inertia, Cn)
    Cn = best[1]; order = np.argsort(np.sqrt((Cn ** 2).mean(1))); Cn = Cn[order]                # regime 0 = calmest
    lab = np.argmin(((X[:, None, :] - Cn[None]) ** 2).sum(-1), 1)
    print(f"\n{sym}: W2 regimes (0 calm .. 2 wild)")
    for j in range(3):
        m1, m2 = (lab == j) & tr, (lab == j) & ~tr
        print(f"  regime {j}: days y1 {m1.sum():3d} y2 {m2.sum():3d} | next-day mean y1 {100*np.nanmean(nxt[m1]):+.3f}% y2 {100*np.nanmean(nxt[m2]):+.3f}% | next-day vol y1 {100*np.nanmean(rv_n[m1]):.3f} y2 {100*np.nanmean(rv_n[m2]):.3f} (5m sd %)")
    sign = {j: np.sign(np.nanmean(nxt[(lab == j) & tr])) for j in range(3)}
    def daytrade(dirs, mask):
        out = []
        for k in np.where(mask & (dirs != 0))[0]:
            if k + 1 >= N or not np.isfinite(atr[k]): continue
            d = dirs[k]; e = c[k]; stop = e - d * 2 * atr[k]; x = l[k + 1] <= stop if d > 0 else h[k + 1] >= stop
            ex = stop if x else c[k + 1]; out.append((idx[k], d * (ex - e) / (2 * atr[k]), e / (2 * atr[k])))
        return pd.DataFrame(out, columns=["t", "gR", "pxR"])
    def rec(name, Dd):
        r = dict(sym=sym[:3], test=name, trades=len(Dd))
        if len(Dd) >= 20:
            for cst in (0, .0002, .0009): R = Dd.gR - cst * Dd.pxR; r[f"R@{cst*100:.2f}%"] = round(R.mean(), 3)
            R = Dd.gR; r.update(t=tt(R), y1=round(R[Dd.t < SP].mean(), 3), y2=round(R[Dd.t >= SP].mean(), 3), t_y2=tt(R[Dd.t >= SP]))
        rows.append(r)
    dirs = np.array([sign[j] for j in lab]); rec("W1 regime -> direction learned in year 1 (judge y2 only)", daytrade(dirs, np.ones(N, bool)))
    rec("   baseline: always long", daytrade(np.ones(N), np.ones(N, bool)))
    # W2 geodesic flow
    for lam in (1.0, 0.5):
        Fq = np.full_like(X, np.nan); Fq[1:] = X[1:] + lam * (X[1:] - X[:-1]); Fq = np.sort(Fq, axis=1)   # sorting = projection back onto valid quantile functions
        err_f = np.sqrt(((Fq[:-1] - X[1:]) ** 2).mean(1)); err_n = np.sqrt(((X[:-1] - X[1:]) ** 2).mean(1))
        vf = np.sqrt((Fq[:-1] ** 2).mean(1)); vn = rv[:-1]; va = rv[1:]
        print(f"  geodesic lam={lam}: W2 forecast error {np.nanmean(err_f[1:]):.5f} vs naive {np.nanmean(err_n[1:]):.5f} | corr(forecast vol, next vol) {np.corrcoef(vf[1:], va[1:])[0,1]:.3f} vs naive {np.corrcoef(vn[1:], va[1:])[0,1]:.3f}")
        mf = np.r_[Fq[:, :].mean(1)]; dirs = np.sign(np.nan_to_num(mf)); rec(f"W2 geodesic flow lam={lam}: sign of forecast mean", daytrade(dirs, np.isfinite(mf)))
    rec("   baseline: naive momentum (sign of today's return)", daytrade(np.sign(c / pc - 1), np.ones(N, bool)))
R = pd.DataFrame(rows); pd.set_option("display.width", 230); print(); print(R.to_string(index=False)); R.to_csv("wass.csv", index=False)
