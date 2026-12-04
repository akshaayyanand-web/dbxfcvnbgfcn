# Model 1 (VRP) and Model 2 (core-satellite ETF book) from the user's spec, 2019-2026, total-return basis. Rules fixed before running.
# Prices: HistData daily closes (S&P 500, Nasdaq 100, gold) + estimated dividends (S&P 1.4%/yr, NDX 0.7%/yr); ETF fees SPY 0.09%, QQQ 0.20%, GLD 0.40%,
# BIL 0.14%; T-bills = FRED DTB3. CBOE: VIX, VIX3M, PUT (S&P 500 PutWrite: cash-secured ATM monthly puts, T-bill collateral), BXM (buy-write).
#  1A put-write: PUT index - 0.38%/yr (PUTW ETF fee).    BXM shown for reference.
#  1B: hold SPY when VIX < VIX3M AND S&P > 200-day SMA (both at the close), else BIL; switch next day, 1 bp per switch. Variants: term structure only, SMA only.
#  2  core-satellite: 40% SPY-if->200SMA-else-BIL (month-end), 40% dual momentum (QQQ/SPY/GLD by 12m, or avg of 6m & 12m; hold #1 if > T-bills else BIL),
#     20% gold trend: (a) GLD > 100-day SMA else BIL (month-end) or (b) GLD 55-day breakout, 3-ATR trailing stop, else BIL (daily).
#     Rebalance to 40/40/20 quarterly; 5 bps on turnover.
import numpy as np, pandas as pd, sys
P2 = open("expand.py").read(); exec(P2.rsplit('\nif __name__ == "__main__":', 1)[0])
def cboe(n):
    d = pd.read_csv(f"cboe_{n}.csv"); d.index = pd.to_datetime(d.DATE, format="%m/%d/%Y"); return d[d.columns[-1] if n in ("PUT", "BXM") else "CLOSE"].astype(float)
days = pd.bdate_range("2019-01-02", "2026-11-13")
px = {}
for s in ("SPX", "NQ", "XAU"):
    b = rs(load_hd(MAP[s]), "1D", s); b.index = pd.DatetimeIndex(b.index.tz_convert(None).normalize()); px[s] = b[~b.index.duplicated()]
C = pd.DataFrame({s: px[s].c for s in px}).reindex(days).ffill(limit=10); H = pd.DataFrame({s: px[s].h for s in px}).reindex(days).ffill(limit=10); L = pd.DataFrame({s: px[s].l for s in px}).reindex(days).ffill(limit=10)
d = pd.read_csv("fred_DTB3.csv"); d.columns = ["d", "v"]; rf = (pd.to_numeric(d.v, errors="coerce") / 100).set_axis(pd.to_datetime(d.d)).dropna().reindex(days, method="ffill"); rfd = rf / 252
TR = pd.DataFrame({"SPY": C.SPX.pct_change(fill_method=None) + (0.014 - 0.0009) / 252, "QQQ": C.NQ.pct_change(fill_method=None) + (0.007 - 0.002) / 252,
                   "GLD": C.XAU.pct_change(fill_method=None) - 0.004 / 252, "BIL": rfd - 0.0014 / 252}).fillna(0)
vix, v3m = cboe("VIX").reindex(days).ffill(), cboe("VIX3M").reindex(days).ffill()
put, bxm = cboe("PUT").reindex(days).ffill(), cboe("BXM").reindex(days).ffill()
def switch_series(sig, a="SPY", b="BIL"):              # sig at close t -> hold from t+1
    held = sig.shift(1).fillna(False).astype(bool); r = np.where(held, TR[a], TR[b]); sw = held.astype(int).diff().abs().fillna(0); return pd.Series(r, days) - sw * 0.0001
sma200 = C.SPX.rolling(200).mean()
R = {}
R["Benchmark: buy & hold SPY (total return)"] = TR.SPY.copy()
R["1A put-write (CBOE PUT index - 0.38% fee)"] = put.pct_change(fill_method=None).fillna(0) - 0.0038 / 252
R["   reference: buy-write (CBOE BXM)"] = bxm.pct_change(fill_method=None).fillna(0)
R["1B VIX<VIX3M AND S&P>200SMA -> SPY, else BIL"] = switch_series((vix < v3m) & (C.SPX > sma200))
R["   1B variant: VIX<VIX3M only"] = switch_series(vix < v3m)
R["   1B variant: S&P>200SMA only (daily)"] = switch_series(C.SPX > sma200)
# Model 2 sleeves
me = days[days.to_series().groupby(days.to_period("M")).transform("max") == days]          # month-end trading days
def monthly(sig_fn):
    hold = pd.Series(np.nan, index=days, dtype=object)
    for i, t in enumerate(me[:-1]):
        hold[(days > t) & (days <= me[i + 1])] = sig_fn(t)
    return hold
def spy_sma(t): return "SPY" if C.SPX.loc[t] > sma200.loc[t] else "BIL"
def dualmom(look):
    def f(t):
        i = days.get_loc(t)
        if i < 252: return np.nan
        sc = {}
        for a, col in (("QQQ", "NQ"), ("SPY", "SPX"), ("GLD", "XAU")):
            sc[a] = np.mean([C[col].iloc[i] / C[col].iloc[i - 21 * m] - 1 for m in look])
        cash = np.mean([(1 + rf.iloc[i - 21 * m:i].mean()) ** (m / 12) - 1 for m in look]); best = max(sc, key=sc.get)
        return best if sc[best] > cash else "BIL"
    return f
gsma = C.XAU.rolling(100).mean()
def gold_sma(t): return "GLD" if C.XAU.loc[t] > gsma.loc[t] else "BIL"
def gold_breakout():
    c, h, l = C.XAU.to_numpy(), H.XAU.to_numpy(), L.XAU.to_numpy(); pc = np.r_[np.nan, c[:-1]]
    atr = pd.Series(np.maximum(h - l, np.maximum(np.abs(h - pc), np.abs(l - pc)))).rolling(20).mean().to_numpy(); h55 = pd.Series(h).rolling(55).max().shift(1).to_numpy()
    on = np.zeros(len(c), bool); pos = False; st = best = 0.0
    for k in range(1, len(c)):
        if pos:
            best = max(best, c[k]); st = max(st, best - 3 * atr[k])
            if c[k] < st: pos = False
        elif np.isfinite(h55[k]) and c[k] > h55[k] and np.isfinite(atr[k]): pos = True; st = c[k] - 2 * atr[k]; best = c[k]
        on[k] = pos
    return pd.Series(np.where(on, "GLD", "BIL"), days)
def held_returns(hold):
    hold = hold.shift(1) if hold.name == "daily" else hold
    r = pd.Series(np.nan, index=days)
    for a in ("SPY", "QQQ", "GLD", "BIL"): m = hold == a; r[m] = TR[a][m]
    sw = (hold != hold.shift(1)) & hold.notna() & hold.shift(1).notna(); return r - sw * 0.0005
s_core = held_returns(monthly(spy_sma)); s_dm12 = held_returns(monthly(dualmom([12]))); s_dm612 = held_returns(monthly(dualmom([6, 12])))
gb = gold_breakout(); gb.name = "daily"; s_gsma = held_returns(monthly(gold_sma)); s_gbo = held_returns(gb)
R["2 sleeve: SPY>200SMA monthly"] = s_core; R["2 sleeve: dual momentum 12m"] = s_dm12; R["2 sleeve: dual momentum 6+12m"] = s_dm612
R["2 sleeve: gold > 100d SMA"] = s_gsma; R["2 sleeve: gold 55d breakout 3-ATR trail"] = s_gbo
def book(parts, w):
    start = max(p.first_valid_index() for p in parts); X = pd.concat(parts, axis=1).loc[start:].fillna(0); vals = np.array(w, float); out = []; q = X.index.to_period("Q")
    for k, (t, row) in enumerate(X.iterrows()):
        if k > 0 and q[k] != q[k - 1]:
            tot = vals.sum(); target = tot * np.array(w); out_cost = np.abs(vals - target).sum() * 0.0005; vals = target * (1 - out_cost / tot)
        prev = vals.sum(); vals = vals * (1 + row.to_numpy()); out.append(vals.sum() / prev - 1)
    return pd.Series(out, X.index)
R["MODEL 2: 40 SPY-SMA / 40 DM12 / 20 gold-SMA"] = book([s_core, s_dm12, s_gsma], [.4, .4, .2])
R["MODEL 2: 40 SPY-SMA / 40 DM6+12 / 20 gold-SMA"] = book([s_core, s_dm612, s_gsma], [.4, .4, .2])
R["MODEL 2: 40 SPY-SMA / 40 DM12 / 20 gold-breakout"] = book([s_core, s_dm12, s_gbo], [.4, .4, .2])
def stats(name, r):
    r = r.dropna(); r = r.loc["2020-02-03":]                                      # common start (12-month lookbacks ready) for a fair comparison
    eq = (1 + r).cumprod(); yrs = len(r) / 252; cagr = eq.iloc[-1] ** (1 / yrs) - 1; dd = (eq / eq.cummax() - 1).min(); sh = (r - rfd.reindex(r.index)).mean() / r.std() * np.sqrt(252)
    y = (1 + r).groupby(r.index.year).prod() - 1
    return dict(strategy=name, CAGR=round(100 * cagr, 1), max_DD=round(100 * dd, 1), sharpe=round(sh, 2), calmar=round(cagr / -dd, 2), **{str(k): round(100 * v, 1) for k, v in y.items()})
T = pd.DataFrame([stats(k, v) for k, v in R.items()]); pd.set_option("display.width", 260); print("Common window 2020-02-03 .. 2026-11-13 (total return, after costs)"); print(T.to_string(index=False)); T.to_csv("vrp_core.csv", index=False)
print("\ncorrelation of daily returns:"); print(pd.DataFrame({"SPY": TR.SPY, "SPY-SMA": s_core, "DM12": s_dm12, "gold-SMA": s_gsma, "gold-BO": s_gbo, "PUT": R["1A put-write (CBOE PUT index - 0.38% fee)"]}).loc["2020-02-03":].corr().round(2).to_string())
