# Market-neutral funding carry on Binance (long spot + short USD-M perpetual, equal notional), BTC and ETH, 2020-01 .. 2026-11, vs US T-bills (FRED DTB3).
# Capital per $1 notional = $1 spot + $0.25 perp margin (4x on the short leg) -> yield on capital = funding / 1.25.  Funding: actual 8-hourly rates.
#  A always on: enter Jan 2020, hold. One round trip of costs (taker: spot 0.10% x2 + perp 0.05% x2 = 0.30%; maker/BNB ~0.15%).
#  B switched monthly: hold next month only if the last 30 days' funding, annualised, > T-bill + 2%; 0.30% per round trip.
# Risk checks: share of negative-funding days, worst month, and the largest 3-day / 30-day spot rally (what the 25% margin on the short perp must survive).
import glob, zipfile, numpy as np, pandas as pd
def funding(sym):
    p = []
    for f in sorted(glob.glob(f"funding/{sym}-fundingRate-*.zip")):
        if not zipfile.is_zipfile(f): continue
        with zipfile.ZipFile(f) as z: x = pd.read_csv(z.open(z.namelist()[0]))
        tcol = [c for c in x.columns if "time" in c.lower()][0]; rcol = [c for c in x.columns if "rate" in c.lower()][-1]
        p.append(pd.Series(pd.to_numeric(x[rcol], errors="coerce").to_numpy(), index=pd.to_datetime(x[tcol], unit="ms")))
    s = pd.concat(p).sort_index(); return s[~s.index.duplicated()].groupby(lambda t: t.normalize()).sum()
def closes(sym):
    p = []
    for f in sorted(glob.glob(f"k1d/{sym}-1d-*.zip")):
        if not zipfile.is_zipfile(f): continue
        with zipfile.ZipFile(f) as z: x = pd.read_csv(z.open(z.namelist()[0]), header=None, usecols=[0, 4])
        x.columns = ["t", "c"]; x["t"] = np.where(x.t > 1e14, x.t // 1000, x.t); p.append(x)
    x = pd.concat(p); return pd.Series(x.c.astype(float).to_numpy(), index=pd.to_datetime(x.t, unit="ms")).sort_index()
d = pd.read_csv("fred_DTB3.csv"); d.columns = ["d", "v"]; tb = (pd.to_numeric(d.v, errors="coerce") / 100).set_axis(pd.to_datetime(d.d)).dropna()
rows = []
for sym in ("BTCUSDT", "ETHUSDT"):
    f = funding(sym); days = pd.date_range(f.index.min(), "2026-11-30"); f = f.reindex(days).fillna(0); rf = tb.reindex(days, method="ffill").bfill()
    me = f.resample("ME").sum(); on = pd.Series(False, index=days); ann30 = f.rolling(30).sum() * 365 / 30
    for i, t in enumerate(me.index[:-1]):
        nxt = me.index[i + 1]; on.loc[(days > t) & (days <= nxt)] = bool(ann30.asof(t) > rf.asof(t) + 0.02)
    sw = on.astype(int).diff().abs().fillna(on.iloc[0]).astype(bool)
    A = f / 1.25; A.iloc[0] -= 0.003 / 1.25
    B = (f * on - sw * 0.0015) / 1.25                                                   # half of a round trip charged at each switch
    px = closes(sym)
    for y in sorted(set(days.year)):
        m = days.year == y; n = m.sum(); scale = 365 / n
        rows.append(dict(asset=sym[:3], year=y, funding_gross_ann=round(100 * f[m].sum() * scale, 1), neg_funding_days=round(100 * (f[m] < 0).mean()),
                         A_always_on_on_capital=round(100 * A[m].sum() * scale, 1), B_switched_on_capital=round(100 * B[m].sum() * scale, 1), months_on_B=int(round(on[m].mean() * 12)),
                         tbill=round(100 * rf[m].mean(), 1)))
    tot = dict(asset=sym[:3], year="2020-26 avg/yr", funding_gross_ann=round(100 * f.sum() * 365 / len(f), 1), neg_funding_days=round(100 * (f < 0).mean()),
               A_always_on_on_capital=round(100 * A.sum() * 365 / len(f), 1), B_switched_on_capital=round(100 * B.sum() * 365 / len(f), 1), months_on_B=int(round(on.mean() * 12)), tbill=round(100 * rf.mean(), 1))
    rows.append(tot)
    r3 = (px / px.shift(3) - 1).max(); r30 = (px / px.shift(30) - 1).max(); wm = (A.resample("ME").sum()).min()
    print(f"{sym}: worst month (always-on, on capital) {100*wm:+.2f}% | largest 3-day spot rally {100*r3:+.0f}% | largest 30-day rally {100*r30:+.0f}% "
          f"(a 4x short leg with 25% margin is liquidated by a ~+25% move unless topped up from the spot leg)")
R = pd.DataFrame(rows); pd.set_option("display.width", 220); pd.set_option("display.max_rows", 40); print(R.to_string(index=False)); R.to_csv("carry.csv", index=False)
