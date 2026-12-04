# High-win-rate futures scalps (user's list #13, #27, #41) on 1-minute S&P 500 / Nasdaq 100 index quotes (HistData SPXUSD / NSXUSD, ~ES/NQ points), 2019-2026.
# Rules fixed before running. 1 tick = 0.25 index point. Results in TICKS per trade, gross, then net per contract.
#  #13 VWAP +-2 SD fade (10:30-14:30 NY, "non-trend": |price - session open| < 0.5%): 1-min close beyond session VWAP +-2 SD -> fade at the next open;
#      target 8 ticks, stop 30 ticks, flat 15:00. VWAP is TIME-weighted (HistData index files have no volume) - an approximation.
#  #27 lunch Bollinger extremes (12:00-13:30 NY): 1-min close outside BB(20, 2.5) -> fade at the next open; target 5 ticks, stop 18 ticks, flat 13:45.
#  #41 ES/NQ lead-lag (RTH 10:00-15:30): 2-minute NQ move minus beta x ES move (beta from the last 60 min), z >= 3 vs the last 2 hours ->
#      trade the LAGGARD (ES) toward the leader; target 6 ticks, stop 20 ticks, 10 minutes max.
# 1-minute bars cannot order a touch of both stop and target inside one bar: PESSIMISTIC = stop first, OPTIMISTIC = target first (truth in between).
# Costs (ticks per round turn): commission MES 0.68, MNQ 1.70, ES 0.32, NQ 0.80; plus 1 tick slippage on stop exits.
import numpy as np, pandas as pd, sys
P2 = open("expand.py").read(); exec(P2.rsplit('\nif __name__ == "__main__":', 1)[0])
TK = 0.25; COMM = {"MES": .68, "ES": .32, "MNQ": 1.70, "NQ": .80}
def rth(sym):
    m = load_hd(MAP[sym]); lt = m.index.tz_convert("America/New_York"); mins = (lt.hour * 60 + lt.minute).to_numpy(); k = (mins >= 570) & (mins < 960)
    x = m[k].copy(); x["mins"] = mins[k]; x["day"] = lt[k].normalize().tz_localize(None); return x
def trade(O, H, L, C, i, d, tgt_t, stop_t, end_i, opt):
    e = O[i]; tp = e + d * tgt_t * TK; sl = e - d * stop_t * TK
    for q in range(i, end_i + 1):
        hs = (L[q] <= sl) if d > 0 else (H[q] >= sl); ht = (H[q] >= tp) if d > 0 else (L[q] <= tp)
        if hs and ht: return (tgt_t, q, False) if opt else (-stop_t, q, True)
        if hs: return ((min(O[q], sl) if d > 0 else max(O[q], sl)) - e) * d / TK, q, True
        if ht: return tgt_t, q, False
    return (C[end_i] - e) * d / TK, end_i, False
def report(name, res):
    out = {}
    for opt in (False, True):
        R = np.array([r[0] for r in res[opt]]); stp = np.array([r[1] for r in res[opt]])
        if len(R) < 30: return dict(setup=name, trades=len(R))
        out[opt] = (R, stp)
    R, stp = out[False]; Ro, stpo = out[True]; yrs = 7.9
    row = dict(setup=name, trades=len(R), per_day=round(len(R) / (yrs * 252), 1), win_pess=round(100 * (R > 0).mean()), win_opt=round(100 * (Ro > 0).mean()),
               gross_ticks_pess=round(R.mean(), 2), gross_ticks_opt=round(Ro.mean(), 2))
    for c in ("MES", "ES", "MNQ", "NQ"):
        row[f"net_{c}_pess"] = round((R - COMM[c] - stp * 1.0).mean(), 2); row[f"net_{c}_opt"] = round((Ro - COMM[c] - stpo * 1.0).mean(), 2)
    return row
rows = []
for sym in ("SPX", "NQ"):
    x = rth(sym); O, H, L, C, mins = (x[c].to_numpy() for c in ("o", "h", "l", "c", "mins")); day = x.day.to_numpy(); N = len(C)
    starts = np.r_[0, np.where(day[1:] != day[:-1])[0] + 1, N]
    tp_ = (H + L + C) / 3; res13 = {False: [], True: []}; res27 = {False: [], True: []}
    for a, b in zip(starts[:-1], starts[1:]):
        seg = slice(a, b); t = tp_[seg]; n = np.arange(1, b - a + 1); vw = np.cumsum(t) / n; sd = np.sqrt(np.maximum(np.cumsum(t * t) / n - vw * vw, 0)); m_ = mins[seg]; op = O[a]
        cs = pd.Series(C[seg]); ma = cs.rolling(20).mean().to_numpy(); bs = cs.rolling(20).std().to_numpy()
        for opt in (False, True):
            busy = -1
            for j in range(20, b - a - 1):
                i = a + j
                if i <= busy: continue
                if 630 <= m_[j] < 870 and abs(C[i] / op - 1) < .005 and sd[j] > 0 and (C[i] > vw[j] + 2 * sd[j] or C[i] < vw[j] - 2 * sd[j]):
                    d = -1 if C[i] > vw[j] else 1; end = a + int(np.searchsorted(m_, 900)) - 1
                    if end > i + 1: r, q, s = trade(O, H, L, C, i + 1, d, 8, 30, end, opt); res13[opt].append((r, s)); busy = q
            busy = -1
            for j in range(20, b - a - 1):
                i = a + j
                if i <= busy: continue
                if 720 <= m_[j] < 810 and np.isfinite(bs[j]) and bs[j] > 0 and abs(C[i] - ma[j]) > 2.5 * bs[j]:
                    d = -1 if C[i] > ma[j] else 1; end = a + int(np.searchsorted(m_, 825)) - 1
                    if end > i + 1: r, q, s = trade(O, H, L, C, i + 1, d, 5, 18, end, opt); res27[opt].append((r, s)); busy = q
    rows.append(report(f"#13 VWAP +-2SD fade ({'ES' if sym == 'SPX' else 'NQ'})", res13)); rows.append(report(f"#27 lunch Bollinger fade ({'ES' if sym == 'SPX' else 'NQ'})", res27)); print(rows[-2], rows[-1], flush=True)
# #41 lead-lag: trade ES when NQ leads
es, nq = rth("SPX"), rth("NQ"); J = es[["o", "h", "l", "c", "mins", "day"]].join(nq[["c"]].rename(columns={"c": "nq"}), how="inner")
O, H, L, C, mins = (J[c].to_numpy() for c in ("o", "h", "l", "c", "mins")); day = J.day.to_numpy(); lnq, les = np.log(J.nq.to_numpy()), np.log(C); N = len(C)
r_nq = pd.Series(lnq).diff(); r_es = pd.Series(les).diff(); beta = (r_nq.rolling(60).cov(r_es) / r_es.rolling(60).var()).shift(1)
div = (pd.Series(lnq).diff(2) - beta * pd.Series(les).diff(2)); zz = ((div - div.rolling(120).mean()) / div.rolling(120).std()).to_numpy(); res41 = {False: [], True: []}
for opt in (False, True):
    busy = -1
    for i in np.where(np.abs(zz) >= 3)[0]:
        if i <= busy or i + 11 >= N or not (600 <= mins[i] < 930) or day[i + 10] != day[i]: continue
        d = 1 if zz[i] > 0 else -1; r, q, s = trade(O, H, L, C, i + 1, d, 6, 20, i + 10, opt); res41[opt].append((r, s)); busy = q
rows.append(report("#41 ES/NQ lead-lag: ES follows NQ", res41))
R = pd.DataFrame(rows); pd.set_option("display.width", 260); print(); print(R.to_string(index=False)); R.to_csv("scalp.csv", index=False)
