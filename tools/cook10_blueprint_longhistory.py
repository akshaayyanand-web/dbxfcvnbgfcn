# The user's blueprint, tested on the longest data available (HistData 2010/11-2026): NR7 checklist AS WRITTEN + the 40/40/20 core-satellite ETF book.
# NR7 as written: long if close > SMA20 > SMA50, SMA20 and SMA50 both rising (vs 5 days earlier); short mirror. Signal: range strictly below each of the previous
#   6 ranges and range <= 1.0 x ATR14. Buy stop 2 ticks above the high (sell stop 2 ticks below the low), valid for the NEXT bar only; stop 2 ticks beyond the
#   other side. After a daily close >= +1.5R the stop trails to the lowest low (highest high) of the last 2 completed bars -/+ 2 ticks; never widened.
#   No time exit. Max 3 open positions across markets (checked in the order NQ, S&P, gold, USDJPY). Risk 0.5% of equity per trade.
#   "Tested" variant = the rules run earlier (NR7 + inside day, order valid 3 days, stop capped at 1 ATR, trail rule as above, 15-day max, no cap).
# Costs: FUTURES (MNQ/MES/MGC/USDJPY spot at IBKR): ~0.007% round trip, no swap.  CFD: spread table + swap.
# Book: 40% SPY-if-above-200SMA (month-end) / 40% dual momentum QQQ-SPY-GLD-cash (12m) / 20% GLD-if-above-100SMA; quarterly rebalance, 5 bps; dividends
#   S&P 1.4%/yr, NDX 0.7%/yr; ETF fees; T-bills from FRED.  Combined account = 87.5% book + NR7 sleeve risking 0.5% of the WHOLE account per trade.
import numpy as np, pandas as pd, sys
P2 = open("expand.py").read(); exec(P2.rsplit('\nif __name__ == "__main__":', 1)[0])
TICK = {"NQ": .25, "SPX": .25, "XAU": .1, "USDJPY": .005}; COST.update(USDJPY=.00007)
daily = {}
for s in ("NQ", "SPX", "XAU", "USDJPY"):
    b = rs(load_hd(MAP[s]), "1D", s); b.index = pd.DatetimeIndex(b.index.tz_convert(None).normalize()); daily[s] = b[~b.index.duplicated()].dropna()
print({s: (str(d.index[0].date()), str(d.index[-1].date()), len(d)) for s, d in daily.items()})
def nr7_trades(s, variant, costmode):
    b = daily[s]; O, H, L, C = (b[k].to_numpy() for k in "ohlc"); T = b.index; N = len(C); tk = TICK[s]
    pc = np.r_[C[0], C[:-1]]; A = pd.Series(np.maximum(H - L, np.maximum(abs(H - pc), abs(L - pc)))).rolling(14).mean().to_numpy()
    s20, s50 = pd.Series(C).rolling(20).mean().to_numpy(), pd.Series(C).rolling(50).mean().to_numpy(); s20p, s50p = np.r_[np.full(5, np.nan), s20[:-5]], np.r_[np.full(5, np.nan), s50[:-5]]
    up = (C > s20) & (s20 > s50) & (s20 > s20p) & (s50 > s50p); dn = (C < s20) & (s20 < s50) & (s20 < s20p) & (s50 < s50p); rng = H - L
    prev6 = pd.Series(rng).shift(1).rolling(6).min().to_numpy()
    if variant == "as written": sig = (rng < prev6) & (rng <= A); valid = 1; buf = 2 * tk; maxhold = 10 ** 6
    else: sig = (rng <= pd.Series(rng).rolling(7).min().to_numpy()) & (H <= np.r_[np.nan, H[:-1]]) & (L >= np.r_[np.nan, L[:-1]]); valid = 3; buf = 0; maxhold = 15
    cost = .00007 if costmode == "futures" else COST[s]; swp = 0 if costmode == "futures" else SWAP[s]; out = []; busy = -1
    for k in np.where(sig & (up | dn))[0]:
        if k <= busy or k + 2 >= N: continue
        d = 1 if up[k] else -1; lvl = H[k] + buf if d > 0 else L[k] - buf; stop = L[k] - buf if d > 0 else H[k] + buf
        if variant != "as written" and abs(lvl - stop) > A[k]: stop = lvl - d * A[k]
        j = next((j for j in range(k + 1, min(k + 1 + valid, N)) if (d > 0 and H[j] > lvl) or (d < 0 and L[j] < lvl)), None)
        if j is None: continue
        e = max(O[j], lvl) if d > 0 else min(O[j], lvl); risk = abs(e - stop)
        if risk <= 0: continue
        st = stop; x = None; trail = False
        for q in range(j, min(j + maxhold, N)):
            if (d > 0 and L[q] <= st) or (d < 0 and H[q] >= st): x = st if q == j else (min(O[q], st) if d > 0 else max(O[q], st)); break
            if not trail and d * (C[q] - e) >= 1.5 * risk: trail = True
            if trail and q >= j + 1: st = max(st, L[q - 1:q + 1].min() - buf) if d > 0 else min(st, H[q - 1:q + 1].max() + buf)
        if x is None: q = min(j + maxhold, N) - 1; x = C[q]
        out.append(dict(mkt=s, entry=T[j], exit=T[q], R=(d * (x - e) - cost * e - swp / 365 * (T[q] - T[j]).days * e) / risk)); busy = q
    return out
def capped(trades, cap=3):
    keep = []; openx = []
    for t in sorted(trades, key=lambda x: x["entry"]):
        openx = [x for x in openx if x > t["entry"]]
        if len(openx) < cap: keep.append(t); openx.append(t["exit"])
    return keep
rows = []; sleeves = {}
for variant in ("as written", "tested"):
    for cm in ("futures", "CFD"):
        allt = []
        for s in daily: allt += nr7_trades(s, variant, cm)
        if variant == "as written": allt = capped(allt, 3)
        D = pd.DataFrame(allt); sleeves[(variant, cm)] = D; yrs = (D.exit.max() - D.entry.min()).days / 365
        R = D.R.to_numpy(); eq = np.cumsum(D.sort_values("exit").R.to_numpy()); dd = (eq - np.maximum.accumulate(eq)).min()
        s_ = max((len(x) for x in "".join("L" if r <= 0 else "W" for r in D.sort_values("exit").R).split("W")), default=0)
        per = D.groupby("mkt").R.agg(["count", "mean"]).round(3); y = D.groupby(D.exit.dt.year).R.sum().round(1)
        rows.append(dict(nr7=variant, costs=cm, trades=len(R), per_yr=round(len(R) / yrs, 1), win=round(100 * (R > 0).mean()), avgR=round(R.mean(), 3), t=round(R.mean() / R.std(ddof=1) * np.sqrt(len(R)), 2),
                         R_per_yr=round(R.sum() / yrs, 1), maxDD_R=round(dd, 1), worst_streak=s_, pos_years=f"{(y > 0).sum()}/{len(y)}",
                         by_market="; ".join(f"{m} {int(r['count'])}x {r['mean']:+.2f}" for m, r in per.iterrows())))
        print(variant, cm, "R by year:", y.to_dict(), flush=True)
pd.set_option("display.width", 260); pd.set_option("display.max_colwidth", 80); print(pd.DataFrame(rows).to_string(index=False))
# ---- the ETF book, long history
days = pd.bdate_range("2010-03-01", "2026-11-13")
C = pd.DataFrame({s: daily[s].c for s in ("SPX", "NQ", "XAU")}).reindex(days).ffill(limit=10)
d = pd.read_csv("fred_DTB3.csv"); d.columns = ["d", "v"]; rf = (pd.to_numeric(d.v, errors="coerce") / 100).set_axis(pd.to_datetime(d.d)).dropna().reindex(days, method="ffill"); rfd = rf / 252
TR = pd.DataFrame({"SPY": C.SPX.pct_change(fill_method=None) + (0.016 - .0009) / 252, "QQQ": C.NQ.pct_change(fill_method=None) + (0.008 - .002) / 252,
                   "GLD": C.XAU.pct_change(fill_method=None) - .004 / 252, "BIL": rfd - .0014 / 252}).fillna(0)
me = days[days.to_series().groupby(days.to_period("M")).transform("max") == days]; sma200 = C.SPX.rolling(200).mean(); gsma = C.XAU.rolling(100).mean()
def monthly(fn):
    h = pd.Series(np.nan, index=days, dtype=object)
    for i, t in enumerate(me[:-1]): h[(days > t) & (days <= me[i + 1])] = fn(t)
    return h
def dm(t):
    i = days.get_loc(t)
    if i < 260: return np.nan
    sc = {a: C[c].iloc[i] / C[c].iloc[i - 252] - 1 for a, c in (("QQQ", "NQ"), ("SPY", "SPX"), ("GLD", "XAU"))}; best = max(sc, key=sc.get)
    return best if sc[best] > rf.iloc[i - 252:i].mean() else "BIL"
def held(h):
    r = pd.Series(np.nan, index=days)
    for a in TR: m = h == a; r[m] = TR[a][m]
    return r - ((h != h.shift(1)) & h.notna() & h.shift(1).notna()) * .0005
s1 = held(monthly(lambda t: "SPY" if C.SPX.loc[t] > sma200.loc[t] else "BIL")); s2 = held(monthly(dm)); s3 = held(monthly(lambda t: "GLD" if C.XAU.loc[t] > gsma.loc[t] else "BIL"))
start = max(s.first_valid_index() for s in (s1, s2, s3)); X = pd.concat([s1, s2, s3], axis=1).loc[start:].fillna(0); w = np.array([.4, .4, .2]); vals = w.copy(); book = []; q = X.index.to_period("Q")
for k, (t, row) in enumerate(X.iterrows()):
    if k and q[k] != q[k - 1]: tot = vals.sum(); tgt = tot * w; vals = tgt * (1 - np.abs(vals - tgt).sum() * .0005 / tot)
    p = vals.sum(); vals = vals * (1 + row.to_numpy()); book.append(vals.sum() / p - 1)
book = pd.Series(book, X.index)
def stats(name, r):
    eq = (1 + r).cumprod(); yrs = len(r) / 252; cagr = eq.iloc[-1] ** (1 / yrs) - 1; dd = (eq / eq.cummax() - 1).min(); sh = (r - rfd.reindex(r.index)).mean() / r.std() * np.sqrt(252)
    y = (1 + r).groupby(r.index.year).prod() - 1
    return dict(portfolio=name, start=r.index[0].date(), CAGR=round(100 * cagr, 1), max_DD=round(100 * dd, 1), sharpe=round(sh, 2), **{str(k): round(100 * v, 1) for k, v in y.items()})
out = [stats("Buy & hold SPY (total return)", TR.SPY.loc[start:]), stats("Core-satellite 40/40/20", book)]
for key in (("as written", "futures"), ("as written", "CFD")):
    D = sleeves[key]; nr = (D.R * .005).groupby(D.exit).sum().reindex(book.index).fillna(0)
    out.append(stats(f"87.5% core-satellite + NR7 {key[0]} ({key[1]}) at 0.5%", .875 * book + nr))
print(); print(pd.DataFrame(out).to_string(index=False)); pd.DataFrame(rows).to_csv("blueprint_nr7.csv", index=False); pd.DataFrame(out).to_csv("blueprint_book.csv", index=False)
