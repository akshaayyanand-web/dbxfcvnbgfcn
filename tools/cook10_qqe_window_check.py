"""Replay the QQE+SSL+WAE port on the user's TradingView window (16 Nov - 5 Dec 2026, BTCUSDT 5m, Binance spot daily klines in SCRATCH/k5new).
TradingView-style sizing: 2% of equity at risk per trade, 0.01% commission per side, $1,000 start.
Usage: python cook10_qqe_window_check.py SCRATCH_DIR"""
import sys, glob, os, zipfile
import numpy as np, pandas as pd
S = sys.argv[1]; __file__ = os.path.abspath(sys.argv[0])
exec(open(os.path.join(os.path.dirname(os.path.abspath(sys.argv[0])), 'cook10_qqe_ssl_wae.py')).read().rsplit('\nif __name__ == "__main__":', 1)[0])
fr = []
for f in sorted(glob.glob(os.path.join(S, 'k5new', '*.zip'))):
    x = pd.read_csv(f, header=None, usecols=[0, 1, 2, 3, 4]); x.columns = ['t', 'o', 'h', 'l', 'c']
    x['t'] = pd.to_datetime(x['t'], unit='ms' if x['t'].iloc[0] < 1e14 else 'us'); fr.append(x.set_index('t'))
df = pd.concat(fr).sort_index(); df = df[~df.index.duplicated()]
print('bars', df.index[0], '..', df.index[-1])
x = indicators(df)
tr = backtest(df, x)
w = tr[tr.time >= '2026-11-16'].reset_index(drop=True)
bh = df.c.iloc[-1] / df.o[df.index >= '2026-11-16'].iloc[0] - 1
print(f'BTC buy&hold Nov16->Dec4: {100*bh:+.1f}%')
def tv_equity(w, cap_notional):
    eq, pk, dd, rows = 1000.0, 1000.0, 0.0, []
    for _, t in w.iterrows():
        qty = eq * 0.02 / t.risk
        if cap_notional: qty = min(qty, eq / t.entry)          # margin 100%: notional <= equity
        pnl = qty * ((t.exit - t.entry) * t.dir - 0.0001 * (t.entry + t.exit))
        eq += pnl; pk = max(pk, eq); dd = min(dd, eq - pk); rows.append(pnl)
    p = pd.Series(rows)
    return eq, dd, p
for cap in (False, True):
    eq, dd, p = tv_equity(w, cap)
    print(f"{'notional capped at equity' if cap else 'no leverage cap        '}: trades {len(w)}, wins {(p>0).sum()} ({100*(p>0).mean():.1f}%), PnL {eq-1000:+.0f} ({(eq/1000-1)*100:+.1f}%), maxDD {dd:.0f}, PF {p[p>0].sum()/-p[p<0].sum():.2f}, best trade {p.max():+.0f}, PnL without best trade {p.sum()-p.max():+.0f}")
R = w.R_gross - 0.0002 * w.cost_frac
print('R per trade (0.02% RT):', round(R.mean(), 3), ' biggest R:', round(R.max(), 1), ' total R', round(R.sum(), 1), ' total R ex best', round(R.sum() - R.max(), 1))
b = w.loc[R.idxmax()]; print('best trade:', b.time, 'dir', b.dir, 'entry', b.entry, 'stop', b.stop, 'exit', b.exit, f'stop dist {100*b.risk/b.entry:.3f}%', 'bars', b.bars)
d = df[df.index >= '2026-11-16']
h1 = d.c.resample('1h').last().pct_change()
print('biggest 1h moves:'); print((100 * h1).round(2).abs().sort_values(ascending=False).head(6))
print('daily closes:'); print(d.c.resample('1D').last().round(0).to_string())
w['R'] = R
print(w.iloc[40:65][['time', 'dir', 'entry', 'stop', 'exit', 'bars', 'R']].round(3).to_string())
