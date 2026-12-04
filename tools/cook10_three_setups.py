# Three setups from the user's message, 2019-2026, HistData 1-minute quotes. Rules fixed before running. Long/short symmetric.
#  T1 NY ORB + retest (NQ, S&P): range 09:30-09:45 ET; skip if range > 1.2x its 14-day average; first 5-min close outside the range (by 11:00) ->
#     limit at the broken edge, filled on the first touch before 11:00; stop at the range midpoint; target 2R / 2.5R; exit 11:00 (also: exit 16:00).
#     Costs in index points: NQ 0.20 + 0.25 slippage on stops | MNQ 0.43 + 0.25 | ES 0.08 + 0.25 | MES 0.17 + 0.25.
#  T2 post-news breakout (gold, NQ, USDJPY): event = 08:30-08:45 ET bar range >= 2x its 20-day median for that window (any weekday), or Wednesday
#     14:00-14:15 ET range >= 3x median (FOMC-like). After the window, first 5-min close beyond the 15-min range -> enter next bar; stop = opposite side
#     (capped at 1x 1h ATR); target 3R; exit 16:00 ET. CFD costs.
#  T3 trend-filtered NR7 inside day (NQ, gold, USDJPY, S&P): NR7 + inside day; long only if close > SMA20 > SMA50 and both rising (5 days), short mirror;
#     buy stop above the high (sell stop below the low) valid 3 days; stop = other side, capped 1x ATR14; exits: 2.5R | 3R | trail 2-day low after +1.5R; 15 days.
#     CFD costs + swap.
import numpy as np, pandas as pd, sys
P2 = open("expand.py").read(); exec(P2.rsplit('\nif __name__ == "__main__":', 1)[0])
COST.update(USDJPY=.00007)
def ny(sym):
    m = load_hd(MAP[sym]); lt = m.index.tz_convert("America/New_York"); m = m.copy(); m["mins"] = (lt.hour * 60 + lt.minute).to_numpy(); m["day"] = lt.normalize().tz_localize(None); m["dow"] = lt.dayofweek
    return m
def res(name, mk, R, extra=None):
    R = np.array(R)
    if len(R) < 20: return dict(setup=name, market=mk, trades=len(R))
    s = max((len(x) for x in "".join("L" if r <= 0 else "W" for r in R).split("W")), default=0)
    d = dict(setup=name, market=mk, trades=len(R), per_yr=round(len(R) / 7.9), win=round(100 * (R > 0).mean()), avgR=round(R.mean(), 3), t=round(R.mean() / R.std(ddof=1) * np.sqrt(len(R)), 2), worst_streak=s)
    if extra: d.update(extra)
    return d
rows = []
# ---------- T1
PT = {"NQ": {"NQ": .45, "MNQ": .68}, "SPX": {"ES": .33, "MES": .42}}
for sym in ("NQ", "SPX"):
    m = ny(sym); O, H, L, C, mins = (m[c].to_numpy() for c in ("o", "h", "l", "c", "mins")); day = m.day.to_numpy()
    starts = np.r_[0, np.where(day[1:] != day[:-1])[0] + 1, len(C)]; rngs = []; out = {k: [] for k in ("2R_11", "2.5R_11", "2R_16")}
    for a, b in zip(starts[:-1], starts[1:]):
        mm = mins[a:b]; ir = np.where((mm >= 570) & (mm < 585))[0]
        if len(ir) < 10: continue
        hi, lo = H[a + ir].max(), L[a + ir].min(); w = hi - lo; hist = rngs[-14:]; rngs.append(w)
        if len(hist) < 10 or w > 1.2 * np.mean(hist) or w <= 0: continue
        mid = (hi + lo) / 2
        # 5-minute closes 09:45..11:00
        d = 0; t0 = None
        for j in range(ir[-1] + 1, b - a):
            if mm[j] >= 660: break
            if (mm[j] - 570) % 5 == 4:
                if C[a + j] > hi: d = 1; t0 = j; break
                if C[a + j] < lo: d = -1; t0 = j; break
        if not d: continue
        edge = hi if d > 0 else lo; fill = None
        for j in range(t0 + 1, b - a):
            if mm[j] >= 660: break
            if (d > 0 and L[a + j] <= edge) or (d < 0 and H[a + j] >= edge): fill = j; break
        if fill is None: continue
        e = min(O[a + fill], edge) if d > 0 else max(O[a + fill], edge); risk = abs(e - mid)
        if risk <= 0: continue
        for key, tgt_r, endm in (("2R_11", 2.0, 660), ("2.5R_11", 2.5, 660), ("2R_16", 2.0, 960)):
            tp = e + d * tgt_r * risk; x = None; stopped = False
            for j in range(fill, b - a):
                if mm[j] >= endm: x = O[a + j]; break
                hs = (L[a + j] <= mid) if d > 0 else (H[a + j] >= mid); ht = (H[a + j] >= tp) if d > 0 else (L[a + j] <= tp)
                if hs: x = mid if j > fill else mid; stopped = True; break                        # pessimistic: stop before target in the same minute
                if ht and j > fill: x = tp; break
            if x is None: x = C[b - 1]
            out[key].append((d * (x - e) / risk, risk, stopped))
    for key, v in out.items():
        g = np.array([r for r, _, _ in v]); rk = np.array([k for _, k, _ in v]); st = np.array([s for _, _, s in v])
        ex = {"avg_risk_pts": round(rk.mean(), 1)}
        for ct, c in PT[sym].items(): ex[f"net_{ct}"] = round(np.mean(g - (c - .25 * (~st)) / rk), 3)
        rows.append(res(f"T1 NY ORB 15m + retest, {key.replace('_11', ', flat 11:00').replace('_16', ', flat 16:00')}", sym, g, ex)); print(rows[-1], flush=True)
# ---------- T2
for sym in ("XAU", "NQ", "USDJPY"):
    m = ny(sym); O, H, L, C, mins, dow = (m[c].to_numpy() for c in ("o", "h", "l", "c", "mins", "dow")); day = m.day.to_numpy(); cost = COST[sym]
    h1 = rs(m[["o", "h", "l", "c"]], "1h", sym); a1 = pd.Series(atr(h1), h1.index).shift(1); a1m = a1.reindex(m.index, method="ffill").to_numpy()
    starts = np.r_[0, np.where(day[1:] != day[:-1])[0] + 1, len(C)]; hist = {510: [], 840: []}; R = []
    for a, b in zip(starts[:-1], starts[1:]):
        mm = mins[a:b]
        for w0, mult, need_wed in ((510, 2.0, False), (840, 3.0, True)):
            iw = np.where((mm >= w0) & (mm < w0 + 15))[0]
            if len(iw) < 10: continue
            hi, lo = H[a + iw].max(), L[a + iw].min(); w = hi - lo; hh = hist[w0][-20:]; hist[w0].append(w)
            if len(hh) < 10 or w < mult * np.median(hh) or (need_wed and dow[a] != 2): continue
            d = 0
            for j in range(iw[-1] + 1, b - a):
                if mm[j] >= 900: break
                if (mm[j] - w0) % 5 == 4:
                    if C[a + j] > hi: d = 1; t0 = j; break
                    if C[a + j] < lo: d = -1; t0 = j; break
            if not d or t0 + 1 >= b - a: continue
            e = O[a + t0 + 1]; cap = a1m[a + t0]; stop = lo if d > 0 else hi
            if np.isfinite(cap) and abs(e - stop) > cap: stop = e - d * cap
            risk = abs(e - stop)
            if risk <= 0: continue
            tp = e + d * 3 * risk; x = None
            for j in range(t0 + 1, b - a):
                if mm[j] >= 960: x = O[a + j]; break
                if (d > 0 and L[a + j] <= stop) or (d < 0 and H[a + j] >= stop): x = stop; break
                if j > t0 + 1 and ((d > 0 and H[a + j] >= tp) or (d < 0 and L[a + j] <= tp)): x = tp; break
            if x is None: x = C[b - 1]
            R.append(((d * (x - e) - cost * e) / risk, "FOMC-like" if w0 == 840 else "08:30"))
    for lab in ("08:30", "FOMC-like"):
        rows.append(res(f"T2 post-news 15m breakout ({lab} shock), 3R", sym, [r for r, l in R if l == lab])); print(rows[-1], flush=True)
# ---------- T3
for sym in ("NQ", "XAU", "USDJPY", "SPX"):
    b = rs(load_hd(MAP[sym]), "1D", sym); O, H, L, C = (b[c].to_numpy() for c in "ohlc"); A = atr(b); cost, swp = COST[sym], SWAP[sym]
    s20, s50 = pd.Series(C).rolling(20).mean().to_numpy(), pd.Series(C).rolling(50).mean().to_numpy(); s20p, s50p = np.r_[np.full(5, np.nan), s20[:-5]], np.r_[np.full(5, np.nan), s50[:-5]]
    up = (C > s20) & (s20 > s50) & (s20 > s20p) & (s50 > s50p); dn = (C < s20) & (s20 < s50) & (s20 < s20p) & (s50 < s50p)
    rng = H - L; nr = (rng <= pd.Series(rng).rolling(7).min().to_numpy()) & (H <= np.r_[np.nan, H[:-1]]) & (L >= np.r_[np.nan, L[:-1]])
    outs = {"2.5R": [], "3R": [], "trail 2-day after +1.5R": []}
    for mode in outs:
        busy = -1
        for k in np.where(nr & (up | dn))[0]:
            if k <= busy or k + 2 >= len(C): continue
            d = 1 if up[k] else -1; lvl = H[k] if d > 0 else L[k]; stop = L[k] if d > 0 else H[k]
            if abs(lvl - stop) > A[k]: stop = lvl - d * A[k]
            j = next((j for j in range(k + 1, min(k + 4, len(C))) if (d > 0 and H[j] > lvl) or (d < 0 and L[j] < lvl)), None)
            if j is None: continue
            e = max(O[j], lvl) if d > 0 else min(O[j], lvl); risk = abs(e - stop)
            if risk <= 0: continue
            st = stop; x = None
            for q in range(j, min(j + 15, len(C))):
                if (d > 0 and L[q] <= st) or (d < 0 and H[q] >= st): x = st if q == j else (min(O[q], st) if d > 0 else max(O[q], st)); break
                if mode != "trail 2-day after +1.5R":
                    tp = e + d * float(mode[:-1]) * risk
                    if q > j and ((d > 0 and H[q] >= tp) or (d < 0 and L[q] <= tp)): x = tp; break
                elif d * (C[q] - e) >= 1.5 * risk and q >= j + 1: st = max(st, L[q - 1:q + 1].min()) if d > 0 else min(st, H[q - 1:q + 1].max())
            if x is None: q = min(j + 14, len(C) - 1); x = C[q]
            outs[mode].append((d * (x - e) - cost * e - swp / 365 * (q - j) * e) / risk); busy = q
    for mode, R in outs.items(): rows.append(res(f"T3 trend-filtered NR7, {mode}", sym, R)); print(rows[-1], flush=True)
T = pd.DataFrame(rows); pd.set_option("display.width", 250); pd.set_option("display.max_rows", 60); print(T.to_string(index=False)); T.to_csv("three.csv", index=False)
