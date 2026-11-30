# Full-detail footprint from Binance USD-M aggTrades: per MINUTE and per price bin, aggressive buy and sell volume; plus per-minute
# large-trade ("whale print") volume by side (trade size >= the day's 99.9th percentile and >= the fixed floor) and trade counts.
# One day at a time: download -> aggregate -> delete raw. Usage: fp2_build.py SYMBOL BIN FLOOR START END
import sys, os, io, zipfile, time, subprocess, numpy as np, pandas as pd
SYM, BIN, FLOOR = sys.argv[1], float(sys.argv[2]), float(sys.argv[3]); OUT = "fp2"
def day(d):
    f = f"{OUT}/{SYM}-{d}.pkl"
    if os.path.exists(f): return "have"
    url = f"https://data.binance.vision/data/futures/um/daily/aggTrades/{SYM}/{SYM}-aggTrades-{d}.zip"; z = f"{OUT}/tmp_{SYM}_{d}.zip"
    r = subprocess.run(["curl", "-s", "--retry", "3", "-o", z, "-w", "%{http_code}", url], capture_output=True, text=True)
    if r.stdout != "200":
        if os.path.exists(z): os.remove(z)
        return "miss"
    with zipfile.ZipFile(z) as zz: raw = zz.open(zz.namelist()[0]).read()
    os.remove(z)
    hdr = 0 if raw[:3] == b"agg" else None
    t = pd.read_csv(io.BytesIO(raw), header=hdr, usecols=[1, 2, 5, 6], names=None if hdr == 0 else ["a", "p", "q", "f", "l", "ts", "m"]); t.columns = ["p", "q", "ts", "m"]
    sell = t.m.astype(str).str.lower().isin(["true", "1"]).to_numpy()            # buyer = maker -> seller was the aggressor
    mi = (t.ts.to_numpy() // 60000).astype(np.int64); lv = (np.floor(t.p.to_numpy() / BIN) * BIN).astype(np.float32); q = t.q.to_numpy()
    df = pd.DataFrame({"m": mi, "lv": lv, "b": np.where(sell, 0.0, q), "s": np.where(sell, q, 0.0)})
    levels = df.groupby(["m", "lv"], sort=True)[["b", "s"]].sum().astype("float32").reset_index()
    big = max(np.quantile(q, 0.999), FLOOR); isbig = q >= big
    mins = pd.DataFrame({"m": mi, "p": t.p.to_numpy(), "n": 1, "bb": np.where(isbig & ~sell, q, 0.0), "bs": np.where(isbig & sell, q, 0.0)})
    bar = mins.groupby("m").agg(o=("p", "first"), h=("p", "max"), l=("p", "min"), c=("p", "last"), n=("n", "sum"), big_buy=("bb", "sum"), big_sell=("bs", "sum")).astype("float32")
    pd.to_pickle({"bars": bar, "levels": levels, "big_size": float(big)}, f, compression="gzip"); return "ok"
if __name__ == "__main__":
    for d in pd.date_range(sys.argv[4], sys.argv[5]):
        t0 = time.time(); s = day(d.strftime("%Y-%m-%d")); print(d.date(), s, round(time.time() - t0, 1), "s", flush=True); time.sleep(0.3)
    print("DONE", flush=True)
