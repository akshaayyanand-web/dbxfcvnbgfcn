# Does SqueezeMetrics' daily GEX (known after the close) tell you what kind of day TOMORROW is on the S&P 500 (cash session, HistData 2011-2026)?
# GEX regime = percentile of today's GEX within the previous 252 days. Measures of tomorrow: session range / ATR20 ("how wide"),
# |close - open| / range ("trend-ness": near 1 = trend day, near 0 = chop), and whether the first-hour breakout direction held to the close.
import numpy as np, pandas as pd, sys
P2 = open("expand.py").read(); exec(P2.rsplit('\nif __name__ == "__main__":', 1)[0])
g = pd.read_csv("dix.csv", parse_dates=["date"]).set_index("date"); pct = g.gex.rolling(252).apply(lambda x: (x[:-1] < x[-1]).mean(), raw=True)
m = load_hd(MAP["SPX"]); lt = m.index.tz_convert("America/New_York"); mins = lt.hour * 60 + lt.minute; k = (mins >= 570) & (mins < 960); x = m[k].copy(); x["d"] = lt[k].normalize().tz_localize(None); x["mn"] = mins[k]
gr = x.groupby("d"); D = pd.DataFrame({"o": gr.o.first(), "h": gr.h.max(), "l": gr.l.min(), "c": gr.c.last()})
fh = x[x.mn < 630].groupby("d").agg(fh_h=("h", "max"), fh_l=("l", "min")); D = D.join(fh)
pc = D.c.shift(1); atr = pd.concat([D.h - D.l, (D.h - pc).abs(), (D.l - pc).abs()], axis=1).max(axis=1).rolling(20).mean().shift(1)
D["range_atr"] = (D.h - D.l) / atr; D["trendness"] = (D.c - D.o).abs() / (D.h - D.l)
D["fh_break_held"] = np.where(D.c > D.fh_h, 1.0, np.where(D.c < D.fh_l, 1.0, 0.0))                       # closed outside the first-hour range
D["gex_pct_yday"] = pct.reindex(D.index, method="ffill").shift(1)                                         # yesterday's GEX percentile (known before today's open)
D = D.dropna(subset=["gex_pct_yday", "range_atr"]); D["bucket"] = pd.cut(D.gex_pct_yday, [0, .2, .4, .6, .8, 1.0001], labels=["lowest 20%", "20-40%", "40-60%", "60-80%", "highest 20%"], include_lowest=True)
T = D.groupby("bucket", observed=True).agg(days=("o", "size"), range_vs_ATR=("range_atr", "mean"), trendness=("trendness", "mean"), closed_outside_first_hour_pct=("fh_break_held", "mean"))
T["closed_outside_first_hour_pct"] = (100 * T.closed_outside_first_hour_pct).round(0); pd.set_option("display.width", 200); print(T.round(3).to_string())
for half, sub in (("2011-2018", D[D.index < "2019-01-01"]), ("2019-2026", D[D.index >= "2019-01-01"])):
    lo, hi = sub[sub.gex_pct_yday <= .2], sub[sub.gex_pct_yday >= .8]
    print(f"{half}: low-GEX days range {lo.range_atr.mean():.2f} ATR, trendness {lo.trendness.mean():.2f}, closed outside 1st hour {100*lo.fh_break_held.mean():.0f}% | "
          f"high-GEX days {hi.range_atr.mean():.2f} ATR, {hi.trendness.mean():.2f}, {100*hi.fh_break_held.mean():.0f}%")
