# Deribit BTC option trades (public history API): one compact file per UTC day with timestamp, instrument, iv, index price, amount.
# Sequential, paged (count=1000), small pause between calls. Usage: deribit_get.py START END
import sys, json, time, os, urllib.request, pandas as pd
URL = "https://history.deribit.com/api/v2/public/get_last_trades_by_currency_and_time?currency=BTC&kind=option&count=1000&sorting=asc&start_timestamp={a}&end_timestamp={b}"
def get(u):
    for k in range(5):
        try:
            with urllib.request.urlopen(u, timeout=60) as r: return json.loads(r.read())["result"]
        except Exception as e: time.sleep(2 * (k + 1))
    return None
for d in pd.date_range(sys.argv[1], sys.argv[2]):
    f = f"deribit/BTC-opt-{d.date()}.pkl"
    if os.path.exists(f): continue
    a = int(d.timestamp() * 1000); end = a + 86400000 - 1; rows = []
    while True:
        r = get(URL.format(a=a, b=end))
        if r is None: break
        tr = r["trades"]; rows += [(t["timestamp"], t["instrument_name"], t.get("iv"), t["index_price"], t["amount"]) for t in tr]
        if not r.get("has_more") or not tr: break
        a = tr[-1]["timestamp"] + 1; time.sleep(0.15)
    pd.DataFrame(rows, columns=["ts", "inst", "iv", "idx", "amt"]).drop_duplicates().to_pickle(f); print(d.date(), len(rows), flush=True); time.sleep(0.1)
print("DONE", flush=True)
