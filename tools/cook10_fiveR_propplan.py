# Tests the user's "make it prop-survivable" plan on the fiveR.py strategies (NQ 2019-2026, gold 2019-2026, CFD costs + swap):
#  exits: fixed 5R  vs  PARTIAL = half off at +2R, stop to breakeven, rest trailed (3 ATR of the bar timeframe) with the 5R target removed
#  portfolio: S1b NQ 1h contraction + NR7 inside day on NQ and gold (+ optional gold 55-day trailing trend), each trade risking r% of $10K
#  The5ers High Stakes 2-step: +8% then +5%, 5% daily loss (closed trades by exit day; intraday open P&L NOT modelled), 10% static max loss,
#  started every week 2019-07 .. 2025-06; reports pass %, fail %, still running after 365 days, median days to pass, yearly return.
import numpy as np, pandas as pd, sys
sys.argv = ["x"]; src = open("fiveR.py").read(); exec(src[:src.index("def run(sym):")])
def walk2(O, H, L, C, A, k0, d, e, stop, risk, maxb, mode, trail_x=3.0):
    st = stop; half = False; best = e; parts = []
    for q in range(k0, min(k0 + maxb, len(C))):
        if (d > 0 and L[q] <= st) or (d < 0 and H[q] >= st):
            x = st if q == k0 else (min(O[q], st) if d > 0 else max(O[q], st)); parts.append((0.5 if half else 1.0, x)); return parts, q
        if mode == "5R" and q > k0 and ((d > 0 and H[q] >= e + 5 * d * risk) or (d < 0 and L[q] <= e + 5 * d * risk)): parts.append((1.0, e + 5 * d * risk)); return parts, q
        if mode == "partial":
            if not half and q > k0 and ((d > 0 and H[q] >= e + 2 * risk) or (d < 0 and L[q] <= e - 2 * risk)): parts.append((0.5, e + 2 * d * risk)); half = True; st = e
            if half and np.isfinite(A[q]): best = max(best, C[q]) if d > 0 else min(best, C[q]); st = max(st, best - trail_x * A[q]) if d > 0 else min(st, best + trail_x * A[q])
    q = min(k0 + maxb, len(C)) - 1; parts.append((0.5 if half else 1.0, C[q])); return parts, q
def trades(sym, which, mode):
    m = load_hd({"NQ": "NSXUSD", "XAU": "XAUUSD"}[sym]); cost, swp = COST[sym], SWAP[sym]; out = []
    if which == "S1b":
        b = rs(m, "1h", sym); O, H, L, C = (b[c].to_numpy() for c in "ohlc"); A = atr(b); T = b.index; hb = 1
        hh = pd.Series(H).rolling(8).max().shift(1).to_numpy(); ll = pd.Series(L).rolling(8).min().shift(1).to_numpy(); sig = ((hh - ll) <= 1.5 * A) & ((C > hh) | (C < ll))
        ev = [(k, 1 if C[k] > hh[k] else -1, None) for k in np.where(sig)[0]]; maxb = 48 if mode == "5R" else 240
    elif which == "NR7":
        b = rs(m, "1D", sym); O, H, L, C = (b[c].to_numpy() for c in "ohlc"); A = atr(b); T = b.index; hb = 24
        rng = H - L; sig = (rng <= pd.Series(rng).rolling(7).min().to_numpy()) & (H <= np.r_[np.nan, H[:-1]]) & (L >= np.r_[np.nan, L[:-1]]); ev = [(k, 0, None) for k in np.where(sig)[0]]; maxb = 10 if mode == "5R" else 40
    else:
        b = rs(m, "1D", sym); O, H, L, C = (b[c].to_numpy() for c in "ohlc"); A = atr(b); T = b.index; hb = 24
        h55 = pd.Series(H).rolling(55).max().shift(1).to_numpy(); l55 = pd.Series(L).rolling(55).min().shift(1).to_numpy()
        ev = [(k, 1 if C[k] > h55[k] else -1, None) for k in np.where((C > h55) | (C < l55))[0]]
    busy = -1
    for k, d, _ in ev:
        if k <= busy or k + 2 >= len(C): continue
        if which == "NR7":
            hi, lo = H[k], L[k]; done = False
            for j in range(k + 1, min(k + 4, len(C))):
                up, dn = H[j] > hi, L[j] < lo
                if up and dn: out.append((T[j], T[j], -1 - cost * C[k] / (hi - lo))); busy = j; done = True; break
                if up or dn:
                    d = 1 if up else -1; e = max(O[j], hi) if up else min(O[j], lo); stop = lo if up else hi; risk = abs(e - stop)
                    parts, q = walk2(O, H, L, C, A, j, d, e, stop, risk, maxb, mode, 2.0); break
            if done or not (up or dn): continue
            k0 = j
        elif which == "S4":
            e = O[k + 1]; stop = e - d * 2 * A[k]; risk = 2 * A[k]; st = stop; best = e; parts = None
            for q in range(k + 1, min(k + 121, len(C))):
                if (d > 0 and L[q] <= st) or (d < 0 and H[q] >= st): parts = [(1.0, st if q == k + 1 else (min(O[q], st) if d > 0 else max(O[q], st)))]; break
                best = max(best, C[q]) if d > 0 else min(best, C[q]); st = max(st, best - 3 * A[q]) if d > 0 else min(st, best + 3 * A[q])
            if parts is None: q = min(k + 120, len(C) - 1); parts = [(1.0, C[q])]
            k0 = k + 1
        else:
            e = O[k + 1]; stop = ll[k] if d > 0 else hh[k]; risk = d * (e - stop)
            if not np.isfinite(risk) or risk <= 0: continue
            parts, q = walk2(O, H, L, C, A, k + 1, d, e, stop, risk, maxb, mode); k0 = k + 1
        hours = (q - k0) * hb; R = sum(w * d * (x - e) for w, x in parts) / risk - (cost * e + swp / 365 * hours / 24 * e * (hours > 6)) / risk
        out.append((T[k0], T[q], R)); busy = q
    return pd.DataFrame(out, columns=["entry", "exit", "R"])
def summary(name, D):
    R = D.R.to_numpy(); s = max((len(x) for x in "".join("L" if r <= 0 else "W" for r in R).split("W")), default=0); yrs = (D.exit.max() - D.entry.min()).days / 365
    y = D.groupby(D.exit.dt.year).R.sum()
    return dict(strategy=name, trades=len(R), win=round(100 * (R > 0).mean()), avgR=round(R.mean(), 3), avg_win=round(R[R > 0].mean(), 2), R_per_yr=round(R.sum() / yrs, 1),
                worst_streak=s, t=round(R.mean() / R.std(ddof=1) * np.sqrt(len(R)), 2), pos_years=f"{(y > 0).sum()}/{len(y)}")
if __name__ == "__main__":
    T = {}; rows = []
    for sym, w in (("NQ", "S1b"), ("NQ", "NR7"), ("XAU", "NR7"), ("XAU", "S1b")):
        for mode in ("5R", "partial"):
            T[(sym, w, mode)] = trades(sym, w, mode); rows.append(summary(f"{w} {sym} {mode}", T[(sym, w, mode)]))
    T[("XAU", "S4", "trail")] = trades("XAU", "S4", "trail"); rows.append(summary("S4 XAU 55-day trail", T[("XAU", "S4", "trail")]))
    pd.set_option("display.width", 220); print(pd.DataFrame(rows).to_string(index=False))
    # The5ers High Stakes simulation on the user's proposed books
    days = pd.date_range("2019-07-01", "2026-11-27", freq="D", tz="UTC")
    def daily(keys, risk):
        s = pd.Series(0.0, index=days)
        for k in keys:
            D = T[k]; s = s.add((D.R * risk).groupby(D.exit.dt.floor("D")).sum(), fill_value=0)
        return s.reindex(days).fillna(0)
    def challenge(p, i):
        def phase(i, tgt):
            bal = 0.0
            for j in range(i, min(i + 365, len(p))):
                if p[j] <= -5.0: return "fail", j
                bal += p[j]
                if bal <= -10.0: return "fail", j
                if bal >= tgt: return "pass", j
            return "open", j
        a, j = phase(i, 8.0)
        if a != "pass": return a, j - i
        b, k = phase(j + 1, 5.0); return b, k - i
    starts = [days.get_loc(d) for d in pd.date_range("2019-07-01", "2025-06-30", freq="7D", tz="UTC")]; out = []
    books = {"S1b NQ alone (5R)": [("NQ", "S1b", "5R")], "S1b NQ alone (partial)": [("NQ", "S1b", "partial")],
             "PLAN: S1b NQ + NR7 NQ + NR7 gold (5R)": [("NQ", "S1b", "5R"), ("NQ", "NR7", "5R"), ("XAU", "NR7", "5R")],
             "PLAN: S1b NQ + NR7 NQ + NR7 gold (partial)": [("NQ", "S1b", "partial"), ("NQ", "NR7", "partial"), ("XAU", "NR7", "partial")],
             "PLAN + gold 55-day trend (partial)": [("NQ", "S1b", "partial"), ("NQ", "NR7", "partial"), ("XAU", "NR7", "partial"), ("XAU", "S4", "trail")]}
    for bk, keys in books.items():
        for risk in (0.25, 0.35, 0.5, 1.0):
            p = daily(keys, risk).to_numpy(); res = [challenge(p, i) for i in starts]; o = np.array([r[0] for r in res]); dd = np.array([r[1] for r in res])
            eq = np.cumsum(p); mdd = (eq - np.maximum.accumulate(eq)).min()
            out.append(dict(book=bk, risk_pct=risk, pass_pct=round(100 * np.mean(o == "pass")), fail_pct=round(100 * np.mean(o == "fail")), unfinished_after_1yr=round(100 * np.mean(o == "open")),
                            median_days_to_pass=np.median(dd[o == "pass"]) if (o == "pass").any() else np.nan, return_per_yr_pct=round(p.sum() / 7.4, 1), max_drawdown_pct=round(mdd, 1)))
    print(); print(pd.DataFrame(out).to_string(index=False)); pd.DataFrame(rows).to_csv("planfit_strats.csv", index=False); pd.DataFrame(out).to_csv("planfit_prop.csv", index=False)
