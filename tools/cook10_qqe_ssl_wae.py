"""QQE MOD + SSL Hybrid + Waddah Attar Explosion (TradingView Pine strategy) - Python port and backtest on 5-minute BTC (and ETH).

Port of the pasted Pine script, default inputs:
  QQE MOD     RSI 6, smoothing 6, QQE factor 3, Bollinger on the QQE line (50, 0.35); second QQE line RSI 6 / smoothing 5, threshold 3.
              qqeBuy  = (RsiMa2 - 50 > 3) and (RsiMa - 50 > upper) on this bar but not both on the previous bar.  qqeSell mirrored.
  SSL Hybrid  baseline HMA(close, 60); Keltner channel baseline +/- 0.2 x EMA(true range, 60).  sslBuy = close above the upper channel
              (and so above the baseline).  Exit line: SSL on HMA(high, 15) / HMA(low, 15).
  WAE         t1 = (MACD(20, 40) - MACD[1]) x 180; e1 = Bollinger(20, 2) width.  waeBuy = t1 > 0 and t1 > e1.  waeSell mirrored.
  Trade       long when qqeBuy and sslBuy and waeBuy on a closed bar -> enter at the next bar's open.  Stop = lowest low of the last
              10 bars (signal bar included).  Exit: stop, or the close crosses below the SSL exit line while the trade is in profit
              (exit at the next open).  Shorts mirrored.  One position at a time.
Variants also tested: QQE as a state (not only the first bar), a fixed 2R target, and the same rules on 15m / 1h BTC bars.
Baseline: random entry bars at the same frequency, random side, same stop and exit rules.

Data: Binance BTCUSDT spot 5m klines 2021-01..2024-10 (data.binance.vision) + Binance BTCUSDT perp 1m bars (from aggTrades) resampled
to 5m, 2024-11..2026-10; ETHUSDT perp 2024-11..2026-10 as a second market.
Costs (round trip, % of price): 0.02% (the script: 0.01% per side), 0.04%, 0.09% (The5ers CFD estimate), 0.10% (Binance taker 0.05% x 2).

Usage: python cook10_qqe_ssl_wae.py SCRATCH_DIR  -> research/results/cook10/qqe_ssl_wae*.csv
"""
import glob, gzip, os, pickle, sys, zipfile
import numpy as np
import pandas as pd

OUT = os.path.join(os.path.dirname(__file__), "..", "research", "results", "cook10")
COSTS = {"0.02%": 0.0002, "0.04%": 0.0004, "0.09%": 0.0009, "0.10%": 0.0010}


# ---------------------------------------------------------------- data
def load_spot_k5(d):
    fr = []
    for f in sorted(glob.glob(os.path.join(d, "k5", "BTCUSDT-5m-*.zip"))):
        if not zipfile.is_zipfile(f):
            continue
        x = pd.read_csv(f, header=None, usecols=[0, 1, 2, 3, 4])
        x.columns = ["t", "o", "h", "l", "c"]
        x["t"] = pd.to_datetime(x["t"], unit="ms" if x["t"].iloc[0] < 1e14 else "us")
        fr.append(x.set_index("t"))
    return pd.concat(fr).sort_index() if fr else None


def load_fp2(d, sym):
    fr = []
    for f in sorted(glob.glob(os.path.join(d, "fp2", f"{sym}-*.pkl"))):
        b = pickle.load(gzip.open(f))["bars"][["o", "h", "l", "c"]].astype(float)
        b.index = pd.to_datetime(b.index.astype("int64") * 60, unit="s")
        fr.append(b)
    m = pd.concat(fr).sort_index()
    m = m[~m.index.duplicated()]
    return m.resample("5min").agg({"o": "first", "h": "max", "l": "min", "c": "last"}).dropna()


# ---------------------------------------------------------------- Pine helpers
def ema(s, n):      # Pine ta.ema (sma seed is irrelevant after warm-up)
    return s.ewm(span=n, adjust=False).mean()


def rma(s, n):
    return s.ewm(alpha=1.0 / n, adjust=False).mean()


def rsi(s, n):
    d = s.diff()
    up, dn = rma(d.clip(lower=0), n), rma((-d).clip(lower=0), n)
    return 100 - 100 / (1 + up / dn)


def wma(s, n):
    w = np.arange(1, n + 1, dtype=float)
    v = s.to_numpy(dtype=float)
    out = np.full(len(v), np.nan)
    if len(v) >= n:
        out[n - 1:] = np.convolve(v, w[::-1] / w.sum(), mode="valid")   # np.convolve flips the kernel: newest bar gets weight n
    return pd.Series(out, index=s.index)


def hma(s, n):
    return wma(2 * wma(s, n // 2) - wma(s, n), int(np.floor(np.sqrt(n))))


def cross_over(a, b):
    return (a > b) & (a.shift() <= b.shift())


# ---------------------------------------------------------------- indicators
def qqe_line(close, rsi_len, sf, qqe):
    wp = rsi_len * 2 - 1
    rsima = ema(rsi(close, rsi_len), sf)
    atr_rsi = (rsima.shift() - rsima).abs()
    dar = ema(ema(atr_rsi, wp), wp) * qqe
    R, D = rsima.to_numpy(), dar.to_numpy()
    n = len(R)
    lb, sb, tr, tl = np.zeros(n), np.zeros(n), np.ones(n, int), np.full(n, np.nan)
    for i in range(1, n):
        if np.isnan(R[i]) or np.isnan(D[i]):
            continue
        nl, ns = R[i] - D[i], R[i] + D[i]
        lb[i] = max(lb[i - 1], nl) if (R[i - 1] > lb[i - 1] and R[i] > lb[i - 1]) else nl
        sb[i] = min(sb[i - 1], ns) if (R[i - 1] < sb[i - 1] and R[i] < sb[i - 1]) else ns
        cross_up = (R[i] > sb[i - 1]) != (R[i - 1] > (sb[i - 2] if i > 1 else sb[i - 1]))    # ta.cross(RSIndex, shortband[1])
        cross_dn = (lb[i - 1] > R[i]) != ((lb[i - 2] if i > 1 else lb[i - 1]) > R[i - 1])    # ta.cross(longband[1], RSIndex)
        tr[i] = 1 if cross_up else (-1 if cross_dn else tr[i - 1])
        tl[i] = lb[i] if tr[i] == 1 else sb[i]
    return rsima, pd.Series(tl, index=close.index)


def indicators(df):
    c, h, l = df["c"], df["h"], df["l"]
    x = pd.DataFrame(index=df.index)
    rsima, tl = qqe_line(c, 6, 6, 3.0)          # script: RSI 6, smoothing 6, factor 3
    basis = (tl - 50).rolling(50).mean()
    dev = 0.35 * (tl - 50).rolling(50).std(ddof=0)
    up, lo = basis + dev, basis - dev
    rsima2 = ema(rsi(c, 6), 5)
    g = ((rsima2 - 50) > 3) & ((rsima - 50) > up)
    r = ((rsima2 - 50) < -3) & ((rsima - 50) < lo)
    x["qqe_up_state"], x["qqe_dn_state"] = g, r
    x["qqe_buy"], x["qqe_sell"] = g & ~g.shift(fill_value=False), r & ~r.shift(fill_value=False)
    # SSL hybrid baseline + Keltner
    bbmc = hma(c, 60)
    trr = pd.concat([h - l, (h - c.shift()).abs(), (l - c.shift()).abs()], axis=1).max(axis=1)
    rng = ema(trr, 60)
    x["ssl_buy"] = (c > bbmc + 0.2 * rng) & (c > bbmc)
    x["ssl_sell"] = (c < bbmc - 0.2 * rng) & (c < bbmc)
    # SSL exit line
    eh, el = hma(h, 15), hma(l, 15)
    hlv = np.where(c > eh, 1, np.where(c < el, -1, 0)).astype(float)
    hlv = pd.Series(hlv, index=c.index).replace(0, np.nan).ffill().fillna(0)
    ssl_exit = pd.Series(np.where(hlv < 0, eh, el), index=c.index)
    x["exit_long"] = cross_over(ssl_exit, c)        # base_cross_Short: close crosses below the exit line
    x["exit_short"] = cross_over(c, ssl_exit)       # base_cross_Long
    # WAE
    macd = ema(c, 20) - ema(c, 40)
    t1 = (macd - macd.shift()) * 180
    e1 = 4 * c.rolling(20).std(ddof=0)              # (basis + 2 sd) - (basis - 2 sd)
    x["wae_buy"], x["wae_sell"] = (t1 > 0) & (t1 > e1), (t1 < 0) & (-t1 > e1)
    x["ll10"], x["hh10"] = l.rolling(10).min(), h.rolling(10).max()
    return x


# ---------------------------------------------------------------- backtest
def backtest(df, x, variant="as_written", target_r=None, rand_p=None, rng=None):
    o, h, l, c = (df[k].to_numpy() for k in "ohlc")
    if variant == "qqe_state":
        L = (x.qqe_up_state & x.ssl_buy & x.wae_buy).to_numpy()
        S = (x.qqe_dn_state & x.ssl_sell & x.wae_sell).to_numpy()
    else:
        L = (x.qqe_buy & x.ssl_buy & x.wae_buy).to_numpy()
        S = (x.qqe_sell & x.ssl_sell & x.wae_sell).to_numpy()
    if rand_p is not None:                       # random-timing baseline: random bars, random side, same stop and exit rules
        u = rng.random(len(L))
        L, S = u < rand_p / 2, (u >= rand_p / 2) & (u < rand_p)
    exL, exS = x.exit_long.to_numpy(), x.exit_short.to_numpy()
    ll, hh = x.ll10.to_numpy(), x.hh10.to_numpy()
    t = df.index
    n, i, trades = len(c), 300, []
    while i < n - 2:
        sig = 1 if L[i] else (-1 if S[i] else 0)
        if sig == 0:
            i += 1
            continue
        e = o[i + 1]
        stop = ll[i] if sig == 1 else hh[i]
        risk = (e - stop) * sig
        if not np.isfinite(risk) or risk <= 0:
            i += 1
            continue
        tgt = e + sig * target_r * risk if target_r else None
        j, ex = i + 1, None
        while j < n:
            if (sig == 1 and l[j] <= stop) or (sig == -1 and h[j] >= stop):
                ex = stop
                if (sig == 1 and o[j] < stop) or (sig == -1 and o[j] > stop):
                    ex = o[j]                                   # gap through the stop
                break
            if tgt is not None and ((sig == 1 and h[j] >= tgt) or (sig == -1 and l[j] <= tgt)):
                ex = tgt
                break
            if (exL[j] if sig == 1 else exS[j]) and (c[j] - e) * sig > 0 and j + 1 < n:
                j += 1
                ex = o[j]
                break
            j += 1
        if ex is None:
            break
        trades.append((t[i + 1], sig, e, stop, ex, risk, j - i - 1))
        i = j
    tr = pd.DataFrame(trades, columns=["time", "dir", "entry", "stop", "exit", "risk", "bars"])
    tr["R_gross"] = (tr.exit - tr.entry) * tr.dir / tr.risk
    tr["cost_frac"] = tr.entry / tr.risk          # cost in R = cost% x entry / risk
    return tr


def summarise(tr, label, cost):
    if tr.empty:
        return {"set": label, "trades": 0}
    R = tr.R_gross - cost * tr.cost_frac
    eq, dd, pk = 1.0, 0.0, 1.0
    for r in R:
        eq *= 1 + 0.02 * max(r, -3)
        pk = max(pk, eq)
        dd = min(dd, eq / pk - 1)
    win = (R > 0).mean()
    pf = R[R > 0].sum() / -R[R < 0].sum() if (R < 0).any() else np.inf
    years = (tr.time.iloc[-1] - tr.time.iloc[0]).days / 365.25 or 1
    return {"set": label, "trades": len(tr), "per_week": round(len(tr) / years / 52, 1), "win%": round(100 * win, 1),
            "avg_R": round(R.mean(), 3), "total_R": round(R.sum(), 1), "PF": round(pf, 2),
            "median_stop_%": round(100 * (tr.risk / tr.entry).median(), 3), "avg_cost_R": round((cost * tr.cost_frac).mean(), 3),
            "eq_2pct_risk_x": round(eq, 2), "maxDD_2pct_risk_%": round(100 * dd, 1)}


def main():
    d = sys.argv[1]
    os.makedirs(OUT, exist_ok=True)
    spot = load_spot_k5(d)
    perp = load_fp2(d, "BTCUSDT")
    btc = pd.concat([spot[spot.index < perp.index[0]], perp]).sort_index()
    eth = load_fp2(d, "ETHUSDT")
    print(f"BTC 5m bars {len(btc)}  {btc.index[0]} .. {btc.index[-1]};  ETH {len(eth)}")
    rows, by_year, all_tr = [], [], {}
    rng = np.random.default_rng(7)
    for mkt, df in (("BTC", btc), ("ETH", eth)):
        x = indicators(df)
        for variant, tgt in (("as_written", None), ("qqe_state", None), ("as_written_2R", 2.0)):
            tr = backtest(df, x, "qqe_state" if variant == "qqe_state" else "as_written", tgt)
            all_tr[(mkt, variant)] = tr
            rows.append({"market": mkt, "variant": variant, "cost_rt": "gross", **summarise(tr, f"{mkt} {variant}", 0.0)})
            for cn, cv in COSTS.items():
                rows.append({"market": mkt, "variant": variant, "cost_rt": cn, **summarise(tr, f"{mkt} {variant}", cv)})
            if variant == "as_written" and not tr.empty:
                g = tr.assign(R=tr.R_gross - 0.0009 * tr.cost_frac, yr=tr.time.dt.year)
                for (yr, dr), s in g.groupby(["yr", "dir"]):
                    by_year.append({"market": mkt, "year": yr, "dir": "long" if dr == 1 else "short", "trades": len(s),
                                    "win%": round(100 * (s.R > 0).mean(), 1), "avg_R_cfd": round(s.R.mean(), 3), "total_R_cfd": round(s.R.sum(), 1)})
                # random-timing baseline: same trade frequency, random side, same stop / exit rules (50 runs).
                # Compared in gross % of price per trade (bp): R explodes on random bars whose 10-bar stop sits on the entry.
                p = ((x.qqe_buy & x.ssl_buy & x.wae_buy) | (x.qqe_sell & x.ssl_sell & x.wae_sell)).mean()
                bp = lambda t: 1e4 * ((t.exit - t.entry) * t.dir / t.entry).mean()
                rnd = [bp(backtest(df, x, "as_written", None, rand_p=p, rng=rng)) for _ in range(50)]
                rows.append({"market": mkt, "variant": "random_timing_baseline", "cost_rt": "gross", "set": f"{mkt} random",
                             "random_avg_bp": round(float(np.mean(rnd)), 2), "random_5_95pct_bp": f"{np.percentile(rnd, 5):.2f}..{np.percentile(rnd, 95):.2f}",
                             "strategy_avg_bp": round(bp(tr), 2)})
    # same rules on slower bars (BTC): costs are smaller relative to the stop
    for tf in ("15min", "1h"):
        df = btc.resample(tf).agg({"o": "first", "h": "max", "l": "min", "c": "last"}).dropna()
        tr = backtest(df, indicators(df))
        rows.append({"market": "BTC", "variant": f"as_written_{tf}", "cost_rt": "gross", **summarise(tr, f"BTC {tf}", 0.0)})
        for cn, cv in COSTS.items():
            rows.append({"market": "BTC", "variant": f"as_written_{tf}", "cost_rt": cn, **summarise(tr, f"BTC {tf}", cv)})
    res = pd.DataFrame(rows)
    yr = pd.DataFrame(by_year)
    res.to_csv(os.path.join(OUT, "qqe_ssl_wae.csv"), index=False)
    yr.to_csv(os.path.join(OUT, "qqe_ssl_wae_by_year.csv"), index=False)
    all_tr[("BTC", "as_written")].to_csv(os.path.join(OUT, "qqe_ssl_wae_btc_trades.csv"), index=False)
    pd.set_option("display.width", 250, "display.max_columns", 30)
    print(res.to_string(index=False))
    print(yr.to_string(index=False))


if __name__ == "__main__":
    main()
