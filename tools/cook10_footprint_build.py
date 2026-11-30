# Real footprint bars from Binance USD-M BTCUSDT aggTrades (every trade with its aggressor side). One day at a time: download -> 5-min footprint -> delete.
# Per bar: OHLC, volume, delta, and the side split at the bar's extremes (bottom 3 / top 3 price bins of $BIN), max-volume bin (POC), POC side split.
import sys, os, io, zipfile, time, subprocess, numpy as np, pandas as pd
SYM = "BTCUSDT"; BIN = 10.0; OUT = "fp"
def day(d):
    f = f"{OUT}/{SYM}-{d}.pkl"
    if os.path.exists(f): return "have"
    url = f"https://data.binance.vision/data/futures/um/daily/aggTrades/{SYM}/{SYM}-aggTrades-{d}.zip"; z = f"{OUT}/tmp_{d}.zip"
    r = subprocess.run(["curl", "-s", "--retry", "3", "-o", z, "-w", "%{http_code}", url], capture_output=True, text=True)
    if r.stdout != "200": os.path.exists(z) and os.remove(z); return "miss"
    with zipfile.ZipFile(z) as zz:
        raw = zz.open(zz.namelist()[0]).read()
    os.remove(z)
    first = raw[:200].decode(errors="ignore").split("\n")[0]; hdr = 0 if first.startswith("agg") else None
    t = pd.read_csv(io.BytesIO(raw), header=hdr, usecols=[1, 2, 5, 6], names=None if hdr == 0 else ["a", "price", "quantity", "f", "l", "transact_time", "is_buyer_maker"])
    t.columns = ["price", "qty", "ts", "maker"]
    t["maker"] = t.maker.astype(str).str.lower().isin(["true", "1"])            # buyer is maker -> the SELLER was the aggressor (hit the bid)
    t["bar"] = (t.ts // 300000) * 300000; t["lvl"] = np.floor(t.price / BIN) * BIN
    t["sell"] = np.where(t.maker, t.qty, 0.0); t["buy"] = np.where(t.maker, 0.0, t.qty)
    ohlc = t.groupby("bar").price.agg(o="first", h="max", l="min", c="last")
    vol = t.groupby("bar")[["buy", "sell"]].sum()
    L = t.groupby(["bar", "lvl"])[["buy", "sell"]].sum().reset_index()
    L["tot"] = L.buy + L.sell; L["rk_lo"] = L.groupby("bar").lvl.rank(method="dense"); L["rk_hi"] = L.groupby("bar").lvl.rank(method="dense", ascending=False)
    lo = L[L.rk_lo <= 3].groupby("bar")[["buy", "sell"]].sum().add_prefix("lo_"); hi = L[L.rk_hi <= 3].groupby("bar")[["buy", "sell"]].sum().add_prefix("hi_")
    poc = L.loc[L.groupby("bar").tot.idxmax(), ["bar", "lvl", "buy", "sell"]].set_index("bar").rename(columns={"lvl": "poc", "buy": "poc_buy", "sell": "poc_sell"})
    nl = L.groupby("bar").lvl.size().rename("nlev"); mx = L.groupby("bar").tot.median().rename("lvl_med")
    b = ohlc.join(vol).join(lo).join(hi).join(poc).join(nl).join(mx).fillna(0.0); b.index = pd.to_datetime(b.index, unit="ms", utc=True)
    b.astype("float32").to_pickle(f); return "ok"
if __name__ == "__main__":
    d0, d1 = pd.Timestamp(sys.argv[1]), pd.Timestamp(sys.argv[2])
    for d in pd.date_range(d0, d1):
        t0 = time.time(); s = day(d.strftime("%Y-%m-%d")); print(d.date(), s, round(time.time() - t0, 1), "s", flush=True); time.sleep(0.3)
    print("DONE", flush=True)
