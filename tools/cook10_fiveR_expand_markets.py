# "Path 2" test: the two +5R breakout systems (1h contraction breakout S1b, daily NR7 inside-day NR7; fixed 5R, unchanged rules) on 11 markets.
# EVERY market goes into the book (no picking after the fact). CFD-like costs + swap. Then The5ers High Stakes simulation and R-velocity / drawdown in R.
import numpy as np, pandas as pd, sys
from multiprocessing import Pool
PSRC = open("planfit.py").read(); exec(PSRC[:PSRC.index('if __name__ == "__main__":')])
MAP = {"NQ": "NSXUSD", "XAU": "XAUUSD", "SPX": "SPXUSD", "DAX": "GRXEUR", "FTSE": "UKXGBP", "NIKKEI": "JPXJPY", "OIL": "WTIUSD", "XAG": "XAGUSD", "GBPJPY": "GBPJPY", "EURUSD": "EURUSD", "USDJPY": "USDJPY"}
COST.update(SPX=.00015, DAX=.00015, FTSE=.0002, NIKKEI=.0002, OIL=.0004, XAG=.0008, GBPJPY=.00012, EURUSD=.00008, USDJPY=.00007)
SWAP.update(SPX=.05, DAX=.05, FTSE=.05, NIKKEI=.05, OIL=.04, XAG=.04, GBPJPY=.02, EURUSD=.02, USDJPY=.02)
_load = load_hd
def load_hd(pair_or_sym): return _load(MAP.get(pair_or_sym, pair_or_sym))
src2 = PSRC[PSRC.index("def trades(sym, which, mode):"):PSRC.index("def summary(")].replace('load_hd({"NQ": "NSXUSD", "XAU": "XAUUSD"}[sym])', 'load_hd(MAP[sym])'); exec(src2)
def job(a): sym, w = a; D = trades(sym, w, "5R"); D["mkt"] = sym; D["strat"] = w; return D
if __name__ == "__main__":
    jobs = [(s, w) for s in MAP for w in ("S1b", "NR7")]
    with Pool(4) as p: res = p.map(job, jobs, chunksize=1)
    rows = []
    for D in res:
        if len(D) < 10: continue
        R = D.R.to_numpy(); yrs = (D.exit.max() - D.entry.min()).days / 365; y = D.groupby(D.exit.dt.year).R.sum()
        rows.append(dict(market=D.mkt.iloc[0], strategy=D.strat.iloc[0], trades=len(R), win=round(100 * (R > 0).mean()), avgR=round(R.mean(), 3), R_per_yr=round(R.sum() / yrs, 1),
                         t=round(R.mean() / R.std(ddof=1) * np.sqrt(len(R)), 2), pos_years=f"{(y > 0).sum()}/{len(y)}"))
    S = pd.DataFrame(rows).sort_values(["strategy", "market"]); pd.set_option("display.width", 200); print(S.to_string(index=False))
    for w in ("S1b", "NR7"):
        x = S[S.strategy == w]; print(f"{w}: positive on {(x.avgR > 0).sum()} of {len(x)} markets; median avgR {x.avgR.median():+.3f}; NEW markets only (excl. NQ, gold): {(x[~x.market.isin(['NQ','XAU'])].avgR > 0).sum()} of {len(x[~x.market.isin(['NQ','XAU'])])}")
    ALL = pd.concat(res); days = pd.date_range("2019-07-01", "2026-11-27", freq="D", tz="UTC")
    def book(mask):
        Dm = ALL[mask]; r = Dm.R.groupby(Dm.exit.dt.floor("D")).sum().reindex(days).fillna(0).to_numpy(); eq = np.cumsum(r)
        return r, round(r.sum() / 7.4, 1), round((eq - np.maximum.accumulate(eq)).min(), 1)
    out = []
    for name, mask in (("NQ + gold only (the original book)", ALL.mkt.isin(["NQ", "XAU"])), ("ALL 11 markets, both systems (no picking)", np.ones(len(ALL), bool)),
                       ("the 9 NEW markets only (out-of-sample)", ~ALL.mkt.isin(["NQ", "XAU"]))):
        r, rpy, mdd = book(mask)
        for risk in (0.25, 0.35, 0.5, 0.75):
            p = r * risk; starts = [days.get_loc(d) for d in pd.date_range("2019-07-01", "2025-06-30", freq="7D", tz="UTC")]
            def phase(i, tgt):
                bal = 0.0
                for j in range(i, min(i + 365, len(p))):
                    if p[j] <= -5: return "fail", j
                    bal += p[j]
                    if bal <= -10: return "fail", j
                    if bal >= tgt: return "pass", j
                return "open", j
            res2 = []
            for i in starts:
                a, j = phase(i, 8.0)
                if a == "pass": b, k = phase(j + 1, 5.0); res2.append((b, k - i))
                else: res2.append((a, j - i))
            o = np.array([x[0] for x in res2]); dd = np.array([x[1] for x in res2])
            out.append(dict(book=name, R_per_yr=rpy, maxDD_R=mdd, risk_pct=risk, pass_pct=round(100 * np.mean(o == "pass")), fail_pct=round(100 * np.mean(o == "fail")),
                            unfinished_1yr=round(100 * np.mean(o == "open")), median_days=np.median(dd[o == "pass"]) if (o == "pass").any() else np.nan))
    print(); print(pd.DataFrame(out).to_string(index=False)); S.to_csv("expand_markets.csv", index=False); pd.DataFrame(out).to_csv("expand_prop.csv", index=False)
