"""Memecoin guide (FXM Brand, Medium, Mar 2026) - its exit rules tested on the memecoins that made it to Binance spot (survivors = best case).
Daily klines from data.binance.vision.  Entry on every 7th day (from day 1 of listing), full position at that day's close.
Guide rules: hard stop -50% (close); time stop: exit at day 30 if no tier was hit and price < +20%; tiers on the close: 2x -> sell half
(initial back), 5x -> sell 25% of the rest, 10x -> 25% of the rest; after 2x the rest has a -20% trailing stop from its highest close.
Compared with simply holding 180 days. Costs 0.2% round trip.  Usage: python cook10_memecoin_rules.py DIR_WITH_ZIPS"""
import glob, os, sys, zipfile, numpy as np, pandas as pd
D = sys.argv[1]; C = 0.002
def load(coin):
    fr = []
    for f in sorted(glob.glob(os.path.join(D, f"{coin}USDT-1d-*.zip"))):
        x = pd.read_csv(f, header=None, usecols=[0, 4]); x.columns = ["t", "c"]
        x["t"] = pd.to_datetime(x.t, unit="ms" if x.t.iloc[0] < 1e14 else "us"); fr.append(x)
    return pd.concat(fr).drop_duplicates("t").set_index("t").c.sort_index()
def guide(p):
    e = p[0]; pos, cash, tier, peak = 1.0, 0.0, 0, None
    for d in range(1, len(p)):
        m = p[d] / e
        if tier == 0 and m <= 0.5: return cash + pos * m * (1 - C)
        if tier == 0 and d >= 30 and m < 1.2: return cash + pos * m * (1 - C)
        for k, (lvl, frac) in enumerate(((2, .5), (5, .25), (10, .25)), 1):
            if tier < k and m >= lvl: cash += pos * frac * m * (1 - C); pos *= 1 - frac; tier = k
        if tier >= 1:
            peak = max(peak or m, m)
            if m <= 0.8 * peak: return cash + pos * m * (1 - C)
    return cash + pos * p[-1] / e * (1 - C)
rows = []
for coin in sorted({os.path.basename(f).split("USDT")[0] for f in glob.glob(os.path.join(D, "*.zip"))}):
    s = load(coin).to_numpy()
    for i in range(0, len(s) - 30, 7):
        w = s[i:i + 181]
        rows.append((coin, i, guide(w) - 1, w[-1] / w[0] * (1 - C) - 1, w.max() / w[0], i < 60))
r = pd.DataFrame(rows, columns=["coin", "day", "guide", "hold180", "max_mult", "first_60d"])
g = r.groupby("coin").agg(entries=("guide", "size"), guide_med=("guide", "median"), guide_mean=("guide", "mean"), hold_med=("hold180", "median"),
                          hold_mean=("hold180", "mean"), hit2x=("max_mult", lambda x: (x >= 2).mean()), hit10x=("max_mult", lambda x: (x >= 10).mean()))
pd.set_option("display.width", 200); print((g * [1, 100, 100, 100, 100, 100, 100]).round(1).to_string())
print("\nALL entries:", len(r), f"guide median {100*r.guide.median():+.1f}% mean {100*r.guide.mean():+.1f}% win {100*(r.guide>0).mean():.0f}% | hold-180d median {100*r.hold180.median():+.1f}% mean {100*r.hold180.mean():+.1f}% | reached 2x {100*(r.max_mult>=2).mean():.0f}%, 10x {100*(r.max_mult>=10).mean():.1f}%, 100x {100*(r.max_mult>=100).mean():.2f}%")
f = r[r.first_60d]
print("Entries in the first 60 days after the Binance listing:", len(f), f"guide median {100*f.guide.median():+.1f}% mean {100*f.guide.mean():+.1f}% | hold median {100*f.hold180.median():+.1f}% mean {100*f.hold180.mean():+.1f}%")
r.to_csv(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "research", "results", "cook10", "memecoin_rules.csv"), index=False)
