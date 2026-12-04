import sys
src = open("combine.py").read(); exec(src[:src.index("rows = [run(m, h)")])
comp = P.copy(); wpack = W; mu = comp.mean()                          # all 21 original EAs incl. both Open Fades, book worst-intraday as is
pack = comp
out = [run(m, h) for h in (1.0, 0.5) for m in (0.4, 0.3, 0.25, 0.2)]
R = pd.DataFrame(out); pd.set_option("display.width", 200); print(R.to_string(index=False)); R.to_csv("combine27.csv", index=False)
risk21 = pd.read_csv("/home/user/dbxfcvnbgfcn/research/results/cook10/export/pack21_risk_table.csv").risk_per_trade_pct_of_balance.sum() / 100
add = 0.45 * 4 + 0.6 + 0.3
print(f"sum of preset risks: 21 EAs {risk21:.2f}% , 6 add-ons {add:.2f}% -> 27 EAs carry {100*add/risk21:.0f}% more risk per round of trades")
