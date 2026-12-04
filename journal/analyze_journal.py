"""Trade-journal analyser for the prop-firm plan. Standard library only.
Usage:  python analyze_journal.py trades.csv [--risk 150] [--dd 2000] [--target 3000]

Columns (see trades_TEMPLATE.csv): date, time_ny (HH:MM), market, setup (failed_auction | delta_surge | other), direction (long/short),
level (PDH/PDL/VAH/VAL/none), entry, stop, target, exit, contracts, point_value ($ per point per contract: MNQ 2, NQ 20, MES 5, ES 50),
commission_usd (round trip, all contracts), gamma (pos/neg/unknown), delta_z, absorption_ok (y/n), mode (replay/sim/eval/funded), notes.

Reports R per trade (gross and after commission), win rate, expectancy, t-score, worst losing streak, drawdown, breakdowns by setup / level /
gamma regime / hour / mode, the GO / NO-GO check for buying evaluations, and a bootstrap of your own trades through an end-of-day prop account.
"""
import argparse, csv, math, random, statistics as st
from collections import defaultdict

def load(path):
    rows = []
    with open(path, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if not r.get("entry") or "EXAMPLE" in (r.get("notes") or "").upper(): continue
            d = 1 if r["direction"].strip().lower().startswith("l") else -1
            e, s, x = float(r["entry"]), float(r["stop"]), float(r["exit"]); q = float(r.get("contracts") or 1); pv = float(r.get("point_value") or 1)
            risk = abs(e - s)
            if risk <= 0: continue
            g = d * (x - e) / risk; com = float(r.get("commission_usd") or 0); net = g - com / (risk * pv * q)
            rows.append(dict(r, R=g, Rn=net, usd=d * (x - e) * pv * q - com, risk_usd=risk * pv * q))
    return rows

def summary(rows, label):
    if not rows: return f"{label:28s} no trades"
    R = [x["Rn"] for x in rows]; n = len(R); m = sum(R) / n; sd = st.stdev(R) if n > 1 else 0
    t = m / sd * math.sqrt(n) if sd > 0 else float("nan"); win = 100 * sum(r > 0 for r in R) / n
    return f"{label:28s} n={n:4d}  win {win:5.1f}%  avg {m:+.3f}R  total {sum(R):+7.1f}R  t {t:+.2f}  ${sum(x['usd'] for x in rows):+,.0f}"

def streak(R):
    best = cur = 0
    for r in R: cur = cur + 1 if r <= 0 else 0; best = max(best, cur)
    return best

def max_dd(R):
    eq = peak = dd = 0.0
    for r in R: eq += r; peak = max(peak, eq); dd = min(dd, eq - peak)
    return dd

def prop_bootstrap(R, risk, dd, target, n=20000, seed=1):
    g = random.Random(seed); passed = 0; lens = []
    for _ in range(n):
        bal = peak = 0.0
        for k in range(400):
            bal += g.choice(R) * risk
            if bal <= peak - dd: break
            peak = max(peak, bal)
            if bal >= target: passed += 1; lens.append(k + 1); break
    return 100 * passed / n, (st.median(lens) if lens else float("nan"))

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("csv"); ap.add_argument("--risk", type=float, default=150); ap.add_argument("--dd", type=float, default=2000)
    ap.add_argument("--target", type=float, default=3000); a = ap.parse_args()
    rows = load(a.csv)
    if not rows: print("No trades found (example rows are ignored)."); return
    rows.sort(key=lambda x: (x["date"], x.get("time_ny", ""))); R = [x["Rn"] for x in rows]
    print(summary(rows, "ALL TRADES (after commission)"))
    print(f"{'':28s} gross avg {sum(x['R'] for x in rows)/len(rows):+.3f}R | worst losing streak {streak(R)} | max drawdown {max_dd(R):+.1f}R")
    for key in ("setup", "level", "gamma", "absorption_ok", "mode", "market"):
        grp = defaultdict(list)
        for x in rows: grp[(x.get(key) or "?").strip().lower()].append(x)
        print(f"\nby {key}:"); [print(summary(v, f"  {k}")) for k, v in sorted(grp.items())]
    grp = defaultdict(list)
    for x in rows: grp[(x.get("time_ny") or "??")[:2] + ":00"].append(x)
    print("\nby hour (NY):"); [print(summary(v, f"  {k}")) for k, v in sorted(grp.items())]
    practice = [x["Rn"] for x in rows if (x.get("mode") or "").lower() in ("replay", "sim")]
    n, m = len(practice), (sum(practice) / len(practice) if practice else 0)
    ok = n >= 50 and m >= 0.2 and streak(practice) <= 6
    print(f"\nGO / NO-GO for buying evaluations (replay/sim trades only): {n} trades (need >= 50), avg {m:+.3f}R (need >= +0.20R), "
          f"worst streak {streak(practice) if practice else 0} (need <= 6)  ->  {'GO' if ok else 'NO-GO: keep practising / fix the setup'}")
    if len(R) >= 20:
        p, med = prop_bootstrap(R, a.risk, a.dd, a.target)
        print(f"Bootstrap of YOUR trades through a ${a.dd:,.0f}-drawdown / ${a.target:,.0f}-target account at ${a.risk:,.0f} risk per trade: "
              f"pass {p:.0f}% of the time, median {med} trades to pass (fail = the rest).")

if __name__ == "__main__":
    main()
