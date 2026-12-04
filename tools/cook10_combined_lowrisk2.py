import sys
src = open("combine.py").read(); exec(src[:src.index("rows = [run(m, h)")])
full = comp.copy(); out = []
for label, cols in (("pack only (19 EAs, no fades)", list(pack.columns)), ("pack + 3 outside sleeves", list(full.columns))):
    comp = full[cols]; mu = comp.mean()
    for h in (1.0, 0.5):
        for m in (0.4, 0.3, 0.25):
            r = run(m, h); r["book"] = label; out.append(r)
R = pd.DataFrame(out); pd.set_option("display.width", 200); print(R[["book", "multiplier", "edge", "ret_per_yr", "max_DD", "worst_day", "pass_pct", "fail_pct", "median_days_to_pass"]].to_string(index=False)); R.to_csv("combine2.csv", index=False)
