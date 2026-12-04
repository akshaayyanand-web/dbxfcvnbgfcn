# Position-trading sleeves (user's plan), daily data 2019-2026 (HistData; oil missing 2024-25; DAX excluded - bad data), real rates from FRED
# (US 3m T-bill DTB3, Japan short rate, UK 3m interbank; monthly series forward-filled). Rules fixed before running. Daily portfolio returns.
#  S1 trend: Donchian 55d and 100d breakout, initial stop 2 ATR, trail 3 ATR from best close; size = 0.5% of equity / (2 ATR); max 1 position per market.
#     CFD financing: index/commodity longs pay T-bill + 2.5%/yr on notional, shorts receive T-bill - 2.5%; FX earns/pays the rate gap - 1% markup. Spread costs.
#     Baskets: guide's (gold, oil, Nasdaq, USDJPY) and all 10 markets.
#  S2 dual momentum (monthly): among Nasdaq, S&P, gold pick the best 12-month return; hold it if it beat 12 months of T-bills, else cash (T-bills).
#     ETF mode: price return - 0.2%/yr fee.  CFD mode: price return - (T-bill + 2.5%) while invested (unfunded CFD, cash earns nothing).
#  S3 FX carry + trend (monthly): long USDJPY / GBPJPY (50/50, unlevered) when price > 100-day SMA and the base rate > yen rate; earns the gap - 1%.
#  S4 trend-filtered S&P (daily): long when close > 200-day SMA, else T-bills (ETF mode).
#  COMBO: equal capital in S1 (guide basket), S2 (ETF), S3, rebalanced monthly. Benchmark: buy-and-hold S&P (ETF mode).
import numpy as np, pandas as pd, sys
P2 = open("expand.py").read(); exec(P2.rsplit('\nif __name__ == "__main__":', 1)[0])
def fred(i):
    d = pd.read_csv(f"fred_{i}.csv"); d.columns = ["d", "v"]; d["v"] = pd.to_numeric(d.v, errors="coerce"); s = d.set_index(pd.to_datetime(d.d)).v.dropna() / 100; return s
MK = ["NQ", "SPX", "XAU", "XAG", "OIL", "USDJPY", "GBPJPY", "EURUSD", "FTSE", "NIKKEI"]
px = {}
for s in MK:
    b = rs(load_hd(MAP[s]), "1D", s); b.index = pd.DatetimeIndex(b.index.tz_convert(None).normalize()); px[s] = b[~b.index.duplicated()]
days = pd.bdate_range("2019-01-02", "2026-11-13")
C = pd.DataFrame({s: px[s].c for s in MK}).reindex(days).ffill(limit=10)
us = fred("DTB3").reindex(days, method="ffill"); jp = fred("IRSTCI01JPM156N").reindex(days, method="ffill"); uk = fred("IR3TIB01GBM156N").reindex(days, method="ffill")
eur = pd.Series(np.where(days < "2022-07-01", -0.005, np.where(days < "2023-10-01", 0.025, np.where(days < "2024-06-01", 0.04, 0.025))), days)   # ECB deposit-rate path (approx.)
rf = us.fillna(0.02); rf_d = rf / 252
def fx_gap(s):                                     # base-currency rate minus quote-currency rate
    return {"USDJPY": us - jp, "GBPJPY": uk - jp, "EURUSD": eur - us}[s]
def S1(markets, n):
    R = pd.Series(0.0, index=days); trades = []
    for s in markets:
        b = px[s].dropna(); b = b[(b.index >= days[0]) & (b.index <= days[-1])]; o, h, l, c = (b[k].to_numpy() for k in "ohlc"); T = b.index; pc = np.r_[np.nan, c[:-1]]
        atr = pd.Series(np.maximum(h - l, np.maximum(np.abs(h - pc), np.abs(l - pc)))).rolling(20).mean().to_numpy()
        hn = pd.Series(h).rolling(n).max().shift(1).to_numpy(); ln = pd.Series(l).rolling(n).min().shift(1).to_numpy()
        pos = 0; stop = best = units = 0.0; r = np.zeros(len(c)); cost = COST[s]
        for k in range(1, len(c)):
            gap = (T[k] - T[k - 1]).days
            if pos and gap > 10:                                                          # real data hole (oil 2024-25): exit at the last known price
                r[k - 1] -= units * c[k - 1] * cost; pos = 0; continue
            if pos:
                r[k] += pos * units * (c[k] - c[k - 1])
                g = fx_gap(s).asof(T[k]) if s in ("USDJPY", "GBPJPY", "EURUSD") else None; rr = rf.asof(T[k])
                fin = (g * pos - 0.01) if g is not None else (-(rr + 0.025) if pos > 0 else (rr - 0.025))
                r[k] += units * c[k] * fin * gap / 365
                best = max(best, c[k]) if pos > 0 else min(best, c[k]); stop = max(stop, best - 3 * atr[k]) if pos > 0 else min(stop, best + 3 * atr[k])
                if (pos > 0 and c[k] < stop) or (pos < 0 and c[k] > stop): r[k] -= units * c[k] * cost; trades.append((s, pos)); pos = 0
            elif np.isfinite(hn[k]) and np.isfinite(atr[k]) and atr[k] > 0 and (c[k] > hn[k] or c[k] < ln[k]):
                pos = 1 if c[k] > hn[k] else -1; units = 0.005 / (2 * atr[k]); stop = c[k] - pos * 2 * atr[k]; best = c[k]; r[k] -= units * c[k] * cost
        R = R.add(pd.Series(r, T).groupby(level=0).sum().reindex(days).fillna(0), fill_value=0)
    return R, len(trades)
def monthly_pick(cands):
    me = C.resample("ME").last().index; hold = pd.Series(index=days, dtype=object)
    for i in range(12, len(me)):
        t = me[i]; past = me[i - 12]; ret = {s: C[s].asof(t) / C[s].asof(past) - 1 for s in cands}; best = max(ret, key=ret.get)
        cash12 = (1 + rf.loc[past:t].mean()) - 1
        nxt = me[i + 1] if i + 1 < len(me) else days[-1] + pd.Timedelta(days=1)
        hold.loc[(days > t) & (days <= nxt)] = best if ret[best] > cash12 else "CASH"
    return hold
def S2(mode):
    hold = monthly_pick(["NQ", "SPX", "XAU"]); dr = C.pct_change(fill_method=None).fillna(0); R = pd.Series(0.0, index=days)
    for s in ("NQ", "SPX", "XAU"):
        m = hold == s; R[m] = dr[s][m] - (0.002 / 252 if mode == "ETF" else (rf_d[m] + 0.025 / 252))
    R[hold == "CASH"] = rf_d[hold == "CASH"]; R[hold.isna()] = np.nan; return R
def S3():
    me = C.resample("ME").last().index; R = pd.Series(0.0, index=days); dr = C.pct_change(fill_method=None).fillna(0)
    for s in ("USDJPY", "GBPJPY"):
        sma = C[s].rolling(100).mean(); on = pd.Series(False, index=days)
        for i in range(len(me) - 1):
            t = me[i]; ok = (C[s].asof(t) > sma.asof(t)) and (fx_gap(s).asof(t) > 0); on.loc[(days > t) & (days <= me[i + 1])] = ok
        R += 0.5 * np.where(on, dr[s] + (fx_gap(s) - 0.01) / 252, rf_d * 0)
    R[days < "2019-06-01"] = np.nan; return R
def S4():
    sma = C.SPX.rolling(200).mean().shift(1); on = C.SPX.shift(1) > sma; dr = C.SPX.pct_change(fill_method=None).fillna(0)
    R = pd.Series(np.where(on, dr - 0.002 / 252, rf_d), days); R[sma.isna()] = np.nan; return R
def stats(name, R, note=""):
    R = R.dropna(); eq = (1 + R).cumprod(); yrs = len(R) / 252; cagr = eq.iloc[-1] ** (1 / yrs) - 1; dd = (eq / eq.cummax() - 1).min()
    ex = R - rf_d.reindex(R.index); sh = ex.mean() / R.std() * np.sqrt(252)
    y = (1 + R).groupby(R.index.year).prod() - 1
    return dict(strategy=name, start=R.index[0].date(), CAGR_pct=round(100 * cagr, 1), vol_pct=round(100 * R.std() * np.sqrt(252), 1), max_DD_pct=round(100 * dd, 1),
                sharpe=round(sh, 2), worst_year_pct=round(100 * y.min(), 1), y2026_pct=round(100 * y.get(2026, np.nan), 1), note=note, **{f"y{k}": round(100 * v, 1) for k, v in y.items()})
rows = []
for n in (55, 100):
    R, nt = S1(["XAU", "OIL", "NQ", "USDJPY"], n); rows.append(stats(f"S1 trend {n}d, guide basket (gold, oil, NQ, USDJPY)", R, f"{nt} trades"))
    R2, nt2 = S1(MK, n); rows.append(stats(f"S1 trend {n}d, all 10 markets", R2, f"{nt2} trades"))
s2e, s2c = S2("ETF"), S2("CFD"); rows.append(stats("S2 dual momentum (NQ/SPX/gold/cash), ETF costs", s2e)); rows.append(stats("S2 dual momentum, CFD financing", s2c))
s3 = S3(); rows.append(stats("S3 FX carry + 100d trend (USDJPY, GBPJPY)", s3)); s4 = S4(); rows.append(stats("S4 S&P above 200d SMA else T-bills (ETF)", s4))
bh = C.SPX.pct_change(fill_method=None) - 0.002 / 252; rows.append(stats("Benchmark: buy & hold S&P (ETF)", bh))
s1g, _ = S1(["XAU", "OIL", "NQ", "USDJPY"], 55); start = max(s2e.first_valid_index(), s3.first_valid_index())
combo = (s1g + s2e + s3) / 3; combo[combo.index < start] = np.nan; rows.append(stats("COMBO: S1 55d guide basket + S2 ETF + S3, equal capital", combo))
R = pd.DataFrame(rows); pd.set_option("display.width", 300); pd.set_option("display.max_columns", 30); print(R.to_string(index=False)); R.to_csv("position.csv", index=False)
