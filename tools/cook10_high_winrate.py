# High-win-rate (negative skew) frameworks from the user's guide, 2019-2026, CFD costs + swap. Rules fixed before running.
#  A close mean reversion (indices): session closes in the bottom 15% of its range -> buy the cash close; A1 exit next session open, A2 exit next session close;
#    catastrophe stop 1 daily ATR. Long only.
#  B gap-fill fade (indices): cash open gaps 0.5%-1.5% vs the previous cash close -> fade at the open; target = previous close; stop 1 daily ATR; flat at session end.
#  C pairs: spread = log(A) - beta log(B) (beta from the previous 60 days, hourly closes); z over 120 hours; |z| > 2 -> trade the spread back, exit |z| < 0.5,
#    stop |z| > 4 or 5 days. Pairs: S&P/Nasdaq, gold/silver, DAX/FTSE. Result in % of one leg's notional, costs on both legs.
#  D exhaustion fade, wide stop: daily close at a new 20-day high -> short next open (low -> long); stop 2.5 ATR; target 0.5 ATR; 10 days. All 11 markets.
# Reported: win %, average win/loss (R = stop distance), expectancy, worst week, worst losing streak, by-year sign; random baseline for A/B/D.
import numpy as np, pandas as pd, sys
from multiprocessing import Pool
P2 = open("expand.py").read(); exec(P2.rsplit('\nif __name__ == "__main__":', 1)[0])
SESS = {"NQ": ("America/New_York", 570, 960), "SPX": ("America/New_York", 570, 960), "DAX": ("Europe/Berlin", 540, 1050), "FTSE": ("Europe/London", 480, 990)}
def sessions(sym):
    m = load_hd(MAP[sym]); tz, a, b = SESS[sym]; lt = m.index.tz_convert(tz); mins = lt.hour * 60 + lt.minute; k = (mins >= a) & (mins < b); x = m[k]; day = lt[k].normalize()
    g = x.groupby(day); S = pd.DataFrame({"o": g.o.first(), "h": g.h.max(), "l": g.l.min(), "c": g.c.last(), "n": g.c.size()}); S = S[S.n > 0.8 * (b - a)]
    S.index = pd.DatetimeIndex(S.index).tz_convert("UTC"); return S, x, day
def summ(name, sym, tr, base=None):
    D = pd.DataFrame(tr, columns=["t", "R"]).dropna()
    if len(D) < 20: return dict(test=name, market=sym, trades=len(D))
    R = D.R.to_numpy(); w = R[R > 0]; l = R[R <= 0]; s = max((len(x) for x in "".join("L" if r <= 0 else "W" for r in R).split("W")), default=0)
    wk = D.groupby(D.t.dt.to_period("W")).R.sum(); y = D.groupby(D.t.dt.year).R.sum()
    r = dict(test=name, market=sym, trades=len(R), win=round(100 * (R > 0).mean()), avg_win=round(w.mean(), 2) if len(w) else np.nan, avg_loss=round(l.mean(), 2) if len(l) else np.nan,
             expectancy=round(R.mean(), 3), t=round(R.mean() / R.std(ddof=1) * np.sqrt(len(R)), 2), worst_week=round(wk.min(), 2), worst_streak=s, pos_years=f"{(y > 0).sum()}/{len(y)}")
    if base: r["random"] = round(np.nanmean(base), 3); r["beats_random"] = round(100 * np.mean(np.array(base) < R.mean()))
    return r
def AB(sym):
    S, x, day = sessions(sym); cost, swp = COST[sym], SWAP[sym]; o, h, l, c = (S[k].to_numpy() for k in "ohlc"); T = S.index; N = len(c)
    pc = np.r_[c[0], c[:-1]]; atr = pd.Series(np.maximum(h - l, np.maximum(abs(h - pc), abs(l - pc)))).rolling(14).mean().to_numpy(); rows = []
    loc = (c - l) / np.maximum(h - l, 1e-9)
    for nm, ex in (("A1 close mean reversion -> next open", "open"), ("A2 close mean reversion -> next close", "close")):
        def run(rand=None):
            out = []
            for k in range(20, N - 1):
                sig = loc[k] <= .15 if rand is None else rand.random() < np.mean(loc[20:] <= .15)
                if not sig or not np.isfinite(atr[k]): continue
                e = c[k]; risk = atr[k]; stop = e - risk
                if ex == "open": x_ = max(o[k + 1], stop) if o[k + 1] > stop else o[k + 1]; x_ = o[k + 1] if o[k + 1] > stop else o[k + 1]   # gap through the stop fills at the open
                else: x_ = c[k + 1] if l[k + 1] > stop else (min(o[k + 1], stop))
                out.append((T[k], (x_ - e - cost * e - swp / 365 * e) / risk))
            return out
        rows.append(summ(nm, sym, run(), [np.mean([t[1] for t in run(np.random.default_rng(s))]) for s in range(20)]))
    # B gap fade
    gap = o / pc - 1
    def runB(rand=None):
        out = []
        for k in range(20, N):
            if not (0.005 <= abs(gap[k]) <= 0.015) or not np.isfinite(atr[k - 1]): continue
            d = -int(np.sign(gap[k])) if rand is None else (1 if rand.random() < .5 else -1); e = o[k]; risk = atr[k - 1]; stop = e - d * risk; tgt = pc[k] if rand is None else e + d * abs(pc[k] - e)
            hit_t = (h[k] >= tgt) if d > 0 else (l[k] <= tgt); hit_s = (l[k] <= stop) if d > 0 else (h[k] >= stop)
            x_ = stop if hit_s else (tgt if hit_t else c[k])                                   # both in one session: assume the stop came first (conservative)
            out.append((T[k], (d * (x_ - e) - cost * e) / risk))
        return out
    rows.append(summ("B gap-fill fade (0.5-1.5% gaps)", sym, runB(), [np.mean([t[1] for t in runB(np.random.default_rng(s))]) for s in range(20)]))
    return rows
def Dfade(sym):
    m = load_hd(MAP[sym]); b = rs(m, "1D", sym); o, h, l, c = (b[k].to_numpy() for k in "ohlc"); T = b.index; N = len(c); cost, swp = COST[sym], SWAP[sym]
    pc = np.r_[c[0], c[:-1]]; atr = pd.Series(np.maximum(h - l, np.maximum(abs(h - pc), abs(l - pc)))).rolling(14).mean().to_numpy()
    h20 = pd.Series(h).rolling(20).max().shift(1).to_numpy(); l20 = pd.Series(l).rolling(20).min().shift(1).to_numpy()
    def run(rand=None):
        out = []; busy = -1
        for k in np.where((c > h20) | (c < l20))[0]:
            if k <= busy or k + 2 >= N or not np.isfinite(atr[k]): continue
            d = (-1 if c[k] > h20[k] else 1) if rand is None else (1 if rand.random() < .5 else -1); e = o[k + 1]; risk = 2.5 * atr[k]; stop = e - d * risk; tgt = e + d * .5 * atr[k]; x_ = None
            for q in range(k + 1, min(k + 11, N)):
                if (d > 0 and l[q] <= stop) or (d < 0 and h[q] >= stop): x_ = stop if q == k + 1 else (min(o[q], stop) if d > 0 else max(o[q], stop)); break
                if (d > 0 and h[q] >= tgt) or (d < 0 and l[q] <= tgt): x_ = tgt; break
            if x_ is None: q = min(k + 10, N - 1); x_ = c[q]
            out.append((T[k], (d * (x_ - e) - cost * e - swp / 365 * (q - k) * e) / risk)); busy = q
        return out
    return [summ("D 20-day exhaustion fade (2.5 ATR stop, 0.5 ATR target)", sym, run(), [np.mean([t[1] for t in run(np.random.default_rng(s))]) for s in range(20)])]
def pairs(ab):
    a, b_ = ab; A = rs(load_hd(MAP[a]), "1h", a).c; B = rs(load_hd(MAP[b_]), "1h", b_).c; X = pd.concat([A, B], axis=1, keys=["a", "b"]).dropna(); la, lb = np.log(X.a), np.log(X.b)
    cov = la.rolling(60 * 23).cov(lb); var = lb.rolling(60 * 23).var(); beta = (cov / var).shift(1); sp = la - beta * lb
    z = ((sp - sp.rolling(120).mean()) / sp.rolling(120).std()).to_numpy(); ra, rb = X.a.to_numpy(), X.b.to_numpy(); bt = beta.to_numpy(); T = X.index; out = []; k = 200
    cst = COST[a] + COST[b_]
    while k < len(z) - 1:
        if np.isfinite(z[k]) and abs(z[k]) > 2 and np.isfinite(bt[k]):
            d = -np.sign(z[k]); j = k + 1
            while j < min(k + 120, len(z) - 1) and abs(z[j]) > .5 and abs(z[j]) < 4: j += 1
            ret = d * ((ra[j] / ra[k] - 1) - bt[k] * (rb[j] / rb[k] - 1)) - cst * (1 + abs(bt[k])) - (SWAP[a] + abs(bt[k]) * SWAP[b_]) / 365 * (j - k) / 23
            out.append((T[k], 100 * ret)); k = j + 1
        else: k += 1
    D = pd.DataFrame(out, columns=["t", "pct"]); R = D.pct.to_numpy(); y = D.groupby(D.t.dt.year).pct.sum()
    s = max((len(x) for x in "".join("L" if r <= 0 else "W" for r in R).split("W")), default=0)
    return dict(test=f"C pairs {a}/{b_} (|z|>2 -> 0.5)", market=f"{a}/{b_}", trades=len(R), win=round(100 * (R > 0).mean()), avg_win=round(R[R > 0].mean(), 3), avg_loss=round(R[R <= 0].mean(), 3),
                expectancy=round(R.mean(), 3), t=round(R.mean() / R.std(ddof=1) * np.sqrt(len(R)), 2), worst_streak=s, pos_years=f"{(y > 0).sum()}/{len(y)}", note="% of one leg per trade")
if __name__ == "__main__":
    with Pool(4) as p:
        r1 = p.map(AB, ["NQ", "SPX", "DAX", "FTSE"]); r2 = p.map(Dfade, list(MAP)); r3 = p.map(pairs, [("SPX", "NQ"), ("XAU", "XAG"), ("DAX", "FTSE")])
    R = pd.DataFrame([r for o in r1 for r in o] + [r for o in r2 for r in o] + r3); pd.set_option("display.width", 250); pd.set_option("display.max_rows", 100); print(R.to_string(index=False)); R.to_csv("hwr.csv", index=False)
