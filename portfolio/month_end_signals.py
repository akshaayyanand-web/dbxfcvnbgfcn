"""40/40/20 core-satellite book - month-end signal calculator (Irish UCITS ETFs on the LSE, USD lines).

Run on (or just after) the last trading day of each month:
    python month_end_signals.py
    python month_end_signals.py --hold CSPX=40000 CNDX=0 IGLN=20000 IB01=40000      # current USD values -> trade list

Rules (the ones tested 2011-2026 in research/results/cook10/blueprint_book.csv):
  Sleeve 1 (40%): CSPX if CSPX closed above its 200-day simple moving average, else IB01.
  Sleeve 2 (40%): dual momentum - the best 12-month return among CNDX, CSPX, IGLN; hold it if that return beats IB01's, else IB01.
  Sleeve 3 (20%): IGLN if IGLN closed above its 100-day simple moving average, else IB01.
  Rebalancing: trade whenever a sleeve's holding changes; otherwise bring weights back to 40/40/20 once a quarter
  (or, to trade less, only when a sleeve has drifted more than 5 percentage points - not separately tested).

Prices: Yahoo Finance daily closes (free, unofficial; check the printed prices against IBKR before trading).
Accumulating ETFs reinvest dividends, so price return = total return. Standard library only (no installs needed).
This is a research tool, not financial advice. The rules are mechanical; past results do not guarantee future ones.
"""
import argparse, json, sys, urllib.request
from datetime import datetime, timezone

TICKERS = {"CSPX": "CSPX.L", "CNDX": "CNDX.L", "IGLN": "IGLN.L", "IB01": "IB01.L"}


def closes(symbol):
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?range=2y&interval=1d"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        res = json.loads(r.read())["chart"]["result"][0]
    ts, cl = res["timestamp"], res["indicators"]["quote"][0]["close"]
    rows = [(datetime.fromtimestamp(t, timezone.utc).date(), c) for t, c in zip(ts, cl) if c is not None]
    return rows                                                     # oldest -> newest


def sma(vals, n):
    return sum(vals[-n:]) / n if len(vals) >= n else None


def ret_12m(rows, asof):
    target = asof.replace(year=asof.year - 1)
    past = [c for d, c in rows if d <= target]
    now = [c for d, c in rows if d <= asof]
    return (now[-1] / past[-1] - 1) if past and now else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--asof", help="signal date YYYY-MM-DD (default: latest close)")
    ap.add_argument("--hold", nargs="*", default=[], help="current holdings in USD, e.g. CSPX=40000 IGLN=20000")
    a = ap.parse_args()
    data = {k: closes(v) for k, v in TICKERS.items()}
    asof = datetime.strptime(a.asof, "%Y-%m-%d").date() if a.asof else min(rows[-1][0] for rows in data.values())
    data = {k: [(d, c) for d, c in rows if d <= asof] for k, rows in data.items()}
    px = {k: rows[-1][1] for k, rows in data.items()}
    print(f"Signals as of {asof} (last close of each ETF on or before that day)\n")
    for k in TICKERS:
        print(f"  {k}: close {px[k]:.4f} on {data[k][-1][0]}")

    c = [x for _, x in data["CSPX"]]; s200 = sma(c, 200)
    s1 = "CSPX" if s200 and c[-1] > s200 else "IB01"
    print(f"\nSleeve 1 (40%): CSPX {c[-1]:.2f} vs 200-day SMA {s200:.2f} -> {s1}")

    r = {k: ret_12m(data[k], asof) for k in TICKERS}
    best = max(("CNDX", "CSPX", "IGLN"), key=lambda k: r[k])
    s2 = best if r[best] > r["IB01"] else "IB01"
    print("Sleeve 2 (40%): 12-month returns " + ", ".join(f"{k} {100*r[k]:+.1f}%" for k in TICKERS) + f" -> best {best} -> {s2}")

    g = [x for _, x in data["IGLN"]]; s100 = sma(g, 100)
    s3 = "IGLN" if s100 and g[-1] > s100 else "IB01"
    print(f"Sleeve 3 (20%): IGLN {g[-1]:.2f} vs 100-day SMA {s100:.2f} -> {s3}")

    target = {k: 0.0 for k in TICKERS}
    for etf, w in ((s1, .4), (s2, .4), (s3, .2)):
        target[etf] += w
    print("\nTARGET WEIGHTS: " + "  ".join(f"{k} {100*w:.0f}%" for k, w in target.items() if w))

    if a.hold:
        hold = {k: 0.0 for k in TICKERS}
        for h in a.hold:
            k, v = h.split("="); hold[k.upper()] = float(v)
        tot = sum(hold.values())
        print(f"\nPortfolio value ${tot:,.0f}. Trades to reach the targets (limit orders, LSE, USD lines):")
        drift = max(abs(hold[k] / tot - target[k]) for k in TICKERS) if tot else 0
        for k in TICKERS:
            diff = target[k] * tot - hold[k]
            if abs(diff) >= 1:
                print(f"  {'BUY ' if diff > 0 else 'SELL'} {k}: ${abs(diff):,.0f}  (~{abs(diff)/px[k]:.1f} units at {px[k]:.2f})")
        print(f"\nLargest weight gap: {100*drift:.1f} percentage points. If no sleeve changed its holding this month and it is not a quarter-end,"
              f" you may skip trading while the gap is under 5 points.")


if __name__ == "__main__":
    sys.exit(main())
