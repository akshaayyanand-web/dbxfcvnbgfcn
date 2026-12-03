# ProfitPro ATAS indicators (user's zip: compiled DLLs, not executed, not decompiled) - rebuilt from their setting names and tested as trades
# on the real BTC/ETH footprint (Binance perp aggTrades; 5m and 15m). Rules fixed before running. Long logic shown; shorts mirrored.
#  P1 Liquidity Catcher  : absorption at the low (bottom-3-bin selling >= 3x bottom-3-bin buying and >= 3x its 1-day median, close in upper half)
#                          -> draw the level (bar low) "till touch"; buy LIMIT at the level on the first touch within 1 day; stop 0.5 ATR under; exit 2 h
#  P1i                   : the same signal traded immediately (next bar open, stop 0.25 ATR under the low)
#  P2 Imbalance Levels   : stacked buy imbalance (>= 3 rows, 300%) -> support level = stack low "till touch"; buy limit on first touch (1 day); 0.5 ATR; 2 h
#  P3 Trapped Traders    : stacked BUY imbalance inside the bar's top 3 bins but the bar closes in its lower half (aggressive buyers trapped)
#                          P3i: short next bar, stop 0.25 ATR over the high | P3t: short limit at the trapped level on first touch (1 day), stop 0.5 ATR over; 2 h
#  P4 Whale Orders       : large-trade buying (>= 3x its 1-day median) in a bar with an upper wick >= 50% of its range that closes in the lower half
#                          (bearish whale at the upper wick) -> short next bar; stop 0.25 ATR over the high; 2 h  (bullish = mirror)
#  P5 Delta Surge        : 3-bar delta change z >= 2.5 -> P5f follow / P5r fade; stop 1 ATR; 1 h
#  P6 POC Pivot          : bar POC below the previous 2 bars' POCs, close above its POC and in the upper half -> long; stop 0.25 ATR under the low; 2 h
# Costs 0 / 0.01% / 0.02% / 0.09% (The5ers CFD). Random-direction baseline (gross). Year 1 Nov24-Oct25, year 2 Nov25-Oct26.
import numpy as np, pandas as pd, sys
from multiprocessing import Pool
sys.argv = ["x"]; src = open("ofl.py").read(); exec(src[:src.index("def signals(")])
def run(job):
    sym, tf = job; B = build(*load(sym), tf, BINS[sym])
    O, H, L, C = (B[c].to_numpy(float) for c in ("o", "h", "l", "c")); N = len(C); D = (B.buy - B.sell).to_numpy(float); T = B.index
    pc = np.r_[C[0], C[:-1]]; A = pd.Series(np.maximum(H - L, np.maximum(abs(H - pc), abs(L - pc)))).ewm(alpha=1 / 14, adjust=False).mean().to_numpy()
    nday = int(1440 / tf); med = lambda x: pd.Series(x).rolling(nday, min_periods=nday // 2).median().shift(1).to_numpy()
    zf = lambda x: ((pd.Series(x) - pd.Series(x).rolling(nday, min_periods=nday // 2).mean().shift(1)) / pd.Series(x).rolling(nday, min_periods=nday // 2).std().shift(1)).to_numpy()
    f = lambda c: np.nan_to_num(B[c].to_numpy(float)); rng = np.maximum(H - L, 1e-9); up = (C - L) >= .5 * rng; dn = (H - C) >= .5 * rng
    ls, lb, hb, hs = f("lo_sell"), f("lo_buy"), f("hi_buy"), f("hi_sell"); poc = np.clip(B.poc.to_numpy(float), L, H)
    sb, ss_ = f("stack_buy"), f("stack_sell"); sbl, sbh = B.stack_buy_lo.to_numpy(float), B.stack_buy_hi.to_numpy(float); ssl, ssh = B.stack_sell_lo.to_numpy(float), B.stack_sell_hi.to_numpy(float)
    bb, bs = f("big_buy"), f("big_sell"); h2, h1 = int(120 / tf), int(60 / tf)
    E = {}                                                         # name -> list of (signal bar, dir, entry_type, level/None, stop)
    def imm(name, mask_l, mask_s, stopL, stopS, hold):
        E[name] = ([(k, 1, None, stopL[k], hold) for k in np.where(np.nan_to_num(mask_l).astype(bool))[0]] + [(k, -1, None, stopS[k], hold) for k in np.where(np.nan_to_num(mask_s).astype(bool))[0]])
    def touch(name, lv_l, lv_s):                                   # limit at the level on the first touch within 1 day
        ev = []
        for d, lv in ((1, lv_l), (-1, lv_s)):
            for k in np.where(np.isfinite(lv))[0]:
                p = lv[k]
                for q in range(k + 1, min(k + 1 + nday, N - h2 - 1)):
                    if (d > 0 and L[q] <= p) or (d < 0 and H[q] >= p):
                        ev.append((q - 1, d, p, p - d * .5 * A[k], h2)); break
        E[name] = ev
    absL = (ls >= 3 * lb) & (ls >= 3 * med(ls)) & up; absS = (hb >= 3 * hs) & (hb >= 3 * med(hb)) & dn
    touch("P1 Liquidity Catcher (touch)", np.where(absL, L, np.nan), np.where(absS, H, np.nan))
    imm("P1i Liquidity Catcher (immediate)", absL, absS, L - .25 * A, H + .25 * A, h2)
    touch("P2 Imbalance Levels (touch)", np.where(sb >= 3, sbl, np.nan), np.where(ss_ >= 3, ssh, np.nan))
    trapS = (sb >= 3) & (sbh >= H - 3 * BINS[sym]) & dn                                                        # buy stack at the top, close low -> short
    trapL = (ss_ >= 3) & (ssl <= L + 3 * BINS[sym]) & up                                                       # sell stack at the bottom, close high -> long
    imm("P3i Trapped Traders (immediate)", trapL, trapS, L - .25 * A, H + .25 * A, h2)
    touch("P3t Trapped Traders (touch)", np.where(trapL, ssl, np.nan), np.where(trapS, sbl, np.nan))
    uw = (H - np.maximum(O, C)) >= .5 * rng; lw = (np.minimum(O, C) - L) >= .5 * rng
    imm("P4 Whale Orders (wick)", (bs >= 3 * med(bs)) & (bs > 0) & lw & up, (bb >= 3 * med(bb)) & (bb > 0) & uw & dn, L - .25 * A, H + .25 * A, h2)
    d3 = pd.Series(D).rolling(3).sum().to_numpy(); dz = zf(d3)
    imm("P5f Delta Surge follow", dz >= 2.5, dz <= -2.5, C - A, C + A, h1); imm("P5r Delta Surge fade", dz <= -2.5, dz >= 2.5, C - A, C + A, h1)
    pp = np.r_[np.nan, poc[:-1]]; ppp = np.r_[np.nan, np.nan, poc[:-2]]
    imm("P6 POC Pivot", (poc < pp) & (poc < ppp) & (C > poc) & up, (poc > pp) & (poc > ppp) & (C < poc) & dn, L - .25 * A, H + .25 * A, h2)
    def sim(ev, rand=None):
        out = []; busy = -1
        for k, d, lvl, stop, hold in sorted(ev, key=lambda x: x[0]):
            if k <= busy or k + hold + 1 >= N or not np.isfinite(stop): continue
            q0 = k + 1
            e = (min(O[q0], lvl) if d > 0 else max(O[q0], lvl)) if lvl is not None else O[q0]
            risk = d * (e - stop)
            if not np.isfinite(risk) or risk <= 0: continue
            if rand is not None: d = 1 if rand.random() < .5 else -1; stop = e - d * risk
            x = None
            for q in range(q0, q0 + hold):
                if (d > 0 and L[q] <= stop) or (d < 0 and H[q] >= stop): x = stop if q == q0 else (min(O[q], stop) if d > 0 else max(O[q], stop)); break
            if x is None: q = q0 + hold - 1; x = C[q]
            out.append((T[k], d * (x - e) / risk, e / risk)); busy = q
        return pd.DataFrame(out, columns=["t", "gR", "pxR"])
    rows = []; SPLIT = pd.Timestamp("2025-11-01", tz="UTC"); tt = lambda v: round(v.mean() / v.std(ddof=1) * np.sqrt(len(v)), 2) if len(v) > 2 else np.nan
    for nm, ev in E.items():
        Dd = sim(ev); r = dict(sym=sym[:3], tf=f"{tf}m", indicator=nm, trades=len(Dd))
        if len(Dd) >= 20:
            r.update(win=round(100 * (Dd.gR > 0).mean()), stop_pct=round(100 / Dd.pxR.median(), 3))
            for c in (0, .0001, .0002, .0009):
                R = Dd.gR - c * Dd.pxR; r[f"R@{c*100:.2f}%"] = round(R.mean(), 3)
                if c == 0: r.update(t_gross=tt(R), y1=round(R[Dd.t < SPLIT].mean(), 3), y2=round(R[Dd.t >= SPLIT].mean(), 3))
            r["beats_random"] = round(100 * np.mean(np.array([sim(ev, np.random.default_rng(s)).gR.mean() for s in range(20)]) < Dd.gR.mean()))
        rows.append(r)
    print(sym, tf, "done", flush=True); return rows
if __name__ == "__main__":
    with Pool(4) as p: res = p.map(run, [(s, tf) for s in ("BTCUSDT", "ETHUSDT") for tf in (5, 15)], chunksize=1)
    R = pd.DataFrame([r for o in res for r in o]); R.to_csv("profitpro.csv", index=False); pd.set_option("display.width", 260); pd.set_option("display.max_rows", 200)
    print(R.drop(columns=["stop_pct"]).to_string(index=False))
