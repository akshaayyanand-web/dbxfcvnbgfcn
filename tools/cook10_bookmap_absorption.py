# Bookmap "Absorption Indicator" examples (user's paste) tested on the real BTC / ETH footprint (Binance USD-M futures aggTrades,
# every trade with its aggressor side, binned to $10 BTC / $1 ETH, Nov 2024 - Oct 2026).
# Bookmap's indicator marks large passive limit-order fills (incl. icebergs). Without the order book we proxy it from the prints:
#   BUYING absorption on a bar  = aggressive SELL volume traded in the bar's bottom 3 price bins >= 3x its median of the last day of bars,
#                                 >= 30% of the bar's volume, and the bar closes in its upper half (sellers hit the bid, price did not follow).
#   SELLING absorption          = mirror at the top (aggressive buys in the top 3 bins, close in the lower half).
# Contexts from the examples (long side written; shorts mirrored unless noted):
#   C1 pullback in an uptrend (ex. 2, 3): EMA50 > EMA200, EMA200 rising, bar low = lowest of the last 12 bars but above the 96-bar low
#                                          (higher low) + buying absorption -> long.
#   C2 stop run + absorption at the low (ex. 1, 5, 8): bar sweeps the prior 48-bar low and closes back above it + buying absorption -> long.
#   C3 round number (ex. 7): bar high within 0.05% below/at a round level (BTC $500, ETH $50 steps), close below it + selling absorption
#                            -> short (mirror: long at a round level from above).
#   C4 trapped absorption in a trend (ex. 2, 6): uptrend + SELLING absorption at the bar high -> the guide says sellers get squeezed:
#                            tested as LONG (squeeze reading) and as SHORT (rejection reading).
# Every context is also run WITHOUT the absorption condition ("context only"): the difference is what absorption adds.
# Entry next bar open. Stop 0.25 ATR(14) beyond the bar extreme. Exits: 2R target | swing target (the 48-bar high/low = "liquidity on the
# offer") | time exit 24 bars; all with the stop and a 24-bar cap. Costs round trip 0 / 0.02% (futures) / 0.09% (The5ers CFD).
# y1 = Nov 2024 - Oct 2025, y2 = Nov 2025 - Oct 2026.  Usage: cd SCRATCH && python cook10_bookmap_absorption.py  (needs fp2/ and ofl.py)
import numpy as np, pandas as pd, sys, os
from multiprocessing import Pool
sys.argv = ["x"]; src = open("ofl.py").read(); exec(src[:src.index("def signals(")])
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "research", "results", "cook10", "bookmap_absorption.csv")
ROUND = {"BTCUSDT": 500.0, "ETHUSDT": 50.0}
COSTS = {"0": 0.0, "0.02%": 0.0002, "0.09%": 0.0009}
HOLD = 24


def sim(O, H, L, C, T, sig, stopv, tgtv):
    out, busy, N = [], -1, len(C)
    for k in np.where(sig != 0)[0]:
        if k <= busy or k + HOLD + 1 >= N:
            continue
        d, e, stop = int(sig[k]), O[k + 1], stopv[k]
        risk = d * (e - stop)
        if not np.isfinite(risk) or risk <= 0:
            continue
        tgt = tgtv(k, d, e, risk)
        if tgt is not None and d * (tgt - e) <= 0:
            continue
        x = None
        for q in range(k + 1, k + 1 + HOLD):
            if (d > 0 and L[q] <= stop) or (d < 0 and H[q] >= stop):
                x = (min(O[q], stop) if d > 0 else max(O[q], stop)); break
            if tgt is not None and ((d > 0 and H[q] >= tgt) or (d < 0 and L[q] <= tgt)):
                x = (max(O[q], tgt) if d > 0 else min(O[q], tgt)); break
        if x is None:
            q = k + HOLD; x = C[q]
        out.append((T[k], d, d * (x - e) / risk, e / risk)); busy = q
    return pd.DataFrame(out, columns=["t", "d", "gR", "pxR"])


def run(job):
    sym, tf = job
    bars, lev = load(sym); B = build(bars, lev, tf, BINS[sym])
    O, H, L, C = (B[c].to_numpy(float) for c in ("o", "h", "l", "c")); T = B.index; N = len(C)
    vol = (B.buy + B.sell).to_numpy(float)
    pc = np.r_[C[0], C[:-1]]
    A = pd.Series(np.maximum(H - L, np.maximum(abs(H - pc), abs(L - pc)))).ewm(alpha=1 / 14, adjust=False).mean().to_numpy()
    nday = int(1440 / tf)
    los, hib = B.lo_sell.fillna(0).to_numpy(float), B.hi_buy.fillna(0).to_numpy(float)
    medL = pd.Series(los).rolling(nday, min_periods=nday // 2).median().shift(1).to_numpy()
    medH = pd.Series(hib).rolling(nday, min_periods=nday // 2).median().shift(1).to_numpy()
    rng = np.maximum(H - L, 1e-9)
    absB = (los >= 3 * medL) & (los >= .3 * vol) & ((C - L) >= .5 * rng)            # buying absorption (bids soak up sellers)
    absS = (hib >= 3 * medH) & (hib >= .3 * vol) & ((H - C) >= .5 * rng)            # selling absorption (offers soak up buyers)
    cs = pd.Series(C); e50, e200 = cs.ewm(span=50, adjust=False).mean().to_numpy(), cs.ewm(span=200, adjust=False).mean().to_numpy()
    e200p = np.r_[np.full(12, np.nan), e200[:-12]]
    up = (e50 > e200) & (e200 > e200p) & (C > e200); dn = (e50 < e200) & (e200 < e200p) & (C < e200)
    Ls, Hs = pd.Series(L), pd.Series(H)
    ll12, hh12 = Ls.rolling(12).min().to_numpy(), Hs.rolling(12).max().to_numpy()
    ll96p, hh96p = Ls.rolling(96).min().shift(1).to_numpy(), Hs.rolling(96).max().shift(1).to_numpy()
    ll48p, hh48p = Ls.rolling(48).min().shift(1).to_numpy(), Hs.rolling(48).max().shift(1).to_numpy()
    hh48, ll48 = Hs.rolling(48).max().to_numpy(), Ls.rolling(48).min().to_numpy()
    R_ = ROUND[sym]
    rup = np.ceil(H / R_) * R_; rdn = np.floor(L / R_) * R_                          # nearest round level at/above the high, at/below the low
    nearTop = ((rup - H) <= .0005 * C) & (C < rup)
    nearBot = ((L - rdn) <= .0005 * C) & (C > rdn)
    stopL, stopS = L - .25 * A, H + .25 * A
    ctx = {
        "C1 pullback in uptrend": (up & (L <= ll12) & (L > ll96p), dn & (H >= hh12) & (H < hh96p), absB, absS),
        "C2 stop run + reclaim": ((L < ll48p) & (C > ll48p), (H > hh48p) & (C < hh48p), absB, absS),
        "C3 round level": (nearBot, nearTop, absB, absS),
        "C4 trend + opposite absorption, LONG=squeeze": (up, dn, absS, absB),
        "C4 trend + opposite absorption, FADE": (dn & False, dn & False, None, None),   # filled below
    }
    rows = []
    for name, (cL, cS, aL, aS) in ctx.items():
        if name.endswith("FADE"):
            cL, cS, aL, aS = dn, up, absB, absS          # fade: short the uptrend bar with selling absorption, long the downtrend bar with buying absorption
            # (in a downtrend, buying absorption at the low = "trapped buyers" reading is the mirror; here we FADE the trend at the absorption)
            sigA = np.where(up & absS, -1, np.where(dn & absB, 1, 0))
            sigC = np.where(up, 0, 0)
        else:
            sigA = np.where(cL & aL, 1, np.where(cS & aS, -1, 0))
            sigC = np.where(cL & ~cS, 1, np.where(cS & ~cL, -1, 0))
        for variant, sig in (("with absorption", sigA), ("context only", sigC)):
            if not (sig != 0).any():
                continue
            for ex in ("2R", "swing", "time"):
                if ex == "2R": tf_ = lambda k, d, e, r: e + d * 2 * r
                elif ex == "swing": tf_ = lambda k, d, e, r: hh48[k] if d > 0 else ll48[k]
                else: tf_ = lambda k, d, e, r: None
                tr = sim(O, H, L, C, T, sig, np.where(sig > 0, stopL, stopS), tf_)
                if len(tr) < 20:
                    rows.append(dict(sym=sym[:3], tf=f"{tf}m", context=name, variant=variant, exit=ex, trades=len(tr))); continue
                y1 = tr.t < pd.Timestamp("2025-11-01", tz="UTC")
                r = dict(sym=sym[:3], tf=f"{tf}m", context=name, variant=variant, exit=ex, trades=len(tr),
                         per_day=round(len(tr) / ((T[-1] - T[0]).days), 2), win=round(100 * (tr.gR > 0).mean(), 1),
                         stop_pct=round(100 / tr.pxR.median(), 3))
                for cn, cv in COSTS.items():
                    R = tr.gR - cv * tr.pxR
                    r[f"R@{cn}"] = round(R.mean(), 3)
                    if cn == "0":
                        r["t_gross"] = round(R.mean() / (R.std() / np.sqrt(len(R))), 2)
                        r["y1_gross"], r["y2_gross"] = round(R[y1].mean(), 3), round(R[~y1].mean(), 3)
                    if cn == "0.02%":
                        r["y1@0.02%"], r["y2@0.02%"] = round(R[y1].mean(), 3), round(R[~y1].mean(), 3)
                rows.append(r)
    return rows


if __name__ == "__main__":
    jobs = [(s, tf) for s in ("BTCUSDT", "ETHUSDT") for tf in (1, 5)]
    with Pool(4) as p:
        res = sum(p.map(run, jobs), [])
    df = pd.DataFrame(res)
    df.to_csv(OUT, index=False)
    pd.set_option("display.width", 250, "display.max_rows", 500, "display.max_columns", 30)
    print(df.to_string(index=False))
