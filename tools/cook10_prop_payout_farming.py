# "Eval-to-payout" farming: Monte Carlo of a typical $50K EOD futures prop account with a ZERO-gross-edge, high-variance strategy.
# All rules are parameters (firms differ and change rules). 100,000 independent attempts per scenario.
import numpy as np, pandas as pd
def run(risk, k, consistency, activation, eval_fee=100, cost=12, edge_R=0.0, n=100_000, seed=0):
    g = np.random.default_rng(seed); p = (1 + edge_R) / (k + 1)                      # win prob that gives the chosen gross edge per trade (in R)
    win, lose = k * risk - cost, -risk - cost
    passed = 0; payouts = np.zeros(n); days_eval = []
    for i in range(n):
        # evaluation: +$3,000 target, $2,000 trailing EOD drawdown, optional consistency (best day <= 50% of total profit at the target)
        bal = 0.0; peak = 0.0; best = 0.0; ok = False
        for d in range(60):
            x = win if g.random() < p else lose; bal += x; best = max(best, x)
            if bal <= peak - 2000: break
            peak = max(peak, bal)
            if bal >= 3000 and (not consistency or best <= 0.5 * bal): ok = True; break
        if not ok: continue
        passed += 1; days_eval.append(d + 1)
        # funded: start 0; trailing EOD floor -2000 that stops trailing at +100 (floor locks at 0 once the peak reaches +2,100)
        bal = 0.0; peak = 0.0; wins = 0; paid = 0.0; best = 0.0; prof_since = 0.0
        for d in range(250):
            x = win if g.random() < p else lose; bal += x; prof_since += x; best = max(best, x)
            floor = min(peak - 2000, 100) if peak < 2100 else 100
            if bal <= floor: break
            peak = max(peak, bal); wins += x >= 200
            if wins >= 5 and bal > 0 and (not consistency or best <= 0.5 * max(prof_since, 1e-9)):
                amt = min(0.5 * bal, 2000); paid += 0.9 * amt; bal -= amt; wins = 0; best = 0.0; prof_since = 0.0
                if paid >= 6 * 0.9 * 2000: break
        payouts[i] = paid
    net = payouts - eval_fee - (activation if True else 0) * 0
    net = np.where(payouts > 0, payouts - activation, 0.0) - eval_fee                   # activation paid only by those who pass (charged on funding)
    netf = []
    return dict(risk=risk, payoff=f"1:{k}", consistency=consistency, activation=activation, pass_pct=round(100 * passed / n, 1),
                funded_paid_pct=round(100 * (payouts > 0).sum() / max(passed, 1), 1), avg_payout_if_funded=round(payouts[payouts > 0].mean() if (payouts > 0).any() else 0),
                EV_per_attempt=round(payouts.mean() - eval_fee - activation * passed / n, 1), chance_any_cash_back=round(100 * (payouts > 0).mean(), 1))
rows = []
for cons in (False, True):
    for act in (0, 149):
        for risk, k in ((250, 3), (500, 3), (500, 5)):
            rows.append(run(risk, k, cons, act, n=40_000)); print(rows[-1], flush=True)
for e in (-0.05, 0.05):
    r = run(500, 3, False, 149, edge_R=e, n=40_000); r["note"] = f"gross edge {e:+.2f}R"; rows.append(r); print(r, flush=True)
R = pd.DataFrame(rows); pd.set_option("display.width", 220); print(R.to_string(index=False)); R.to_csv("propfarm.csv", index=False)
