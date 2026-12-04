# "+5R" strategy families (user's guide) on Nasdaq 100 (HistData NSXUSD), gold (XAUUSD) and BTC (Binance perp), 2019-2026 (BTC Nov24-Oct26).
# Rules fixed before running; longs and shorts mirrored. Costs: CFD-like round trip (NQ 0.015%, gold 0.012%, BTC 0.09%) + swap on overnight holds.
#  S1a daily NR7 inside day -> next days: buy stop above its high / sell stop below its low (first hit; both on the same day = counted as a loss);
#      stop = the other side of the pattern; target 5R; exit after 10 days.
#  S1b 1h contraction: last 8 hours' range <= 1.5 x ATR(1h) -> close beyond that range: enter next bar; stop = other side of the range; target 5R; 48 h.
#  S2  multi-timeframe pullback: daily uptrend (yesterday's close > EMA20 > EMA50); on 15m, price has pulled back >= 0.5 daily ATR from the 2-day high;
#      a 15m bar closes above the previous bar's high -> long; stop under the lowest low of the last 8 bars; target 5R (S2) or the 20-day high (S2h); 5 days.
#  S3  liquidity sweep: a 15m bar trades beyond the previous day's high/low and closes back inside -> fade; stop 0.1 ATR beyond the sweep extreme;
#      target 5R (S3) or the opposite end of the previous day's range (S3o); exit at the end of the next day.
#  S4  trend following: daily close beyond the 55-day high/low -> next open; initial stop 2 ATR; trail 3 ATR from the best close; no target; 120 days max.
# Reported: trades, win %, average R, % of trades reaching >= +5R, longest losing streak, R per year, random-direction baseline (same stops/targets).
import glob, io, zipfile, numpy as np, pandas as pd, sys
from multiprocessing import Pool
COST = {"NQ": .00015, "XAU": .00012, "BTC": .0009}; SWAP = {"NQ": .05, "XAU": .04, "BTC": .15}
def load_hd(pair):
    p = []
    for f in sorted(glob.glob(f"hd/{pair}_*.zip")):
        with zipfile.ZipFile(f) as z:
            n = [x for x in z.namelist() if x.endswith(".csv")][0]; p.append(pd.read_csv(z.open(n), sep=";", header=None, names=["t", "o", "h", "l", "c", "v"]))
    d = pd.concat(p); t = pd.to_datetime(d.t, format="%Y%m%d %H%M%S"); d.index = t.dt.tz_localize("America/New_York", ambiguous="NaT", nonexistent="NaT").dt.tz_convert("UTC")
    d = d[d.index.notna()]; return d[["o", "h", "l", "c"]].astype(float).sort_index().loc[lambda x: ~x.index.duplicated()]
def load_btc():
    p = [pd.read_pickle(f, compression="gzip")["bars"] for f in sorted(glob.glob("fp2/BTCUSDT-*.pkl"))]; b = pd.concat(p)
    b.index = pd.to_datetime(b.index.to_numpy() * 60, unit="s", utc=True); return b[["o", "h", "l", "c"]].astype(float).sort_index().loc[lambda x: ~x.index.duplicated()]
def rs(m, rule, sym):
    if rule == "1D":
        key = (m.index.tz_convert("America/New_York") + pd.Timedelta(hours=7)).normalize() if sym != "BTC" else m.index.normalize()
        g = m.groupby(key); d = pd.DataFrame({"o": g.o.first(), "h": g.h.max(), "l": g.l.min(), "c": g.c.last()}); d.index = pd.DatetimeIndex(d.index).tz_convert("UTC") if d.index.tz else d.index
        return d[d.index.dayofweek < 5] if sym != "BTC" else d
    return pd.DataFrame({"o": m.o.resample(rule).first(), "h": m.h.resample(rule).max(), "l": m.l.resample(rule).min(), "c": m.c.resample(rule).last()}).dropna()
def atr(b, n=14):
    pc = b.c.shift(1); return pd.concat([b.h - b.l, (b.h - pc).abs(), (b.l - pc).abs()], axis=1).max(axis=1).rolling(n).mean().to_numpy()
def walk(O, H, L, C, k0, d, e, stop, tgt, maxb, trail=None, A=None, worst_first=True):
    best = e; st = stop
    for q in range(k0, min(k0 + maxb, len(C))):
        if (d > 0 and L[q] <= st) or (d < 0 and H[q] >= st): return (st if q == k0 else (min(O[q], st) if d > 0 else max(O[q], st))), q
        if tgt is not None and q > k0 and ((d > 0 and H[q] >= tgt) or (d < 0 and L[q] <= tgt)): return (max(O[q], tgt) if d > 0 else min(O[q], tgt)) if False else tgt, q
        if trail is not None and np.isfinite(A[q]):
            best = max(best, C[q]) if d > 0 else min(best, C[q]); st = max(st, best - trail * A[q]) if d > 0 else min(st, best + trail * A[q])
    q = min(k0 + maxb, len(C)) - 1; return C[q], q
def run(sym):
    m = load_btc() if sym == "BTC" else load_hd({"NQ": "NSXUSD", "XAU": "XAUUSD"}[sym]); cost, swp = COST[sym], SWAP[sym]
    Dd, H1, M15 = rs(m, "1D", sym), rs(m, "1h", sym), rs(m, "15min", sym); rows = []
    def stats(name, tr, base):
        D = pd.DataFrame(tr, columns=["t", "R"])
        if len(D) < 20: return dict(market=sym, strategy=name, trades=len(D))
        R = D.R.to_numpy(); lose = R <= 0; streak = max((len(s) for s in "".join("L" if x else "W" for x in lose).split("W")), default=0)
        yrs = max((D.t.max() - D.t.min()).days / 365, 1)
        return dict(market=sym, strategy=name, trades=len(D), per_yr=round(len(D) / yrs), win=round(100 * (R > 0).mean()), hit_5R=round(100 * (R >= 4.9).mean(), 1),
                    avgR=round(R.mean(), 3), R_per_yr=round(R.sum() / yrs, 1), worst_streak=streak, t=round(R.mean() / R.std(ddof=1) * np.sqrt(len(R)), 2),
                    random_avgR=round(np.nanmean(base), 3), beats_random=round(100 * np.mean(np.array(base) < R.mean())))
    def go(b, ev, hold_bar_h, rand=None):
        O, H, L, C = (b[c].to_numpy() for c in "ohlc"); T = b.index; A = atr(b); out = []; busy = -1
        for k, d, stop, tgt_kind, maxb, trail in ev:
            if k <= busy or k + 2 >= len(C): continue
            e = O[k + 1]; risk = d * (e - stop)
            if not np.isfinite(risk) or risk <= 0: continue
            if rand is not None: d = 1 if rand.random() < .5 else -1; stop = e - d * risk
            if isinstance(tgt_kind, tuple):
                lv = tgt_kind[1]
                if not np.isfinite(lv) or (d0 := (1 if lv > e else -1)) == 0: continue
                if rand is None and d * (lv - e) <= 0: continue                                   # target not in the trade's direction: no trade
                tgt = e + d * abs(lv - e)                                                          # random runs: same distance, own direction
            else: tgt = e + d * 5 * risk if tgt_kind == "5R" else None
            x, q = walk(O, H, L, C, k + 1, d, e, stop, tgt, maxb, trail, A); hours = (q - k) * hold_bar_h
            out.append((T[k], (d * (x - e) - cost * e - swp / 365 * hours / 24 * e * (hours > 6)) / risk)); busy = q
        return out
    def add(name, b, ev, hbh):
        tr = go(b, ev, hbh); base = [np.mean([x[1] for x in go(b, ev, hbh, np.random.default_rng(s))] or [np.nan]) for s in range(20)]; rows.append(stats(name, tr, base)); print(rows[-1], flush=True)
    # S1a daily NR7 inside day (stop-order entry simulated on daily bars; same-day both-sides = loss)
    O, H, L, C = (Dd[c].to_numpy() for c in "ohlc"); rng = H - L; A = atr(Dd); T = Dd.index
    nr7 = rng <= pd.Series(rng).rolling(7).min().to_numpy(); inside = (H <= np.r_[np.nan, H[:-1]]) & (L >= np.r_[np.nan, L[:-1]]); tr = []; trR = []; busy = -1
    for k in np.where(nr7 & inside)[0]:
        if k <= busy or k + 2 >= len(C): continue
        hi, lo = H[k], L[k]; r_ = hi - lo
        if r_ <= 0: continue
        for j in range(k + 1, min(k + 4, len(C))):                                    # order valid 3 days
            up, dn = H[j] > hi, L[j] < lo
            if up and dn: tr.append((T[j], -1 - cost * C[k] / r_)); busy = j; break
            if up or dn:
                d = 1 if up else -1; e = max(O[j], hi) if up else min(O[j], lo); stop = lo if up else hi; risk = abs(e - stop)
                x, q = walk(O, H, L, C, j, d, e, stop, e + d * 5 * risk, 10); tr.append((T[j], (d * (x - e) - cost * e - swp / 365 * (q - j) * e) / risk)); busy = q; break
    rng_base = [np.nan]                                                              # no meaningful random version of a two-sided stop-order entry
    rows.append(stats("S1a daily NR7 inside-day breakout, 5R", tr, rng_base)); print(rows[-1], flush=True)
    # S1b 1h contraction breakout
    O, H, L, C = (H1[c].to_numpy() for c in "ohlc"); A = atr(H1); hh = pd.Series(H).rolling(8).max().shift(1).to_numpy(); ll = pd.Series(L).rolling(8).min().shift(1).to_numpy()
    tight = (hh - ll) <= 1.5 * A; ev = []
    for k in np.where(tight & ((C > hh) | (C < ll)))[0]:
        d = 1 if C[k] > hh[k] else -1; ev.append((k, d, ll[k] if d > 0 else hh[k], "5R", 48, None))
    add("S1b 1h contraction breakout, 5R", H1, ev, 1)
    # daily context for S2 / S3 mapped onto 15m bars
    dc = Dd.c; e20, e50 = dc.ewm(span=20, adjust=False).mean(), dc.ewm(span=50, adjust=False).mean()
    up = ((dc > e20) & (e20 > e50)).shift(1); dn = ((dc < e20) & (e20 < e50)).shift(1); dA = pd.Series(atr(Dd), Dd.index).shift(1)
    h20, l20 = Dd.h.rolling(20).max().shift(1), Dd.l.rolling(20).min().shift(1); pdh, pdl = Dd.h.shift(1), Dd.l.shift(1)
    key = (M15.index.tz_convert("America/New_York") + pd.Timedelta(hours=7)).normalize().tz_convert("UTC") if sym != "BTC" else M15.index.normalize()
    if sym != "BTC": key = pd.DatetimeIndex(key)
    mp = lambda s: s.reindex(key).to_numpy()
    O, H, L, C = (M15[c].to_numpy() for c in "ohlc"); A15 = atr(M15); upm, dnm, dAm, h20m, l20m, pdhm, pdlm = (mp(x) for x in (up.astype(float), dn.astype(float), dA, h20, l20, pdh, pdl))
    hi2 = pd.Series(H).rolling(192).max().to_numpy(); lo2 = pd.Series(L).rolling(192).min().to_numpy(); l8 = pd.Series(L).rolling(8).min().to_numpy(); h8 = pd.Series(H).rolling(8).max().to_numpy()
    ph, pl = np.r_[np.nan, H[:-1]], np.r_[np.nan, L[:-1]]
    L_sig = (upm == 1) & (hi2 - C >= .5 * dAm) & (C > ph); S_sig = (dnm == 1) & (C - lo2 >= .5 * dAm) & (C < pl)
    for nm, tk in (("S2 multi-timeframe pullback, 5R", "5R"), ("S2h multi-timeframe pullback, target 20-day high/low", "htf")):
        ev = [(k, 1, l8[k] - .1 * A15[k], "5R" if tk == "5R" else ("x", h20m[k]), 480, None) for k in np.where(L_sig)[0]] + [(k, -1, h8[k] + .1 * A15[k], "5R" if tk == "5R" else ("x", l20m[k]), 480, None) for k in np.where(S_sig)[0]]
        add(nm, M15, sorted(ev), .25)
    swH = (H > pdhm) & (C < pdhm); swL = (L < pdlm) & (C > pdlm)
    for nm, tk in (("S3 liquidity sweep reversal, 5R", "5R"), ("S3o liquidity sweep reversal, target other side of prev day", "opp")):
        ev = [(k, -1, H[k] + .1 * A15[k], "5R" if tk == "5R" else ("x", pdlm[k]), 192, None) for k in np.where(swH)[0]] + [(k, 1, L[k] - .1 * A15[k], "5R" if tk == "5R" else ("x", pdhm[k]), 192, None) for k in np.where(swL)[0]]
        add(nm, M15, sorted(ev), .25)
    # S4 trend following, trailing
    O, H, L, C = (Dd[c].to_numpy() for c in "ohlc"); A = atr(Dd); h55 = pd.Series(H).rolling(55).max().shift(1).to_numpy(); l55 = pd.Series(L).rolling(55).min().shift(1).to_numpy()
    ev = [(k, 1, C[k] - 2 * A[k], None, 120, 3.0) for k in np.where(C > h55)[0]] + [(k, -1, C[k] + 2 * A[k], None, 120, 3.0) for k in np.where(C < l55)[0]]
    add("S4 55-day breakout, 3-ATR trailing stop, no target", Dd, sorted(ev), 24)
    return rows
if __name__ == "__main__":
    with Pool(3) as p: res = p.map(run, ["NQ", "XAU", "BTC"])
    R = pd.DataFrame([r for o in res for r in o]); R.to_csv("fiveR.csv", index=False); pd.set_option("display.width", 250); print(R.to_string(index=False))
