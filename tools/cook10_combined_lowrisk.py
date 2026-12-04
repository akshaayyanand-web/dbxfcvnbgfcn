# Combined book: the 21-EA pack (daily P&L at its 3x presets, research export) minus the two Open Fades, plus three outside sleeves rebuilt from HistData
# (CFD costs + swap): NQ 1h contraction breakout 5R, trend-filtered NR7 on NQ/S&P/gold/USDJPY ("tested" rules), gold 55-day trend (3-ATR trail).
# Outside sleeves risk 0.5% per trade at multiplier 1.0. ONE multiplier m scales everything. Period 2020-04 .. 2026-10 (common data).
# Edge haircut h: daily P&L of every component minus (1-h) x its own average daily P&L (keeps the real sequence of wins/losses, removes part of the drift).
#   h = 1: backtest as is | h = 0.5: live edge half the backtest | h = 0: no edge at all (pure variance).
# For each m and h: max drawdown (closed P&L + worst intraday), worst day, average return per year, and The5ers High Stakes (8% then 5%, 5% daily,
# 10% static) pass/fail from weekly starts 2020-09 .. 2025-09.
import numpy as np, pandas as pd, sys
P2 = open("blueprint.py").read(); exec(P2[:P2.index("rows = []; sleeves = {}")])
PL = open("planfit.py").read(); exec(PL[PL.index("def walk2("):PL.index("def summary(")].replace('load_hd({"NQ": "NSXUSD", "XAU": "XAUUSD"}[sym])', 'load_hd(MAP[sym])'))
P = pd.read_csv("/home/user/dbxfcvnbgfcn/research/results/cook10/export/pack21_daily_pnl.csv", parse_dates=["server_date"], index_col="server_date")
days = P.index; W = P.pop("BOOK_worst_intraday"); P.pop("BOOK_total")
pack = P.drop(columns=["Open_Fade_1m_SPX", "NQ_Open_Fade_1m"])                                       # % of start per EA at 3x presets
wpack = W * (pack.sum(axis=1).abs() / P.sum(axis=1).abs().replace(0, np.nan)).fillna(1).clip(upper=1.5)  # rough: scale the book's worst-intraday dip
def to_daily(D, risk_pct=0.5):
    s = (D.R * risk_pct).groupby(pd.DatetimeIndex(D.exit).tz_localize(None).normalize()).sum(); return s.reindex(days).fillna(0)
s1b = to_daily(trades("NQ", "S1b", "5R"))
nr7 = pd.DataFrame([t for s in ("NQ", "SPX", "XAU", "USDJPY") for t in nr7_trades(s, "tested", "CFD")]); snr7 = to_daily(nr7)
g55 = pd.read_csv("/home/user/dbxfcvnbgfcn/research/results/cook10/gold55_trades.csv", parse_dates=["exit"]); sg55 = to_daily(g55)
comp = pack.copy(); comp["S1b_NQ"] = s1b; comp["NR7_trend_4mkts"] = snr7; comp["Gold_55d"] = sg55
print("component average return per year (% of start, multiplier 1):"); print((comp.sum() / ((days[-1] - days[0]).days / 365)).round(1).sort_values().to_string())
mu = comp.mean()
def run(m, h):
    X = m * (comp - (1 - h) * mu); d = X.sum(axis=1).to_numpy(); w = (m * wpack).to_numpy() - (1 - h) * m * mu[pack.columns].sum()
    eq = np.cumsum(d); low = np.minimum(eq, np.r_[0, eq[:-1]] + np.minimum(w, 0)); dd = (low - np.maximum.accumulate(np.r_[0, eq[:-1]].clip(min=None))).min()
    peak = np.maximum.accumulate(eq); dd = min((eq - peak).min(), (low - np.r_[0, peak[:-1]]).min())
    starts = np.where((days >= "2020-09-01") & (days <= "2025-09-30"))[0][::5]; res = []
    for i in starts:
        def phase(i, tgt):
            bal = 0.0
            for j in range(i, min(i + 260, len(d))):
                if min(w[j], d[j]) <= -5 or bal + min(w[j], d[j]) <= -10: return "fail", j
                bal += d[j]
                if bal >= tgt: return "pass", j
            return "open", j
        a, j = phase(i, 8.0)
        if a == "pass": b, k = phase(j + 1, 5.0); res.append((b, k - i))
        else: res.append((a, j - i))
    o = np.array([r[0] for r in res]); dd_days = np.array([r[1] for r in res])
    return dict(multiplier=m, edge=f"{int(100*h)}% of backtest", ret_per_yr=round(d.sum() / ((days[-1] - days[0]).days / 365), 1), max_DD=round(dd, 1), worst_day=round(min(d.min(), w.min()), 2),
                pass_pct=round(100 * np.mean(o == "pass")), fail_pct=round(100 * np.mean(o == "fail")), median_days_to_pass=np.median(dd_days[o == "pass"]) * 7 / 5 if (o == "pass").any() else np.nan)
rows = [run(m, h) for h in (1.0, 0.5, 0.0) for m in (1.0, 0.6, 0.4, 0.3, 0.2)]
R = pd.DataFrame(rows); pd.set_option("display.width", 200); print(); print(R.to_string(index=False)); R.to_csv("combine.csv", index=False)
