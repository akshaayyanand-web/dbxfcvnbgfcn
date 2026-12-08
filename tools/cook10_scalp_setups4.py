# "Top Scalping Setups" (user's paste) - 4 setups x the EMA table, rules fixed before running.
# Data: HistData 1-minute (EST, no DST) XAUUSD, NSXUSD (~NQ), EURUSD, GBPJPY, 2019 - Nov 2026. 5m bars resampled from 1m.
# Sessions (liquid only, as the guide says): XAU/FX 07:00-17:00 London; NQ 09:30-16:00 New York.
# S1 EMA PULLBACK (1m and 5m): M15 trend = last CLOSED 15m bar above a rising EMA50 (down: mirror). On the entry chart the EMA set is
#    stacked in order and close is on the right side of EMA200; the bar's low touches the pullback EMA (9/21 -> 21, 8/13/21 -> 21,
#    5/8/13 -> 13, 20/50 -> 20) and closes back above it, bullish candle. Entry next open.
#    Stop = signal low - 0.25 ATR(14). Target 1.5R (5/8/13: 1.25R). Time exit 30 bars.
# S2 ASIAN SWEEP & REVERSAL: range 00:00-07:00 London (XAU/FX) / 00:00-09:30 NY (NQ). In 07:00-10:00 + 13:30-16:00 London (NQ 09:30-11:30 NY)
#    a bar trades above the range high and closes back inside -> short next open; stop = highest high since the window opened + 0.1 ATR;
#    target = range midpoint (skip if < 1R) | 2R. Mirror at the low. One trade per side per day. 1m and 5m.
# S3 BREAK & RETEST (5m): a close beyond the previous day's high (London-day / NY-RTH day); within 24 bars the low comes back to within
#    0.1 ATR of that level and the bar closes above it, bullish -> long next open; stop = retest low - 0.1 ATR; target 2R; time 48 bars.
# S4 OSCILLATOR (1m and 5m): TREND: close above EMA200 and EMA50 > EMA200; RSI(7) crosses back above 30 -> long (mirror); stop 1 ATR,
#    target 1R, 20 bars.  RANGE: ADX(14) < 20; Stoch %K(14,3) crosses up through 20 -> long, down through 80 -> short; stop 1 ATR, target 1R.
# Intrabar stop+target in the same bar = STOP first (pessimistic). Costs round trip, % of price (raw-spread CFD + commission):
#    XAU 0.012%, NQ 0.012%, EURUSD 0.008%, GBPJPY 0.012%; also shown at 0. Train 2019-2022, holdout 2023-2026.
# Usage: python cook10_scalp_setups4.py HD_DIR
import glob, os, sys, zipfile, numpy as np, pandas as pd
from multiprocessing import Pool
HD = sys.argv[1] if len(sys.argv) > 1 else "hd"
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "research", "results", "cook10", "scalp_setups4.csv")
MK = {"XAU": ("XAUUSD", "Europe/London", 0.00012), "NQ": ("NSXUSD", "America/New_York", 0.00012),
      "EURUSD": ("EURUSD", "Europe/London", 0.00008), "GBPJPY": ("GBPJPY", "Europe/London", 0.00012)}


def load(pair, tz):
    fr = []
    for f in sorted(glob.glob(os.path.join(HD, f"{pair}_*.zip"))):
        if not zipfile.is_zipfile(f) or int(os.path.basename(f).split("_")[1][:4]) < 2019:
            continue
        z = zipfile.ZipFile(f); n = [x for x in z.namelist() if x.lower().endswith(".csv")][0]
        fr.append(pd.read_csv(z.open(n), sep=";", header=None, usecols=[0, 1, 2, 3, 4], names=["t", "o", "h", "l", "c"]))
    d = pd.concat(fr); d["t"] = pd.to_datetime(d.t, format="%Y%m%d %H%M%S") + pd.Timedelta(hours=5)
    d = d.drop_duplicates("t").set_index("t").sort_index(); d.index = d.index.tz_localize("UTC").tz_convert(tz)
    return d


def rs(d, rule):
    return d.resample(rule, label="left", closed="left").agg({"o": "first", "h": "max", "l": "min", "c": "last"}).dropna()


def ema(s, n): return s.ewm(span=n, adjust=False).mean()


def atr(d, n=14):
    pc = d.c.shift(); tr = pd.concat([d.h - d.l, (d.h - pc).abs(), (d.l - pc).abs()], axis=1).max(axis=1)
    return tr.ewm(alpha=1 / n, adjust=False).mean()


def rsi(c, n):
    x = c.diff(); u = x.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean(); v = (-x).clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    return 100 - 100 / (1 + u / v)


def adx(d, n=14):
    up, dn = d.h.diff(), -d.l.diff()
    pdm = pd.Series(np.where((up > dn) & (up > 0), up, 0.0), d.index); mdm = pd.Series(np.where((dn > up) & (dn > 0), dn, 0.0), d.index)
    a = atr(d, n); pdi = 100 * pdm.ewm(alpha=1 / n, adjust=False).mean() / a; mdi = 100 * mdm.ewm(alpha=1 / n, adjust=False).mean() / a
    dx = 100 * (pdi - mdi).abs() / (pdi + mdi); return dx.ewm(alpha=1 / n, adjust=False).mean()


def sim(d, sig, stop, tgt_fn, hold, cost, inwin, one_per_day=False):
    O, H, L, C = (d[k].to_numpy() for k in "ohlc"); N = len(C); T = d.index; day = T.normalize()
    out, busy, seen = [], -1, set()
    for k in np.flatnonzero(sig != 0):
        if k <= busy or k + 2 >= N or not inwin[k + 1]:
            continue
        s = int(sig[k])
        if one_per_day:
            key = (day[k], s)
            if key in seen: continue
        e, st = O[k + 1], stop[k]; risk = s * (e - st)
        if not np.isfinite(risk) or risk <= 0: continue
        tp = tgt_fn(k, s, e, risk)
        if tp is None or s * (tp - e) <= 0: continue
        if one_per_day: seen.add((day[k], s))
        x, q = None, k + 1
        for q in range(k + 1, min(k + 1 + hold, N)):
            if day[q] != day[k + 1] or not inwin[q]:
                x = O[q]; break
            if (s > 0 and L[q] <= st) or (s < 0 and H[q] >= st):
                x = min(O[q], st) if s > 0 else max(O[q], st); break
            if (s > 0 and H[q] >= tp) or (s < 0 and L[q] <= tp):
                x = tp; break
        if x is None: x = C[q]
        out.append((T[k], s * (x - e) / risk, cost * e / risk)); busy = q
    return pd.DataFrame(out, columns=["t", "gR", "cR"])


def window(d, sym):
    m = d.index.hour * 60 + d.index.minute
    return ((m >= 570) & (m < 960)) if sym == "NQ" else ((m >= 420) & (m < 1020))


def run(sym):
    pair, tz, cost = MK[sym]; m1 = load(pair, tz); rows = []
    m15 = rs(m1, "15min"); e15 = ema(m15.c, 50)
    tr15 = pd.Series(np.where((m15.c > e15) & (e15 > e15.shift()), 1, np.where((m15.c < e15) & (e15 < e15.shift()), -1, 0)), m15.index)
    tr15.index = tr15.index + pd.Timedelta(minutes=15)                  # known only once the 15m bar has closed
    for tfn, d in (("1m", m1), ("5m", rs(m1, "5min"))):
        A = atr(d).to_numpy(); c = d.c; inwin = window(d, sym)
        htf = tr15.reindex(d.index, method="ffill").fillna(0).to_numpy()
        e200 = ema(c, 200).to_numpy()
        O, H, L, C = (d[k].to_numpy() for k in "ohlc"); bull, bear = C > O, C < O
        # ---- S1 EMA pullback
        for name, ns, sup, rr in (("9/21", (9, 21), 21, 1.5), ("8/13/21", (8, 13, 21), 21, 1.5), ("5/8/13", (5, 8, 13), 13, 1.25), ("20/50", (20, 50), 20, 1.5)):
            E = {n: ema(c, n).to_numpy() for n in ns}; S = E[sup]
            stackU = np.all([E[a] > E[b] for a, b in zip(ns[:-1], ns[1:])], axis=0); stackD = np.all([E[a] < E[b] for a, b in zip(ns[:-1], ns[1:])], axis=0)
            Lg = (htf > 0) & stackU & (C > e200) & (L <= S) & (C > S) & bull & inwin
            Sh = (htf < 0) & stackD & (C < e200) & (H >= S) & (C < S) & bear & inwin
            sig = np.where(Lg, 1, np.where(Sh, -1, 0)); stop = np.where(sig > 0, L - .25 * A, H + .25 * A)
            rows.append((sym, tfn, "S1 EMA pullback " + name, sim(d, sig, stop, lambda k, s, e, r, rr=rr: e + s * rr * r, 30, cost, inwin)))
        # ---- S2 Asian sweep & reversal
        mins = d.index.hour * 60 + d.index.minute; dayk = d.index.normalize()
        rmask = (mins < 570) if sym == "NQ" else (mins < 420)
        g = pd.DataFrame({"h": np.where(rmask, H, np.nan), "l": np.where(rmask, L, np.nan)}, d.index).groupby(dayk)
        rh = g.h.transform("max").to_numpy(); rl = g.l.transform("min").to_numpy()
        sw = ((mins >= 570) & (mins < 690)) if sym == "NQ" else (((mins >= 420) & (mins < 600)) | ((mins >= 810) & (mins < 960)))
        hh = pd.Series(np.where(sw, H, np.nan), d.index).groupby(dayk).cummax().to_numpy()
        ll = pd.Series(np.where(sw, L, np.nan), d.index).groupby(dayk).cummin().to_numpy()
        Sh = sw & (H > rh) & (C < rh) & (C > rl); Lg = sw & (L < rl) & (C > rl) & (C < rh)
        sig = np.where(Sh & ~Lg, -1, np.where(Lg & ~Sh, 1, 0)); stop = np.where(sig < 0, hh + .1 * A, ll - .1 * A); mid = (rh + rl) / 2
        rows.append((sym, tfn, "S2 Asian sweep -> range mid", sim(d, sig, stop, lambda k, s, e, r: mid[k] if s * (mid[k] - e) >= r else None, 60, cost, sw | inwin, True)))
        rows.append((sym, tfn, "S2 Asian sweep -> 2R", sim(d, sig, stop, lambda k, s, e, r: e + s * 2 * r, 60, cost, sw | inwin, True)))
        # ---- S3 break & retest of the previous day's high / low (5m only)
        if tfn == "5m":
            dd = pd.DataFrame({"h": np.where(inwin, H, np.nan), "l": np.where(inwin, L, np.nan)}, d.index).groupby(dayk).agg({"h": "max", "l": "min"})
            pdh = dd.h.shift().reindex(dayk).to_numpy(); pdl = dd.l.shift().reindex(dayk).to_numpy()
            brkU = pd.Series(np.where(inwin & (C > pdh), np.arange(len(C)), np.nan)).groupby(dayk.to_numpy()).ffill().to_numpy()
            brkD = pd.Series(np.where(inwin & (C < pdl), np.arange(len(C)), np.nan)).groupby(dayk.to_numpy()).ffill().to_numpy()
            idx = np.arange(len(C)); prevU = np.r_[np.nan, brkU[:-1]]; prevD = np.r_[np.nan, brkD[:-1]]
            Lg = inwin & np.isfinite(prevU) & (idx - prevU <= 24) & (idx - prevU >= 1) & (L <= pdh + .1 * A) & (C > pdh) & bull
            Sh = inwin & np.isfinite(prevD) & (idx - prevD <= 24) & (idx - prevD >= 1) & (H >= pdl - .1 * A) & (C < pdl) & bear
            sig = np.where(Lg, 1, np.where(Sh, -1, 0)); stop = np.where(sig > 0, L - .1 * A, H + .1 * A)
            rows.append((sym, tfn, "S3 break & retest PDH/PDL", sim(d, sig, stop, lambda k, s, e, r: e + s * 2 * r, 48, cost, inwin, True)))
        # ---- S4 oscillators
        r7 = rsi(c, 7).to_numpy(); r7p = np.r_[np.nan, r7[:-1]]; e50 = ema(c, 50).to_numpy()
        Lg = inwin & (C > e200) & (e50 > e200) & (r7p < 30) & (r7 >= 30); Sh = inwin & (C < e200) & (e50 < e200) & (r7p > 70) & (r7 <= 70)
        sig = np.where(Lg, 1, np.where(Sh, -1, 0)); stop = np.where(sig > 0, C - A, C + A)
        rows.append((sym, tfn, "S4 RSI(7) pullback in trend", sim(d, sig, stop, lambda k, s, e, r: e + s * r, 20, cost, inwin)))
        lo, hi = d.l.rolling(14).min(), d.h.rolling(14).max(); k_ = (100 * (c - lo) / (hi - lo)).rolling(3).mean().to_numpy(); kp = np.r_[np.nan, k_[:-1]]
        ax = adx(d).to_numpy()
        Lg = inwin & (ax < 20) & (kp < 20) & (k_ >= 20); Sh = inwin & (ax < 20) & (kp > 80) & (k_ <= 80)
        sig = np.where(Lg, 1, np.where(Sh, -1, 0)); stop = np.where(sig > 0, C - A, C + A)
        rows.append((sym, tfn, "S4 Stoch range fade (ADX<20)", sim(d, sig, stop, lambda k, s, e, r: e + s * r, 20, cost, inwin)))
    res = []
    for s_, tf_, name, tr in rows:
        if len(tr) < 30:
            res.append(dict(market=s_, tf=tf_, setup=name, trades=len(tr))); continue
        R = tr.gR - tr.cR; ho = tr.t >= pd.Timestamp("2023-01-01", tz=tr.t.iloc[0].tz); y = R.groupby(tr.t.dt.year).sum()
        res.append(dict(market=s_, tf=tf_, setup=name, trades=len(tr), per_day=round(len(tr) / (len(y) * 252), 2),
                        win=round(100 * (R > 0).mean(), 1), gross_R=round(tr.gR.mean(), 3), cost_R=round(tr.cR.mean(), 3), net_R=round(R.mean(), 3),
                        PF=round(R[R > 0].sum() / -R[R < 0].sum(), 2), net_train=round(R[~ho].mean(), 3), net_hold=round(R[ho].mean(), 3),
                        t_net=round(R.mean() / R.std() * np.sqrt(len(R)), 2), pos_years=f"{(y > 0).sum()}/{len(y)}"))
    return res


if __name__ == "__main__":
    with Pool(4) as p:
        out = sum(p.map(run, list(MK)), [])
    df = pd.DataFrame(out); df.to_csv(OUT, index=False)
    pd.set_option("display.width", 250, "display.max_rows", 300); print(df.to_string(index=False))
